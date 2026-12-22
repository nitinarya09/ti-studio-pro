@echo off
title Tailscale Dual Funnel Activator
echo =======================================================================
echo   ACTIVATING TAILSCALE DUAL FUNNEL
echo   Office of the Accountant General (A&E), MP, Gwalior
echo =======================================================================
echo.
echo.
echo [SECURITY NOTICE] Tailscale Funnel publishes local ports to the public Internet.
echo Verify strong non-default passwords are active for all accounts first.
set /p "_confirm=Type YES to enable Tailscale Funnel: "
if /i not "%_confirm%"=="YES" (
    echo Cancelled by operator.
    exit /b 1
)
echo [*] Enabling Funnel for Fund Sections Dashboard on Port 443 (Local 8000)...
tailscale funnel --bg --https=443 8000

echo [*] Enabling Funnel for TI Studio Pro on Port 8443 (Local 8080)...
tailscale funnel --bg --https=8443 8080

echo.
echo =======================================================================
echo   CURRENT LIVE FUNNEL STATUS:
echo =======================================================================
tailscale funnel status
echo.
echo =======================================================================
echo   PUBLIC LIVE ACCESS URLS (Accessible from any browser anywhere):
echo   * Fund Sections Dashboard: https://ita-pc.tailfee24a.ts.net/
echo   * TI Studio Pro Suite:     https://ita-pc.tailfee24a.ts.net:8443/
echo =======================================================================
pause
