@echo off
chcp 936 >nul
title 重建 PCM2025 DLL（奖金倍率/等级上限/合同）
cd /d "D:\Desktop\work\pcm2025-汉化"
echo 当前设置：
echo   合同年限 = 5
echo   比赛奖金额外 +500000
echo   属性上限 = 99（突破原版 85）
echo   奖金倍率（1 = 不变，2 = 双倍）
set /p MULT=输入奖金倍率 [默认 2]:
if "%MULT%"=="" set MULT=2
echo.
echo 正在重建 DLL（奖金倍率 x%MULT%，属性上限 99）...
"D:\Desktop\work\pcm2026-汉化\.venv\Scripts\python.exe" tools\pcm2025_dllpatch.py --dll "D:\Steam\steamapps\common\Pro Cycling Manager 2025\PCM\Binaries\Win64\GameCyclingDLL_Master.dll.bak-zh-original" --contract-years 5 --race-bonus 500000 --mailbox-prize --prize-scale %MULT% --carac-cap 99
if errorlevel 1 (echo 构建失败 & pause & exit /b 1)
copy /y "build\payload\GameCyclingDLL_Master.dll" "D:\Steam\steamapps\common\Pro Cycling Manager 2025\PCM\Binaries\Win64\GameCyclingDLL_Master.dll" >nul
echo.
echo 完成！DLL 已安装（奖金倍率 x%MULT%，属性上限 99）
pause