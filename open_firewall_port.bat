@echo off
title Open Windows Firewall for TI Studio Pro Web Server
color 0A
cd /d "%~dp0"

echo ======================================================================
echo    TI Studio Pro — Firewall Configuration for Wi-Fi ^& LAN Access
echo ======================================================================
echo.

:: Check for Administrator privileges
net session >nul 2>&1
if %errorLevel% neq 0 (
    echo [INFO] Administrator permissions required to configure Windows Firewall.
    echo Requesting Windows elevation prompt (UAC)...
    powershell -Command "Start-Process cmd -ArgumentList '/c \"\"%~f0\"\"' -Verb RunAs"
    exit /b
)

echo Adding Windows Firewall Inbound Rule for Port 8080 (TCP, Private/Domain networks only)...
netsh advfirewall firewall delete rule name="TI Studio Pro Web Server (8080)" >nul 2>&1
netsh advfirewall firewall add rule name="TI Studio Pro Web Server (8080)" dir=in action=allow protocol=TCP localport=8080 profile=private,domain

if %errorLevel% equ 0 (
    echo.
    echo ======================================================================
    echo [SUCCESS] Port 8080 is now ALLOWED on Private and Domain network profiles!
    echo Trusted office Wi-Fi / LAN PCs can connect without exposing Public Wi-Fi.
    echo ======================================================================
) else (
    echo.
    echo [ERROR] Failed to add firewall rule. Error code: %errorLevel%
)

echo.
pause
