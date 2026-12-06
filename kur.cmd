@echo off
title BT Konsol - Kurulum
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONPATH="
set "PYTHONHOME="
set "PYTHONSTARTUP="

rem Once py launcher, sonra PATH'teki python, sonra python3
set "PY="
where py >nul 2>&1 && set "PY=py -3"
if not defined PY (
  where python >nul 2>&1 && set "PY=python"
)
if not defined PY (
  where python3 >nul 2>&1 && set "PY=python3"
)

if not defined PY (
  echo.
  echo   Python bulunamadi.
  echo.
  echo   https://python.org/downloads adresinden Python 3.10 veya uzerini kur.
  echo   Kurulum ekraninda "Add python.exe to PATH" kutusunu isaretle.
  echo.
  pause
  exit /b 1
)

%PY% kur.py %*
echo.
pause
