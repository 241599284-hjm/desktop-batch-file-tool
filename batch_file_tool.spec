# PyInstaller spec - single-file Windows .exe
# Build on Windows with:  py -m PyInstaller --clean --noconfirm batch_file_tool.spec
# (or just double-click build_exe.bat)
# -*- mode: python ; coding: utf-8 -*-

a = Analysis(
    ['batch_file_tool.py'],
    pathex=[],
    binaries=[],
    # Bundle the sample data so --demo and the GUI starting folder work
    # out of the box. A sample_data folder next to the .exe takes priority.
    datas=[('sample_data', 'sample_data')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='DesktopBatchFileTool',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    # UPX off: slightly larger .exe, but fewer antivirus false positives.
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    # GUI program: no console window on double-click. CLI mode attaches to
    # the parent terminal's console when launched from one, and otherwise
    # writes output to batch_file_tool_cli.log next to the .exe
    # (see _prepare_cli_output in batch_file_tool.py and the README).
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
