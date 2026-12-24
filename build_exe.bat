@echo off
REM One-click build of DesktopBatchFileTool.exe on Windows.
REM Requires Python 3.10+ from https://www.python.org (tick "Add python.exe to PATH").
setlocal
cd /d %~dp0

where py >nul 2>nul
if errorlevel 1 (
    echo Python launcher ^(py^) not found. Install Python from https://www.python.org and try again.
    pause
    exit /b 1
)

echo Installing dependencies...
py -m pip install --upgrade pip
py -m pip install -r requirements.txt pyinstaller
if errorlevel 1 (
    echo Dependency installation failed.
    pause
    exit /b 1
)

echo Building DesktopBatchFileTool.exe ...
py -m PyInstaller --clean --noconfirm batch_file_tool.spec
if errorlevel 1 (
    echo Build failed. See the messages above.
    pause
    exit /b 1
)

echo.
echo Done: dist\DesktopBatchFileTool.exe
echo Double-click it to open the GUI (no Python needed on the target PC),
echo or run it from a terminal with --demo / rename / organize / convert-encoding.
pause
