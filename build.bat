@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 goto fail
)

set "PY=.venv\Scripts\python.exe"

echo Installerer biblioteker...
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 goto fail

echo Bygger programmet...
"%PY%" -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --onedir ^
    --windowed ^
    --name "Elektra Moving Head Control" ^
    --icon="ElektraLogo-01.ico" ^
    --add-data "ElektraLogo-01.ico;." ^
    --version-file version.txt ^
    --collect-all customtkinter ^
    --collect-all usb ^
    --collect-all libusb_package ^
    main.py

if errorlevel 1 goto fail

echo Bygger installasjonsprogram...

set "ISCC="

for %%D in ("%ProgramFiles(x86)%" "%ProgramFiles%" "%LOCALAPPDATA%\Programs") do for %%V in (7 6) do if exist "%%~D\Inno Setup %%V\ISCC.exe" set "ISCC=%%~D\Inno Setup %%V\ISCC.exe"

if not defined ISCC for /f "delims=" %%I in ('where ISCC.exe 2^>nul') do set "ISCC=%%I"

if not defined ISCC (
    echo Inno Setup ikke funnet. Installer Inno Setup 6 eller 7.
    goto fail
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