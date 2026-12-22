@echo off
setlocal EnableDelayedExpansion
title TI Studio Pro v3.5.2 - Compile Patch Setup Only
echo ====================================================================
echo      TI STUDIO PRO v3.5.2 - COMPILE LIGHTWEIGHT PATCH ONLY
echo ====================================================================
echo.

:: 1. Locate Inno Setup Compiler (ISCC.exe)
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
    pause
    exit /b 1
)

:: 2. Terminate any running application instances
echo Terminating any active TI Studio Pro instances...
taskkill /f /im TI_Studio_Pro.exe >nul 2>&1

:: 3. Prepare output directory
if not exist "output" mkdir "output"

:: 4. Verify distribution folder exists or compile fresh portable executable
if "%1"=="--quick" (
    if not exist "dist\TI_Studio_Pro\TI_Studio_Pro.exe" (
        echo [ERROR] Quick mode requires an existing dist\TI_Studio_Pro\TI_Studio_Pro.exe build.
        exit /b 1
    )
    echo [INFO] Quick mode enabled: refreshing web/config assets only ^(Python code in PYZ is unchanged^)...
    if exist "web" xcopy /e /i /y "web" "dist\TI_Studio_Pro\_internal\web" >nul 2>&1
    if exist "dist\TI_Studio_Pro\web" xcopy /e /i /y "web" "dist\TI_Studio_Pro\web" >nul 2>&1
    copy /y "settings.json" "dist\TI_Studio_Pro\" >nul 2>&1
    copy /y "settings_pro.json" "dist\TI_Studio_Pro\" >nul 2>&1
    copy /y "custom_rules.json" "dist\TI_Studio_Pro\" >nul 2>&1
    copy /y "Icon.ico" "dist\TI_Studio_Pro\" >nul 2>&1
    copy /y "Icon.png" "dist\TI_Studio_Pro\" >nul 2>&1
    if exist "data" xcopy /e /i /y "data" "dist\TI_Studio_Pro\data\" >nul 2>&1
    if exist "data" xcopy /e /i /y "data" "dist\TI_Studio_Pro\_internal\data\" >nul 2>&1
    for /r "dist\TI_Studio_Pro" %%f in (*.db *.sqlite *.sqlite3 *.py *.pyc *.pyo *.db-wal *.db-shm *-journal *.ppk license.key license.json credentials.txt salary_settings.json users_registry.json oracle_vault.bin oracle_config.json) do del /f /q "%%f" >nul 2>&1
    for /d /r "dist\TI_Studio_Pro" %%d in (__pycache__) do if exist "%%d" rmdir /s /q "%%d" >nul 2>&1
    set "PYTHON_CMD=python"
    if exist "%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe" set "PYTHON_CMD=%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe"
    "!PYTHON_CMD!" "%~dp0tools\verify_build_hygiene.py" "dist\TI_Studio_Pro"
    if !ERRORLEVEL! neq 0 (
        echo [ERROR] Distribution hygiene check failed!
        exit /b !ERRORLEVEL!
    )
) else (
    echo [INFO] Compiling fresh portable application with PyInstaller...
    call build_portable_exe.bat
    if !ERRORLEVEL! neq 0 (
        echo [ERROR] Portable compilation failed!
        exit /b !ERRORLEVEL!
    )
)

:: 5. Compile Patch Installer with Inno Setup
echo.
echo Packaging Lightweight Patch Updater (TI_Studio_Pro_Patch_Setup.exe)...
"%ISCC_PATH%" setup_patch.iss

if !ERRORLEVEL! neq 0 (
    echo [ERROR] Patch Setup packaging failed!
    exit /b !ERRORLEVEL!
)

echo.
echo ====================================================================
echo [SUCCESS] TI STUDIO PRO PATCH UPDATER READY!
echo Output: output\TI_Studio_Pro_Patch_Setup.exe
echo ====================================================================
echo.
