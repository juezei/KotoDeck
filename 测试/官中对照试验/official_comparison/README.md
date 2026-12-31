# 官中对照复跑

## 日常抓取率回归

从仓库根目录执行。当前机器已建库，后续直接复用快照。报告首页显示内置中文与精翻的抓取率、分引擎差异和逐款漏抓，另列 MTool 等补充样本。详见[全库固定参考集](../09-全库固定参考集.md)。

```powershell
$recall = '测试/官中对照试验/official_comparison/recall.py'
python -X utf8 $recall --frozen --jobs 3
python -X utf8 $recall --frozen --case fallen ria --fail-on-loss
```

## 历史小样本与位置验证

参考集由独立读取器生成。复跑时脚本启动当前源码的本地 Sidecar，给每个样本建一个临时项目，调用桌面工作台使用的入库和提取 API，等待任务结束，再取完词典与场景的全部分页。游戏输入使用授权隔离副本。标准答案只采用官中或已认可的人工精翻，生成的数据默认保存在 Git 忽略的 cache 目录。

### 第一次建小样本参考集

在仓库根目录执行。先用 list 查看用例，准备与清单对应的游戏副本。目录不同可复制 cases.json，用 --manifest 指向本地副本并修改 game_dir。

```powershell
$toolDir = '测试/官中对照试验/official_comparison'
$runner = Join-Path $toolDir 'run_comparison.py'
$sampleRoot = 'D:/download/KotoDeck测试'
python -X utf8 $runner list
python -X utf8 $runner reference --inputs $sampleRoot --case butterfly --case 3dcube
python -X utf8 $runner run --inputs $sampleRoot --case butterfly --case 3dcube --out cache/official-comparison/before
```

每次改完抓取逻辑，沿用同一份参考集，加 --previous 查看逐位置变化。默认测当前工作区，--repo 可指定另一份源码或旧版的源码导出。

```powershell
python -X utf8 $runner run --inputs $sampleRoot --case butterfly --case 3dcube --previous cache/official-comparison/before --out cache/official-comparison/after
```

### Unity 原装资源和历史回放

- Fallen 读取游戏目录下 *_Data/StreamingAssets/aa 的英文、简中 StringTable bundle。独立解析器需要 UnityPy。
- Ria 读取 *_Data/StreamingAssets/Content 下原始五语 JSON，保留文件与每条 JSON 路径。
- 有原装隔离副本时，使用 fallen 或 ria 用例。目录应与 cases.json 对应，或通过本地清单修改。
- 从前次试验的本地 CSV 生成测试树时，使用 fallen-replay 和 ria-replay。Fallen 回放重建无类型树 UnityFS，Ria 回放重建嵌套多语 JSON。历史摘表缺少原始包的独有条目、重复位置和其他字段。

```powershell
$replayRoot = 'cache/official-comparison/unity-fixtures'
New-Item -ItemType Directory -Force cache/official-comparison | Out-Null
python -X utf8 (Join-Path $toolDir 'replay_unity.py') --study '测试/官中对照试验' --output $replayRoot
python -X utf8 $runner reference --inputs $replayRoot --case fallen-replay --case ria-replay
python -X utf8 $runner run --inputs $replayRoot --case fallen-replay --case ria-replay --out cache/official-comparison/unity-current
```

## 运行脚本自测

在仓库根目录执行。自测使用临时生成的文本样本和本地 Sidecar，不需要游戏副本。

```powershell
python -X utf8 -m unittest discover -s '测试/官中对照试验/official_comparison' -v
```

## 读报告

- counts.source 按 API 的唯一原文键计数。rows 保留参考位置，即使同一句出现多次。只有原始位置能映射到 API 地址时才核对位置、分类和人物。无映射记为 unknown。位置已匹配时，场景的上下文译文优先用于该位置的评分。
- dst_unique_source 对照同一原文的全部官方译法。单一译法精确回填为 match，有多种且命中任一时为 matching_variant。多种译法下尚未回填为 variant_ambiguous。原文未被提取、空译文和不同译文各自计数。参考侧缺少译文或配对证据时，按 no_reference 记录。
- outside_reference 列出参考范围之外的 API 原文。对照只覆盖子集时，这些条目需要逐项核对。Butterfly 的 Ren’Py 框架字符串在报告中有独立标记。
- delta 逐参考位置与字段列出 fixed、regressed 和其他变化，也列出新增或移除的参考集外条目。一个位置同时补原文、补译文和补定位时会产生多项变化。比较要求两份报告使用同一参考集及输入指纹。
- 游戏版本、样本文件内容或参考口径变化时，重新生成参考集。原包不完整、读取失败和无可用分母会明确报错。输出 JSON 包含本地游戏文本，留在本机。

新增样本时，在 cases.json 记录版本、官中或人工精翻出处、覆盖范围与参与指纹校验的文件匹配规则。为新格式编写独立只读读取器，从原始资源直接产出位置、原文与对应译文，然后在 run_comparison.py 登记。实际提取与评分仍由同一 runner 完成。
