@echo off
setlocal
cd /d "%~dp0"
if not exist "ELC+.ico" (
    echo Fant ikke ELC+.ico. Legg ikonfilen ved siden av main.py.
    goto fail
)
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 goto fail
)
set "PY=.venv\Scripts\python.exe"
"%PY%" -m pip install -r requirements-build.txt
if errorlevel 1 goto fail
"%PY%" -c "from PIL import Image; icon=Image.open('ELC+.ico'); assert icon.format=='ICO'; icon.load()"
if errorlevel 1 (
    echo ELC+.ico er ikke en gyldig ikonfil.
    goto fail
)
"%PY%" -m PyInstaller --noconfirm --clean --onedir --windowed ^
    --name "Elektra Light Controller Qt" ^
    --version-file version.txt ^
    --collect-all usb ^
    --collect-all libusb_package ^
    --icon="ELC+.ico" ^
    --add-data "ELC+.ico;." ^
    main.py
if errorlevel 1 goto fail
set "ISCC="
for %%D in ("%ProgramFiles(x86)%" "%ProgramFiles%" "%LOCALAPPDATA%\Programs") do for %%V in (7 6) do if exist "%%~D\Inno Setup %%V\ISCC.exe" set "ISCC=%%~D\Inno Setup %%V\ISCC.exe"
if not defined ISCC for /f "delims=" %%I in ('where ISCC.exe 2^>nul') do set "ISCC=%%I"
if not defined ISCC (
    echo Inno Setup 6 eller 7 ble ikke funnet. EXE er bygget i dist-mappen.
    pause
    exit /b 0
)
"%ISCC%" installer.iss
if errorlevel 1 goto fail
echo Ferdig! Se Output-mappen.
pause
exit /b 0
:fail
echo Bygging mislyktes.
pause
exit /b 1
