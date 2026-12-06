@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONPATH="
set "PYTHONHOME="
set "PYTHONSTARTUP="
if exist ".v\Scripts\python.exe" (
  ".v\Scripts\python.exe" btcli.py %*
) else (
  python btcli.py %*
)
