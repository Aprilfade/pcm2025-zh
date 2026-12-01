param(
    [string]$GamePath = "",
    [ValidateSet("install", "uninstall", "status")][string]$Action = "install",
    [string]$PayloadDir = ""
)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
if (-not $PayloadDir) { $PayloadDir = Join-Path $root "payload" }
$DllRel = "PCM\Binaries\Win64\GameCyclingDLL_Master.dll"
$PakRel = "PCM\Content\Paks\pakchunk99-PCM2025ZH_P.pak"
$BakSuffix = ".bak-zh-original"
$OriginalSha = "4e8027f7db6975dd86128c74c42c22eb18a7f08ccae2776cfeaa26076e44e80a"

function Find-Game {
    $candidates = @(
        "D:\Steam\steamapps\common\Pro Cycling Manager 2025",
        "C:\Program Files (x86)\Steam\steamapps\common\Pro Cycling Manager 2025",
        "C:\Program Files\Steam\steamapps\common\Pro Cycling Manager 2025"
    )
    foreach ($base in @("C:\Program Files (x86)\Steam", "D:\Steam", "E:\Steam", "F:\Steam", "C:\Steam")) {
        if (-not (Test-Path $base)) { continue }
        $vdf = Join-Path $base "steamapps\libraryfolders.vdf"
        if (Test-Path $vdf) {
            foreach ($m in [regex]::Matches((Get-Content $vdf -Raw), '"path"\s+"([^"]+)"')) {
                $p = $m.Groups[1].Value -replace '\\\\', '\'
                $candidates += (Join-Path $p "steamapps\common\Pro Cycling Manager 2025")
            }
        }
    }
    foreach ($c in $candidates) {
        if (Test-Path (Join-Path $c "PCM\Binaries\Win64\PCM-Win64-Shipping.exe")) { return $c }
    }
    throw "找不到 PCM2025 安装目录，请用 -GamePath 指定（例如 -GamePath `"D:\Steam\steamapps\common\Pro Cycling Manager 2025`"）"
}

function Sha([string]$path) { (Get-FileHash $path -Algorithm SHA256).Hash.ToLower() }

if (-not $GamePath) { $GamePath = Find-Game }
$dll = Join-Path $GamePath $DllRel
$pak = Join-Path $GamePath $PakRel
$bak = "$dll$BakSuffix"
Write-Host "游戏目录: $GamePath"

if ($Action -eq "status") {
    Write-Host ("当前 DLL sha256: " + (Sha $dll))
    Write-Host ("原始 DLL 备份: " + $(if (Test-Path $bak) { "存在" } else { "不存在" }))
    Write-Host ("中文 pak: " + $(if (Test-Path $pak) { "已安装" } else { "未安装" }))
    exit 0
}

if ($Action -eq "uninstall") {
    if (Test-Path $bak) {
        Copy-Item $bak $dll -Force
        Write-Host "[OK] 已恢复原始 DLL"
    } elseif ((Sha $dll) -eq $OriginalSha) {
        Write-Host "[OK] DLL 已是原版，无需恢复"
    } else {
        throw "找不到原始 DLL 备份，请让 Steam 校验文件完整性"
    }
    if (Test-Path $pak) { Remove-Item $pak -Force; Write-Host "[OK] 已删除中文 pak" }
    Write-Host "卸载完成。"
    exit 0
}

# install
if (-not (Test-Path $PayloadDir)) { throw "找不到 payload 目录: $PayloadDir" }
$newDll = Join-Path $PayloadDir "GameCyclingDLL_Master.dll"
$newPak = Join-Path $PayloadDir "pakchunk99-PCM2025ZH_P.pak"
foreach ($f in @($newDll, $newPak)) {
    if (-not (Test-Path $f)) { throw "payload 缺少文件: $f" }
}
if (Get-Process -Name "PCM-Win64-Shipping" -ErrorAction SilentlyContinue) {
    throw "请先关闭游戏再安装"
}

$manifest = Join-Path $PayloadDir "manifest.json"
if (Test-Path $manifest) {
    $m = Get-Content $manifest -Raw | ConvertFrom-Json
    foreach ($k in @("dll_sha256", "pak_sha256")) {
        $actual = if ($k -eq "dll_sha256") { Sha $newDll } else { Sha $newPak }
        if ($m.$k -and $actual -ne $m.$k) { throw "payload 校验失败: $k 不匹配（文件损坏？）" }
    }
}

# 备份原始 DLL（只备份原版；如果当前是补丁版且已有备份则跳过）
$current = Sha $dll
if ($current -eq $OriginalSha) {
    Copy-Item $dll $bak -Force
    Write-Host "[OK] 已备份原始 DLL"
} elseif (Test-Path $bak) {
    Write-Host "[OK] 已有原始 DLL 备份，跳过备份"
} else {
    throw "当前 DLL 既不是原版也没有备份，无法安全安装。请先用 Steam 校验游戏文件。"
}

Copy-Item $newDll $dll -Force
Write-Host "[OK] 已安装中文 DLL"
Copy-Item $newPak $pak -Force
Write-Host ("[OK] 已安装中文 pak (" + [math]::Round((Get-Item $pak).Length/1MB,1) + " MB)")
Write-Host ""
Write-Host "安装完成！启动游戏后，语言选择 Dansk（丹麦语）即为中文。"
Write-Host "如要卸载，运行 卸载汉化.cmd。"
