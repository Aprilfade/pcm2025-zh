# PCM2025 新机制（DLL 补丁 + 工具）

本项目在汉化之外新增三个机制，全部基于 PCM25 逆向（PDB 符号可用）与存档数据库编辑。
游戏版本基本不再更新，因此 DLL 补丁可长期使用。

## ① 合同年限自由化

**原版行为**：职业车手（Pro Cyclist）新签/转会后合同固定 1 年——`OfficializeProcyclistTransfer`
里结束年写死为 `当前年 + 1`；`ComputeContractLength` 里职业车手长度写死为 1。

**补丁**：`tools/pcm2025_dllpatch.py --contract-years N`（N=1..8，默认构建用 5）
- `0x280185`：`lea eax,[r12+1]` → `lea eax,[r12+N]`（真正的玩家合同结束年）
- `0x27C5F8`：`mov eax,1` → `mov eax,N`（ComputeContractLength 中的职业车手分支）

验证：安装后的 `GameCyclingDLL_Master.dll` 中 `lea [r12+5]` 恰好出现 1 次。

## ② 赛季挑战 / 奖金

工具：`tools/season_challenge.py`（从 PCM2026 汉化项目移植并适配 PCM25）

```powershell
python tools/season_challenge.py init --save <Career_N.cdb>      # 生成挑战 + 中文通知
python tools/season_challenge.py status --save <Career_N.cdb>    # 查看进度
python tools/season_challenge.py snapshot --file <周备份.cdb>     # 记录进度
python tools/season_challenge.py auto --cloud <存档目录>          # 退出游戏后自动结算
```

- 挑战难度/目标/奖金按存档日期折算剩余赛季
- 结算时写入预算（DYN_team.value_i_budget）并注入中文收件箱通知
- 通知使用 LOC 16927（通知）+ 10278（`$CUSTOMNEWS`）+ `DYN_news_tag` 的 `CUSTOMNEWS` 标签
- PCM25 的 `DYN_news` 列名为 `fkIDformatedObject` / `fkIDformated_string`（与 PCM26 不同，已适配）

已验证：init → snapshot → auto 全流程在 PCM25 存档副本上跑通（2038 赛季结算 +2,300,000 EUR）。

## ③ 国家队 / 世锦赛规则

### 3.1 中国 WC 名额（世界库）

`tools/patch_china_slots.py`：把 `STA_country` 里 China 的
`gene_i_num_cyclist_WC=8`、`gene_i_num_cyclist_WC_ITT=2`。
已应用到 PCM25 的 3 个世界库（2 个创意工坊数据包 + `Mod\Default`），自动备份
`OfficialRelease.cdb.bak-nt-*`。效果：**新生涯**会生成中国国家队并参加世锦赛。

### 3.2 职业车手国家队邀请（存档）

规则（PCM26 已验证）：每年 1 月 30 日的国家队邀请 = **队内能力最高车手所属国家**。

`tools/set_national_invite.py --save <ProCyclist_N.cdb> --country China`
把队内最强车手的 `fkIDregion` 改到中国（region 2501，country 25），下次邀请即中国国家队。

已在 ProCyclist_1 副本上验证：Liu SKY（id 3688）region → 2501（China）。

## 测试加速工具

- `tools/save_backup.py`：备份/列出/一键还原 Career_* 与 ProCyclist_* 存档（含 cdb/cdi/bkp）
- `tools/set_contract_years.py`：查看/直接修改车手合同结束年（应急/测试）
- `启动游戏-自动挑战.cmd`：退出游戏后自动结算赛季挑战

## 状态

| 机制 | 状态 |
|---|---|
| ① 合同年限 | ✅ 玩家游戏内验证通过（新签合同 = 当前年 + 5） |
| ② 赛季挑战/奖金 | ✅ 玩家游戏内验证通过（挑战与中文通知正常显示） |
| ③ 国家队/世锦赛 | ✅ 玩家游戏内验证通过（Liu SKY 中国国籍 / 国家队邀请） |

游戏内验证：2026-12-02，由玩家在 ProCyclist 生涯中确认三个机制全部生效。

## ③.3 现有存档的中国国家队（save 快照补丁）

生涯存档自带 STA_country 快照，China 的 WC=0 会阻止中国队生成。
	ools/patch_china_slots_save.py --save <存档> 把快照里的 China 改为 WC=8 / ITT=2，
配合 set_national_invite.py（把队内最强车手改为中国）后，下一次赛季转换（1 月）
应生成中国国家队并发出征召。已应用到 ProCyclist_1（备份 .bak-chinant）。
## ④ 游戏内实时奖金（DLL 补丁，已安装）

