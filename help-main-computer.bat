@echo off
rem Lends this computer's NPU, graphics chip or processor to the computer that runs Stream Avatar.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Run setup.bat first.
  pause
  exit /b 1
)
if exist data\paired.json (
  .venv\Scripts\python -m streamavatar help %*
) else (
  goto pair
)
pause
exit /b 0
:pair
set /p CODE=Pairing code from the other computer's control page: 
.venv\Scripts\python -m streamavatar help --code %CODE% %*
pause
