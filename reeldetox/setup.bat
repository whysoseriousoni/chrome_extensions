@echo off
setlocal
cd /d "%~dp0"
echo Setting up ReelDetox...
set "PY="
py -3.12 -c "" >nul 2>&1 && set "PY=py -3.12"
if not defined PY py -3.13 -c "" >nul 2>&1 && set "PY=py -3.13"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3,12))" >nul 2>&1 && set "PY=python"
if not defined PY goto nopython
if not exist venv %PY% -m venv venv
if errorlevel 1 goto failed
venv\Scripts\python.exe -m pip install --upgrade pip
venv\Scripts\python.exe -m pip install -r engine\requirements.txt
if errorlevel 1 goto failed
call check.bat
exit /b
:nopython
echo.
echo Python 3.12 was not found. Open PowerShell and run:
echo     winget install -e --id Python.Python.3.12
echo Then close this window and run setup.bat again.
pause
exit /b 1
:failed
echo.
echo Setup stopped. Copy the red or last lines above and send them for a fix.
pause
exit /b 1
