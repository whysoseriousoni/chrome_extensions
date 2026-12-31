@echo off
rem Optional: a small image model that tells gameplay and filler from the real video.
cd /d "%~dp0"
if not exist venv\Scripts\python.exe (
  echo Run setup.bat first.
  pause
  exit /b 1
)
venv\Scripts\python.exe -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu126
if errorlevel 1 venv\Scripts\python.exe -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu130
venv\Scripts\python.exe -m pip install open_clip_torch pillow
call check.bat
