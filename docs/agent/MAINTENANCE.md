# 记忆维护与交接

[返回任务导航](INDEX.md) · [当前状态](CURRENT.md) · [协作规范](../COLLABORATION.md) · [任务卡](../TASK_CARD_TEMPLATE.md)

## 启动与接单

1. 按 [AGENTS.md](../../AGENTS.md) 启动。以用户本次目标为准，记下基点、分支、工作区已有修改、成功样例和一个失败或边界样例。用户未指定任务时才按总表的待办顺序选一项。重构与新功能分开。
2. 从 [INDEX.md](INDEX.md) 选一个主模块，先看相关 ADR 的状态和取代范围，再查同一动作的历史问题。涉及接口、存储、引擎、UI 或性能时，按入口表读相应专项规范。仅在调用、共享状态或格式跨界时再读相邻模块。没有匹配项时从架构与业务词检索源码，确认存在独立且长期维护的职责后再增加模块入口。
3. 沿实际入口 → 分发 → 实现 → 持久化或外部调用 → 返回值和调用方追踪，找正反测试。列明受影响的旧数据、锁、失败恢复、打包或前端兼容，再定实施与验证方案。已读且未变的部分沿用本会话的定位结果。
4. 授权内的局部可逆工作可直接推进。若要改写已采纳的决策、触及真实库或游戏、进行不可逆操作，或存在会改变方案的需求歧义，先说明影响、选项及回退办法，缺授权时等确认。任务卡和命令示例不授予提交、推送、发布或外部通信权限。

### 只读定位示例

在仓库根目录运行。把关键词和路径换成当前问题。新文件还未被 Git 跟踪时用 `Get-Content` 或 `Select-String` 直接查文件。

```powershell
git status -sb
git log -1 --oneline
git diff --name-status
git diff --cached --name-status
git grep -n -E 'ADR-013|词典导入|对照查漏' -- docs/DECISIONS.md PROGRESS.md
git grep -n -E 'import-dict|apply_dict_import' -- desktop/src/api server core/library tests
git log -5 --oneline -- core/library/dict_import.py server/routes_translate_export.py
```

若 [CURRENT.md](CURRENT.md) 的基点落后，用 `git diff --name-status <基点> HEAD -- <相关目录>` 查看已提交变化，再看暂存、未暂存和未跟踪文件。基点不在本地历史时先查本地分支与文件历史，把跨版本结论标为待确认。找不到当前证据才扩大到 [实测记录](../../测试/README.md) 和 [历史归档](../README.md)。不要默认读取整份归档、对话、构建目录或本机业务数据。

## 证据与纠偏

- **已核代码**　写清相对路径、稳定符号或端点，附测试入口。模块页的初始证据见[建立记录](records/2027-01-01-bootstrap.md)，后续以该页和实现的 Git 历史追踪。未提交的结论注明日期、基点和工作树范围。
- **实测**　写明版本或提交、环境、命令、退出状态、覆盖范围、跳过和失败。引用他人或历史结果要带原记录，区分静态分析、单测、真实安装和发布。失败未复现只能说明本次未复现。
- **待确认**　注明不确定点、风险、下一步验证方式与负责角色。推测和备选方向仅留在任务卡，验证前不写进稳定模块说明。禁止记录密钥、令牌、真实存档、私有绝对路径、原始用户语料或整段对话。
- **冲突**　先核对版本、运行配置、测试和消费者。当前可复现行为用于描述实现，规范和已采纳 ADR 用于判定预期。两者冲突时登记到 [DRIFT.md](DRIFT.md)，不要用现状默默取代约束。可在授权内修正文档时优先修原处，并标明消解证据。

## 实测资料如何保存

