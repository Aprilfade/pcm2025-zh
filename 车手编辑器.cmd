@echo off
chcp 936 >nul
title PCM2025 车手编辑器
cd /d "D:\Desktop\work\pcm2025-汉化"
"D:\Desktop\work\pcm2026-汉化\.venv\Scripts\python.exe" tools\editor_gui.py
if errorlevel 1 pause