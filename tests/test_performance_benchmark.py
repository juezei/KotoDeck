"""Tests for F14 synthetic performance benchmark & regression threshold enforcement."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import benchmark_performance  # noqa: E402


class TestPerformanceBenchmark(unittest.TestCase):
    def test_10k_synthetic_benchmark_within_baseline_thresholds(self):
        baseline_path = SCRIPTS_DIR / "perf_baseline.json"
        cfg = json.loads(baseline_path.read_text(encoding="utf-8"))

        report = benchmark_performance.run_benchmark_suite([10000])
        bench_10k = report["benchmarks"]["10000"]
        self.assertEqual(bench_10k["cached_entries"], 9500)
        self.assertEqual(bench_10k["incremental_queued"], 500)
        self.assertEqual(bench_10k["projects_listed"], 1)

        failures = benchmark_performance.check_against_thresholds(report, cfg)
        self.assertEqual(failures, [], f"10k benchmark exceeded thresholds: {failures}")

    def test_missing_or_invalid_metrics_are_not_zero(self):
        cfg = {'thresholds': {'10000': {'import_ms': 1200}}}
        for sample in ({}, {'import_ms': float('nan')}, {'import_ms': -1}, {'import_ms': None}):
            self.assertTrue(benchmark_performance.check_against_thresholds({'benchmarks': {'10000': sample}}, cfg))
        self.assertTrue(benchmark_performance.check_against_thresholds({'benchmarks': {}}, cfg))

    def test_threshold_checker_flags_regression(self):
        fake_report = {
            "benchmarks": {
                "10000": {
                    "import_ms": 99999.0,
                    "import_peak_mib": 1.0,
                    "lookup_ms": 10.0,
                    "lookup_peak_mib": 1.0,
                    "incremental_ms": 10.0,
                    "incremental_peak_mib": 1.0,
                    "startup_list_ms": 10.0,
                    "startup_list_peak_mib": 1.0,
                }
            }
        }
        cfg = {"thresholds": {"10000": {"import_ms": 1200.0}}}
        failures = benchmark_performance.check_against_thresholds(fake_report, cfg)
        self.assertEqual(len(failures), 1)
        self.assertIn("import_ms", failures[0])


if __name__ == "__main__":
    unittest.main()
