"""KotoDeck synthetic performance benchmark & regression threshold checker (F14).

Measures wall-clock latency (ms) and peak Python heap memory (MiB) across
10,000 and 100,000 synthetic dictionary entries for:
1. Bulk dictionary import (`CacheStore.update_many`)
2. Indexed lookup & stats (`CacheStore.get`, `get_many`, `Project.stats`)
3. Incremental translation job planning (`build_jobs` with 95% cache hit rate)
4. Project listing (`list_projects` startup metadata & coverage scan)
"""
from __future__ import annotations

import argparse
import gc
import math
import json
import os
import platform
import sqlite3
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path
from typing import Any

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))


def _measure_step(fn) -> tuple[Any, float, float]:
    """Run `fn()` and return `(result, elapsed_ms, peak_heap_mib)`."""
    gc.collect()
    tracemalloc.start()
    t0 = time.perf_counter()
    try:
        res = fn()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        _, peak_bytes = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return res, round(elapsed_ms, 2), round(peak_bytes / (1024.0 * 1024.0), 3)


def generate_synthetic_dataset(size: int) -> tuple[dict[str, str], dict[str, Any], dict[str, Any]]:
    """Generate `size` synthetic lines (95% cached, 5% incremental new lines)."""
    cached_count = max(1, int(size * 0.95))
    mapping: dict[str, str] = {}
    scenes: list[dict[str, Any]] = []
    ui_items: list[dict[str, Any]] = []

    scene_size = 200
    cur_entries: list[dict[str, Any]] = []
    scene_idx = 0

    for i in range(size):
        src = f"第{i:06d}話：美咲と[mc]の冒険記録・選択肢テスト文字列_{i}"
        if i < cached_count:
            mapping[src] = f"第{i:06d}话：美崎与[mc]的冒险记录·选项测试文本_{i}"
        if i % 5 == 0:
            ui_items.append({"id": f"ui:{i}", "file": "ui.rpy", "type": "ui", "text": src, "dst": ""})
        else:
            cur_entries.append({"id": f"e:{i}", "speaker": "misaki" if i % 2 == 0 else "hero", "text": src})
            if len(cur_entries) >= scene_size:
                scenes.append({"scene_id": f"scene_{scene_idx:04d}.rpy", "entries": cur_entries})
                cur_entries = []
                scene_idx += 1

    if cur_entries:
        scenes.append({"scene_id": f"scene_{scene_idx:04d}.rpy", "entries": cur_entries})

    return mapping, {"scenes": scenes}, {"count": len(ui_items), "items": ui_items}


