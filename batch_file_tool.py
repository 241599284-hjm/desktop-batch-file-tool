"""Desktop Batch File Tool: batch rename, organize, and convert CSV encodings.

A small Tkinter desktop app for people who do not have Python installed
(packaged as a single-file Windows .exe with PyInstaller). The same file also
provides a command-line mode so the core logic can be tested headlessly.

Safety design
-------------
- Preview first: every operation builds a *plan* (dry-run) listing exactly
  what would change. Nothing on disk is touched until the user confirms
  (GUI "Apply" button / CLI ``--apply`` flag).
- Never overwrite: if a destination name is already taken, a numeric suffix
  (``_1``, ``_2``, ...) is added instead, and the plan says so.
- Encoding conversion writes to a ``converted_<encoding>`` subfolder by
  default; in-place conversion is opt-in and keeps a ``.bak`` backup.
- Every run produces a plain-text log of planned / done / skipped / error
  items.

Usage
-----
    python batch_file_tool.py                 # open the GUI (double-click .exe)
    python batch_file_tool.py --demo          # run the bundled demo end to end
    python batch_file_tool.py rename <dir> --prefix project_ --numbering
    python batch_file_tool.py rename <dir> --find " " --replace "_" --apply
    python batch_file_tool.py organize <dir> [--apply]
    python batch_file_tool.py convert-encoding <dir> --from gbk --to utf-8 [--apply]

Without ``--apply`` the CLI only previews (dry-run) and changes nothing.
Core logic (plan_*/apply_actions) is GUI-free pure functions over pathlib;
Tkinter is imported lazily inside launch_gui() so the CLI works on headless
machines without a display or even without Tkinter installed.
"""

from __future__ import annotations

import argparse
import base64
import codecs
import logging
import shutil
import sys
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

__version__ = "0.1.0"

APP_NAME = "Desktop Batch File Tool"

# Library-style logging: silent by default (the CLI/GUI report results via
# ApplyResult lines); `cli_main --verbose` turns it on for diagnostics.
logger = logging.getLogger(__name__)
logger.addHandler(logging.NullHandler())
LOG_FILENAME = "batch_file_tool_log.txt"
CLI_LOG_FILENAME = "batch_file_tool_cli.log"

# Extension -> subfolder used by "organize". Anything unlisted goes to "other".
CATEGORIES: dict[str, tuple[str, ...]] = {
    "images": (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".svg", ".webp"),
    "documents": (".pdf", ".doc", ".docx", ".txt", ".md", ".rtf", ".odt"),
    "spreadsheets": (".csv", ".xls", ".xlsx", ".ods"),
    "presentations": (".ppt", ".pptx", ".odp"),
    "archives": (".zip", ".rar", ".7z", ".tar", ".gz"),
    "audio": (".mp3", ".wav", ".flac", ".m4a"),
    "video": (".mp4", ".mov", ".avi", ".mkv"),
    "code": (".py", ".js", ".html", ".css", ".json"),
}
EXT_TO_FOLDER = {ext: folder for folder, exts in CATEGORIES.items() for ext in exts}
INVALID_NAME_CHARS = '<>:"/\\|?*'


