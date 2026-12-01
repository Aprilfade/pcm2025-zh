param([int]$Years = 0)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$game = "D:\Steam\steamapps\common\Pro Cycling Manager 2025"
$dll = Join-Path $game "PCM\Binaries\Win64\GameCyclingDLL_Master.dll"
$bak = "$dll.bak-zh-original"
$py = "D:\Desktop\work\pcm2026-汉化\.venv\Scripts\python.exe"
if ($Years -lt 1 -or $Years -gt 8) {
    Write-Host "职业车手合同年限可设为 1-8 年（原版固定 1 年）"
    $input = Read-Host "请输入年限 [5]"
    if (-not $input) { $Years = 5 } else { $Years = [int]$input }
}
if ($Years -lt 1 -or $Years -gt 8) { throw "年限必须在 1-8 之间" }
if (Get-Process -Name "PCM-Win64-Shipping" -ErrorAction SilentlyContinue) { throw "请先关闭游戏再修改" }
if (-not (Test-Path $bak)) { throw "找不到原始 DLL 备份：$bak（请先用 Steam 校验文件恢复原版）" }
Set-Location $root
& $py tools\pcm2025_dllpatch.py --dll $bak --contract-years $Years | Select-Object -Last 3
Copy-Item (Join-Path $root "build\payload\GameCyclingDLL_Master.dll") $dll -Force
$sha = (Get-FileHash $dll -Algorithm SHA256).Hash.ToLower()
Write-Host "[OK] 已安装：职业车手合同年限 = $Years 年（DLL sha256 $($sha.Substring(0,16))...）"
Write-Host "启动游戏后新签合同即为此年限。"