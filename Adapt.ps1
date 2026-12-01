param(
    [Parameter(Mandatory=$true)][string]$GamePath,
    [string]$Oodle='',
    [string]$ReportPath='',
    [int]$Show=5
)
$ErrorActionPreference='Stop'
$root=$PSScriptRoot
$python=Join-Path $root '.venv\Scripts\python.exe'
if(-not (Test-Path -LiteralPath $python)){
    $candidate=Get-Command python -ErrorAction SilentlyContinue
    if($null -eq $candidate){throw 'Python 3.12 not found. Create .venv or install Python 3.12 x64.'}
    $python=$candidate.Source
}
$game=(Resolve-Path -LiteralPath $GamePath).Path
if(-not $ReportPath){$ReportPath=Join-Path $root 'build-adapt\report.json'}
$pyArgs=@((Join-Path $root 'tools\adapt_check.py'),'--game',$game,'--show',$Show,'--json',$ReportPath)
if($Oodle -ne ''){
    $pyArgs+=@('--oodle',(Resolve-Path -LiteralPath $Oodle).Path)
}else{
    Write-Host '提示: 未提供 -Oodle，资源哈希与译文对齐会被跳过。' -ForegroundColor Yellow
}
# Native Python writes UTF-8; align the console decoder so Chinese text
# is not mangled by the system code page.
$env:PYTHONIOENCODING='utf-8'
try{[Console]::OutputEncoding=[Text.Encoding]::UTF8}catch{}
& $python @pyArgs
$code=$LASTEXITCODE
Write-Host ''
Write-Host '=== 新版本适配清单（详见 docs/ADAPTING.md）===' -ForegroundColor Cyan
if($code -eq 0){
    Write-Host '本版本已支持，无需改动。直接构建即可:' -ForegroundColor Green
    Write-Host ('  .\.venv\Scripts\python.exe tools\build.py --game "'+$game+'" --oodle "<Oodle DLL>" --original-dll "<原版 DLL 备份>"')
}else{
    Write-Host '本版本需要适配，按顺序处理以下 6 处:' -ForegroundColor Yellow
    Write-Host '  1. resources.json                     14 项资源 SHA256（本次不一致的条目）'
    Write-Host '  2. tools/build.py:19                ORIGINAL 常量 = 新版原版 DLL 的 SHA256'
    Write-Host '  3. tools/pcm2026_cjk.py:PROFILES    新增 sha -> (unicode_delta, font_delta)，并复核 5 个补丁点的原始字节'
    Write-Host '  4. translations/zh-CN.json          补译新增/源文变化的条目，保持 idloc/strid/source_sha256 不动'
    Write-Host '  5. tools/build.py                   manifest 的 version / game_build / replaces_overlay_sha256'
    Write-Host '  6. Install.ps1:48 + tests + verify_release.py   备份目录名 PCM26-ZH-Backup-<新 build>'
    Write-Host ''
    Write-Host '改完先跑测试，再构建；不要只改哈希绕过校验。' -ForegroundColor Yellow
}
Write-Host ('完整报告: '+$ReportPath)
exit $code
