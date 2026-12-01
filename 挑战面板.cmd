@echo off
chcp 65001 >nul
start "" /b powershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "%~dp0tools\challenge_overlay.ps1"