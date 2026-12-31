@echo off
title ReelDetox engine
cd /d "%~dp0engine"
..\venv\Scripts\python.exe -m reeldetox.server
pause
