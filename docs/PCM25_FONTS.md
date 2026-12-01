# PCM2025 字体系统分析（汉化关键）

## 结论：与 PCM2026 同一套图集机制

PCM25 的 UI 是自定义 Menu 渲染层（不是 UE UMG），文字通过**图集（TextureAtlas）**绘制：

- `PCM/Content/Gui/all_{sma,nor,big,4k}.xml`：图集定义，每个字体变体 224 个
  `<SubTexture name="{scale}_font_{variant}-{codepoint:04d}">`，坐标 + 宽高
- `PCM/Content/Gui/all_{sma,nor,big,4k}.uasset/.uexp`：实际纹理
  - sma/nor/big = 2048×2048 BGRA8（16 MB），4k = 4096×2048（32 MB）
- `PCM/Content/Gui/fonts/*.def`：每个字体每个字的宽度/字距表（224 行）
- 每个 scale 有 9 个字体变体：basic/bold13/caption/home/light30/numeric/regular18/
  regular30/titleh1/titleh2/value（`all_nor.xml` 共 2016 条 SubTexture = 9×224）

## 渲染链路（PCM25 DLL 符号，全部有 PDB）

```
文本 UTF-8
  → ConvertUTF8toUTF32                      @0x6c2390
  → Menu_CSprite2DAbstract::SetMapIndicesFromUTF8 @0x6c2860
        逐字符 → dl（Latin-1 编号）
        cmp edx,0x2013 → 特殊字符映射链（0x2014..0x2122 → 0x80..0x9F）
        >0x2122 → 兜底：用 edx 低字节 dl
        dl → 字体表 [r8+0x230][ (dl+0x54)*8 ] → 精灵索引，写入输出数组 [r13+0x238]
  → Menu_CSpriteMap::ReadSpriteIndex @0x67b850
        解析 XML SubTexture 名 → edi = 精灵索引；
        memset(this+0x140, 0, 0x400)    // 256 个 int：索引 → 记录号
        memset(this+0x540, 0, 0x1000)   // 256 条 × 16B：记录（3 个 float）
        cmp edi,0x100 ; jge 跳过       // ← 只接受 0..255，PCM26 对应的补丁点
        写入 (x,y,w,h,offsets) 到对象
  → Menu_CSpriteMap::GetWOffset @0x67b7c0
        cmp edx,0x100 ; jge 返回 0     // ← 宽度：只支持 0..255
        ecx = [this+0x140+edx*4]; 返回 [this+0x544+ecx*16 + {0,4,8}] 之和
  → Menu_CSpriteMap::GetArea / GetTexPix / GetImagePix / GetAreaPix
        按索引取区域 / UV / 像素
```

已截图验证：**overlay pak 生效、中文已进游戏**，但每个中文字符渲染成 `?`
（引擎把 >0x2122 的码点落回兜底路径）。

## PCM2026 的做法（可参考，但不能照搬）

PCM26 只改了 5 处 DLL 指令：
- `SetMapIndicesFromUTF8` 里 `cmp edx,0x2000` 改成跳到注入的 65536 项映射表
  （码点 → 新精灵索引 256+）
- `SpriteMap::Load` 把 `jne`→`jb`，放行 >=0x100 的索引
- `GetWOffset` 对 >=0x100 的索引查注入的宽度表
- 图集重建：把 2048×2048 扩成 4096×4096/8192 等，追加中文 SubTexture
  （PCM26 的字体对象是动态容器，改 5 处即可）

## PCM2025 的难点

PCM25 的 `Menu_CSpriteMap` 里同时有两套结构：

1. **固定 256 槽的字符表**（只服务 Latin-1）：
   - `+0x140`：256 个 int（字符码 → 记录号）
   - `+0x540`：256 条 × 16B 记录（精灵索引 + 3 个 float：宽/偏移）
   - `ReadSpriteIndex @0x67ba1d` 的 `cmp edi,0x100; jge 结束解析`
     —— 遇到索引 >=256 就**停止整个 XML 解析**
2. **动态区域数组**（`std::vector`）：
   - `+0x1540` begin / `+0x1548` end / `+0x1550` cap，`+0x155c` 数量
   - `GetArea @0x67b6c0` 就是按**精灵索引**从这个数组取区域指针，
     和 PCM26 的 advance 补丁里 `[rcx+0x1540]` / `[rcx+0x155c]` 完全一致
   - 也就是说 PCM25 引擎**天然支持 >256 个精灵区域**，
     限制只在 `ReadSpriteIndex` 的固定字符表和那个 `jge`

因此 PCM25 的方案 = PCM26 的五点补丁思路 + 处理 `ReadSpriteIndex` 的截断：
- 图集 XML 追加中文 SubTexture（索引 256+），纹理扩容
- `ReadSpriteIndex`：索引 >=0x100 时把区域写进动态数组（而不是固定字符表）
- `SetMapIndicesFromUTF8`：CJK 码点 → 扩展索引（注入 65536 项映射表）
- `GetWOffset`：索引 >=0x100 时用动态区域的宽度字段（可直接照搬 PCM26 注入代码，
  字段偏移 `[rcx+0x1540]`/`[rcx+0x155c]`、区域宽度 `+0x20` 都相同）
