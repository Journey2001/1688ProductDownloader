@echo off
chcp 65001 >nul
set PYTHON_EXE=python
if exist ".venv\Scripts\python.exe" set PYTHON_EXE=.venv\Scripts\python.exe
"%PYTHON_EXE%" gui.py
pause
