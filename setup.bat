@echo off
setlocal
cd /d "%~dp0"
set PY=
for %%v in (3.13 3.12 3.14 3.11) do if not defined PY py -%%v -c "exit()" >nul 2>&1 && set PY=py -%%v
if not defined PY (
  echo Python 3.11 to 3.14 was not found. Install it from python.org, then run this again.
  pause
  exit /b 1
)
if exist .venv\Scripts\python.exe .venv\Scripts\python -m streamavatar autostart stop >nul 2>&1
echo Setting up with %PY%. This downloads about 300 MB the first time.
if not exist .venv\Scripts\python.exe %PY% -m venv .venv || goto bad
.venv\Scripts\python -m pip install --disable-pip-version-check -q --upgrade -r requirements.txt || goto bad
echo.
echo Measuring this computer. The tracking models are downloaded from Google the first time.
.venv\Scripts\python -m streamavatar bench --quick || goto bad
rem A helper that starts by itself goes on with the new version.
.venv\Scripts\python -m streamavatar autostart start >nul 2>&1
echo.
echo Ready. Double-click start.bat.
pause
exit /b 0
:bad
echo.
echo Setup did not finish. The lines above say why. docs\TROUBLESHOOTING.md may help.
pause
exit /b 1
