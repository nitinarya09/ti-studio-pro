@echo off
title Building TI Studio Pro (Developer Edition) Standalone Executable...
echo ====================================================================
echo    TI STUDIO PRO (DEVELOPER EDITION) - PORTABLE EXECUTABLE BUILDER
echo ====================================================================
echo.

:: 1. Locate Python executable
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
    if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PYTHON_CMD=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" set "PYTHON_CMD=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    if exist "%LOCALAPPDATA%\Programs\Python\Python310\python.exe" set "PYTHON_CMD=%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
    if exist "C:\Python312\python.exe" set "PYTHON_CMD=C:\Python312\python.exe"
    if exist "C:\Python311\python.exe" set "PYTHON_CMD=C:\Python311\python.exe"
    if exist "C:\Python310\python.exe" set "PYTHON_CMD=C:\Python310\python.exe"
)
if "%PYTHON_CMD%"=="" (
    echo [ERROR] Python was not found on your system!
    echo Please install Python [version 3.10 to 3.14] and ensure it is in your PATH.
    pause
    exit /b 1
)

echo [OK] Using Python: %PYTHON_CMD%
echo.

:: 2. Clean previous build artifacts
echo [1/4] Cleaning previous build cache and dist folders...
if exist "build" rmdir /s /q "build"
if exist "dist" rmdir /s /q "dist"
:: if exist "TI_Studio_Pro.spec" del /f /q "TI_Studio_Pro.spec"

echo.
echo [2/4] Compiling TI_Studio_Pro.spec into portable onedir application directory...
%PYTHON_CMD% -m PyInstaller --noconfirm "TI_Studio_Pro.spec"

if %ERRORLEVEL% neq 0 (
    echo.
    echo [ERROR] PyInstaller compilation failed! Check output above.
    exit /b %ERRORLEVEL%
)

:: 3. Clean database, source and temporary cache files from dist
echo.
echo [3/4] Purging source, databases and cache from build distribution...
for /r "dist\TI_Studio_Pro" %%f in (*.db *.sqlite *.sqlite3 *.py *.pyc *.pyo *.db-wal *.db-shm *-journal *.ppk license.key license.json credentials.txt salary_settings.json users_registry.json oracle_vault.bin oracle_config.json) do del /f /q "%%f" >nul 2>&1
for /d /r "dist\TI_Studio_Pro" %%d in (__pycache__) do if exist "%%d" rmdir /s /q "%%d" >nul 2>&1
if exist "dist\TI_Studio_Pro\%%SystemDrive%%" rmdir /s /q "dist\TI_Studio_Pro\%%SystemDrive%%" >nul 2>&1

:: Copy root configuration and icons next to executable
copy /y "Icon.ico" "dist\TI_Studio_Pro\" >nul 2>&1
copy /y "Icon.png" "dist\TI_Studio_Pro\" >nul 2>&1
copy /y "settings.json" "dist\TI_Studio_Pro\" >nul 2>&1
copy /y "settings_pro.json" "dist\TI_Studio_Pro\" >nul 2>&1
copy /y "custom_rules.json" "dist\TI_Studio_Pro\" >nul 2>&1
if not exist "dist\TI_Studio_Pro\tools\vlc_bridge" mkdir "dist\TI_Studio_Pro\tools\vlc_bridge" >nul 2>&1
copy /y "tools\vlc_bridge\*" "dist\TI_Studio_Pro\tools\vlc_bridge\" >nul 2>&1
if not exist "dist\TI_Studio_Pro\lib" mkdir "dist\TI_Studio_Pro\lib" >nul 2>&1
if exist "lib\ojdbc11.jar" copy /y "lib\ojdbc11.jar" "dist\TI_Studio_Pro\lib\" >nul 2>&1
if exist "lib\jre" xcopy /e /i /y "lib\jre" "dist\TI_Studio_Pro\lib\jre\" >nul 2>&1
if not exist "dist\TI_Studio_Pro\data" mkdir "dist\TI_Studio_Pro\data" >nul 2>&1
copy /y "data\*" "dist\TI_Studio_Pro\data\" >nul 2>&1
if not exist "dist\TI_Studio_Pro\_internal\data" mkdir "dist\TI_Studio_Pro\_internal\data" >nul 2>&1
copy /y "data\*" "dist\TI_Studio_Pro\_internal\data\" >nul 2>&1

:: Bundle Microsoft Visual C++ 2015-2022 Redistributable DLLs for clean Windows environments
if exist "C:\Windows\System32\msvcp140.dll" copy /y "C:\Windows\System32\msvcp140.dll" "dist\TI_Studio_Pro\_internal\" >nul 2>&1
if exist "C:\Windows\System32\msvcp140_1.dll" copy /y "C:\Windows\System32\msvcp140_1.dll" "dist\TI_Studio_Pro\_internal\" >nul 2>&1
if exist "C:\Windows\System32\msvcp140_2.dll" copy /y "C:\Windows\System32\msvcp140_2.dll" "dist\TI_Studio_Pro\_internal\" >nul 2>&1
if exist "C:\Windows\System32\vcomp140.dll" copy /y "C:\Windows\System32\vcomp140.dll" "dist\TI_Studio_Pro\_internal\" >nul 2>&1
if exist "C:\Windows\System32\vcruntime140.dll" copy /y "C:\Windows\System32\vcruntime140.dll" "dist\TI_Studio_Pro\_internal\" >nul 2>&1
if exist "C:\Windows\System32\vcruntime140_1.dll" copy /y "C:\Windows\System32\vcruntime140_1.dll" "dist\TI_Studio_Pro\_internal\" >nul 2>&1

if exist "C:\Windows\System32\msvcp140.dll" copy /y "C:\Windows\System32\msvcp140.dll" "dist\TI_Studio_Pro\" >nul 2>&1
if exist "C:\Windows\System32\msvcp140_1.dll" copy /y "C:\Windows\System32\msvcp140_1.dll" "dist\TI_Studio_Pro\" >nul 2>&1
if exist "C:\Windows\System32\msvcp140_2.dll" copy /y "C:\Windows\System32\msvcp140_2.dll" "dist\TI_Studio_Pro\" >nul 2>&1
if exist "C:\Windows\System32\vcomp140.dll" copy /y "C:\Windows\System32\vcomp140.dll" "dist\TI_Studio_Pro\" >nul 2>&1
if exist "C:\Windows\System32\vcruntime140.dll" copy /y "C:\Windows\System32\vcruntime140.dll" "dist\TI_Studio_Pro\" >nul 2>&1
if exist "C:\Windows\System32\vcruntime140_1.dll" copy /y "C:\Windows\System32\vcruntime140_1.dll" "dist\TI_Studio_Pro\" >nul 2>&1

echo.
echo [4/4] Verifying build hygiene (no source, databases or secrets)...
%PYTHON_CMD% "%~dp0tools\verify_build_hygiene.py" "dist\TI_Studio_Pro"
if %ERRORLEVEL% neq 0 (
    echo.
    echo [ERROR] Build hygiene check failed. Fix the items listed above and rebuild.
    exit /b 1
)
echo.
echo ====================================================================
echo [SUCCESS] TI Studio Pro v3.5.2 Portable Executable Ready!
echo Executable directory: dist\TI_Studio_Pro\
echo Launch via: dist\TI_Studio_Pro\TI_Studio_Pro.exe
echo ====================================================================
exit /b 0
