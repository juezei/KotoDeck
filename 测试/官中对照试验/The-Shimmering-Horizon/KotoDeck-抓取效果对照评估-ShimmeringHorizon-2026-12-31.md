# KotoDeck 抓取效果对照评估：The Shimmering Horizon and Cursed Blacksmith

日期：2026-12-31。只读对照，未改游戏与 KotoDeck 数据。

## 官中形态

- RPG Maker MZ（Electron 打包，数据在 `resources/app/src/data/`，245 个文件，Map 180+）。
- 多语言表形态：`chineseS.json` / `chineseT.json` / `english.json` / `japanese.json` /
  `korean.json` / `russian.json` 并列，另有 `h_*` 一套；每表 232 个键。
- `System.json` locale=zh_TW，标题与系统词条繁体中文；地图事件名、选项多为繁体。
- 对白不在 101/401 指令里，而在 355 脚本指令
  `MessageText(languageText.<键>[<下标>],0)` 中引用语言表
  （样本地图 Map212 实证；CommonEvents 中 355 共 1,838 条，101 仅 3、401 仅 5、102 仅 5）。
- 说话人：语言表 `characterName` 7 人（多萝艾尔、蕾希亚、丝裘瓦、夏诺雅、
  史坦卡、诺克赛尔、克拉莉丝），对白键名带人物（如 noxelTalk_6_3）。

## 标准答案（chineseS 语言表）

- 非空字符串 5,268 条，唯一 5,073 条，其中含中文 5,237 条（出现次数口径）。
- 对白类键（Talk/member_/prologue/epilogue/anotherEnd/Select 等）125 个键、2,012 条；
  其余为物品/技能/敌人名与说明、日志、系统词条等。
- english 表同构 5,246 条非空、唯一 5,049——原文与官中一一对应，现成对照表。

## KotoDeck 提取（v0.20.32，2026-12-31 实机）

- 出现次数 2,877（对白 0、旁白 8、选项 1,577、界面 1,292），唯一句 1,416。
- 选项 1,577 次只对应 145 个唯一文本（Yes/No 各 308 次、沒事 230、交談 227……），
  是 102 指令硬编码选项的重复计数，繁英混杂。
- 旁白 8 条来自 401（试玩版致谢等残留文本，中英各半）。
- 界面 1,292 条以 db_name 969、map_info 197 为主（数据库名、地图名，繁体）。
- extract_audit：unparsed_plugins 1,290 段未识别插件指令——对白所在的
  355 脚本段未解析；dst 全部为空，已有中文零回填。

## 集合差（提取唯一句 vs chineseS 唯一句）

- 交集仅 148 条，**召回率 2.9%**；漏抓 4,925 条唯一句（见漏抓清单 CSV）。
- 多抓 1,268 条唯一句（见多抓清单 CSV）：绝大多数是真实存在的地图选项、
  数据库名、地图名（繁体 1,232 条含中文），不在 chineseS 表内，
  属对照口径差异而非误抓；真误抓为 `en(...)` 条件表达式混入选项文本 3 条唯一。
- 分类错位：真对白 2,012 条一条没抓到（对白类召回 0）；
  界面数字主要由数据库名撑起；选项次数被 Yes/No 重复放大。

## 结论

1. 本作官中是语言表形态，提取器既不读 chineseS/english 语言表，
   也不解析 355 脚本里的 `MessageText(languageText.…)` 引用，
   对白整类漏抓，召回率 2.9%。
2. 修复路径明确：识别 `languageText.<键>[<下标>]` 引用 + 读取语言表，
   键名可还原说话人（noxelTalk→诺克赛尔）与场景；
   english/chineseS 双表直接给出原文-官中对照，查漏只需比两表差异。
3. 选项应按唯一文本计数并标注繁英混杂（Yes/No 未本地化是作者遗留，
   正是查漏应报的待补项）；`en(...)` 条件式不应混入选项文本。
4. dst 回填缺失：已有中文 5,073 条唯一句在工作台呈现为 0，
   与 My Bully 同一问题。

## 附件

- KotoDeck-集合差-ShimmeringHorizon-漏抓清单-2026-12-31.csv（4,925 条）
- KotoDeck-集合差-ShimmeringHorizon-多抓清单-2026-12-31.csv（1,268 条）
