# KotoDeck 项目知识导航

[会话入口](../../AGENTS.md) · [开发准则](../../CLAUDE.md) · [当前状态](CURRENT.md) · [进度、待办与迭代记录](../../PROGRESS.md)

## 按任务进入

| 任务线索 | 先读模块 | 专项规范 | 在 [决策记录](../DECISIONS.md) 检索 |
|---|---|---|---|
| 代码分组、旧导入路径、共享锁、打包收集 | [词库边界](modules/DICTIONARY.md) · [构建](modules/DELIVERY.md) | [架构边界](../ARCHITECTURE.md) · [整理记录](../archive/REPOSITORY_CLEANUP_2027-01-01.md) | ADR-004、005 |
| 扫盘、入库、归并、安装切换、封面、译名、回收站 | [游戏库与身份](modules/LIBRARY.md) | [数据归属](../DATA_MODEL.md) | ADR-006、010、013 |
| 引擎识别、重提、对白、人物、内置中文、抓取率 | [提取与对照](modules/EXTRACTION.md) | [兼容矩阵](../COMPATIBILITY_MATRIX.md) · [独立参考集](../../测试/官中对照试验/README.md) | ADR-003、006、013 |
| 词典、MTool、锁定、译文包、历史、迁移 | [词库与交换](modules/DICTIONARY.md) | [数据模型](../DATA_MODEL.md) · [性能基线](../PERFORMANCE_BASELINE.md) | ADR-003、005、008、013 |
| LLM、提示词、估价、流水线、重试、续传、QA | [翻译与队列](modules/TRANSLATION.md) | [任务契约](../../contracts/README.md) · [性能基线](../PERFORMANCE_BASELINE.md) | ADR-005、007、008、013 |
| 挂载、启动、漏句、伴随窗、截屏、OCR | [运行期与 OCR](modules/RUNTIME.md) | [兼容矩阵](../COMPATIBILITY_MATRIX.md) · [运行期接口](../../contracts/README.md) | ADR-003、005、009、012 |
| Vue、Pinia、HTTP、鉴权、后台任务、SSE | [桌面端与 API](modules/DESKTOP_API.md) | [界面规范](../UI_DESIGN.md) · [接口契约](../../contracts/README.md) | ADR-001、002、005、011、013 |
| 存档备份、还原、WebDAV | [存档与同步](modules/SAVES.md) | [数据模型](../DATA_MODEL.md) · [接口契约](../../contracts/README.md) | ADR-006 |
| 运行、隔离、Sidecar、打包、升级、CI | [构建与交付](modules/DELIVERY.md) | [协作与验收](../COLLABORATION.md) | ADR-001、002、004、012 |

## ADR 专题索引

按主题快速找到原始决策。状态、完整背景、取舍和影响以 [DECISIONS.md](../DECISIONS.md) 为准。

| 主题 | 决策入口 |
|---|---|
| 桌面架构与协作 | [ADR-001 保留 Python 并采用 Tauri / Vue](../DECISIONS.md#adr-001保留-python-后端仅用-tauri-2-vue-3-重写桌面端) · [ADR-002 移除旧前端](../DECISIONS.md#adr-002直接废弃并移除旧前端不维护双端并行) · [ADR-004 文件规模与测试纪律](../DECISIONS.md#adr-004引入单文件体积熔断与模块化测试纪律) |
| 游戏库、词库与质量 | [ADR-003 非侵入式挂载与统一词库](../DECISIONS.md#adr-003坚持全引擎非侵入式挂载与统一词库资产) · [ADR-006 作品、多版本安装与名称库](../DECISIONS.md#adr-006游戏库向作品-多版本安装-本地名称库平滑演进专项-b-一期-二期) · [ADR-007 质量评估与静态门禁](../DECISIONS.md#adr-007翻译质量量化评分三层规则可视化与-ci-静态门禁专项-c-一期) · [ADR-008 场景校对与双层缓存](../DECISIONS.md#adr-008上下文场景校对器与双层缓存直连专项-c-二期) |
| 任务安全与数据规则 | [ADR-005 Runtime 安全、任务契约与 SQLite](../DECISIONS.md#adr-005runtime-安全边界统一任务契约与-sqlite-按需查询专项-a) · [ADR-013 中文状态、来源与独立计分口径](../DECISIONS.md#adr-013中文有无来源标签统一词库与独立抓取率口径) |
| 窗口、OCR 与启动器 | [ADR-009 伴随窗与热键 OCR](../DECISIONS.md#adr-009tauri-独立半透明悬浮窗与全局热键截屏-ocr专项-d) · [ADR-010 批量刮削与游玩统计](../DECISIONS.md#adr-010批量元数据刮削与游玩时长数据看板专项-e) · [ADR-012 Rust 原生 OCR 与截屏](../DECISIONS.md#adr-012混合演进winrt-离线-ocr-与-win32-截屏框选下沉-rust-原生层方案-b) |
| 界面规则及后续口径 | [ADR-011 UI v2 与五个标签](../DECISIONS.md#adr-011桌面端-ui-v2-转向无边框-48px-一体化单顶栏与单游戏页-5-tab-压平)。其中「按官中来源裁剪入口」已由上列 ADR-013 取代，顶栏、标签和主题继续有效 |

## 共用入口

- [产品概览与 CLI](../../README.md) · [分层、依赖和兼容入口](../ARCHITECTURE.md) · [规范与归档总目录](../README.md)
- [维护、ADR 模板与并行交接](MAINTENANCE.md) · [任务卡模板](../TASK_CARD_TEMPLATE.md) · [已知文档偏差](DRIFT.md)
- [实测资料如何保存](MAINTENANCE.md#实测资料如何保存) · [实测索引](../../测试/README.md) · [早期进度归档](../archive/PROGRESS_ARCHIVE.md) · [记忆体系初始核验](records/2027-01-01-bootstrap.md)
