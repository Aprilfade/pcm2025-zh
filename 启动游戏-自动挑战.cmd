@echo off
chcp 65001 >nul
echo ===== PCM2025 赛季挑战启动器 =====
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\auto_play.ps1"
pause