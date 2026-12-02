# PCM2025 自动挑战启动器（支持连续玩多个赛季）
# 游戏运行时：每 10 秒检查新的每周自动备份，记录赛季进度
# 游戏退出时：一次性结算所有未结算赛季（12 月自动结算 / 跨季补结算）
param(
    [string]$CloudDir = "C:\Users\ice\AppData\Roaming\Pro Cycling Manager 2025\Cloud\76561198399095160",
    [string]$GameExe = "D:\Steam\steamapps\common\Pro Cycling Manager 2025\PCM\Binaries\Win64\PCM-Win64-Shipping.exe",
    [string]$GameArgs = "",
    [int]$PollSeconds = 10
)
$ErrorActionPreference = "Continue"
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    $py26 = "D:\Desktop\work\pcm2026-汉化\.venv\Scripts\python.exe"
    if (Test-Path $py26) { $python = $py26 }
    else { $python = "python" }
}
$tool = Join-Path $root "tools\season_challenge.py"
$steamId = Split-Path $CloudDir -Leaf
$appRoot = Split-Path (Split-Path $CloudDir -Parent) -Parent
$weeklyDir = Join-Path $appRoot "WeeklySaves\$steamId"

if (-not (Test-Path $GameExe)) {
    Write-Host "找不到游戏 exe：$GameExe" -ForegroundColor Red
    Read-Host "按回车关闭"
    exit 1
}

if (Test-Path $python) {
    Write-Host "启动前备份存档..."
    & $python (Join-Path $root "tools\save_backup.py") backup 2>$null | Select-Object -Last 2 | Out-Host
    Write-Host "启动前检查上一次的结算..."
    & $python $tool auto --cloud $CloudDir
    Write-Host ""
}
Write-Host "启动挑战悬浮窗..."
$overlay = Join-Path $root "tools\challenge_overlay.ps1"
$overlayProc = $null
if (Test-Path $overlay) {
    $overlayProc = Start-Process -FilePath "powershell" -ArgumentList "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$overlay`"" -PassThru
}
$menuSettleProc = $null
$menuTool = Join-Path $root "tools\menu_settle.py"
if ((Test-Path $menuTool) -and (Test-Path $python)) {
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like "*menu_settle*" -or $_.CommandLine -like "*realtime_settle*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Write-Host "启动菜单结算守护..."
    $menuSettleProc = Start-Process -FilePath $python -ArgumentList "`"$menuTool`"" -WorkingDirectory $root -WindowStyle Hidden -PassThru
}
$realtimeProc = $null
$rtTool = Join-Path $root "tools\realtime_settle.py"
if ((Test-Path $rtTool) -and (Test-Path $python)) {
    Write-Host "启动实时结算守护..."
    $realtimeProc = Start-Process -FilePath $python -ArgumentList "`"$rtTool`" --interval 5" -WorkingDirectory $root -WindowStyle Hidden -PassThru
}
# PCM25 使用 Steam DRM：直接运行 exe 会以 exit 53 退出，必须经 Steam 启动。
# 用 steam:// 协议可以不在前台打开 Steam 界面（Steam 后台运行即可）。
Write-Host "正在启动游戏（经 Steam 后台，不打开 Steam 界面）..."
Start-Process "steam://rungameid/2511310"
$game = $null
for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep -Seconds 2
    $game = Get-Process -Name "PCM-Win64-Shipping" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($game) { break }
}
if (-not $game) { Write-Host "游戏未能启动（请确认 Steam 已登录）" -ForegroundColor Red; Read-Host "按回车关闭"; exit 1 }
$startTime = (Get-Date).AddSeconds(-5)
Write-Host "游戏已启动 (PID $($game.Id))。游戏中会自动记录每周进度，退出时统一结算。"

$seen = @{}
while (-not $game.HasExited) {
    Start-Sleep -Seconds $PollSeconds
    if ($game.HasExited) { break }
    if (-not (Test-Path $weeklyDir)) { continue }
    $newFiles = Get-ChildItem $weeklyDir -Filter "*-*.cdb" | Where-Object { $_.BaseName -match "^(Career|ProCyclist)_\d+-" } -ErrorAction SilentlyContinue |
        Where-Object { $_.LastWriteTime -ge $startTime -and -not $seen.ContainsKey($_.FullName) }
    foreach ($f in $newFiles) {
        $seen[$f.FullName] = $true
        & $python $tool snapshot --file $f.FullName 2>$null | Out-Host
    }
}

Write-Host ""
Write-Host "游戏已退出，结算所有未完成赛季..."
if (Test-Path $python) {
    & $python $tool auto --cloud $CloudDir
} else {
    Write-Host "找不到 .venv 里的 Python，跳过自动结算" -ForegroundColor Yellow
}
# 关闭所有本工具配套的辅助进程（悬浮窗等），不留后台窗口
foreach ($p in (Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue |
                Where-Object { $_.CommandLine -like "*challenge_overlay*" })) {
    Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
}
if ($overlayProc -and -not $overlayProc.HasExited) {
    Stop-Process -Id $overlayProc.Id -Force -ErrorAction SilentlyContinue
}
if ($menuSettleProc -and -not $menuSettleProc.HasExited) {
    Stop-Process -Id $menuSettleProc.Id -Force -ErrorAction SilentlyContinue
}
if ($realtimeProc -and -not $realtimeProc.HasExited) {
    Stop-Process -Id $realtimeProc.Id -Force -ErrorAction SilentlyContinue
}
Write-Host "辅助程序已全部关闭，本窗口 3 秒后自动退出。"
Start-Sleep -Seconds 3
exit 0