- `GetAreaPix`：它会 `movzx edx,bl` 截断并断言 <0xFF，需要放行全宽索引

因此 PCM25 需要**侧挂表（side table）**方案：

1. `SetMapIndicesFromUTF8`：CJK 码点 → 扩展索引（256+i），沿用 PCM26 的注入表思路
2. `ReadSpriteIndex`：索引 >=0x100 时不再跳过，而是把解析出的 (x,y,w,h,偏移)
   存进注入段的侧表（按“图集对象指针 → scale 槽位”注册）
3. `GetWOffset` / `GetArea` / `GetTexPix` / `GetImagePix` / `GetAreaPix`：
   索引 >=0x100 时改从侧表取值
4. 重建 `all_{sma,nor,big,4k}.xml` + `.uexp`：追加中文字形
   （纹理格式：BGRA8，`PF_B8G8R8A8`，PCM26 的 `texture()` 反序列化逻辑可直接改）
5. 字体来源：微软雅黑 UI（同 PCM26，`font-config.json` 里 family=Microsoft YaHei UI）

## 下一步

1. 补完剩余译文（当前 5782/7153）
2. 反汇编 `GetArea` / `GetTexPix` / `GetImagePix` / `GetAreaPix`，确定侧表需要的数据布局
3. 写 PCM25 版注入器（`tools/pcm2025_font.py`）：DLL 补丁 + 图集重建
4. 用 userspace 验证：启动游戏截图确认中文渲染
5. 打包安装器 → 首个可安装 Preview


## 构建与实测记录（Round 3）

已实现并验证的部分：

- `tools/pcm2025_font.py plan`：解析 4 张图集 XML（每张 9 个字体变体 × 224 字形），
  规划 1687 个非 ASCII 字符的字形位置（按 (字符,字号) 去重 → 每张图集 8435 个字形），
  写出 `build/fontbuild/plan.json`（25305 个光栅化任务）
- `tools/rasterize_slot_probe.ps1`：用微软雅黑 UI 渲染字形（49 秒完成 25305 个）
- `tools/pcm2025_font.py finish`：重写 `all_{sma,nor,big,4k}.xml`（追加 32 个占位 +
  中文字形）、扩容 `.uexp/.uasset`（sma 2048×4096、nor/big 2048×8192、4k 4096×8192），
  打包 overlay pak **296 MB**（`build/payload/pakchunk99-PCM2025ZH_P.pak`）
- `tools/pcm2025_dllpatch.py`：4 个补丁点 + 注入段（UTF8→精灵索引表 256KB、
  宽度读取、区域索引放行）

实测：

- **原版 DLL + 新图集 pak**：游戏正常运行（说明 pak/图集/数据库本身没问题）
- **补丁 DLL + 新图集 pak**：启动后黑屏并弹出 Crash Reporter → DLL 补丁有问题，需逐点排查
  （下一步：一次只打一个补丁点，定位是 SetMapIndices 注入、GetWOffset 宽度还是 Load 放行导致）


## 根因（Round 7 确认）

SetMapIndicesFromUTF8（0x6c2860）内部先判断系统码页：

```
0x6c28f7  mov dword [rsp+0x48], 0x4E4      ; 1252 = CP1252
0x6c2908  call GetCPInfo(1252, ...)
0x6c2917  call IsValidCodePage(1252)
0x6c2921  xor r12b, r12b ; jmp ANSI路径     ; CP1252 有效 -> UTF-8 转 CP1252 单字节
0x6c2929  mov r12b, 1                       ; 只有 CP1252 无效才走 UTF-32 分支
```

Windows 上 CP1252 永远有效，所以游戏永远走 UTF-8 转 CP1252 的分支，中文在这一步
全部变成 ?，后面按单字节查表（只有 256 个字形）的路径就是死路。

强制改走 UTF-32（4 字节补丁：0x6C2924 跳转目标改到 0x6C2929）后游戏黑屏卡死：这段
UTF-32 代码在本构建里是从未测试过的死代码，行为不可靠。日志停在 CreateSystem END。

## 下一步方案

A. 弄明白 UTF-32 死代码为何卡死，修好它。
B. 备选：保持 ANSI 路径，把转换码页改成 936（GBK），并在逐字节映射循环里加入
   GBK 双字节到扩展字形索引的解码（首字节映射到中文字形，尾字节映射到零宽空白字形）。
   只改 0x6c28f7 的码页常量和 0x6c2c72 附近的取字节逻辑，不碰死代码。


## Round 8 决定：GBK 方案

放弃强制 UTF-32（死代码会卡死），改为：

1. 把 SetMapIndicesFromUTF8 里硬编码的转换码页 1252 改成 936（GBK），
   中文变成 GBK 双字节而不是问号
2. 在 ANSI 字节解码循环入口（0x6C2B04）注入自己的解码器：
   逐字节读；ASCII 走原字体表；GBK 双字节按 (lead<<8|trail) 查注入表得到扩展
   字形索引（256+i）；解码完成后写字符数并跳回函数收尾
3. 需要的数据：plan.json 里增加 gbk_mapping（字符 -> GBK 编码 -> 字形槽位）

keystone-engine 已装进构建环境，注入代码改用汇编器生成，避免手工编码错误。
