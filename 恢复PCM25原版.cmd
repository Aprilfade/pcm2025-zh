@echo off
chcp 65001 >nul
setlocal
set "GAME=D:\Steam\steamapps\common\Pro Cycling Manager 2025"
set "DLL=%GAME%\PCM\Binaries\Win64\GameCyclingDLL_Master.dll"
set "BAK=%DLL%.bak-zh-original"
set "PAK=%GAME%\PCM\Content\Paks\pakchunk99-PCM2025ZH_P.pak"

if exist "%BAK%" (
    copy /y "%BAK%" "%DLL%" >nul
    echo [OK] 已恢复原始 DLL
) else (
    echo [警告] 找不到原始 DLL 备份：%BAK%
)
if exist "%PAK%" (
    del /f /q "%PAK%"
    echo [OK] 已删除汉化 pak
) else (
    echo [OK] 没有汉化 pak
)
echo.
echo 现在可以正常启动 PCM2025（英文原版）。
echo 如果 Steam 提示文件校验，让它校验即可。
pause
