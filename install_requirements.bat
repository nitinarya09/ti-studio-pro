@echo off
chcp 65001 >nul
title TI Studio Pro (Web Server Edition) — Automated Library Installer
color 0B
cd /d "%~dp0"

echo ==============================================================================
echo      TI STUDIO PRO (WEB SERVER EDITION) — AUTOMATED DEPENDENCY INSTALLER
echo ==============================================================================
echo.

:: 1. Detect Real Python Executable (ignoring Microsoft Store alias stubs)
set "LAUNCH_CMD="

py -3 -c "import sys" >nul 2>&1
if %errorLevel% equ 0 (
    set LAUNCH_CMD=py -3
    goto :RUN_INSTALLER
)

python -c "import sys" >nul 2>&1
if %errorLevel% equ 0 (
    set LAUNCH_CMD=python
    goto :RUN_INSTALLER
)

:: Check common local AppData installations (Python 3.10 - 3.14)
if exist "%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe" (
    set LAUNCH_CMD="%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe"
    goto :RUN_INSTALLER
)
if exist "%LOCALAPPDATA%\Programs\Python\Python314\python.exe" (
    set LAUNCH_CMD="%LOCALAPPDATA%\Programs\Python\Python314\python.exe"
    goto :RUN_INSTALLER
)
if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" (
    set LAUNCH_CMD="%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
    goto :RUN_INSTALLER
)
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" (
    set LAUNCH_CMD="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    goto :RUN_INSTALLER
)
if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" (
    set LAUNCH_CMD="%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    goto :RUN_INSTALLER
)
if exist "%LOCALAPPDATA%\Programs\Python\Python310\python.exe" (
    set LAUNCH_CMD="%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
    goto :RUN_INSTALLER
)

:: Check Program Files installations
if exist "C:\Program Files\Python314\python.exe" (
    set LAUNCH_CMD="C:\Program Files\Python314\python.exe"
    goto :RUN_INSTALLER
)
if exist "C:\Program Files\Python313\python.exe" (
    set LAUNCH_CMD="C:\Program Files\Python313\python.exe"
    goto :RUN_INSTALLER
)
if exist "C:\Program Files\Python312\python.exe" (
    set LAUNCH_CMD="C:\Program Files\Python312\python.exe"
    goto :RUN_INSTALLER
)
if exist "C:\Program Files\Python311\python.exe" (
    set LAUNCH_CMD="C:\Program Files\Python311\python.exe"
    goto :RUN_INSTALLER
)
if exist "C:\Program Files\Python310\python.exe" (
    set LAUNCH_CMD="C:\Program Files\Python310\python.exe"
    goto :RUN_INSTALLER
)

color 0C
echo [ERROR] Python 3.10+ was not found on this PC!
echo Please install Python (3.11, 3.12, 3.13, or 3.14) from https://www.python.org/downloads/
echo Make sure to check "Add python.exe to PATH" during installation.
echo.
pause
exit /b 1

:RUN_INSTALLER
echo [INFO] Detected Python: %LAUNCH_CMD%
echo [INFO] Starting full dependency and browser setup via install_requirements.py...
echo.

%LAUNCH_CMD% install_requirements.py

if %errorLevel% neq 0 (
    color 0E
    echo.
    echo [WARNING] Setup completed with warnings or missing modules. Please review the log above.
    pause
    exit /b %errorLevel%
)

color 0A
echo.
echo ==============================================================================
echo   ALL REQUIRED LIBRARIES AND PLAYWRIGHT BROWSERS ARE INSTALLED AND VERIFIED!
echo   Double-click "start_server.bat" to launch the TI Studio Pro Web Server.
echo ==============================================================================
echo.
pause
