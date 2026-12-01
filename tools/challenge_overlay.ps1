param([string]$Python = "")
if (-not $Python) {
    $cand = @("D:\Desktop\work\pcm2026-汉化\.venv\Scripts\python.exe", (Join-Path (Split-Path $PSScriptRoot -Parent) ".venv\Scripts\python.exe"))
    $Python = $cand | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $Python) { $Python = "python" }
}
$ErrorActionPreference = "Continue"
$root = Split-Path $PSScriptRoot -Parent
$tool = Join-Path $root "tools\season_challenge.py"
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

$form = New-Object System.Windows.Forms.Form
$form.Text = "PCM2025 赛季挑战"
$form.Size = New-Object System.Drawing.Size(380, 330)
$form.StartPosition = "Manual"
$form.Location = New-Object System.Drawing.Point(40, 120)
$form.TopMost = $true
$form.BackColor = [System.Drawing.Color]::FromArgb(14, 18, 28)
$form.Opacity = 0.93
$form.ForeColor = [System.Drawing.Color]::White
$form.FormBorderStyle = "FixedToolWindow"

$title = New-Object System.Windows.Forms.Label
$title.Dock = "Top"; $title.Height = 42
$title.TextAlign = "MiddleCenter"
$title.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 12, [System.Drawing.FontStyle]::Bold)
$title.ForeColor = [System.Drawing.Color]::FromArgb(120, 220, 160)
$title.BackColor = [System.Drawing.Color]::FromArgb(14, 18, 28)
$form.Controls.Add($title)

$body = New-Object System.Windows.Forms.Label
$body.Dock = "Fill"; $body.Padding = New-Object System.Windows.Forms.Padding(12)
$body.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 9.5)
$body.ForeColor = [System.Drawing.Color]::FromArgb(225, 230, 240)
$body.BackColor = [System.Drawing.Color]::FromArgb(14, 18, 28)
$form.Controls.Add($body)

function Update-Panel {
    try {
        $jsonFile = Join-Path $env:TEMP "pcm25_panel.json"
        $env:PYTHONIOENCODING = "utf-8"
        & $Python $tool panel --out $jsonFile 2>$null | Out-Null
        $raw = [IO.File]::ReadAllText($jsonFile, [Text.Encoding]::UTF8)
        $st = $raw | ConvertFrom-Json
    } catch {
        $title.Text = "赛季挑战（等待存档）"
        $body.Text = "启动游戏或运行 season_challenge.py init"
        ([IO.File]::WriteAllText((Join-Path $env:TEMP "pcm25_overlay_err.txt"), $_.Exception.ToString()))
        return
    }
    $lines = New-Object System.Collections.Generic.List[string]
    $lines.Add("存档: " + $st.save + "    " + $st.date)
    $lines.Add("")
    foreach ($it in $st.items) {
        $mark = "[ ]"
        if ($it.done) { $mark = "[x]" }
        $lines.Add("$mark " + $it.label)
        $lines.Add(("     当前 " + $it.current + " / 目标 " + $it.target + "   奖金 " + ("{0:N0}" -f [double]$it.reward) + " EUR"))
    }
    $lines.Add("")
    $lines.Add("待结算奖励: " + ("{0:N0}" -f [double]$st.pending) + " EUR（回主菜单入账）")
    $lines.Add("累计已发: " + ("{0:N0}" -f [double]$st.total) + " EUR")
    if ($st.settled) { $lines.Add("状态: 本赛季已结算") } else { $lines.Add("状态: 进行中（实时刷新）") }
    $title.Text = "PCM2025 赛季挑战 " + $st.season
    $body.Text = ($lines -join "`r`n")
}
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 5000
$timer.Add_Tick({ Update-Panel })
Update-Panel
$timer.Start()
[void]$form.ShowDialog()