# MY PLACE IS CURSED 翻译漏项检查（2026-12-31）

官中对照试验第二款。只做“标准答案”一侧：KotoDeck 项目
MY_PLACE_IS_CURSED_d4e5a7 尚无提取数据，抓取集合差等提取跑完再补。

## 方法

- 游戏目录 D:\Mygame\engingupdate\MY PLACE IS CURSED\...\game\，
  只有 .rpyc 编译文件（源 39 个 + tl/schinese 19 个），archive.rpa 未碰。
- rpyc 用 stub unpickler 安全解析（不执行未知类），58 个文件全部解析成功。
- 对照口径：按 Ren'Py 官方算法重算每句的 translation identifier
  （label + md5(说话人 属性 "原文" + CRLF) 前 8 位），
  与 schinese 译文表的 Translate identifier 逐条匹配。
  旁白 2,909 句 identifier 全部对上，算法口径已验证。

## 标准答案计数

| 类别 | 出现次数 | 唯一句 |
|---|---|---|
| 对白（带说话人） | 4,951 | 4,385 |
| 旁白 | 2,909 | 2,733 |
| 选项（menu） | 163 | 89 |
| 合计唯一句并集 | — | 7,113 |

- 说话人代码 44 个：PLAYER 1,920 句最多，其次 lynxcs 447、ruby 336、
  kuroi 294、gama 271、mistycs 262、pearl 240。
- schinese 译文表：Translate 条目 8,964 条（中文句 8,790 条，98.1%），
  old/new 字符串 682 条。
- 字符串条目里游戏自有部分几乎全译（Quest_Translate 98/98 含中文、
  各 Version 文件全含中文）；未译的是 Ren'Py 引擎默认 UI：
  common.rpy 344 条中 339 条与英文相同、screens.rpy 84 条中 81 条相同
  （无障碍/存档槽等引擎界面，中文模式下仍显示英文）。
- 选项 89 个唯一句全部有字符串对照，87 个译成中文，
  例外只有 "..." 和 "Cancel"。
- 旧版孤儿译文 1,100 条（identifier 已不在当前剧本，中文 1,099 条），
  集中在 Class_Version060（459）、HSceneFile（169）、script（126），
  是版本迭代留下的死条目，不计入待补。

## 查漏结论：已有中文 7,848 条 · 待补 12 条（其中真漏 7 条）

源剧本 7,860 句中 7,848 句 identifier 与译文表对上。未对上 12 句分三类：

1. **真漏项 5 句（译文存在但 identifier 对不上，中文模式回退英文）**，
   与 My Bully 的空白/标点不一致同类，原文改过而译文表没跟上：
   - Class_Version080.rpy:2403 ruby "Alright, so... what do you want me to wear?"
     （译文表有“好吧……你想让我穿什么？”，identifier 不同）
   - Class_Version090.rpy:931 gama "So you're saying you've got no feelings for her at all?{fast}"
   - Class_Version090.rpy:1770 mistycs "Exactly. Let's just say, you help me boost my Marelyfans..."
   - Class_Version090.rpy:2318 mistycs "Hey, coming to see me like this—what's up?{fast}"
   - script.rpy:918 Pearl "{cps=0}Did you see my panty, right?"
     （译文表有“{cps=0}你看到我的内裤了，对吧？”，identifier 不同）
2. **动态说话人 7 句**（Class_Version080.rpy:1728-1767，警察喊话段）：
   说话人是表达式，identifier 无法从编译文件重算；译文表同段有对应中文
   （“全都不许动！我们是警察！”等），判定为已覆盖，不算漏。
3. 另有 **2 句 identifier 对上但译文仍是英文原文**（译者漏译）：
   - Class_Event.rpy:645 "Pearl! Your hand is bleeding."
   - Class_Event.rpy:665 "Well, thank you, Lynx for treating Pearl's wounds."
   其余对上但无中文的 171 条是纯标点/人名/变量/图片标签，合理。

## 中文来源性质（只报证据）

- 译文表随版本文件逐版维护（Class_Version040-090 各有对应 schinese 文件，
  新版文件译文覆盖完整），孤儿条目 1,100 条说明长期迭代维护。
- 译文含口语化处理与标点本地化（...→……、!→！），未见整段机翻腔证据；
  是否人工精翻无法从文件断定，不臆测。
- 未发现转包广告注入行（全文扫“欲望/官网/521”等无命中；
  仅有作者自己的 Discord/Patreon 链接，在 script.rpy GameEnd 段）。
- 另有 japanese/russian/spanish/thai 四个语言目录，与 schinese 并列，
  符合官方多语言发布的形态。

## 与 My Bully 对比

| | My Bully | MY PLACE IS CURSED |
|---|---|---|
| 源句总数 | 41,267 次出现 | 7,860 句 |
| 真漏项 | 13 条（空白/标点不一致） | 5 条 identifier 不一致 + 2 条漏译 |
| 孤儿译文 | 约 4,695 条 | 1,100 条 |
| 引擎 UI 未译 | 少 | common/screens 基本未译（420 条字符串与英文相同） |
| 转包广告 | 有（已删） | 无 |

## 待补一步

KotoDeck 对本游戏尚无提取数据。提取跑完后，按 My Bully 同口径补：
工作台唯一句 vs 本报告标准答案（唯一句 7,113 + 选项 89 + 字符串 682）
逐条集合差，算召回率、漏抓分类、说话人归属。
