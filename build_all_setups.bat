@echo off
title TI Studio Pro v3.5.2 - Release Compiler [Unified Setup and Portable ZIP]
echo ====================================================================
echo      TI STUDIO PRO v3.5.2 - AUTOMATED RELEASE AND SETUP COMPILER
echo ====================================================================
echo.

:: 1. Locate Inno Setup Compiler [ISCC.exe]
set "ISCC_PATH="
if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" set "ISCC_PATH=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if exist "C:\Program Files\Inno Setup 6\ISCC.exe" set "ISCC_PATH=C:\Program Files\Inno Setup 6\ISCC.exe"
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC_PATH=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"

if "%ISCC_PATH%"=="" (
    where ISCC >nul 2>&1
    if %ERRORLEVEL% equ 0 set "ISCC_PATH=ISCC"
)

if "%ISCC_PATH%"=="" (
    echo [ERROR] Inno Setup 6 compiler [ISCC.exe] was not found!
    echo Please install Inno Setup 6 from https://jrsoftware.org/isdl.php
    pause
    exit /b 1
)

echo [OK] Using Inno Setup: "%ISCC_PATH%"
echo.

:: 2. Terminate any running application instances to avoid file lock conflicts
echo Terminating any active TI Studio Pro instances...
taskkill /f /im TI_Studio_Pro.exe >nul 2>&1

:: 3. Prepare output directory
if not exist "output" mkdir "output"

:: 4. Step 1: Compile Portable Executable Distribution
echo.
echo ====================================================================
echo [1/3] Compiling Portable Application with PyInstaller...
echo ====================================================================
call build_portable_exe.bat
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Portable build failed! Aborting release packaging.
    exit /b %ERRORLEVEL%
)

:: 5. Step 2: Compile Unified Setup Wizard (handles BOTH fresh install and in-place update)
echo.
echo ====================================================================
echo [2/3] Compiling Unified Installer [TI_Studio_Pro_Setup_v3.5.2.exe]...
echo ====================================================================
"%ISCC_PATH%" setup.iss
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Unified Setup compilation failed!
    exit /b %ERRORLEVEL%
)

:: 6. Step 3: Package Standalone Portable Zip Archive
echo.
echo ====================================================================
echo [3/3] Packaging Standalone Portable ZIP [TI_Studio_Pro_v3.5.2_Portable.zip]...
echo ====================================================================
set "PYTHON_CMD="
if exist "%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe" set "PYTHON_CMD=%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe"
if "%PYTHON_CMD%"=="" (
    py -0 >nul 2>&1
    if %ERRORLEVEL% equ 0 set "PYTHON_CMD=py"
)
if "%PYTHON_CMD%"=="" (
    python --version >nul 2>&1
    if %ERRORLEVEL% equ 0 set "PYTHON_CMD=python"
)

if "%PYTHON_CMD%"=="" (
    echo [ERROR] Python was not found to compress portable zip!
    exit /b 1
)

"%PYTHON_CMD%" -c "import shutil, os; print('Compressing dist/TI_Studio_Pro into output/TI_Studio_Pro_v3.5.2_Portable.zip...'); shutil.make_archive('output/TI_Studio_Pro_v3.5.2_Portable', 'zip', 'dist/TI_Studio_Pro'); print('Portable archive ready. Size:', round(os.path.getsize('output/TI_Studio_Pro_v3.5.2_Portable.zip') / (1024*1024), 2), 'MB')"
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Portable ZIP packaging failed!
    exit /b %ERRORLEVEL%
)

echo.
echo ====================================================================
echo [SUCCESS] ALL TI STUDIO PRO RELEASES COMPILED SUCCESSFULLY!
echo.
echo 1. Portable Directory:   dist\TI_Studio_Pro\TI_Studio_Pro.exe
echo 2. Unified Setup/Update: output\TI_Studio_Pro_Setup_v3.5.2.exe
echo 3. Portable Release ZIP: output\TI_Studio_Pro_v3.5.2_Portable.zip
echo.
"%PYTHON_CMD%" -c "import glob, hashlib, os; paths = sorted(glob.glob('output/TI_Studio_Pro_Setup_v*.exe')) + sorted(glob.glob('output/TI_Studio_Pro_v*_Portable.zip')); [print('   SHA-256 ({}): {} ({:.2f} MB)'.format(p.replace('\\','/'), hashlib.sha256(open(p, 'rb').read()).hexdigest(), os.path.getsize(p)/(1024*1024))) for p in paths if os.path.exists(p)]"
echo ====================================================================
echo.
