@echo off
call "%~dp0Start_ELC_Qt.bat" --simulate %*
exit /b %errorlevel%
