# PCM 2025 简体中文汉化（开发中）

《Pro Cycling Manager 2025》非官方简体中文补丁，参考 [PCM2026 汉化项目](https://github.com/Aprilfade/pcm2026-zh) 的技术路线开发。

> **当前状态：v0.1.0-preview 可用**。界面文本 100% 覆盖（7133 条翻译 + 97 条内部/版权保留），
> 赛事名、车队名、车手名等游戏数据保留原名。

## 进度

| 阶段 | 状态 |
| --- | --- |
| 游戏资源提取（Oodle 解压） | ✅ Local.cdb、OfficialRelease.cdb、字体 def |
| 译文（2026 库迁移 + 补译） | ✅ 7133 条翻译 + 97 条保留，100% 覆盖 |
| 语言库替换（丹麦语列 → 中文） | ✅ 已实现 |
| 字体补丁（GBK 解码 + 字形图集） | ✅ 已实现（1687 个中文字形，4 套分辨率） |
| 安装器 / 发布包 | ✅ 一键安装/卸载 + v0.1.0-preview 发布包 |

## 技术要点

- PCM2025 的文本在 `PCM/Content/Database/Local.cdb` 的 LOC 表（7233 行 × 12 语言列），
  游戏内语言选 **Dansk（丹麦语）** 即读取该列。
- 语言库在 pak 内是 **Oodle 压缩**；本项目用 `oodle-data-shared.dll`（OodleLZ_Decompress）
  解压提取，提取脚本见 `tools/pcm2025_pak_extract.py`（待整理）。
- 译文按**英文原文 SHA256** 对应，与 2026 汉化库共享翻译记忆；接近但不同的句子用
  模糊匹配（阈值 0.9）自动采纳并标记，便于人工复核。

## 数据来源与声明

- 仅包含原创工具代码、译文与构建脚本；**不包含游戏本体、原始数据库、纹理或字体文件**。
- 游戏资源由安装器在使用者本机根据其正版游戏生成/替换。
- 本项目为非官方作品，与 Nacon / Cyanide 无关。

## 仓库

- 本仓库：<https://github.com/Aprilfade/pcm2025-zh>
- 参考项目（PCM2026）：<https://github.com/Aprilfade/pcm2026-zh>