def _app_dir() -> Path:
    """Folder the program lives in (the .exe folder when frozen)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _resource_dir() -> Path:
    """Folder holding bundled files (PyInstaller one-file extraction dir)."""
    return Path(getattr(sys, "_MEIPASS", _app_dir()))


BASE_DIR = _app_dir()


def _output_dir() -> Path:
    """Writable output folder next to the program, falling back to home."""
    for candidate in (BASE_DIR / "output", Path.home() / "DesktopBatchFileTool_output"):
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return candidate
        except OSError:
            continue
    return Path.home()


def default_folder() -> Path:
    """Sensible starting folder for the GUI file picker.

    A ``sample_data`` folder next to the program wins (so the bundled demo is
    one click away); otherwise start in the user's home folder. The bundled
    copy inside a frozen .exe is deliberately *not* used here because it
    lives in a temporary extraction folder that disappears on exit.
    """
    sample = BASE_DIR / "sample_data"
    if sample.is_dir():
        return sample
    return Path.home()


# --------------------------------------------------------------------------
# Core logic (no GUI, no printing): build a plan, then apply it.
# --------------------------------------------------------------------------

@dataclass
class Action:
    """One planned file operation."""

    kind: str  # "rename" | "organize" | "convert"
    source: Path
    dest: Path
    note: str = ""
    status: str = "ready"  # "ready" | "skip"
    from_encoding: str = ""
    to_encoding: str = ""
    in_place: bool = False

    def describe(self, folder: Path) -> str:
        """One-line human-readable form, paths relative to *folder*."""
        def rel(p: Path) -> str:
            try:
                return str(p.relative_to(folder))
            except ValueError:
                return str(p)

        verb = {"rename": "RENAME", "organize": "MOVE", "convert": "CONVERT"}[self.kind]
        if self.status == "skip":
            return f"[SKIP] {rel(self.source)} -- {self.note}"
        line = f"{verb} {rel(self.source)} -> {rel(self.dest)}"
        if self.note:
            line += f"  ({self.note})"
        return line


def _check_folder(folder: Path) -> Path:
    folder = Path(folder).expanduser()
    if not folder.exists():
        raise ValueError(f"Folder does not exist: {folder}")
    if not folder.is_dir():
        raise ValueError(f"Not a folder: {folder}")
    return folder.resolve()


def _top_level_files(folder: Path, pattern: str = "*") -> list[Path]:
    """Files directly inside *folder* (subfolders are never touched)."""
    return sorted(
        (p for p in folder.glob(pattern) if p.is_file()),
        key=lambda p: p.name.casefold(),
    )


def _unique_dest(dest: Path, reserved: set[Path]) -> tuple[Path, bool]:
    """Return a destination that overwrites nothing, plus whether it changed."""
    candidate, n = dest, 1
    while candidate in reserved or candidate.exists():
        candidate = dest.with_name(f"{dest.stem}_{n}{dest.suffix}")
        n += 1
    reserved.add(candidate)
    return candidate, candidate != dest


def _validate_name_part(value: str, label: str) -> None:
    bad = sorted(set(value) & set(INVALID_NAME_CHARS))
    if bad:
        raise ValueError(f"{label} contains characters not allowed in file "
                         f"names: {' '.join(bad)}")


def plan_rename(
    folder: Path,
    prefix: str = "",
    suffix: str = "",
    find: str = "",
    replace: str = "",
    numbering: bool = False,
    start: int = 1,
    digits: int = 3,
    extensions: tuple[str, ...] = (),
) -> list[Action]:
    """Plan a batch rename of top-level files in *folder*.

    New name = prefix + [number + "_"] + stem(with find->replace) + suffix + ext.
    ``extensions`` (e.g. ``(".txt", ".csv")``) limits which files are renamed.
    """
    folder = _check_folder(folder)
    for value, label in ((prefix, "Prefix"), (suffix, "Suffix"), (replace, "Replace text")):
        _validate_name_part(value, label)
    if not (prefix or suffix or find or numbering):
        raise ValueError("Nothing to do: give a prefix, suffix, find/replace, "
                         "or turn numbering on.")
    wanted = {e.lower() if e.startswith(".") else f".{e.lower()}" for e in extensions}

    actions: list[Action] = []
    reserved: set[Path] = set()
    number = start
    for src in _top_level_files(folder):
        if src.name == LOG_FILENAME:
            actions.append(Action("rename", src, src, "tool log file", "skip"))
            continue
        if wanted and src.suffix.lower() not in wanted:
            continue
        stem = src.stem.replace(find, replace) if find else src.stem
        num = f"{number:0{digits}d}_" if numbering else ""
        number += 1
        new_name = f"{prefix}{num}{stem}{suffix}{src.suffix}"
        if new_name == src.name:
            actions.append(Action("rename", src, src, "name unchanged", "skip"))
            continue
        dest, adjusted = _unique_dest(folder / new_name, reserved)
        note = "name taken, suffix added" if adjusted else ""
        actions.append(Action("rename", src, dest, note))
    return actions


def plan_organize(folder: Path) -> list[Action]:
    """Plan moving top-level files into category subfolders by extension."""
    folder = _check_folder(folder)
    actions: list[Action] = []
    reserved: set[Path] = set()
    for src in _top_level_files(folder):
        if src.name == LOG_FILENAME:
            actions.append(Action("organize", src, src, "tool log file", "skip"))
            continue
        sub = EXT_TO_FOLDER.get(src.suffix.lower(), "other")
        dest, adjusted = _unique_dest(folder / sub / src.name, reserved)
        note = "name taken, suffix added" if adjusted else ""
        actions.append(Action("organize", src, dest, note))
    return actions


def plan_convert_encoding(
    folder: Path,
    from_encoding: str,
    to_encoding: str,
    pattern: str = "*.csv",
    in_place: bool = False,
    out_dir: Path | None = None,
) -> list[Action]:
    """Plan re-encoding matching files from one text encoding to another.

    Files are test-decoded during planning so undecodable files are reported
    as skipped in the preview instead of failing halfway through applying.
    Default output is ``<folder>/converted_<to-encoding>/``; ``in_place``
    rewrites the originals (a ``.bak`` backup is kept when applying).
    """
    folder = _check_folder(folder)
    for enc in (from_encoding, to_encoding):
        try:
            codecs.lookup(enc)
        except LookupError:
            raise ValueError(f"Unknown encoding: {enc}") from None
    if codecs.lookup(from_encoding).name == codecs.lookup(to_encoding).name:
        raise ValueError("Source and target encodings are the same.")

    dest_dir = Path(out_dir).expanduser() if out_dir else folder / f"converted_{to_encoding.lower()}"
    actions: list[Action] = []
    reserved: set[Path] = set()
    for src in _top_level_files(folder, pattern):
        try:
            src.read_bytes().decode(from_encoding)  # strict: catch bad files early
        except (UnicodeDecodeError, LookupError) as exc:
            actions.append(Action("convert", src, src,
                                  f"cannot decode as {from_encoding}: {exc}", "skip"))
            continue
        if in_place:
            actions.append(Action("convert", src, src, "in place, .bak backup kept",
                                  from_encoding=from_encoding,
                                  to_encoding=to_encoding, in_place=True))
        else:
            dest, adjusted = _unique_dest(dest_dir / src.name, reserved)
            note = "name taken, suffix added" if adjusted else ""
            actions.append(Action("convert", src, dest, note,
                                  from_encoding=from_encoding, to_encoding=to_encoding))
    return actions


@dataclass
class ApplyResult:
    """Outcome of apply_actions: display lines plus done/skipped/error counts."""

    lines: list[str] = field(default_factory=list)
    done: int = 0
    skipped: int = 0
    errors: int = 0

    @property
    def summary(self) -> str:
        return f"Done: {self.done}  Skipped: {self.skipped}  Errors: {self.errors}"


def apply_actions(actions: list[Action], folder: Path, dry_run: bool = True) -> ApplyResult:
    """Execute (or, with dry_run, merely describe) a plan. Never overwrites."""
    folder = Path(folder).resolve()
    result = ApplyResult()
    for action in actions:
        if action.status == "skip":
            result.skipped += 1
            result.lines.append(action.describe(folder))
            continue
        if dry_run:
            result.lines.append(f"[PREVIEW] {action.describe(folder)}")
            continue
        try:
            if action.kind in ("rename", "organize"):
                dest = action.dest
                if dest.exists():  # appeared since preview: still never overwrite
                    dest, _ = _unique_dest(dest, set())
                    result.lines.append(f"[NOTE] {action.dest.name} was taken in the "
                                        f"meantime; using {dest.name} instead")
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(action.source), str(dest))
                done = Action(action.kind, action.source, dest, action.note)
                result.lines.append(f"[DONE] {done.describe(folder)}")
            elif action.kind == "convert":
                text = action.source.read_bytes().decode(action.from_encoding)
                data = text.encode(action.to_encoding)
                if action.in_place:
                    backup, _ = _unique_dest(
                        action.source.with_name(action.source.name + ".bak"), set())
                    shutil.copy2(action.source, backup)
                    tmp = action.source.with_name(action.source.name + ".tmp-convert")
                    tmp.write_bytes(data)
                    tmp.replace(action.source)
                    result.lines.append(
                        f"[DONE] CONVERT {action.source.name} "
                        f"{action.from_encoding} -> {action.to_encoding} in place "
                        f"(backup: {backup.name})")
                else:
                    dest = action.dest
                    if dest.exists():
                        dest, _ = _unique_dest(dest, set())
                        result.lines.append(f"[NOTE] {action.dest.name} was taken in "
                                            f"the meantime; using {dest.name} instead")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(data)
                    done = Action("convert", action.source, dest,
                                  f"{action.from_encoding} -> {action.to_encoding}")
                    result.lines.append(f"[DONE] {done.describe(folder)}")
            else:  # pragma: no cover - defensive
                raise ValueError(f"Unknown action kind: {action.kind}")
            result.done += 1
        except Exception as exc:  # keep going; report per-file failures
            logger.warning("failed to %s %s: %s", action.kind, action.source, exc)
            result.errors += 1
            result.lines.append(f"[ERROR] {action.source.name}: {exc}")
    result.lines.append(result.summary)
    return result


def format_plan(actions: list[Action], folder: Path, title: str) -> list[str]:
    """Render a plan as display lines: a header plus one line per action."""
    ready = sum(1 for a in actions if a.status == "ready")
    lines = [f"--- {title}: {ready} change(s) planned, "
             f"{len(actions) - ready} skipped ---"]
    lines += [a.describe(Path(folder).resolve()) for a in actions]
    if not actions:
        lines.append("(no matching files)")
    return lines


def tree_listing(folder: Path) -> list[str]:
    """Relative paths of every file under *folder*, sorted."""
    folder = Path(folder)
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file())


# --------------------------------------------------------------------------
# Bundled fictional sample data + --demo
# --------------------------------------------------------------------------

# 1x1 transparent PNG / 1x1 white JPEG, so the sample "images" really open.
_PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8Xw8AAwMCAO+ip1sAAAAASUVORK5CYII=")
_JPG_1PX = base64.b64decode(
    "/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////"
    "2wBDAf//////////////////////////////////////////////////////////////////////////////////////wAARCAABAAEDASIAAhEBAxEB/8QAFAABAAAAAAAAAAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/xAAUAQEAAAAAAAAAAAAAAAAAAAAA/8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/aAAwDAQACEQMRAD8AvwH/2Q==")
_SAMPLE_PDF = (
    b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
    b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]"
    b"/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>endobj\n"
    b"4 0 obj<</Length 58>>stream\nBT /F1 18 Tf 72 720 Td "
    b"(Sample invoice - fictional) Tj ET\nendstream endobj\n"
    b"5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\n"
    b"trailer<</Root 1 0 R>>\n%%EOF\n"
)


def create_sample_data(dest: Path) -> Path:
    """Write the fictional demo files into *dest* (created if needed)."""
    dest.mkdir(parents=True, exist_ok=True)
    text_files = {
        "Copy of meeting notes.txt": "Meeting notes (fictional demo file).\n",
        # Windows-style duplicate suffix, as in "file (1).txt".
        "meeting notes (1).txt": "Duplicate copy of the meeting notes "
                                 "(fictional demo file).\n",
        "draft report (final) v2.txt": "Draft report (fictional demo file).\n",
        "notes 2026-12-01.txt": "Daily notes (fictional demo file).\n",
        "project_readme.md": "# Demo project\n\nFictional file for the organize demo.\n",
        "sales_data.csv": "month,product,amount\n2026-11,Widget,1200\n2026-12,Gadget,950\n",
        # UTF-8 CSV with a quoted field containing a comma; the GBK file
        # below is the one the encoding demo converts.
        "price list (copy).csv": 'item,price,note\nWidget,25.00,"standard, '
                                 'in stock"\nGadget,49.50,standard\n',
        "helper_script.py": 'print("hello from a fictional demo script")\n',
        "data_export.xyz": "Unknown file type, lands in other/ (fictional).\n",
    }
    for name, content in text_files.items():
        (dest / name).write_text(content, encoding="utf-8")
    (dest / "photo_001.jpg").write_bytes(_JPG_1PX)
    (dest / "photo_002.png").write_bytes(_PNG_1PX)
    (dest / "invoice_jan.pdf").write_bytes(_SAMPLE_PDF)
    # Uppercase extension, as produced by some scanners; organize must
    # still recognise it as a document. ("receipt" is the same length as
    # "invoice", so the hand-written PDF stream length stays valid.)
    (dest / "receipt_2026-12-02.PDF").write_bytes(
        _SAMPLE_PDF.replace(b"Sample invoice", b"Sample receipt"))
    # GBK-encoded CSV, as exported by some Chinese Windows software.
    gbk_csv = "姓名,城市,备注\n张三,北京,演示数据\n李四,上海,虚构客户\n王五,广州,示例行\n"
    (dest / "customers_gbk.csv").write_bytes(gbk_csv.encode("gbk"))
    with zipfile.ZipFile(dest / "backup_2026.zip", "w") as zf:
        zf.writestr("readme.txt", "Fictional backup archive.\n")
    return dest


def run_demo() -> int:
    """Copy sample_data to output/demo_workspace and run all three features.

    The original sample_data is never modified. A marker file next to the
    demo workspace records that the folder is generated, so re-running the
    demo can safely reset it (and refuses to delete anything else).
    """
    out = _output_dir()
    workspace = out / "demo_workspace"
    marker = out / ".demo_workspace.marker"
    if workspace.exists():
        if not marker.exists():
            print(f"Refusing to overwrite {workspace}: it was not created by "
                  f"--demo. Move it aside and re-run.")
            return 1
        shutil.rmtree(workspace)

    bundled = next((p for p in (BASE_DIR / "sample_data",
                                _resource_dir() / "sample_data") if p.is_dir()), None)
    if bundled is not None:
        shutil.copytree(bundled, workspace)
        source_note = f"copied from {bundled}"
    else:
        create_sample_data(workspace)
        source_note = "generated (no bundled sample_data found)"
    marker.write_text("generated by batch_file_tool.py --demo\n", encoding="utf-8")

    lines = [f"{APP_NAME} demo",
             f"Workspace: {workspace} ({source_note})",
             "Original sample_data is left untouched.", "",
             f"Before ({len(tree_listing(workspace))} files):"]
    lines += [f"  {p}" for p in tree_listing(workspace)]

    # Each step is planned against the folder state left by the previous one,
    # exactly like a user previewing then applying one operation at a time.
    step_planners = [
        ("Step 1: convert GBK CSV to UTF-8",
         lambda: plan_convert_encoding(workspace, "gbk", "utf-8",
                                       pattern="*_gbk.csv")),
        ("Step 2: rename .txt files (prefix + numbering, spaces to underscores)",
         lambda: plan_rename(workspace, prefix="project_", find=" ",
                             replace="_", numbering=True, extensions=(".txt",))),
        ("Step 3: organize remaining files into category subfolders",
         lambda: plan_organize(workspace)),
    ]
    total_errors = 0
    for title, make_plan in step_planners:
        plan = make_plan()
        lines += [""] + format_plan(plan, workspace, title + " [preview]")
        result = apply_actions(plan, workspace, dry_run=False)
        lines += result.lines
        total_errors += result.errors

    converted = workspace / "converted_utf-8" / "customers_gbk.csv"
    header = converted.read_bytes().decode("utf-8").splitlines()[0]
    lines += ["", f"Verified: converted_utf-8/customers_gbk.csv decodes as "
                  f"UTF-8, header is: {header}", "",
              f"After ({len(tree_listing(workspace))} files):"]
    lines += [f"  {p}" for p in tree_listing(workspace)]

    log_path = out / "demo_log.txt"
    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\nDemo log written to {log_path}")
    return 1 if total_errors else 0


# --------------------------------------------------------------------------
# Command-line interface
# --------------------------------------------------------------------------

def _prepare_cli_output() -> None:
    """Make CLI output visible from the windowed (console=False) .exe.

    A GUI-subsystem exe has no console of its own. When it is launched from
    a terminal we attach to that terminal's console so prints show up there;
    when that is not possible (e.g. double-clicked with arguments via a
    shortcut), output is redirected to batch_file_tool_cli.log next to the
    .exe instead of vanishing. See README "console=False trade-off".
    """
    if not (getattr(sys, "frozen", False) and sys.platform == "win32"):
        return
    try:
        import ctypes
        if ctypes.windll.kernel32.AttachConsole(-1):  # ATTACH_PARENT_PROCESS
            sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace")
            sys.stderr = open("CONOUT$", "w", encoding="utf-8", errors="replace")
            return
    except Exception:
        pass
    try:
        log = open(BASE_DIR / CLI_LOG_FILENAME, "a", encoding="utf-8", errors="replace")
        sys.stdout = sys.stderr = log
    except OSError:
        pass


def _run_plan_cli(title: str, folder: Path, plan: list[Action],
                  apply: bool, log_path: str | None) -> int:
    # Header from the plan, then the per-file result lines (which repeat the
    # plan with [PREVIEW]/[DONE]/[SKIP] prefixes, so don't print both).
    lines = [format_plan(plan, folder, title)[0]]
    result = apply_actions(plan, folder, dry_run=not apply)
    if apply:
        lines += result.lines
    else:
        lines += result.lines[:-1]  # preview lines, without the summary
        lines.append("Preview only -- nothing was changed. "
                     "Re-run with --apply to execute.")
    text = "\n".join(lines)
    print(text)
    if log_path:
        Path(log_path).write_text(
            f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {title} in {folder}\n{text}\n",
            encoding="utf-8")
        print(f"Log written to {log_path}")
    return 1 if result.errors else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="batch_file_tool.py",
        description="Batch rename / organize files / convert CSV encodings. "
                    "No arguments opens the GUI. CLI commands preview by "
                    "default; add --apply to actually change files.")
    parser.add_argument("--demo", action="store_true",
                        help="copy sample_data to output/demo_workspace and "
                             "run rename + organize + encoding conversion")
    parser.add_argument("--version", action="version",
                        version=f"{APP_NAME} {__version__}")
    parser.add_argument("--verbose", action="store_true",
                        help="also emit diagnostic logging to stderr")
    sub = parser.add_subparsers(dest="command")

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("folder", help="folder whose top-level files are processed")
        p.add_argument("--apply", action="store_true",
                       help="execute the plan (default: preview only)")
        p.add_argument("--log", metavar="PATH", help="also write the log to PATH")

    p = sub.add_parser("rename", help="batch rename files")
    common(p)
    p.add_argument("--prefix", default="")
    p.add_argument("--suffix", default="")
    p.add_argument("--find", default="", help="text to find in file names")
    p.add_argument("--replace", default="", help="replacement text")
    p.add_argument("--numbering", action="store_true",
                   help="insert 001_, 002_, ... after the prefix")
    p.add_argument("--start", type=int, default=1)
    p.add_argument("--digits", type=int, default=3)
    p.add_argument("--ext", default="",
                   help="only rename these extensions, e.g. --ext .txt,.csv")

    p = sub.add_parser("organize", help="move files into category subfolders")
    common(p)

    p = sub.add_parser("convert-encoding", help="re-encode text/CSV files")
    common(p)
    p.add_argument("--from", dest="from_encoding", required=True,
                   help="current encoding, e.g. gbk")
    p.add_argument("--to", dest="to_encoding", required=True,
                   help="target encoding, e.g. utf-8")
    p.add_argument("--pattern", default="*.csv", help="file pattern (default *.csv)")
    p.add_argument("--in-place", action="store_true",
                   help="rewrite originals (keeps a .bak backup); default "
                        "writes to a converted_<encoding> subfolder")
    p.add_argument("--out-dir", default=None, help="custom output folder")
    return parser


def cli_main(argv: list[str]) -> int:
    """Run a CLI command; returns a process exit code (0 ok, 1 errors, 2 usage)."""
    _prepare_cli_output()
    args = build_parser().parse_args(argv)
    if args.verbose:
        logging.basicConfig(level=logging.DEBUG,
                            format="%(levelname)s %(name)s: %(message)s")
    try:
        if args.demo:
            return run_demo()
        if args.command == "rename":
            exts = tuple(e.strip() for e in args.ext.split(",") if e.strip())
            plan = plan_rename(Path(args.folder), prefix=args.prefix,
                               suffix=args.suffix, find=args.find,
                               replace=args.replace, numbering=args.numbering,
                               start=args.start, digits=args.digits, extensions=exts)
            return _run_plan_cli("Rename", Path(args.folder), plan, args.apply, args.log)
        if args.command == "organize":
            plan = plan_organize(Path(args.folder))
            return _run_plan_cli("Organize", Path(args.folder), plan, args.apply, args.log)
        if args.command == "convert-encoding":
            plan = plan_convert_encoding(
                Path(args.folder), args.from_encoding, args.to_encoding,
                pattern=args.pattern, in_place=args.in_place,
                out_dir=Path(args.out_dir) if args.out_dir else None)
            return _run_plan_cli("Convert encoding", Path(args.folder), plan,
                                 args.apply, args.log)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    build_parser().print_help()
    return 2


# --------------------------------------------------------------------------
# Tkinter GUI (thin shell over the core logic above)
# --------------------------------------------------------------------------

def launch_gui() -> int:
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except Exception as exc:  # no Tkinter on this machine
        print(f"GUI unavailable ({exc}). Use the command-line mode instead; "
              f"see --help.", file=sys.stderr)
        return 2

    root = tk.Tk()
    root.title(APP_NAME)
    root.minsize(780, 580)

    folder_var = tk.StringVar(value=str(default_folder()))
    operation_var = tk.StringVar(value="rename")
    prefix_var, suffix_var = tk.StringVar(), tk.StringVar()
    find_var, replace_var = tk.StringVar(), tk.StringVar()
    numbering_var = tk.BooleanVar(value=False)
    ext_var = tk.StringVar()
    from_var, to_var = tk.StringVar(value="gbk"), tk.StringVar(value="utf-8")
    pattern_var = tk.StringVar(value="*.csv")
    in_place_var = tk.BooleanVar(value=False)
    status_var = tk.StringVar(value="Choose a folder, preview the changes, then Apply.")

    state: dict = {"plan": None, "folder": None, "title": ""}

    frame = ttk.Frame(root, padding=12)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(1, weight=1)
    frame.rowconfigure(6, weight=1)

    ttk.Label(frame, text="Folder:").grid(row=0, column=0, sticky="w", pady=4)
    ttk.Entry(frame, textvariable=folder_var).grid(row=0, column=1, sticky="ew", pady=4)

    def browse() -> None:
        chosen = filedialog.askdirectory(initialdir=folder_var.get() or str(Path.home()),
                                         title="Choose a folder")
        if chosen:
            folder_var.set(chosen)

    ttk.Button(frame, text="Browse...", command=browse).grid(row=0, column=2, padx=(8, 0))

    ops = ttk.LabelFrame(frame, text="Operation", padding=8)
    ops.grid(row=1, column=0, columnspan=3, sticky="ew", pady=6)
    for i, (value, label) in enumerate([
            ("rename", "Batch rename"), ("organize", "Organize by file type"),
            ("convert", "Convert text/CSV encoding")]):
        ttk.Radiobutton(ops, text=label, value=value,
                        variable=operation_var).grid(row=0, column=i, sticky="w", padx=8)

    rename_box = ttk.LabelFrame(frame, text="Rename options", padding=8)
    rename_box.grid(row=2, column=0, columnspan=3, sticky="ew", pady=4)
    for col in (1, 3, 5):
        rename_box.columnconfigure(col, weight=1)
    fields = [("Prefix:", prefix_var), ("Suffix:", suffix_var),
              ("Find:", find_var), ("Replace:", replace_var),
              ("Only extensions (e.g. .txt,.csv):", ext_var)]
    for i, (label, var) in enumerate(fields):
        r, c = divmod(i, 3)
        ttk.Label(rename_box, text=label).grid(row=r, column=c * 2, sticky="w", pady=2)
        ttk.Entry(rename_box, textvariable=var, width=16).grid(
            row=r, column=c * 2 + 1, sticky="ew", padx=(4, 12), pady=2)
    ttk.Checkbutton(rename_box, text="Add numbering (001_, 002_, ...)",
                    variable=numbering_var).grid(row=1, column=4, columnspan=2, sticky="w")

    convert_box = ttk.LabelFrame(frame, text="Encoding options", padding=8)
    convert_box.grid(row=3, column=0, columnspan=3, sticky="ew", pady=4)
    encodings = ["gbk", "utf-8", "utf-8-sig", "big5", "latin-1", "shift_jis"]
    ttk.Label(convert_box, text="From:").grid(row=0, column=0, sticky="w")
    ttk.Combobox(convert_box, textvariable=from_var, values=encodings,
                 width=12).grid(row=0, column=1, padx=(4, 12))
    ttk.Label(convert_box, text="To:").grid(row=0, column=2, sticky="w")
    ttk.Combobox(convert_box, textvariable=to_var, values=encodings,
                 width=12).grid(row=0, column=3, padx=(4, 12))
    ttk.Label(convert_box, text="Pattern:").grid(row=0, column=4, sticky="w")
    ttk.Entry(convert_box, textvariable=pattern_var, width=12).grid(
        row=0, column=5, padx=(4, 12))
    ttk.Checkbutton(convert_box, text="In place (keeps .bak backup)",
                    variable=in_place_var).grid(row=0, column=6, sticky="w")
    ttk.Label(frame, text="Organize needs no options: files move into images/, "
                          "documents/, spreadsheets/, ... subfolders.",
              foreground="gray").grid(row=4, column=0, columnspan=3, sticky="w")

    log_text = tk.Text(frame, height=16, wrap="none")
    log_text.grid(row=6, column=0, columnspan=3, sticky="nsew", pady=6)
    scroll = ttk.Scrollbar(frame, orient="vertical", command=log_text.yview)
    scroll.grid(row=6, column=3, sticky="ns", pady=6)
    log_text.configure(yscrollcommand=scroll.set, state="disabled")

    def show(lines: list[str]) -> None:
        log_text.configure(state="normal")
        log_text.delete("1.0", "end")
        log_text.insert("1.0", "\n".join(lines))
        log_text.configure(state="disabled")

    apply_btn = ttk.Button(frame, text="Apply changes", state="disabled")

    def invalidate(*_args) -> None:
        state["plan"] = None
        apply_btn.configure(state="disabled")

    for var in (folder_var, operation_var, prefix_var, suffix_var, find_var,
                replace_var, numbering_var, ext_var, from_var, to_var,
                pattern_var, in_place_var):
        var.trace_add("write", invalidate)

    def build_plan() -> tuple[Path, str, list[Action]]:
        folder = Path(folder_var.get().strip().strip('"'))
        op = operation_var.get()
        if op == "rename":
            exts = tuple(e.strip() for e in ext_var.get().split(",") if e.strip())
            return folder, "Rename", plan_rename(
                folder, prefix=prefix_var.get(), suffix=suffix_var.get(),
                find=find_var.get(), replace=replace_var.get(),
                numbering=numbering_var.get(), extensions=exts)
        if op == "organize":
            return folder, "Organize", plan_organize(folder)
        return folder, "Convert encoding", plan_convert_encoding(
            folder, from_var.get().strip(), to_var.get().strip(),
            pattern=pattern_var.get().strip() or "*.csv",
            in_place=in_place_var.get())

    def preview() -> None:
        try:
            folder, title, plan = build_plan()
        except Exception as exc:
            messagebox.showerror(APP_NAME, str(exc))
            return
        state.update(plan=plan, folder=folder, title=title)
        lines = format_plan(plan, folder, title + " preview")
        lines.append("")
        lines.append("Nothing has been changed yet. Click 'Apply changes' to execute.")
        show(lines)
        ready = sum(1 for a in plan if a.status == "ready")
        apply_btn.configure(state="normal" if ready else "disabled")
        status_var.set(f"Preview: {ready} change(s) planned in {folder}")

    def apply() -> None:
        plan, folder, title = state["plan"], state["folder"], state["title"]
        if not plan:
            messagebox.showinfo(APP_NAME, "Preview the changes first.")
            return
        ready = sum(1 for a in plan if a.status == "ready")
        if not messagebox.askyesno(
                APP_NAME, f"Apply {ready} change(s) in:\n{folder}\n\n"
                          "Existing files are never overwritten."):
            return
        result = apply_actions(plan, folder, dry_run=False)
        lines = [f"--- {title} result ---"] + result.lines
        try:
            log_path = Path(folder) / LOG_FILENAME
            with log_path.open("a", encoding="utf-8") as fh:
                fh.write(f"\n[{datetime.now():%Y-%m-%d %H:%M:%S}] {title} in {folder}\n")
                fh.write("\n".join(result.lines) + "\n")
            lines.append(f"Log appended to {log_path}")
        except OSError as exc:
            lines.append(f"(Could not write log file: {exc})")
        show(lines)
        status_var.set(result.summary)
        invalidate()
        if result.errors:
            messagebox.showwarning(APP_NAME, f"Finished with {result.errors} "
                                             "error(s). See the log below.")
        else:
            messagebox.showinfo(APP_NAME, f"Done. {result.summary}")

    buttons = ttk.Frame(frame)
    buttons.grid(row=5, column=0, columnspan=3, sticky="ew")
    ttk.Button(buttons, text="Preview (dry-run)", command=preview).pack(side="left")
    apply_btn.configure(command=apply)
    apply_btn.pack(side="left", padx=8)
    ttk.Label(frame, textvariable=status_var).grid(
        row=7, column=0, columnspan=3, sticky="w")

    show(["Welcome. Pick a folder and an operation, then click "
          "'Preview (dry-run)'.",
          "Preview never changes anything; files are only touched after you "
          "confirm with 'Apply changes'.",
          f"Starting folder: {folder_var.get()}"])
    root.mainloop()
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv:  # any argument -> CLI mode
        return cli_main(argv)
    try:
        return launch_gui()
    except Exception as exc:
        # Double-clicked .exe must not just flash and vanish: show a dialog
        # if at all possible, and always leave a log next to the program.
        try:
            (BASE_DIR / CLI_LOG_FILENAME).write_text(
                f"{APP_NAME} failed to start: {exc!r}\n", encoding="utf-8")
        except OSError:
            pass
        try:
            import tkinter as tk
            from tkinter import messagebox
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(APP_NAME, f"Something went wrong:\n{exc}\n\n"
                                           f"Details were written to {CLI_LOG_FILENAME} "
                                           "next to the program.")
            root.destroy()
        except Exception:
            print(f"{APP_NAME} failed to start: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
