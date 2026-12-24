# Changelog

All notable changes to this project are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-23

Initial release (portfolio sample project with fictional demo data).

### Added

- Tkinter desktop GUI with three operations: batch rename
  (prefix/suffix/find-and-replace/numbering, optional extension filter),
  organize files into category subfolders by extension, and convert
  text/CSV encodings (e.g. GBK to UTF-8).
- Preview-first safety model: every operation builds a dry-run plan and
  only touches disk after confirmation (`Apply` in the GUI, `--apply` on
  the CLI); existing files are never overwritten (a `_1`, `_2`, ...
  suffix is added instead), undecodable files are skipped and reported,
  and in-place encoding conversion keeps a `.bak` backup.
- Command-line mode (`rename` / `organize` / `convert-encoding`,
  `--demo`, `--version`, `--verbose`) sharing the same GUI-free core
  logic as the desktop app.
- Bundled fictional `sample_data/` (15 files, including messily named
  notes, a Windows-style `meeting notes (1).txt` duplicate, an uppercase
  `.PDF`, and a GBK-encoded CSV) and a `--demo` mode that runs all three
  operations on a copy of it under `output/demo_workspace/`.
- PyInstaller single-file Windows `.exe` packaging
  (`batch_file_tool.spec`, `build_exe.bat`, GitHub Actions workflow).
- pytest test suite under `tests/` covering rename/organize/encoding
  conversion, dry-run behaviour, and name-collision handling.