- **日常实测**　需要留证时，在当前工作区按 `测试/本地记录/YYYY-MM-DD/任务名/` 建目录，写明版本或提交、环境、样本代号、复现步骤、预期与实测、未验项。截图、临时分析、逐句差异和日志放在同一任务目录，保存前移除密钥和令牌。目录由 [.gitignore](../../.gitignore) 排除，新工作区按需创建。放在 `测试/` 根目录的新文件仍可能进入 Git。
- **长期复用**　保留 [实测索引](../../测试/README.md)、[母本、固定输入说明及对照工具](../../测试/官中对照试验/README.md) 和原有归档。自动化用例继续放 `tests/` 或 `desktop/tests/`。有长期价值的修复结论、验收范围和回归摘要经核实、脱敏后写入相应规范或进度记录。共享记录须能独立读懂，常规 CI 不依赖本地原件。
- **交接与备份**　换机、移除工作区或整理目录前，核对本地记录、原有对照清单及 `cache/official-comparison/library/` 等固定输入。在已获授权的独立备份位置保留不可重建的资料并核验摘要。没有可用备份时保留原件并标明风险。Git 不会备份被忽略的文件，不要强制加入或把私有样本上传到共享仓库。

在仓库根目录用 `git check-ignore -v -- "测试/本地记录/示例/记录.md"` 核对规则，再用 `git status --short --untracked-files=all -- 测试` 检查是否有误放的材料。两条命令都不会创建示例文件。

## 收尾时逐项判断

| 触发条件 | 维护位置与做法 |
|---|---|
| 新增功能、修复关键问题、改变调用链或失败语义 | 同一交付中更新相关模块页的入口、影响和测试，跨层依赖变化更新 [ARCHITECTURE.md](../ARCHITECTURE.md)，入口变化再改索引 |
| 数据归属、路径、格式、迁移或回滚变更 | 更新 [DATA_MODEL.md](../DATA_MODEL.md)，写明旧版读取、高版本保护与恢复样例 |
| API、任务、SSE、流水线字段变化 | 更新 [contracts](../../contracts/README.md) 中受影响的说明、Schema、共享样例与两端测试，核对兼容基线，勿用覆盖基线来消除差异 |
| 引擎能力、UI 规则或性能基准变化 | 分别维护 [兼容矩阵](../COMPATIBILITY_MATRIX.md)、[UI 规范](../UI_DESIGN.md)、[性能基线](../PERFORMANCE_BASELINE.md)，附适用版本与实测范围 |
| 重大决策或已有 ADR 失效 | 先按下节登记，批准后同步规范与受影响的模块页 |
| 任务完成、阻塞、技术债或验收改变 | [PROGRESS.md](../../PROGRESS.md) 是唯一正式台账。当前状态记限制和解除条件，待办区按优先顺序列任务和债务，近期日志顶部按开发准则写不超过 5 行的关键变化。完成后勾选，未验事项保留，切勿把代码完成当作实机验收 |
| 上述变化影响下一会话的起点 | 整合者刷新 [CURRENT.md](CURRENT.md) 的日期、已知源码基点、优先事项和证据链接。不要复制整份任务池、阻塞表或日志 |

最后查看 `git status --short --untracked-files=all`、相关 Git 差异和 `git diff --check`。新文件也要单独审阅。按 [AGENTS.md](../../AGENTS.md) 跑适用门禁并记录实际结果。若重要知识缺少修改授权，把精确差异和待同步位置交给整合者，不能宣称同步完毕。无实质变化时只在交付说明记录已检查，不制造空日志。

## ADR 写法

唯一决策册是 [DECISIONS.md](../DECISIONS.md)。按编号、业务词和替代关系检索。跨层边界、长期标识、存储兼容、公共协议或业务口径发生重大变化时，在任务卡中先记录提案。整合者核对最新编号，按原有格式追加，不复用旧编号。提案不具有已采纳效力。可使用以下字段。

```markdown
## ADR-NNN  决策标题
- 日期与状态　YYYY-MM-DD，提议 / 已采纳 / 被取代，关联任务或提交
- 背景与问题　触发条件、证据、约束和失败样例
- 备选方案　包括维持现状，按同一标准比较代价与风险
- 选择与原因　选定方案、权衡和放弃其他方案的原因
- 影响与验证　受影响模块、兼容、迁移、回退、验证结果和未验证项
- 替代关系　完整或部分取代的 ADR、适用范围和仍有效的规则
```

替代旧决策时保留旧正文，补状态和双向引用。例如 ADR-013 只替代 ADR-011 中按中文来源裁剪入口的部分。

