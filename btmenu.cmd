@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem Kendi venv'imizi izole et: baska bir uygulamanin PYTHONPATH'i
rem yabanci site-packages sizdirip winrt/bleak surumlerini karistirabilir.
set "PYTHONPATH="
set "PYTHONHOME="
set "PYTHONSTARTUP="
if exist ".v\Scripts\python.exe" (
  ".v\Scripts\python.exe" btmenu.py %*
) else (
  python btmenu.py %*
)
if errorlevel 1 pause
