@echo off
cd /d "%~dp0engine"
..\venv\Scripts\python.exe -m reeldetox.doctor
pause
