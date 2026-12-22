@echo off
chcp 65001 >nul
title TI Studio Pro - Central Web Server Edition
color 0B
cd /d "%~dp0"

echo ==============================================================================
echo       TI Studio Pro - Central Web Server Edition (Host Launcher)
echo ==============================================================================
echo.

:: 1. Detect Real Python Executable (ignoring Microsoft Store alias stubs)
set "LAUNCH_CMD="

py -3 -c "import sys" >nul 2>&1
if %errorLevel% equ 0 (
    set LAUNCH_CMD=py -3
    goto :CHECK_DEPS
)

python -c "import sys" >nul 2>&1
if %errorLevel% equ 0 (
    set LAUNCH_CMD=python
    goto :CHECK_DEPS
)

:: Check common local AppData installations (Python 3.10 - 3.14)
if exist "%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe" (
    set LAUNCH_CMD="%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe"
    goto :CHECK_DEPS
)

if exist "C:\Users\nitin\AppData\Local\Python\pythoncore-3.14-64\python.exe" (
    set LAUNCH_CMD="C:\Users\nitin\AppData\Local\Python\pythoncore-3.14-64\python.exe"
    goto :CHECK_DEPS
)

if exist "%LOCALAPPDATA%\Programs\Python\Python314\python.exe" (
    set LAUNCH_CMD="%LOCALAPPDATA%\Programs\Python\Python314\python.exe"
    goto :CHECK_DEPS
)

if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" (
    set LAUNCH_CMD="%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
    goto :CHECK_DEPS
)

if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" (
    set LAUNCH_CMD="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    goto :CHECK_DEPS
)

if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" (
    set LAUNCH_CMD="%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    goto :CHECK_DEPS
)

if exist "%LOCALAPPDATA%\Programs\Python\Python310\python.exe" (
    set LAUNCH_CMD="%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
    goto :CHECK_DEPS
)

:: Check Program Files installations
if exist "C:\Program Files\Python314\python.exe" (
    set LAUNCH_CMD="C:\Program Files\Python314\python.exe"
    goto :CHECK_DEPS
)

if exist "C:\Program Files\Python313\python.exe" (
    set LAUNCH_CMD="C:\Program Files\Python313\python.exe"
    goto :CHECK_DEPS
)

if exist "C:\Program Files\Python312\python.exe" (
    set LAUNCH_CMD="C:\Program Files\Python312\python.exe"
    goto :CHECK_DEPS
)

if exist "C:\Program Files\Python311\python.exe" (
    set LAUNCH_CMD="C:\Program Files\Python311\python.exe"
    goto :CHECK_DEPS
)

if exist "C:\Program Files\Python310\python.exe" (
    set LAUNCH_CMD="C:\Program Files\Python310\python.exe"
    goto :CHECK_DEPS
)

:PYTHON_NOT_FOUND
color 0C
echo [ERROR] Python was not found on your system!
echo Please make sure Python 3.10+ is installed and added to PATH.
echo.
pause
exit /b 1

:CHECK_DEPS
echo [INFO] Using Python: %LAUNCH_CMD%

:: Pre-flight dependency check: auto-run installer if core libraries are missing on a new PC
%LAUNCH_CMD% -c "import fastapi, uvicorn, multipart, websockets, pandas, polars, duckdb, openpyxl, xlsxwriter, xlrd, playwright, psutil, rapidfuzz" >nul 2>&1
if %errorLevel% neq 0 (
    echo [SETUP] First-time setup detected or missing libraries found on this PC.
    echo [SETUP] Automatically installing all required dependencies now...
    echo.
    %LAUNCH_CMD% install_requirements.py
    echo.
)

:LAUNCH_SERVER
echo [INFO] Starting TI Studio Pro Web Server on port 8080...
echo.

:: 2. Launch Server without quotes wrapping parameters together
%LAUNCH_CMD% server.py 8080

if %errorLevel% neq 0 (
    echo.
    echo ==============================================================================
    echo [WARNING] Server stopped with exit code %errorLevel%.
    echo ==============================================================================
    pause
)
