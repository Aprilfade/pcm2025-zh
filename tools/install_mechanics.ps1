param([int]$Years = 0, [string]$Save = "")
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$game = "D:\Steam\steamapps\common\Pro Cycling Manager 2025"
$dll = Join-Path $game "PCM\Binaries\Win64\GameCyclingDLL_Master.dll"
$bak = "$dll.bak-zh-original"
$py = "D:\Desktop\work\pcm2026-汉化\.venv\Scripts\python.exe"
Set-Location $root

Write-Host "===== PCM2025 机制安装器 =====" -ForegroundColor Cyan
if ($Years -lt 1 -or $Years -gt 8) {
    $input = Read-Host "职业车手合同年限 1-8 年 [5]"
    if (-not $input) { $Years = 5 } else { $Years = [int]$input }
}
if ($Years -lt 1 -or $Years -gt 8) { throw "年限必须在 1-8 之间" }
if (Get-Process -Name "PCM-Win64-Shipping" -ErrorAction SilentlyContinue) { throw "请先关闭游戏" }
if (-not (Test-Path $bak)) { throw "找不到原始 DLL 备份：$bak" }

Write-Host "`n[1/4] 构建并安装 DLL（中文 + 合同年限 $Years 年）" -ForegroundColor Yellow
& $py tools\pcm2025_dllpatch.py --dll $bak --contract-years $Years | Select-Object -Last 2
Copy-Item (Join-Path $root "build\payload\GameCyclingDLL_Master.dll") $dll -Force
Write-Host "  [OK] DLL 已安装"

Write-Host "`n[2/4] 中国 WC 名额（世界数据库，3 个库 + 备份）" -ForegroundColor Yellow
& $py tools\patch_china_slots.py | Select-Object -Last 4
Write-Host "  [OK] 世界库已处理"

Write-Host "`n[3/4] 中国 WC 名额（生涯存档快照）" -ForegroundColor Yellow
if (-not $Save) {
    $saves = Get-ChildItem "C:\Users\ice\AppData\Roaming\Pro Cycling Manager 2025\Cloud\76561198399095160" -Filter "*.cdb" | Where-Object { $_.BaseName -match "^(Career|ProCyclist)_\d+$" }
    $i = 1
    foreach ($s in $saves) { Write-Host "  $i) $($s.BaseName)"; $i++ }
    $pick = Read-Host "选择要应用中国国家队的存档编号（回车跳过）"
    if ($pick) { $Save = $saves[[int]$pick - 1].FullName }
}
if ($Save) {
    & $py tools\patch_china_slots_save.py --save $Save | Select-Object -Last 2
    & $py tools\set_national_invite.py --save $Save --country China | Select-Object -Last 2
} else {
    Write-Host "  跳过（稍后可用 tools\patch_china_slots_save.py / set_national_invite.py）"
}

Write-Host "`n[4/4] 赛季挑战工具已就绪：启动游戏-自动挑战.cmd" -ForegroundColor Yellow
Write-Host "`n全部完成。启动游戏测试：合同年限 $Years 年 / 中国国家队（新赛季 1 月征召）" -ForegroundColor Green