def run_scale_benchmark(size: int) -> dict[str, Any]:
    """Run all four benchmark stages for a given synthetic entry count."""
    import core.common as _common
    from core.library import project as _project_mod
    from core.library.project import Project, list_projects
    from core.translation.translation_jobs import build_jobs

    mapping, dc, ui = generate_synthetic_dataset(size)

    with tempfile.TemporaryDirectory(prefix=f"kotodeck_perf_{size}_") as tmp:
        projects_dir = Path(tmp) / "projects"
        projects_dir.mkdir(parents=True, exist_ok=True)

        orig_common = _common.PROJECTS_DIR
        orig_proj = _project_mod.PROJECTS_DIR
        _common.PROJECTS_DIR = str(projects_dir)
        _project_mod.PROJECTS_DIR = str(projects_dir)
        try:
            proj = Project(f"bench_{size}")
            proj.save_meta(name=f"Benchmark {size}", engine="renpy", game_dir=str(Path(tmp) / "game"))
            Path(proj.contexts_path).write_text(json.dumps(dc, ensure_ascii=False), encoding="utf-8")
            Path(proj.ui_path).write_text(json.dumps(ui, ensure_ascii=False), encoding="utf-8")

            # 1. Bulk import into SQLite CacheStore
            _, import_ms, import_mem = _measure_step(
                lambda: proj.update_cache(mapping, source="imported", status="auto", return_dict=False)
            )

            # 2. Indexed lookup (100 single gets + 5 batches of 200 get_many + stats)
            sample_keys = list(mapping.keys())
            step_stride = max(1, len(sample_keys) // 1000)
            probe_keys = sample_keys[::step_stride][:1000]

            def _do_lookup():
                for k in probe_keys[:100]:
                    _ = proj.get_cached(k)
                for b in range(0, len(probe_keys), 200):
                    _ = proj.get_cached_many(probe_keys[b : b + 200])
                return proj.stats()

            stats_res, lookup_ms, lookup_mem = _measure_step(_do_lookup)

            # 3. Incremental translation job planning (only 5% uncached lines queued)
            def _do_incremental():
                full_cache = proj.load_cache()
                return build_jobs(dc, ui, full_cache, {"batch_size": 30, "max_batch_chars": 2200})

            jobs, incr_ms, incr_mem = _measure_step(_do_incremental)
            queued_items = sum(int(j.get("size") or 0) for j in jobs)

            # 4. Project listing in the benchmark process, excluding desktop startup
            listed, startup_ms, startup_mem = _measure_step(list_projects)

            return {
                "size": size,
                "cached_entries": int(stats_res["cache_size"]),
                "incremental_queued": queued_items,
                "projects_listed": len(listed),
                "import_ms": import_ms,
                "import_peak_mib": import_mem,
                "lookup_ms": lookup_ms,
                "lookup_peak_mib": lookup_mem,
                "incremental_ms": incr_ms,
                "incremental_peak_mib": incr_mem,
                "startup_list_ms": startup_ms,
                "startup_list_peak_mib": startup_mem,
            }
        finally:
            _common.PROJECTS_DIR = orig_common
            _project_mod.PROJECTS_DIR = orig_proj


def run_benchmark_suite(sizes: list[int]) -> dict[str, Any]:
    results = [run_scale_benchmark(sz) for sz in sizes]
    return {
        "hardware": {
            "platform": platform.platform(),
            "processor": platform.processor() or platform.machine(),
            "cpu_count": os.cpu_count() or 1,
            "python_version": platform.python_version(),
            "sqlite_version": sqlite3.sqlite_version,
        },
        "benchmarks": {str(r["size"]): r for r in results},
    }


def check_against_thresholds(report: dict[str, Any], baseline_cfg: dict[str, Any]) -> list[str]:
    """Compare measured metrics against configured regression thresholds."""
    failures: list[str] = []
    thresholds = baseline_cfg.get("thresholds") or {}
    measured = report.get("benchmarks") or {}
    if not measured or not thresholds:
        return ['Empty benchmark report or thresholds']
    for size_key, actual in measured.items():
        limits = thresholds.get(size_key)
        if not limits or not isinstance(actual, dict):
            failures.append(f'scale={size_key} missing thresholds or results')
            continue
        for metric_name, max_allowed in limits.items():
            val = actual.get(metric_name)
            if any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in (val, max_allowed)):
                failures.append(f'scale={size_key} missing or invalid metric/limit: {metric_name}')
                continue
            if val > float(max_allowed):
                failures.append(
                    f"scale={size_key} {metric_name}: {val} exceeds threshold {max_allowed}"
                )
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run KotoDeck synthetic performance benchmarks (F14).")
    parser.add_argument(
        "--sizes",
        type=str,
        default="10000,100000",
        help="Comma-separated synthetic dictionary entry counts (default: 10000,100000)",
    )
    parser.add_argument("--baseline-json", type=Path, default=None, help="Optional baseline threshold JSON to enforce")
    parser.add_argument("--output-json", type=Path, default=None, help="Optional path to write benchmark report JSON")
    args = parser.parse_args(argv)

    sizes = [int(x.strip()) for x in args.sizes.split(",") if x.strip()]
    if not sizes or any(n <= 0 for n in sizes):
        parser.error('Expected positive benchmark sizes')
    report = run_benchmark_suite(sizes)

    if args.output_json is not None:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps(report, ensure_ascii=False, indent=2))

    if args.baseline_json is not None:
        cfg = json.loads(args.baseline_json.read_text(encoding="utf-8"))
        failures = check_against_thresholds(report, cfg)
        for size in sizes:
            if str(size) not in report.get('benchmarks', {}):
                failures.append(f'Missing requested scale {size}')
        if failures:
            print("[FAIL] Performance regression detected:", file=sys.stderr)
            for f in failures:
                print(f"  - {f}", file=sys.stderr)
            return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
