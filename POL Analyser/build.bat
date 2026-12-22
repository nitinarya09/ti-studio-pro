@echo off
echo ===================================================
echo Building Payment Order List Analyzer Executable
echo ===================================================

:: Check if PyInstaller is installed
where pyinstaller >nul 2>nul
if %errorlevel% neq 0 (
    echo PyInstaller is not installed. Installing via pip...
    pip install pyinstaller rapidfuzz openpyxl xlsxwriter pandas pyside6 calamine xlrd
)

echo.
echo Running PyInstaller...
pyinstaller --noconsole --onefile --name="PaymentAnalyzer" main.py

if %errorlevel% equ 0 (
    echo.
    echo ===================================================
    echo Build Successful!
    echo Executable is located in the "dist" folder:
    echo dist\PaymentAnalyzer.exe
    echo ===================================================
) else (
    echo.
    echo ===================================================
    echo Build Failed! Please check the output logs above.
    echo ===================================================
)
pause
