@echo off
title Building TI Studio Pro Windows Installer...
echo ====================================================================
echo             TI STUDIO PRO — WINDOWS INSTALLER BUILDER
echo ====================================================================
echo.

:: 1. Locate Inno Setup compiler (ISCC.exe)
set "ISCC_PATH="
if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" set "ISCC_PATH=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if exist "C:\Program Files\Inno Setup 6\ISCC.exe" set "ISCC_PATH=C:\Program Files\Inno Setup 6\ISCC.exe"
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC_PATH=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"

if "%ISCC_PATH%"=="" (
    where ISCC >nul 2>&1
    if %ERRORLEVEL% equ 0 set "ISCC_PATH=ISCC"
)

if "%ISCC_PATH%"=="" (
    echo [INFO] Inno Setup 6 not found on system. Attempting automatic installation via winget...
    winget install --id JRSoftware.InnoSetup -e --accept-source-agreements --accept-package-agreements
    if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" set "ISCC_PATH=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
    if exist "C:\Program Files\Inno Setup 6\ISCC.exe" set "ISCC_PATH=C:\Program Files\Inno Setup 6\ISCC.exe"
    if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC_PATH=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
)

if "%ISCC_PATH%"=="" (
    echo.
    echo [ERROR] Inno Setup 6 is required to build the installer setup file.
    echo Please install Inno Setup 6 from https://jrsoftware.org/isdl.php and rerun this script.
    pause
    exit /b 1
)

echo [OK] Using Inno Setup Compiler: "%ISCC_PATH%"
echo.

:: 2. Clean previous Output folder
if exist "Output" rmdir /s /q "Output"
mkdir "Output" >nul 2>&1

:: 3. Build Portable onedir distribution first
echo [1/2] Compiling portable application directory...
call build_portable_exe.bat
if %ERRORLEVEL% neq 0 (
    echo.
    echo [ERROR] Portable build failed! Cannot proceed with installer packaging.
    exit /b %ERRORLEVEL%
)

echo.
echo [2/2] Packaging installer with Inno Setup...
"%ISCC_PATH%" "installer.iss"

if %ERRORLEVEL% neq 0 (
    echo.
    echo [ERROR] Inno Setup packaging failed! Check output above.
    exit /b %ERRORLEVEL%
)

echo.
echo ====================================================================
echo [SUCCESS] Windows Installer generated successfully!
echo Installer path: Output\Setup_TI_Studio_Pro.exe
echo Portable path:  dist\TI_Studio_Pro\TI_Studio_Pro.exe
echo ====================================================================
echo.
