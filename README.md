# Desktop Batch File Tool

![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Version 0.1.0](https://img.shields.io/badge/version-0.1.0-lightgrey)

A small Python desktop app (Tkinter GUI, packaged as a single-file Windows
`.exe`) for the three file chores that eat office time: batch renaming,
sorting a messy folder into subfolders by file type, and converting CSV/text
encodings (for example GBK exports that open as mojibake in UTF-8 tools).
This is a **portfolio sample project** built with fictional data; it is not
based on a client engagement.

## The problem it solves

Downloads and shared folders fill up with files like
`draft report (final) v2.txt`, `Copy of meeting notes.txt`, and
`meeting notes (1).txt`, mixed in with photos, PDFs, spreadsheets, and
archives. Renaming or sorting them by hand is slow, and a careless bulk
rename can overwrite files. CSVs exported from some Chinese Windows
software arrive in GBK encoding and display as garbled text everywhere
else. This tool does all three jobs in a window anyone can use — no Python
needed — and shows a **preview of every change before anything on disk is
touched**.

## What it does

- **Batch rename** top-level files in a folder: add a prefix and/or suffix,
  find-and-replace text in names (e.g. spaces to underscores), and/or insert
  numbering (`001_`, `002_`, ...). Optionally limit to certain extensions.
- **Organize by type**: move files into `images/`, `documents/`,
  `spreadsheets/`, `presentations/`, `archives/`, `audio/`, `video/`,
  `code/`, or `other/` subfolders based on extension (case-insensitive,
  so a scanner's `receipt_2026-12-02.PDF` still lands in `documents/`).
- **Convert encoding**: re-encode matching files (default `*.csv`) between
  encodings such as GBK, UTF-8, UTF-8-SIG, Big5, Latin-1, Shift_JIS.
  Output goes to a `converted_<encoding>/` subfolder by default; in-place
  conversion is opt-in and keeps a `.bak` backup.
- **Safety first**: every operation is previewed (dry-run) and only runs
  after confirmation. Existing files are **never overwritten** — a taken
  name gets a `_1`, `_2`, ... suffix and the log says so. Files that cannot
  be decoded in the chosen source encoding are skipped and reported, not
  half-converted. Subfolders are never touched. Each run writes a
  plain-text log (`batch_file_tool_log.txt` in the folder from the GUI,
  `--log PATH` from the CLI).

## Input / output

- **Input:** any folder; only the files directly inside it are processed.
  The bundled `sample_data/` holds 15 fictional demo files: four messily
  named `.txt` notes (spaces, `Copy of ...`, a Windows-style
  `meeting notes (1).txt` duplicate, `(final) v2`), a Markdown readme, two
  PDFs (one with an uppercase `.PDF` extension), two 1-pixel images
  (`.jpg`/`.png`), a UTF-8 sales CSV, a UTF-8 `price list (copy).csv`
  with a quoted field, a **GBK-encoded** `customers_gbk.csv` with Chinese
  headers, a `.zip` archive, a Python script, and one unknown `.xyz` file.
- **Output:** the renamed/organized files in place, converted files under
  `converted_<encoding>/`, plus a log of planned / done / skipped / error
  items for every run.

### Example: CLI preview (real output, nothing changed)

```console
$ python batch_file_tool.py rename sample_data --prefix project_ --numbering --find " " --replace "_" --ext .txt
--- Rename: 4 change(s) planned, 0 skipped ---
[PREVIEW] RENAME Copy of meeting notes.txt -> project_001_Copy_of_meeting_notes.txt
[PREVIEW] RENAME draft report (final) v2.txt -> project_002_draft_report_(final)_v2.txt
[PREVIEW] RENAME meeting notes (1).txt -> project_003_meeting_notes_(1).txt
[PREVIEW] RENAME notes 2026-12-01.txt -> project_004_notes_2026-12-01.txt
Preview only -- nothing was changed. Re-run with --apply to execute.
```

### Example result (bundled sample data, `--demo`)

`python batch_file_tool.py --demo` copies `sample_data/` to
`output/demo_workspace/` (the original is never modified) and runs all three
features: convert the GBK CSV to UTF-8, rename the `.txt` files with prefix
+ numbering + spaces-to-underscores, then organize everything. Actual output
(full log in `output/demo_log.txt`):

```
Before (15 files): Copy of meeting notes.txt, backup_2026.zip,
  customers_gbk.csv, data_export.xyz, draft report (final) v2.txt, ...

Step 1: CONVERT customers_gbk.csv -> converted_utf-8/customers_gbk.csv
        Done: 1  Skipped: 0  Errors: 0
Step 2: RENAME Copy of meeting notes.txt -> project_001_Copy_of_meeting_notes.txt
        RENAME draft report (final) v2.txt -> project_002_draft_report_(final)_v2.txt
        RENAME meeting notes (1).txt -> project_003_meeting_notes_(1).txt
        RENAME notes 2026-12-01.txt -> project_004_notes_2026-12-01.txt
        Done: 4  Skipped: 0  Errors: 0
Step 3: MOVE ... (15 files into category subfolders)
        Done: 15  Skipped: 0  Errors: 0

Verified: converted_utf-8/customers_gbk.csv decodes as UTF-8, header is: 姓名,城市,备注

After (16 files):
  archives/backup_2026.zip            documents/project_003_meeting_notes_(1).txt
  code/helper_script.py               documents/project_004_notes_2026-12-01.txt
  converted_utf-8/customers_gbk.csv   documents/project_readme.md
  documents/invoice_jan.pdf           documents/receipt_2026-12-02.PDF
  documents/project_001_Copy_of_meeting_notes.txt
                                      images/photo_001.jpg
  documents/project_002_draft_report_(final)_v2.txt
                                      images/photo_002.png
                                      other/data_export.xyz
                                      spreadsheets/customers_gbk.csv
                                      spreadsheets/price list (copy).csv
                                      spreadsheets/sales_data.csv
```

## Run it with Python

No third-party dependencies (standard library only), Python 3.10+:

```bash
python batch_file_tool.py                 # open the GUI
python batch_file_tool.py --demo          # run the bundled demo end to end

# Command-line mode (previews by default; add --apply to execute):
python batch_file_tool.py rename <folder> --prefix project_ --numbering --find " " --replace "_" --ext .txt
python batch_file_tool.py rename <folder> --prefix project_ --numbering --apply
python batch_file_tool.py organize <folder> [--apply]
python batch_file_tool.py convert-encoding <folder> --from gbk --to utf-8 [--apply]
python batch_file_tool.py convert-encoding <folder> --from utf-8 --to gbk --in-place --apply
```

The GUI and CLI share the same core: `plan_rename` / `plan_organize` /
`plan_convert_encoding` build a previewable plan, `apply_actions` executes
it. Tkinter is imported lazily, so the CLI works on headless machines.

### CLI reference

Global options (before the subcommand):

| Option | Meaning |
|---|---|
| `--demo` | Copy `sample_data/` to `output/demo_workspace/` and run rename + organize + encoding conversion on the copy |
| `--version` | Print version (`Desktop Batch File Tool 0.1.0`) and exit |
| `--verbose` | Also emit diagnostic logging to stderr |

Common subcommand options:

| Option | Meaning |
|---|---|
| `folder` | Folder whose **top-level** files are processed (subfolders are never touched) |
| `--apply` | Execute the plan. Without it, the command only previews (dry-run) |
| `--log PATH` | Also write the run log to `PATH` |

`rename` options:

| Option | Default | Meaning |
|---|---|---|
| `--prefix TEXT` | `""` | Text added before the file name |
| `--suffix TEXT` | `""` | Text added after the stem, before the extension |
| `--find TEXT` / `--replace TEXT` | `""` / `""` | Find-and-replace inside file names |
| `--numbering` | off | Insert `001_`, `002_`, ... after the prefix |
| `--start N` | `1` | First number used with `--numbering` |
| `--digits N` | `3` | Zero-padding width for numbering |
| `--ext .txt,.csv` | all | Only rename these extensions |

`convert-encoding` options:

| Option | Default | Meaning |
|---|---|---|
| `--from ENC` | required | Current encoding, e.g. `gbk` |
| `--to ENC` | required | Target encoding, e.g. `utf-8` |
| `--pattern GLOB` | `*.csv` | Which files to convert |
| `--in-place` | off | Rewrite originals (keeps a `.bak` backup); default writes to `converted_<encoding>/` |
| `--out-dir PATH` | — | Custom output folder instead of `converted_<encoding>/` |

Exit codes: `0` success, `1` some files failed (see the log), `2` usage
error (bad folder, unknown encoding, nothing to do, ...).

## Run it as a Windows .exe (no Python needed)

If a prebuilt `DesktopBatchFileTool.exe` is provided (for example from the
GitHub Actions artifact or a release download), just double-click it:

- The GUI opens with a sensible starting folder: a `sample_data` folder next
  to the `.exe` if there is one, otherwise your home folder. Pick a folder,
  choose an operation, click **Preview (dry-run)**, check the list, then
  **Apply changes** and confirm. Errors pop up in a dialog instead of the
  window silently closing.
- The same `.exe` also accepts the CLI commands above, e.g.
  `DesktopBatchFileTool.exe --demo` or
  `DesktopBatchFileTool.exe organize C:\Users\me\Downloads --apply`.
- **Console trade-off:** the `.exe` is built with PyInstaller's
  `console=False` so double-clicking opens a clean GUI with no black console
  window behind it. The downside is that a GUI-subsystem program has no
  console of its own for CLI output. To cover that, CLI mode attaches to the
  parent terminal's console when launched from one (so output appears where
  you typed the command); if no console is available, output is written to
  `batch_file_tool_cli.log` next to the `.exe` instead of vanishing. The
  alternative, `console=True`, would show CLI output natively but leave a
  console window open behind the GUI for every double-click user, which is
  the worse default for a desktop tool aimed at non-technical users.

## Build the .exe yourself (developers, Windows)

PyInstaller cannot cross-compile, so the .exe must be built on Windows:

- **Easiest:** double-click `build_exe.bat` (requires Python 3.10+). It
  installs dependencies and produces `dist\DesktopBatchFileTool.exe`.
- **Manually:**
  ```bat
  pip install -r requirements.txt pyinstaller
  pyinstaller --clean --noconfirm batch_file_tool.spec
  ```
- **GitHub Actions:** `.github/workflows/build-exe.yml` builds the .exe on a
  `windows-latest` runner with Python 3.12 and uploads it as a downloadable
  artifact. Note the workflow file must sit at the repository root, i.e. this
  project folder should be the root of its GitHub repository.

## Project structure

```
desktop-batch-file-tool/
├── batch_file_tool.py        # the whole app: core logic + CLI + Tkinter GUI
├── sample_data/              # 15 fictional demo files (tracked in git)
├── tests/
│   ├── conftest.py           # puts the project root on sys.path
│   └── test_batch_file_tool.py
├── .github/workflows/build-exe.yml
├── batch_file_tool.spec      # PyInstaller single-file .exe config
├── build_exe.bat             # one-click Windows build
├── requirements.txt          # empty of deps: standard library only
├── requirements-dev.txt      # pytest, for running the tests
├── CHANGELOG.md
├── LICENSE                   # MIT
└── README.md
# output/ is generated by --demo / runs and is git-ignored
```

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest -q     # 17 tests
```

The suite covers the GUI-free core in temporary folders (the bundled
`sample_data/` is never modified): rename prefix/numbering/find-replace,
dry-run changing nothing, name collisions getting a `_1` suffix instead of
overwriting, organize by extension (including uppercase `.PDF` and unknown
types), GBK→UTF-8 conversion, undecodable files being skipped, in-place
conversion keeping a `.bak`, and CLI exit codes.

## FAQ / limitations

**Will it overwrite my files?**
No. If a destination name is taken — including by a file that appears
between preview and apply — the tool adds a `_1`, `_2`, ... suffix and
says so in the log.

**Does it process subfolders recursively?**
No, deliberately. Only files directly inside the chosen folder are
touched, so pointing it at a big folder tree cannot rearrange things
deep inside it. Run it once per folder.

**Can I undo a rename/organize run?**
There is no built-in undo. The plain-text log records every
`old -> new` pair, which is enough to reverse a run manually or with a
small script; previewing first is the main safeguard.

**Which encodings are supported?**
Any encoding Python's `codecs` module knows (`gbk`, `utf-8`,
`utf-8-sig`, `big5`, `latin-1`, `shift_jis`, ...). The tool does not
auto-detect the source encoding — you choose it, and files that do not
decode strictly in that encoding are skipped and reported.

**What about very long file names or names with characters Windows
forbids?** Prefix/suffix/replacement text containing `< > : " / \ | ? *`
is rejected up front. Resulting names are not checked against the
255-character limit; an over-long name surfaces as a per-file error in
the log and the rest of the batch still runs.

## Roadmap

Not implemented yet (honest list, roughly in order of usefulness):

- [ ] Recursive mode with a depth limit and per-folder previews
- [ ] Undo from the run log
- [ ] Regex find-and-replace in rename
- [ ] Encoding auto-detection as a suggestion (still user-confirmed)
- [ ] Custom organize categories (user-editable extension mapping)
- [ ] Date-based renaming from file modification time / EXIF

## Tech

Python 3.10+, standard library only (Tkinter GUI, `pathlib`, `argparse`).
Single-file .exe packaging via PyInstaller (`batch_file_tool.spec`, sample
data bundled, UPX off to reduce antivirus false positives).

## License

MIT — see [LICENSE](LICENSE). Changes are recorded in
[CHANGELOG.md](CHANGELOG.md).
