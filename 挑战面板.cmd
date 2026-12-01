@echo off
chcp 936 >nul
start "" /b powershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "%~dp0tools\challenge_overlay.ps1"
