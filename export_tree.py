

#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Экспорт дерева проекта в один UTF-8 .txt в формате «запроса для GPT» (по-русски).
ПО УМОЛЧАНИЮ: сохраняет ТОЛЬКО на Рабочий стол: ~/Desktop/parent_<ИМЯ_ПАПКИ>.txt (перезапись).
Можно указать явный путь через --output для записи в один файл.
"""

from __future__ import annotations
import argparse
import datetime as dt
import fnmatch
import os
import sys
import traceback
from pathlib import Path

# --- Defaults ---
DEFAULT_IGNORE_DIRS = {
    ".git", ".hg", ".svn", ".idea", ".vscode",
    "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".cache",
    "node_modules", "dist", "build", "out", "target",
    ".venv", "venv", "env", ".env", ".conda", ".tox",
    ".ipynb_checkpoints"
}

DEFAULT_EXCLUDE_GLOBS = [
    "*.pyc", "*.pyo", "*.pyd",
    "*.jpg", "*.jpeg", "*.png", "*.gif", "*.bmp", "*.tiff", "*.webp", "*.ico",
    "*.pdf", "*.zip", "*.rar", "*.7z", "*.tar", "*.gz", "*.xz",
    "*.woff", "*.woff2", "*.ttf", "*.otf",
    "*.mp3", "*.wav", "*.ogg", "*.flac",
    "*.mp4", "*.mov", "*.avi", "*.mkv",
    "*.exe", "*.dll", "*.so", "*.dylib", "*.bin", "*.class"
]

# Текстовые расширения
DEFAULT_INCLUDE_EXTS = {
    # code
    ".py", ".ipynb", ".js", ".jsx", ".ts", ".tsx", ".java", ".c", ".h", ".cpp", ".hpp",
    ".cs", ".go", ".rs", ".swift", ".kt", ".kts", ".php", ".rb", ".m", ".mm", ".sh", ".bat", ".ps1",
    # web
    ".html", ".htm", ".css", ".scss", ".sass", ".less",
    # config / data
    ".json", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".conf", ".env",
    ".csv", ".tsv", ".sql", ".xml",
    # docs
    ".md", ".rst", ".txt", ".log", ".gitignore", ".gitattributes", ".editorconfig",
    ".license", ".licence"
}

SPECIAL_NAME_WHITELIST = {
    "makefile", "dockerfile", "license", "licence", "readme", "changelog"
}

DEFAULT_MAX_SIZE = 2 * 1024 * 1024  # 2 МБ
FALLBACK_ENCODINGS = ("utf-8", "utf-8-sig", "cp1251", "cp866", "latin-1")


# --- Utils ---
def get_desktop_path() -> Path:
    p = Path.home() / "Desktop"
    try:
        p.mkdir(parents=True, exist_ok=True)
    except Exception:
        p = Path.cwd()
    return p

def sanitize_name(name: str) -> str:
    # Разрешим буквы/цифры (включая кириллицу), пробел, точку, дефис, подчёркивание, скобки.
    return "".join(ch if (ch.isalnum() or ch in " .-_()") else "_" for ch in name) or "root"

def default_output_for_root(root: Path) -> Path:
    base = f"parent_{sanitize_name(root.name)}.txt"
    return get_desktop_path() / base

def is_probably_binary(sample: bytes) -> bool:
    if not sample:
        return False
    if b"\x00" in sample:
        return True
    text_whitelist = {9, 10, 13}
    non_text = 0
    for b in sample:
        if b in text_whitelist:
            continue
        if b < 32 or b > 226:  # допускаем много юникода
            non_text += 1
    return (non_text / max(1, len(sample))) > 0.30

def read_text_safely(path: Path) -> tuple[str, str]:
    data = path.read_bytes()
    for enc in FALLBACK_ENCODINGS:
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace"), "utf-8(replace)"

def should_skip_by_glob(path: Path, patterns: list[str]) -> bool:
    s = str(path)
    return any(fnmatch.fnmatch(s, pat) for pat in patterns)

def should_include_file(path: Path, include_exts: set[str], exclude_exts: set[str]) -> bool:
    name = path.name
    ext = path.suffix.lower()
    if ext in exclude_exts:
        return False
    if ext in include_exts:
        return True
    stem_lower = path.stem.lower()
    name_lower = name.lower()
    if ext == "" and (stem_lower in SPECIAL_NAME_WHITELIST or name_lower in SPECIAL_NAME_WHITELIST):
        return True
    if name_lower.startswith(".env") or name_lower.startswith(".gitignore"):
        return True
    return False

def guess_fence_lang(path: Path) -> str:
    ext = path.suffix.lower()
    mapping = {
        ".py": "python", ".ipynb": "json", ".js": "javascript", ".jsx": "jsx",
        ".ts": "ts", ".tsx": "tsx", ".java": "java", ".c": "c", ".h": "c",
        ".cpp": "cpp", ".hpp": "cpp", ".cs": "csharp", ".go": "go", ".rs": "rust",
        ".swift": "swift", ".kt": "kotlin", ".kts": "kotlin", ".php": "php",
        ".rb": "ruby", ".m": "objectivec", ".mm": "objectivec", ".sh": "bash",
        ".bat": "batch", ".ps1": "powershell", ".html": "html", ".htm": "html",
        ".css": "css", ".scss": "scss", ".sass": "sass", ".less": "less",
        ".json": "json", ".yml": "yaml", ".yaml": "yaml", ".toml": "toml",
        ".ini": "ini", ".cfg": "ini", ".conf": "ini", ".csv": "csv", ".tsv": "text",
        ".sql": "sql", ".xml": "xml", ".md": "markdown", ".rst": "text",
        ".txt": "text", ".gitignore": "text", ".gitattributes": "text",
        ".editorconfig": "ini", ".license": "text", ".licence": "text",
    }
    return mapping.get(ext, "text")

def pick_directory_with_gui() -> Path | None:
    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception:
        return None
    root = tk.Tk()
    root.withdraw()
    root.update_idletasks()
    path = filedialog.askdirectory(title="Выберите корневую папку для экспорта")
    root.destroy()
    return Path(path) if path else None

def notify_gui(message: str) -> None:
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showinfo("Готово", message)
        root.destroy()
    except Exception:
        pass


# --- Writers (GPT-style) ---
def write_folder_block(out, root: Path, current_dir: Path, dirnames: list[str], filenames: list[str]) -> None:
    def rel(p: Path) -> Path:
        return p.relative_to(root) if (root in p.parents or p == root) else p
    out.write("\n\n# Папка\n")
    out.write(f"Путь к папке: `{rel(current_dir)}`\n")
    out.write("Содержимое папки:\n")
    if not dirnames and not filenames:
        out.write("- (пусто)\n"); return
    for d in sorted(dirnames):
        out.write(f"- Папка: `{rel(current_dir / d)}`\n")
    for f in sorted(filenames):
        out.write(f"- Файл: `{rel(current_dir / f)}`\n")

def write_file_block(out, root: Path, fpath: Path, size: int, mtime: str, text: str, used_enc: str) -> None:
    rel = fpath.relative_to(root) if (root in fpath.parents or fpath == root) else fpath
    lang = guess_fence_lang(fpath)
    out.write("\n## Файл\n")
    out.write(f"Путь к файлу: `{rel}`\n")
    out.write(f"Метаданные: размер {size} байт; изменён: {mtime}; кодировка: {used_enc}\n")
    out.write("Содержимое файла:\n")
    out.write(f"```{lang}\n")
    out.write(text)
    if not text.endswith("\n"):
        out.write("\n")
    out.write("```\n")

def write_file_skipped(out, root: Path, fpath: Path, reason: str) -> None:
    rel = fpath.relative_to(root) if (root in fpath.parents or fpath == root) else fpath
    out.write("\n## Файл (пропущен)\n")
    out.write(f"Путь к файлу: `{rel}`\n")
    out.write(f"Причина: {reason}\n")

def walk_and_export_gpt(
    out,
    root: Path,
    include_exts: set[str],
    exclude_exts: set[str],
    ignore_dirs: set[str],
    exclude_globs: list[str],
    max_size: int,
    follow_symlinks: bool,
    include_all_text_like: bool,
    list_folders: bool,
    output_path: Path
) -> None:
    ts = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    out.write("## ЗАПРОС ДЛЯ GPT: Экспорт проекта\n\n")
    out.write("_Подставьте свою задачу здесь:_ **[МОЙ ВОПРОС ДЛЯ GPT]**\n\n")
    out.write("Ниже приведены структура папок и содержимое файлов проекта. ")
    out.write("Используй эти данные, чтобы решить мою задачу. ")
    out.write("Каждый блок помечен и на русском: сначала идут папки и их содержимое, затем файлы и их содержимое в кодовых блоках Markdown.\n\n")
    out.write("### Контекст экспорта\n")
    out.write(f"- Корневая папка: `{root}`\n")
    out.write(f"- Время экспорта: {ts}\n")
    out.write(f"- Лимит размера файла: {max_size} байт\n")
    out.write(f"- Режим включения: {'все текстоподобные (с проверкой на бинарность)' if include_all_text_like else 'только указанные расширения'}\n")
    out.write(f"- Игнорируемые папки: {', '.join(sorted(ignore_dirs)) if ignore_dirs else '(нет)'}\n")
    out.write(f"- Исключающие GLOB-паттерны: {', '.join(exclude_globs) if exclude_globs else '(нет)'}\n")
    out.write(f"- Куда сохранено: {output_path}\n")

    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=follow_symlinks):
        dirnames[:] = [d for d in dirnames if d not in ignore_dirs]
        current_dir = Path(dirpath)
        pruned = []
        for d in dirnames:
            cand = current_dir / d
            if should_skip_by_glob(cand, exclude_globs):
                continue
            pruned.append(d)
        dirnames[:] = pruned

        visible_files = [f for f in filenames if not should_skip_by_glob(current_dir / f, exclude_globs)]
        if list_folders:
            write_folder_block(out, root, current_dir, dirnames, visible_files)

        for fname in filenames:
            fpath = current_dir / fname
            if should_skip_by_glob(fpath, exclude_globs):
                continue
            try:
                if fpath.is_symlink() and not follow_symlinks:
                    write_file_skipped(out, root, fpath, "симлинк (отключено следование)"); continue
                try:
                    st = fpath.stat()
                    size = st.st_size
                    mtime = dt.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
                except FileNotFoundError:
                    write_file_skipped(out, root, fpath, "файл недоступен (гонка/битая ссылка)"); continue

                ext = fpath.suffix.lower()
                include_this = should_include_file(fpath, include_exts, set()) if not include_all_text_like else True
                if not include_all_text_like and (not include_this or ext in exclude_exts):
                    write_file_skipped(out, root, fpath, "пропущен по расширению/настройкам"); continue

                if size > max_size:
                    write_file_skipped(out, root, fpath, f"слишком большой (> {max_size} байт)"); continue

                if include_all_text_like:
                    try:
                        with fpath.open("rb") as fh:
                            sample = fh.read(8192)
                        if is_probably_binary(sample):
                            write_file_skipped(out, root, fpath, "похож на бинарный"); continue
                    except Exception as e:
                        write_file_skipped(out, root, fpath, f"не удалось прочитать ({e})"); continue

                text, used_enc = read_text_safely(fpath)
                write_file_block(out, root, fpath, size, mtime, text, used_enc)
            except Exception as e:
                rel = fpath.relative_to(root) if (root in fpath.parents or fpath == root) else fpath
                out.write("\n## Файл (ошибка чтения)\n")
                out.write(f"Путь к файлу: `{rel}`\n")
                out.write(f"Ошибка: {e}\n")
                out.write("Трассировка:\n```\n")
                out.write("".join(traceback.format_exc()))
                out.write("```\n")


# --- CLI ---
def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Экспортирует дерево проекта в .txt (русский «запрос для GPT»). "
                    "По умолчанию пишет ТОЛЬКО на Desktop в файл parent_<ИМЯ_ПАПКИ>.txt (перезапись)."
    )
    p.add_argument("--root", type=str, help="Корневая папка. Если не указана — появится окно выбора.")
    p.add_argument("--output", type=str, help="Если указан, пишет ТОЛЬКО в этот путь (перезапись).")
    p.add_argument("--include-exts", type=str,
                   help="Через запятую: .py,.txt,...  (по умолчанию преднастроенный список). "
                        "Укажи 'ALL' чтобы включать любые текстовые (с проверкой на бинарность).")
    p.add_argument("--exclude-exts", type=str, default="", help="Через запятую исключаемые расширения.")
    p.add_argument("--ignore-dirs", type=str, default="", help="Через запятую имена папок для полного пропуска.")
    p.add_argument("--exclude-globs", type=str, default="", help="Через запятую glob-паттерны исключения.")
    p.add_argument("--max-size-mb", type=float, default=DEFAULT_MAX_SIZE / (1024 * 1024),
                   help=f"Лимит размера файла (МБ), по умолчанию {DEFAULT_MAX_SIZE / (1024*1024):.1f}.")
    p.add_argument("--follow-symlinks", action="store_true", help="Следовать по симлинкам.")
    p.add_argument("--no-folders", action="store_true", help="Не печатать блоки с перечнем содержимого папок.")
    p.add_argument("--no-gui", action="store_true", help="Не открывать окно, если --root не указан.")
    return p.parse_args()


def main() -> int:
    args = parse_args()

    # Определяем корень
    if args.root:
        root = Path(args.root).expanduser().resolve()
    else:
        root = None
        if not args.no_gui:
            root = pick_directory_with_gui()
        if root is None:
            print("Папка не выбрана. Можно указать через --root /path/to/dir", file=sys.stderr)
            return 1
    if not root.exists() or not root.is_dir():
        print(f"Некорректная папка: {root}", file=sys.stderr); return 1

    # Включение/исключение
    include_all_text_like = False
    if args.include_exts:
        if args.include_exts.strip().upper() == "ALL":
            include_exts = set(); include_all_text_like = True
        else:
            include_exts = { (("." + e.strip().lower()) if not e.strip().startswith(".") else e.strip().lower())
                             for e in args.include_exts.split(",") if e.strip() }
    else:
        include_exts = set(DEFAULT_INCLUDE_EXTS)

    exclude_exts = { (("." + e.strip().lower()) if not e.strip().startswith(".") else e.strip().lower())
                     for e in args.exclude_exts.split(",") if e.strip() }

    ignore_dirs = set(DEFAULT_IGNORE_DIRS)
    if args.ignore_dirs:
        for name in args.ignore_dirs.split(","):
            name = name.strip()
            if name: ignore_dirs.add(name)

    exclude_globs = list(DEFAULT_EXCLUDE_GLOBS)
    if args.exclude_globs:
        exclude_globs += [g.strip() for g in args.exclude_globs.split(",") if g.strip()]

    max_size = int(args.max_size_mB * 1024 * 1024) if hasattr(args, "max_size_mB") else int(args.max_size_mb * 1024 * 1024)

    # Куда писать: ТОЛЬКО Desktop (если не указан --output)
    if args.output:
        out_path = Path(args.output).expanduser().resolve()
    else:
        out_path = default_output_for_root(root)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        with out_path.open("w", encoding="utf-8", newline="\n") as out:
            walk_and_export_gpt(
                out=out,
                root=root,
                include_exts=include_exts,
                exclude_exts=exclude_exts,
                ignore_dirs=ignore_dirs,
                exclude_globs=exclude_globs,
                max_size=max_size,
                follow_symlinks=args.follow_symlinks,
                include_all_text_like=include_all_text_like,
                list_folders=not args.no_folders,
                output_path=out_path
            )
    except KeyboardInterrupt:
        print("\nОстановлено пользователем.", file=sys.stderr); return 130

    msg = f"Экспорт завершён.\n- {out_path}"
    print(msg)
    notify_gui(msg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
