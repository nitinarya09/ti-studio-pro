@echo off
setlocal EnableDelayedExpansion
title TI Studio Pro v3.5.2 - Compile Full Setup & Portable ZIP
echo ====================================================================
echo      TI STUDIO PRO v3.5.2 - FULL SETUP & PORTABLE ZIP BUILDER
echo ====================================================================
echo.

:: 1. Locate Inno Setup Compiler
set "ISCC_PATH=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if not exist "%ISCC_PATH%" (
    where ISCC >nul 2>&1
    if !ERRORLEVEL! equ 0 set "ISCC_PATH=ISCC"
)
if not exist "%ISCC_PATH%" (
    echo [ERROR] Inno Setup compiler was not found!
    exit /b 1
)

:: 2. Terminate any running application instances
taskkill /f /im TI_Studio_Pro.exe >nul 2>&1

:: 3. Prepare output directory
if not exist "output" mkdir "output"

:: 4. Compile fresh portable executable (pass --reuse-dist only to skip PyInstaller intentionally)
set "PYTHON_CMD="
if exist "%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe" set "PYTHON_CMD=%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe"
if "%PYTHON_CMD%"=="" (
    where python >nul 2>&1
    if !ERRORLEVEL! equ 0 set "PYTHON_CMD=python"
)

if /I "%1"=="--reuse-dist" if exist "dist\TI_Studio_Pro\TI_Studio_Pro.exe" (
    echo [OK] Reusing existing distribution in dist\TI_Studio_Pro\ ^(--reuse-dist^)...
    if exist "data" xcopy /e /i /y "data" "dist\TI_Studio_Pro\data\" >nul 2>&1
    if exist "data" xcopy /e /i /y "data" "dist\TI_Studio_Pro\_internal\data\" >nul 2>&1
    "%PYTHON_CMD%" "%~dp0tools\verify_build_hygiene.py" "dist\TI_Studio_Pro"
    if !ERRORLEVEL! neq 0 (
        echo [ERROR] Existing distribution failed build hygiene check!
        exit /b !ERRORLEVEL!
    )
) else (
    echo [INFO] Compiling fresh portable executable...
    call build_portable_exe.bat
    if !ERRORLEVEL! neq 0 (
        echo [ERROR] PyInstaller build failed!
        exit /b !ERRORLEVEL!
    )
)

:: 5. Compile Full Setup Wizard
echo.
echo ====================================================================
echo [1/2] Compiling Complete Installation Wizard (TI_Studio_Pro_Setup_v3.5.2.exe)...
echo ====================================================================
"%ISCC_PATH%" setup.iss
if !ERRORLEVEL! neq 0 (
    echo [ERROR] Full Setup compilation failed!
    exit /b !ERRORLEVEL!
)

:: 6. Package Standalone Portable ZIP
echo.
echo ====================================================================
echo [2/2] Packaging Standalone Portable ZIP (TI_Studio_Pro_v3.5.2_Portable.zip)...
echo ====================================================================

"%PYTHON_CMD%" -c "import shutil, os; print('Compressing dist/TI_Studio_Pro into output/TI_Studio_Pro_v3.5.2_Portable.zip...'); shutil.make_archive('output/TI_Studio_Pro_v3.5.2_Portable', 'zip', 'dist/TI_Studio_Pro'); print('Portable archive ready. Size:', round(os.path.getsize('output/TI_Studio_Pro_v3.5.2_Portable.zip') / (1024*1024), 2), 'MB')"
if !ERRORLEVEL! neq 0 (
    echo [ERROR] Portable ZIP packaging failed!
    exit /b !ERRORLEVEL!
)

echo.
echo ====================================================================
echo [SUCCESS] UNIFIED SETUP AND PORTABLE PACKAGING COMPLETE!
echo 1. Unified Setup/Update: output\TI_Studio_Pro_Setup_v3.5.2.exe
echo 2. Portable Archive:     output\TI_Studio_Pro_v3.5.2_Portable.zip
echo.
"%PYTHON_CMD%" -c "import glob, hashlib, os; paths = sorted(glob.glob('output/TI_Studio_Pro_Setup_v*.exe')) + sorted(glob.glob('output/TI_Studio_Pro_v*_Portable.zip')); [print('   SHA-256 ({}): {} ({:.2f} MB)'.format(p.replace('\\','/'), hashlib.sha256(open(p, 'rb').read()).hexdigest(), os.path.getsize(p)/(1024*1024))) for p in paths if os.path.exists(p)]"
echo ====================================================================
echo.
