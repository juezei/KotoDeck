# 引擎提取、中文对照与抓取率

[导航](../INDEX.md) · [兼容矩阵](../../COMPATIBILITY_MATRIX.md) · [ADR-003、006、013](../../DECISIONS.md) · [数据模型](../../DATA_MODEL.md)

## 先辨认分支

[注册表](../../../adapters/__init__.py) 的 `detect_adapter` 按顺序取首个匹配，`get_adapter` 按保存的引擎名取实例。Generic 排在最后。能力要查 [EngineAdapter.get_capabilities](../../../adapters/base.py) 与实际安装，不能仅凭游戏名推断。

| 适配器 | 代码里需要区分的路径 |
|---|---|
| [Ren’Py](../../../adapters/renpy/adapter.py)、[MV/MZ](../../../adapters/rpgmaker/adapter.py)、[Tyrano](../../../adapters/tyrano/adapter.py)、[Unity](../../../adapters/unity/adapter.py) | 有运行期挂载实现。Ren’Py 还检查本地版本，Unity 需看实际插件布局。能提取不保证可挂载 |
| [Godot](../../../adapters/godot/adapter.py)、[RGSS](../../../adapters/rpgmaker_rgss/adapter.py)、[NScripter](../../../adapters/nscripter/adapter.py)、[Generic](../../../adapters/generic/adapter.py) | 离线提取或通用扫描，安装钩子返回 `skipped`。后两者共用 `export_snapshot_mtool` |
| [Kirikiri / KAG](../../../adapters/kirikiri/adapter.py)、[Wolf](../../../adapters/wolf/adapter.py) | 离线专用路径，分别看编码和源语言、空快照确认。不能套用通用重提预览 |

## 重提后丢句或覆盖人物

1. [workbench.ts](../../../desktop/src/api/workbench.ts) 的 `startProjectExtraction` → `POST /api/projects/{id}/extract` → [routes_translate.py](../../../server/routes_translate.py)。后台提取为独占任务。`review` 仅用于支持的后台路径，`undo_token` 进入[撤回处理](../../../core/library/extraction_review.py)。自动流水线还要查 [pipeline.py](../../../core/translation/pipeline.py)。
2. 通用途径由 `extract_with_progress` 进入 [extract_snapshot](../../../core/library/extraction.py)，在临时目录执行适配器的 `_extract`。落盘前复核安装、修订、引擎、源文件指纹和人设。原文与审计路径由 [extraction_paths](../../../core/library/installations.py) 绑定，首份可能沿用无后缀旧路径。
3. 查 [runtime_sources.py](../../../core/library/runtime_sources.py) 的 `merge_snapshot_runtime`，再查 [prepare_translations](../../../core/library/translation_sources.py) 和 [compare_snapshot](../../../core/library/text_updates.py)。区分内置中文、可复用译文、增改句与归档旧句。已存在中文时默认查漏，来源标签不关闭工作台。全量与增量的送译范围见[翻译页](TRANSLATION.md)。

## 验收口径

优先查[人物保护](../../../tests/test_cast_preservation.py)、[原文位置](../../../tests/test_adapter_text_positions.py)、[中文对照及导出](../../../tests/test_chinese_comparison_flow.py)、[专项 KAG](../../../tests/test_kirikiri_extraction.py) 和 [Wolf](../../../tests/test_wolf_extraction.py)。改挂载继续查[运行期页](RUNTIME.md)。

抓取率要从[独立参考集说明](../../../测试/官中对照试验/README.md)进入，核对 [reference.py](../../../测试/官中对照试验/official_comparison/reference.py) 的指纹、[后端提取](../../../测试/官中对照试验/official_comparison/comparison_api.py) 和 [recall.measure](../../../测试/官中对照试验/official_comparison/recall.py)。按列明资源的参考原文计分，分母缺失记待核。报告须区分静态命中、译文质量和实机显示。保留母本与逐款记录。
