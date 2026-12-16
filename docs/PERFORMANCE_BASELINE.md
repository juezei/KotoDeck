# PERFORMANCE_BASELINE.md — KotoDeck 性能基准与回归阈值（F14）

> 本文档记录固定硬件与合成词库规模（1 万条、10 万条）下的实测性能基线及回归阈值。任何改动词库存储（`cache_store.py`）、项目统计（`project.py`）或增量任务切分（`translation_jobs.py`）后，可使用本基准复核是否发生性能退化。

---

`startup_list_ms` 保留历史字段名，仅测量当前进程的 `list_projects()`。它不包含桌面初始化、Sidecar 启动和窗口渲染。指定 `--baseline-json` 时，所选规模必须有阈值，缺失、非数值、负数或非有限指标均导致检查失败。

## 1. 基准硬件与运行环境

- **测量日期**：`2026-12-16`
- **操作系统**：`Windows-11-10.0.26300-SP0`
- **处理器**：`Intel64 Family 6 Model 154 Stepping 3, GenuineIntel`（16 逻辑核心）
- **Python / SQLite**：`Python 3.13.2` / `SQLite 3.45.3`（WAL 模式）
- **合成数据集构成**：95% 已缓存译文 + 5% 未翻译新增句（每 200 句切分一个场景，20% 归入 UI 文本）。

---

## 2. 实测基线与回归阈值

### 2.1 10,000 条词库规模（1 万条）

| 指标项 | 测试内容 | 实测基线 | 回归阈值上限 |
|---|---|---:|---:|
| **批量导入耗时** (`import_ms`) | `CacheStore.update_many` 写入 9,500 条 | `185.13 ms` | `1,200.0 ms` |
| **批量导入峰值堆内存** (`import_peak_mib`) | `tracemalloc` Python 堆峰值 | `2.15 MiB` | `15.0 MiB` |
| **按需查询耗时** (`lookup_ms`) | 100 次单句 `get()` + 1,000 句分批 `get_many()` + `Project.stats()` | `756.42 ms` | `3,000.0 ms` |
| **按需查询峰值堆内存** (`lookup_peak_mib`) | `tracemalloc` Python 堆峰值 | `5.21 MiB` | `25.0 MiB` |
| **增量任务准备耗时** (`incremental_ms`) | 加载缓存并切分 500 条新增句 `build_jobs()` | `209.22 ms` | `1,200.0 ms` |
| **增量任务峰值堆内存** (`incremental_peak_mib`) | `tracemalloc` Python 堆峰值 | `3.18 MiB` | `20.0 MiB` |
| **项目列表耗时** (`startup_list_ms`) | `list_projects()` 统计词库覆盖率 | `221.72 ms` | `1,500.0 ms` |
| **项目列表峰值堆内存** (`startup_list_peak_mib`) | `tracemalloc` Python 堆峰值 | `4.98 MiB` | `25.0 MiB` |

### 2.2 100,000 条词库规模（10 万条）

| 指标项 | 测试内容 | 实测基线 | 回归阈值上限 |
|---|---|---:|---:|
| **批量导入耗时** (`import_ms`) | `CacheStore.update_many` 写入 95,000 条 | `1,563.77 ms` | `8,000.0 ms` |
| **批量导入峰值堆内存** (`import_peak_mib`) | `tracemalloc` Python 堆峰值 | `21.58 MiB` | `80.0 MiB` |
| **按需查询耗时** (`lookup_ms`) | 100 次单句 `get()` + 1,000 句分批 `get_many()` + `Project.stats()` | `2,226.62 ms` | `10,000.0 ms` |
| **按需查询峰值堆内存** (`lookup_peak_mib`) | `tracemalloc` Python 堆峰值 | `50.05 MiB` | `150.0 MiB` |
| **增量任务准备耗时** (`incremental_ms`) | 加载缓存并切分 5,000 条新增句 `build_jobs()` | `1,699.01 ms` | `8,000.0 ms` |
| **增量任务峰值堆内存** (`incremental_peak_mib`) | `tracemalloc` Python 堆峰值 | `34.67 MiB` | `120.0 MiB` |
| **项目列表耗时** (`startup_list_ms`) | `list_projects()` 统计词库覆盖率 | `1,518.28 ms` | `8,000.0 ms` |
| **项目列表峰值堆内存** (`startup_list_peak_mib`) | `tracemalloc` Python 堆峰值 | `49.98 MiB` | `150.0 MiB` |

---

## 3. 执行命令

```powershell
# 运行完整 1 万与 10 万规模基准测试并校验回归阈值
python scripts/benchmark_performance.py --sizes 10000,100000 --baseline-json scripts/perf_baseline.json

# 仅快速运行 1 万规模基准（日常单测默认执行）
python scripts/benchmark_performance.py --sizes 10000 --baseline-json scripts/perf_baseline.json
```
