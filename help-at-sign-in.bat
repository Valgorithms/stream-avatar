@echo off
rem Lets help-main-computer.bat's work start by itself, with no window, when you sign in to Windows. Run it again to look or to turn it off.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Run setup.bat first.
  pause
  exit /b 1
)
.venv\Scripts\python -m streamavatar autostart %*
pause
