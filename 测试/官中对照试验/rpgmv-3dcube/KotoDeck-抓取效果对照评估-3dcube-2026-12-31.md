# KotoDeck 抓取效果对照评估：rpgmv 3dcube（3D魔方rmmv）

日期：2026-12-31。只读对照，未改游戏与 KotoDeck 数据。

## 官中形态

- RPG Maker MV 测试样本（`D:\download\KotoDeck测试\rpgmv-3dcube\game`，
  www/data 共 15 个文件，地图仅 Map001 一张）。
- 数据本身中文：`System.json` locale=zh_CN，标题「3D魔方rmmv」，
  系统词条、数据库名均为 MV 中文版默认数据库（霍尔德/勇者/药水/蝙蝠等）。
  无多语言表、无 data_cn 目录——不是作者本地化作品，
  是中文版编辑器建的空工程样本，中文即原文。
- 对白为零：Map001 无事件（events 全 null），CommonEvents 4 条、
  Troops 4 组战斗事件均为 code 0 空指令；全数据事件指令只有 code 0 共 8 条，
  无 101/401 对白、无 102 选项、无 355/356 脚本/插件指令。说话人无。

## 标准答案（玩家可见文本字段）

口径：System 标题/货币/属性/装备·技能·武器·防具类型/terms
（basic/commands/params/messages）+ 数据库
Actors/Classes/Skills/Items/Weapons/Armors/Enemies/States 的
name/description/message1-4/nickname/profile 非空字段；
不含 note 备注、素材名、编辑器名（Troops 名 4 条、MapInfos 名 1 条）。

- 出现 207 次，唯一 175 条，其中含中文 169 条（唯一口径），
  其余为 Lv/HP/MP/TP/EXP/Miss/G 等符号词。
- 分布：System 131、States 35、Skills 20、Classes/Items/Weapons/
  Armors/Enemies 各 4、Actors 1（出现口径）。
- 对白 0、选项 0、界面/数据库 207——本作全部文本就是界面与数据库。

## KotoDeck 提取（v0.20.32，2026-12-31 实机）

- 出现 208 次（全界面，对白/旁白/选项/系统/消息均为 0），唯一 176 条。
- 来源分布与标准答案逐文件一致，仅多 MapInfos.json 1 条。
- extract_audit：failed 0、unparsed_plugins 0；dst 208 条全部为空，
  已有中文零回填。

## 集合差（提取唯一句 vs 标准答案唯一句）

- 交集 175 条，**召回率 100%**（位置口径 207/207 同样全中）；
  漏抓 0 条（漏抓清单 CSV 为空表）。
- 多抓 1 条唯一句：`MAP001`（MapInfos 地图名，编辑器内部名，
  玩家不可见，属轻微多抓）。
- 分类无错位：本作真对白本就是 0，「全界面、无对白」是正确结果，
  不是分类故障——与苍色之光（对白整类漏抓）、存在感薄い妹
  （对白 0 分类错位）性质不同，不能拿本作证明 RPG Maker 对白提取正常。

## 结论

1. 空工程样本上提取完整：数据库+系统词条字段覆盖齐全
   （含 States/Skills 的 message1-4），召回 100%。
2. 唯一瑕疵：MapInfos 编辑器地图名混入界面文本（1 条），
   地图名应只取 displayName 或标注为编辑器名。
3. dst 回填缺失依旧：175 条已有中文在工作台呈现为待翻译，
   与其他官中游戏同一问题；本作中文即原文，
   对照查漏口径下应报「已有中文 175 · 待补 0」。
4. 本作只能验证数据库/界面提取，不能验证对白、选项、说话人、
   脚本引用——样本无事件，后续 RPG Maker 对照仍以有剧情作品为准。

## 附件

- KotoDeck-集合差-3dcube-漏抓清单-2026-12-31.csv（0 条）
- KotoDeck-集合差-3dcube-多抓清单-2026-12-31.csv（1 条）
