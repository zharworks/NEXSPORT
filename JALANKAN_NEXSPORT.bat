@echo off
setlocal
cd /d "%~dp0"
title NEXSPORT ESPN 4.2.7
where py >nul 2>nul
if %errorlevel%==0 (set PY=py) else (set PY=python)
%PY% --version >nul 2>nul
if errorlevel 1 (
  echo Python belum terpasang. Instal Python 3 dari https://www.python.org/downloads/
  echo Saat instalasi, centang Add Python to PATH.
  pause
  exit /b 1
)
if not exist "pyodide\pyodide.js" (
  echo Menyiapkan engine browser Pyodide. Perlu internet untuk unduhan awal...
  %PY% download_pyodide.py
  if errorlevel 1 (
    echo Unduhan Pyodide gagal. Periksa internet lalu jalankan file ini lagi.
    pause
    exit /b 1
  )
)
echo Menjalankan NEXSPORT. Jangan tutup jendela ini selama website digunakan.
%PY% server.py
pause
