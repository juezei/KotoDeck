> **历史建议 / 探索记录**：保留原文供溯源，现行业务口径见 [ADR-013](../../docs/DECISIONS.md#adr-013中文有无来源标签统一词库与独立抓取率口径)，现行静态结果见 [12-全库抓取率](12-v0.20.42-全库抓取率.json)。

# Unity bundle 试解：Fallen Brand New World（2026-12-31）

## 结论：能读，标准答案可静态建成

Unity 官中静态提取全 0 不是文本读不出，是 KotoDeck 提取环境
`unitypy_available=false`、根本没扫 bundle。本次 VM 实测解包成功。

## 样本

- 游戏：Fallen Brand New World（Unity IL2CPP，官中）
- 包：`fallen_Data/StreamingAssets/aa/StandaloneWindows64/`
  - `localization-string-tables-chinese(simplified)(zh-hans)_assets_all.bundle`（62,560 B）
  - `localization-string-tables-english(en)_assets_all.bundle`（64,464 B）
- 只读下载到 VM 解析，未改 PC 数据、未启动游戏。

## 解析结果

- 每包 42 个对象：41 个 MonoBehaviour（StringTable）+ 1 AssetBundle。
- IL2CPP 裁剪后无 typetree，`read_typetree()` 直接 MemoryError/EOF，
  不能靠类型树；改扫 MonoBehaviour 原始字节：
  StringTable 条目结构为 `m_Id(int64) + m_Localized(int32长度+UTF-8+4字节对齐)`，
  长度前缀扫描即可完整还原。
- 中文包：字符串 2,921，唯一 2,620，含汉字 2,803（唯一 2,542）；
  表名形如 `View_DailyResult_zh-Hans`，次串为 locale `zh-Hans`。
- 英文包：字符串 3,109，唯一 2,851，汉字 0。
- 按表名去 locale 后缀对齐：41/41 表全对上；
  按条目 id 对齐：**src/dst 对 2,829 条**（中文条目 2,839、英文 3,027，
  差额为单语独有条目）。
- 抽样核对无误：`Church→教会`、`Meat Pie→肉派`、
  `New menu is doing well→新菜单做得不错`、教程长段落完整对应，
  占位符 `{0}`、`<sprite name=...>` 保留。
- 对照 CSV：`Fallen-Brand-New-World/Fallen-中英对照标准答案.csv`
  （table,id,src_en,dst_zh）。

## 给 Codex 的修复路径

1. 提取环境自带 UnityPy（或等价 bundle 解析器），消除
   `unitypy_available=false` 零扫描；IL2CPP 不妨碍资产静态解析。
2. 扫 `StreamingAssets/aa/**/localization-string-tables-*_assets_all.bundle`
   及中文命名包（简体中文/繁體中文/cn/tw），按 locale 分组。
3. 无 typetree 时用长度前缀扫描还原条目，id 对齐中英表，
   直接生成 src=英文、dst=已有中文，界面报「已有中文 N · 待补 M」，
   待补 = 英文有、中文缺/未译的条目。
4. 同法适用于其余 Unity 官中（Dusk City、Peeping 系列、Mad Island 等
   Addressables StringTable 型）；Naninovel 型（出会い朝霧煙草、
   Immoral Bathhouse）脚本在 assets 内需另行解析；
   明文语言文件（Fox Sex Farm CSV、Rebirth Pub JSON、Ria 五语 JSON）
   连 bundle 都不用解，扫内容 locale 键即可。
5. 已确认官中但封存未解的标「官中·封存待解包」，不标无中文、
   不推荐 XUnity 机翻绕路。