- 注入点：GM2_CGameProcess_Finance::SendPrizes 两处奖金入账调用
  （FinancialOperationWithDate(op=0x102d) 与 DBS_CAccessor::fAdd）
- 补丁器参数：python tools/pcm2025_dllpatch.py --race-bonus 500000（每笔奖金额外 +50 万，可调）
- 效果：比赛结束奖金立即到账（实时，无需退出游戏）；在「车队 → 财务/预算」可见预算增加
- 当前安装版本：中文 + 合同 5 年 + 每笔奖金 +50 万（DLL sha256 cc97db33...）

## ⑤ 桌面悬浮窗（挑战面板）

- 挑战面板.cmd：置顶半透明小窗，每 5 秒刷新
- 显示：存档/游戏日期、每项挑战进度（当前/目标）、奖金、已达成奖金合计、结算状态
- 数据来源：season_challenge.py panel --out <json>（实时读取存档计算进度）
- 已验证：正确显示 2038 赛季三项挑战与 1,000,000 EUR 已达成奖金
## ⑥ 回主菜单自动结算（2026-12-02）

- 守护程序 	ools/menu_settle.py 随启动器自动运行：
  1. 监视游戏日志的"回到主菜单"标记（Page_Home from Page_Principale / QuitGame）
  2. 备用触发：最新存档写完并静置 8 秒
- 检测后等 5 秒（确保游戏写完存档）再结算；遇到文件占用自动重试
- 结算内容：累计型任务达成即发奖（财务流水 + 余额 + 预算），任务自动换新
- 排名型任务（车队/车手排名、预算目标）等 12 月赛季末结算
- 注意：退出生涯时游戏会用内存数据覆盖存档，因此结算必须在存档写完之后执行
- 已知限制：HUD 余额要月结后才刷新；游戏内邮件通知因曾导致脚本崩溃已关闭（改用无通知）
## ⑦ 实时任务奖励（搭便车入账，2026-12-02）

- 原理：给 FinancialOperationWithDate 加入口钩子，仅当操作类型为「奖金收入」(0x102d) 时，
  把内存邮箱里的待发奖励加到金额寄存器 → 由游戏自己完成入账（只改数值，不调用游戏函数）
- 数据流：ealtime_settle.py（游戏运行中）检测任务达成 → 写入 DLL 内存邮箱
  → 下一笔比赛奖金入账时自动叠加 → 任务立即换新、标记 collected
- 兜底：若退出前没有比赛奖金入账，奖励保留在待结算池，由回主菜单结算入账
- 协调：t_pending 记录已写入邮箱但尚未消费的任务，主菜单结算会跳过它们，避免重复发钱
- 验证方式：任务奖励 1,234,567 叠加到 Scheldeprijs 奖金 → 84,500 + 1,234,567 = 1,319,067 ✅
- 启动器会同时启动菜单结算守护和实时结算守护，游戏退出时统一关闭
## ⑧ 车手奖励 + 编辑器 + 奖金倍率（2026-12-02）

- 任务奖励类型（eward_type）：money（奖金，走邮箱实时入账）/ growth / age
  - growth：任务完成 → 队内最年轻车手能力 +1（回主菜单结算时写入存档）
  - age：逆天奖励 → 队内最年长车手年轻 5 岁（改出生日期）
  - 非奖金奖励只在主菜单结算生效（实时守护会跳过它们）
- 修复：迁移车手时生日被写成 2012-12-29，已用备份恢复 29 名车手真实生日
- 车手编辑器：车手编辑器.cmd / 	ools/editor_gui.py（改能力/潜力/出生年份，自动备份 .bak-editor）
- 奖金倍率：重建DLL.cmd 可输入倍率重建 DLL（当前 x2；公式 = 原奖金×倍率 + 500000 + 任务奖励）
- 任务库 21 → 24 条，新增成长/减龄奖励任务
## ⑨ 能力突破 99 + 年龄下限（2026-12-02）

- PCM 默认把每名车手的 charac_i_*（属性）和 limit_i_*（上限）写死在 85；
  能力值由属性计算，所以单纯改 alue_f_current_ability 无效
- 突破方式：把全队属性的 charac_i_* 与 limit_i_* 一起改到 99，并同步能力值
  - 工具：能力突破99.cmd（游戏关闭时双击）
  - 编辑器：车手编辑器.cmd → 「全队突破到99」按钮
  - 备份：Career_2.cdb.bak-cap99
- 车手成长奖励改为：最年轻车手**全属性 +1**（上限 99）
- 减龄奖励限制：年龄不低于 18 岁（自动选择满足条件的车手）
- 生涯年份按存档日期动态计算（不再固定 2025）