## 并行交接与定期复核

- 按[协作规范](../COLLABORATION.md)隔离分支、worktree、端口与数据目录，开工时约定唯一整合者。其余会话只改分配到的模块，重叠文档的增量写入各自[任务卡](../TASK_CARD_TEMPLATE.md)。使用已有任务卡或独立交付记录，不创建共享追加队列。
- 交接最少给出 **任务与基点、改动路径、旧结论与新证据、相关 ADR、验证与未验、建议更新位置、下一步**。没有整合者时保留交接，避免争写 `PROGRESS.md`、`CURRENT.md`、`INDEX.md`、`DRIFT.md` 或决策册。
- 整合者合入前重读共享文件、工作树和各任务差异。写入前再次核对 `git rev-parse HEAD` 和相关文件内容，可用 `Get-FileHash -LiteralPath PROGRESS.md,docs/agent/CURRENT.md` 对比开工时的摘要。出现意外变化时停用旧补丁，按最新内容逐条合并，保留其他任务的新进展。冲突无法用证据消解就保留两方依据并标待确认，禁止整文件覆盖。先更新正式台账和规范，再刷新短摘要。
- **每次交付**检查受影响的路径、符号、契约和验证记录。**每次发版前或持续开发满一个月时**，由整合者复核过期基点、未关闭偏差、未验项与债务优先级，抽取一个真实问题按新会话路径复查。重复内容合并引用，历史资料按仓库规则保留。没有漂移就不改日期。

## 后续升级的启用条件

- **导航校验**　随 `scripts/check.ps1` 的 Python unittest 检查 `AGENTS.md`、`CLAUDE.md` 和 `docs/agent/` Markdown 的本地链接、章节锚点、模块入口和 ADR 覆盖。这些检查依赖标准库和项目 Markdown，不读取本地实测附件。
- **细分模块页**　只有当一页反复承载互不相关的任务，导致入口提示必须先加载整篇、相邻模块边界清晰时，才拆成两个按需读取的页，并同步 INDEX。源代码模块增多本身不是拆文档的理由。
- **ADR 专题**　通用专题导航放 INDEX 的 ADR 专题表；原始决策和历史仍只写 DECISIONS.md。只有专题数或 ADR 数量增加到无法快速定位时才引入独立目录或生成机制，避免重复正文。
- **语义检索**　当前不用。只有 Git 搜索和专题导航在多个真实任务中持续找不到关键证据，且能举出具体的检索失败样例时，才评估本地实现。先估算维护负担、泄露风险、索引更新和删除同步，再与普通 Markdown/Git 按同一任务集比较收益。届时单独提案，不自动加入外部向量服务。

### 复查导航是否可用

在仓库根目录用 PowerShell 运行。只读检查两个入口和本目录的相对链接、模块收录情况，包含尚未提交的 Markdown。锚点、函数、测试名称和业务结论仍需要沿任务路径核实。

```powershell
@'
from pathlib import Path
import re
from urllib.parse import unquote
root = Path.cwd().resolve()
index = root / 'docs/agent/INDEX.md'
assert index.is_file(), 'Run from the repository root'
pages = [root / 'AGENTS.md', root / 'CLAUDE.md', *index.parent.rglob('*.md')]
errors = []
for page in pages:
    text = page.read_text(encoding='utf-8-sig')
    for link in re.findall(r'\]\(([^)\n]+)\)', text):
        path = unquote(link.partition('#')[0])
        if not path or re.match(r'^[a-zA-Z]+:|^[/\\]', path):
            continue
        target = (page.parent / path).resolve()
        if not target.is_relative_to(root) or not target.exists():
            errors.append(f'{page.name} -> {path}')
index_text = index.read_text(encoding='utf-8-sig')
for module in (index.parent / 'modules').glob('*.md'):
    if 'modules/' + module.name not in index_text:
        errors.append(f'Missing from index: {module.name}')
print(len(pages), 'pages,', len(errors), 'issues', *errors, sep=' ')
raise SystemExit(bool(errors))
'@ | python -B -X utf8 -
```
