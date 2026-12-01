@echo off
chcp 65001 >nul
title PCM2025 中文版启动器
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\auto_play.ps1"