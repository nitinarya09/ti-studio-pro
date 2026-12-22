@echo off
title TI Studio Pro - Cloudflare Public Tunnel
color 0B
cd /d "%~dp0"

echo =====================================================================
echo   TI Studio Pro - Starting Secure Cloudflare Public HTTPS Tunnel
echo =====================================================================
echo.

:: Check if the server is running on port 8080
netstat -ano | findstr /R /C:":8080 .*LISTENING" >nul
if %ERRORLEVEL% neq 0 (
    echo [NOTICE] Web Server is not running on port 8080.
    echo Automatically starting TI Studio Pro Web Server first...
    echo.
    start "TI Studio Pro Web Server" "%~dp0start_server.bat"
    echo Waiting for Web Server to initialize...
    timeout /t 5 /nobreak >nul
) else (
    echo [OK] Detected active TI Studio Pro Web Server on port 8080.
)

echo.
echo [SECURITY NOTICE] This exposes TI Studio Pro Web Server to the public Internet!
echo Ensure ALL default admin/user passwords have been rotated before continuing.
set /p "_confirm=Type YES to start public Cloudflare tunnel: "
if /i not "%_confirm%"=="YES" (
    echo Cancelled by operator.
    exit /b 1
)
echo Connecting to Cloudflare global edge network...
echo Your secure public HTTPS address will appear below:
echo (Share the https://...trycloudflare.com link with remote users)
echo.

"%~dp0tools\cloudflared.exe" tunnel --url http://127.0.0.1:8080

pause

