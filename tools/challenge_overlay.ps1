param([string]$StateDir = "")
$ErrorActionPreference = "Continue"
if (-not $StateDir) { $StateDir = Join-Path (Split-Path $PSScriptRoot -Parent) "build\challenges" }
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

$form = New-Object System.Windows.Forms.Form
$form.Text = "PCM2025 赛季挑战"
$form.Size = New-Object System.Drawing.Size(360, 340)
$form.StartPosition = "Manual"
$form.Location = New-Object System.Drawing.Point(40, 120)
$form.TopMost = $true
$form.BackColor = [System.Drawing.Color]::FromArgb(230, 16, 20, 30)
$form.ForeColor = [System.Drawing.Color]::White
$form.FormBorderStyle = "FixedToolWindow"
$form.ShowInTaskbar = $true

$title = New-Object System.Windows.Forms.Label
$title.AutoSize = $false
$title.Dock = "Top"
$title.Height = 46
$title.TextAlign = "MiddleCenter"
$title.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 13, [System.Drawing.FontStyle]::Bold)
$title.ForeColor = [System.Drawing.Color]::FromArgb(120, 220, 160)
$form.Controls.Add($title)

$body = New-Object System.Windows.Forms.Label
$body.AutoSize = $false
$body.Dock = "Fill"
$body.Padding = New-Object System.Windows.Forms.Padding(10)
$body.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 9.5)
$body.ForeColor = [System.Drawing.Color]::FromArgb(225, 230, 240)
$form.Controls.Add($body)

$script:last = [DateTime]::MinValue
function Update-Panel {
    if (-not (Test-Path $StateDir)) { $title.Text = "赛季挑战（无数据）"; $body.Text = "先运行 tools\season_challenge.py init"; return }
    $files = Get-ChildItem $StateDir -Filter "*.json" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending
    if (-not $files) { $title.Text = "赛季挑战（无数据）"; $body.Text = "先运行 tools\season_challenge.py init"; return }
    try { $st = Get-Content $files[0].FullName -Raw | ConvertFrom-Json } catch { return }
    $lines = New-Object System.Collections.Generic.List[string]
    $lines.Add("存档: " + [System.IO.Path]::GetFileNameWithoutExtension($files[0].Name))
    if ($st.date) { $lines.Add("游戏日期: " + $st.date) }
    $lines.Add("")
    $total = 0
    foreach ($c in $st.challenges) {
        $mark = "  "
        if ($c.done) { $mark = "[x]" }
        $lines.Add("$mark " + $c.name)
        $lines.Add("     进度 " + $c.current + " / " + $c.target + "   奖金 " + ("{0:N0}" -f [double]$c.bonus))
        if ($c.done) { $total += [double]$c.bonus }
    }
    $lines.Add("")
    $lines.Add("已达成奖金合计: " + ("{0:N0}" -f $total) + " EUR")
    if ($st.settled) { $lines.Add("状态: 本赛季已结算") } else { $lines.Add("状态: 进行中") }
    $title.Text = "PCM2025 赛季挑战 " + $st.season
    $body.Text = ($lines -join "`r`n")
}
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 5000
$timer.Add_Tick({ Update-Panel })
Update-Panel
$timer.Start()
[void]$form.ShowDialog()