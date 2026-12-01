# 新游戏版本的适配流程（维护者）

本页把 [README](../README.md#新游戏版本的汉化适配流程维护者) 的七步流程落成可执行清单。
适用于 Steam 更新了游戏 Build、本仓库尚未声明支持的情况。

先读一条原则：**适配不是改版本号。** 资源哈希、DLL 补丁位置、译文源文哈希三者
互相独立，任何一项没核对就发布，后果是中文变问号、界面错位或游戏崩溃。
本仓库的构建脚本会主动断言这些前提，失败是保护，不是障碍。

## 0. 先跑诊断，别急着动手

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Adapt.ps1 `
  -GamePath "D:\Steam\steamapps\common\Pro Cycling Manager 2026" `
  -Oodle "D:\Tools\oodle-data-shared.dll"
```

`Adapt.ps1` 调用 [tools/adapt_check.py](../tools/adapt_check.py)，全程**只读游戏**：

- 读取同目录 `appmanifest_*.acf` 里的 Steam buildid
- 取当前 DLL 与 `PCM26-ZH-Backup-*/` 里的原版 DLL 哈希，判断是否已知版本、是否已装汉化
- 把 14 项受管资源解压到临时目录，逐个比对 [resources.json](../resources.json)
- 用新版 `Local.cdb` 的英文原文与 [translations/zh-CN.json](../translations/zh-CN.json)
  逐条对齐：完全匹配 / 英文源文变化 / 文本键改名 / 未翻译保留（国家地区名等）/ 已失效
- 与上次构建的源文基线（`build/catalog.json`）对比：新增 / 源文变化 / 文本键改名 / 消失
  条目。`catalog.json` 不存在时首次运行会写一份 `build-adapt/source-baseline.json`，
  下次 Steam 更新后重跑即可看到新增条目

退出码：`0` 可直接构建，`1` 需要适配，`2` 执行出错。报告写入 `build-adapt/report.json`。

首次扫描要读 12 个 pak 的索引，约 5 分钟属正常。

## 1. 留证：先把原版 DLL 存好

Steam 更新后立刻复制一份原版 DLL 和 PDB 到游戏目录外的只读位置，并记录 SHA256。

```powershell
Get-FileHash "<游戏>\PCM\Binaries\Win64\GameCyclingDLL_Master.dll" -Algorithm SHA256
```

**不要**跳过这一步。后面的 `--original-dll` 参数、`PROFILES` 白名单、`Install.ps1`
的备份校验全都依赖这个哈希；丢了它就只能让 Steam 重新校验文件。

## 2. 六处必须改的地方

| # | 位置 | 改什么 | 不改的后果 |
|---|---|---|---|
| 1 | [resources.json](../resources.json) | 14 项资源的新 SHA256 | 构建在 `Unsupported game resource` 处停止 |
| 2 | [tools/build.py:19](../tools/build.py#L19) | `ORIGINAL` = 新版原版 DLL 的 SHA256 | 构建在 `Unsupported DLL version` 处停止 |
| 3 | [tools/pcm2026_cjk.py](../tools/pcm2026_cjk.py) | `PROFILES` 增加 `sha -> (unicode_delta, font_delta)`，并复核 5 个补丁点 | 补丁写到错误位置，中文变问号或游戏崩溃 |
| 4 | [translations/zh-CN.json](../translations/zh-CN.json) | 补译新增与源文变化的条目 | 新文本显示英文，旧译文被静默丢弃 |
| 5 | [tools/build.py:111](../tools/build.py#L111) | `version`、`game_build`、`replaces_overlay_sha256` | 安装器版本判断与 Repair 白名单错误 |
| 6 | [Install.ps1:48](../Install.ps1#L48) 等 4 处 | 备份目录名 `PCM26-ZH-Backup-<新 build>` | 新旧备份混用，卸载恢复错文件 |

第 6 处的目录名是硬编码的，改一处要同步四处：
[Install.ps1](../Install.ps1)、[tests/test_project.py](../tests/test_project.py)、
[tests/test_recovery.py](../tests/test_recovery.py)、[tools/verify_release.py](../tools/verify_release.py)。

### 关于第 3 处：DLL 补丁位置怎么定

`PROFILES` 的两个增量决定 `relocate()` 如何把补丁 RVA 映射到新版布局。新增一个版本要：

1. 用符号与反汇编定位三个字体/Unicode 相关函数，比对控制流、指令与跳转表，
   而不是只比补丁字节；
2. 确认 5 个补丁点（`0x6c421e`、`0x6c446a`、`0x67d4a9`、`0x67d7bc`、`0x67dc17`）
   在新版中应有的原始字节；
3. 把新 SHA256 与增量写进 `PROFILES`。

安全网：[pcm2026_cjk.py](../tools/pcm2026_cjk.py) 的 `patch()` 会断言目标位置
「原本的机器码必须等于记录值」。偏移算错会直接构建失败，不会写坏 DLL。
此外 `.cjkext` 段会由 Capstone 完整反汇编并落盘到 `build/payload/patch-disassembly.txt`，
发布前值得扫一眼。

**只改哈希、跳过断言**是本项目明确禁止的做法，它能让构建"通过"，但产物是坏的。

### 关于第 4 处：译文只用三种字段定位

每条译文只有 `idloc`、`strid`、`source_sha256` 三个定位字段，**都不许动**；
`zh` 才是要编辑的内容。构建时：

- `idloc` 找不到 → 视为新增
- `strid` 变了 → 视为改名
- 英文源文 SHA256 变了 → 视为源文变化

后两种会被丢进 `build/payload/pending.json` 并让构建失败（`Invalid translation formatting`）。
翻译规范见 [BUILD.md](BUILD.md#译文维护)：保留 `$VARIABLE`、`<style>` 标记、`\n` 数量，
两条赛事说明的 `\t` 是特例，不要把格式检查整体关掉。

## 3. 构建与验证

```powershell
# 构建（首次需 .venv，见 docs/BUILD.md）
.\.venv\Scripts\python.exe tools\build.py `
  --game "<游戏目录>" `
  --oodle "<Oodle DLL>" `
  --original-dll "<原版 DLL 备份>"

# 自动测试：18 项，约 30-40 秒
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# 打包
powershell -NoProfile -ExecutionPolicy Bypass -File .\New-Release.ps1 -Version v0.x.x-preview

# 隔离审计：解压 ZIP，在假游戏目录真装真卸
.\.venv\Scripts\python.exe tools\verify_release.py build\releases\PCM26-ZH-v0.x.x-preview.zip `
  --original-dll "<原版 DLL 备份>" --assets "build\assets\PCM\Content"
```

`verify_release.py` 会独立重算译文的期望值并与包内数据库比对、检查其余 13 个语言列
保持原版、在临时目录执行 Install → Check → Install → Uninstall。

构建目录 `build/` 存在时构建会拒绝覆盖；重建前先改名保存。

## 4. 游戏内实测

必须人工确认，脚本替代不了：

- 中文菜单、长段落、新闻与合同文本
- 比赛 HUD 与实时界面
- 1280×720 / 1080p / 1440p / 4K 各分辨率的字图集
- 语言选 **Dansk（丹麦语）**，英语及其他语言保持原文
- 卸载后原版恢复

没做完就保留 `-preview` 后缀，并在 README、CHANGELOG、docs/VALIDATION.md、
docs/RELEASE_NOTES.md 如实写出验证缺口。

## 5. 发布

```powershell
git add -A
git commit -m "Adapt to Steam build <新 build>"
git tag v0.x.x-preview
git push origin main
git push origin v0.x.x-preview
powershell -NoProfile -ExecutionPolicy Bypass -File .\Publish-Release.ps1 `
  -Repository huolianJiao/pcm2026-zh -Version v0.x.x-preview
```

`Publish-Release.ps1` 只创建 **Draft Release** 并上传 ZIP 与 `.sha256`，要求远端 tag 已存在。
到 GitHub 核对说明后手动点 Publish。

## 绝对不做的事

- 不用 Python `-O` 运行构建：完整性检查全靠 `assert`，`-O` 会让它们全部失效
- 不只改哈希／只改版本号来绕过兼容校验
- 不把游戏 DLL、PDB、`.pak`、`.cdb`、字体、解压库、存档提交进仓库
- 不用旧版卸载器或旧 DLL 去"恢复"新版游戏
- 不把 `Repair.cmd` 当作普通重装手段：它只接受 `replaces_overlay_sha256`
  里的已知旧覆盖包，其余情况会主动拒绝
- 不把预览版说成正式版；未实测就必须标明

## 附：本仓库的已知工程细节

- **行尾**：`.gitattributes` 规定 `.ps1`/`.cmd` 用 CRLF，源码、文档、数据用 LF。
  历史上仓库里有 21 个文件以 `CR CR LF` 提交，导致 git 把它们当二进制、
  PowerShell 行号翻倍；已归一化，新增文件请勿手工制造双 CR。
- **PowerShell 编码**：含非 ASCII 字符的 `.ps1` 必须存成 UTF-8 **带 BOM**。
  PowerShell 5.1 会把无 BOM 的脚本按系统 ANSI（简体中文下是 GBK）解析，
  中文字符串会把引号拆坏，脚本看似执行却整段失效。`Install.ps1`、
  `Adapt.ps1`、`Publish-Release.ps1` 都带 BOM，新增脚本请照做。
  纯 ASCII 脚本（如 `New-Release.ps1`）可以不带。
- **打包**：`New-Release.ps1` 用 .NET `ZipArchive` 写正斜杠条目名。
  PowerShell 5.1 的 `Compress-Archive` 会写反斜杠，在非 Windows 工具上解压成扁平文件。
- **入口脚本**：`Install.cmd` / `Check.cmd` / `Uninstall.cmd` / `Recover.cmd` / `Repair.cmd`
  都是 `Install.ps1 -Mode ...` 的薄包装，改逻辑只改 `Install.ps1`。
