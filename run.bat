@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -u main.py
) else (
    echo No .venv found - creating it with Python 3.12...
    py -3.12 setup.py
    if exist ".venv\Scripts\python.exe" ".venv\Scripts\python.exe" -u main.py
)
pause
