# PCM 2025 简体中文汉化（开发中）

《Pro Cycling Manager 2025》非官方简体中文补丁，参考 [PCM2026 汉化项目](https://github.com/Aprilfade/pcm2026-zh) 的技术路线开发。

> **当前状态：开发中（WIP）**，还没有可安装的发布包。安装包、字体补丁、DLL 补丁完成后会发布 Preview。

## 进度

| 阶段 | 状态 |
| --- | --- |
| 游戏资源提取（Oodle 解压） | ✅ 完成：Local.cdb、OfficialRelease.cdb、80 个字体 def |
| 译文迁移（从 2026 汉化库复用） | ✅ 75.5%（5403 / 7153 可翻译行） |
| 剩余译文补译（1739 行 + 11 歧义） | ⏳ 进行中 |
| 语言库替换（丹麦语列 → 中文） | ⏳ 待做 |
| 字体补丁（DLL + 字形图集） | ⏳ 待做（2025 字体系统与 2026 不同，需要逆向） |
| 安装器 / 发布包 | ⏳ 待做 |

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
