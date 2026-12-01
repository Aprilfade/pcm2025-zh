@echo off
chcp 936 >nul
title PCM2025
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\auto_play.ps1"
