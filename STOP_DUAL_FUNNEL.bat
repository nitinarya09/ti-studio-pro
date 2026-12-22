@echo off
title Stop Tailscale Funnels
echo [*] Turning off all public Tailscale Funnels...
tailscale funnel --https=443 off
tailscale funnel --https=8443 off
echo.
echo [*] Status after disabling:
tailscale funnel status
pause
