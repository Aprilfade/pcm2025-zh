@echo off
chcp 936 >nul
title 立即结算赛季挑战
echo 正在结算（请确保游戏停在主菜单/进入页面）...
"D:\Desktop\work\pcm2026-汉化\.venv\Scripts\python.exe" "D:\Desktop\work\pcm2025-汉化\tools\season_challenge.py" auto --cloud "C:\Users\ice\AppData\Roaming\Pro Cycling Manager 2025\Cloud\76561198399095160"
echo.
echo 结算完成，回游戏载入存档即可看到。
pause