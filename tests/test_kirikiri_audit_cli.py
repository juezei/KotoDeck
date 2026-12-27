"""直接运行审计命令，覆盖退出码、诊断材料和真实内嵌 XP3。"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from tests.kirikiri_fixtures import hxv4_archive, xp3

ROOT = Path(__file__).resolve().parents[1]


class KirikiriAuditCliTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.game = self.root / "游戏"
        self.game.mkdir()
        self.out = self.root / "审计"

    def cli(self, *args, status=0):
        result = subprocess.run(
            [sys.executable, "-X", "utf8", "scripts/audit_kirikiri.py", *args],
            cwd=ROOT, capture_output=True, encoding="utf-8", timeout=60,
        )
        self.assertEqual(result.returncode, status, result.stderr)
        if status:
            self.assertRegex(result.stderr, "[一-龥]")
            self.assertNotRegex(result.stderr, "Traceback|Errno|Expecting|invalid choice|unrecognized arguments|usage:")
        return result

    def read(self, name):
        return json.loads((self.out / name).read_text(encoding="utf-8"))

    def review(self, targets):
        data = self.read("review.json")
        data["reviewer"] = "AI"
        data["precision"] = dict.fromkeys(data["precision"], "correct")
        data["coverage_notes"] = dict.fromkeys(data["coverage_notes"], "未检查")
        data["targets"] = targets
        (self.out / "review.json").write_text(json.dumps(data), encoding="utf-8")

    def test_empty_unrelated_and_zero_positions_fail_even_after_review(self):
        for case in ("empty", "readme", "comments"):
            with self.subTest(case=case):
                self.out = self.root / case
                if case == "readme":
                    (self.game / "readme.txt").write_text("Hello", encoding="utf-8")
                if case == "comments":
                    (self.game / "data.xp3").write_bytes(xp3({"a.ks": b"; comment only"}))
                    (self.game / "ManualTransFile.json").write_bytes(b'{"Extra":"Extra"}')
                sample = self.cli("sample", self.game, self.out, status=2)
                self.assertIn(f"positions=0 decoded={int(case == 'comments')} issues=0", sample.stderr)
                self.assertEqual(self.read("precision.json"), [])
                self.review([])
                failed = self.cli("score", self.game, self.out, status=2)
                self.assertIn("精确率分母为 0", failed.stderr)
                self.assertEqual(failed.stdout, "")

    def test_hxv4_only_fails_and_mixed_archive_reports_skips(self):
        (self.game / "data.xp3").write_bytes(hxv4_archive())
        failed = self.cli("sample", self.game, self.out, "--window", "opening:a.ks:1-1", status=2)
        self.assertIn("Hxv4", failed.stderr)
        sample = self.cli("sample", self.game, self.out, status=2)
        self.assertIn("positions=0 decoded=0 issues=1", sample.stderr)
        for detail in ("data.xp3", "Hxv4", "第 2 段索引", "第 1 个顶层块", "14 字节", "已跳过整包", "OCR"):
            self.assertIn(detail, sample.stderr)
        self.assertEqual(self.read("summary.json")["resources"]["entries"], 0)
        self.review([])
        self.assertIn("精确率分母为 0", self.cli("score", self.game, self.out, status=2).stderr)
        (self.game / "extra.xp3").write_bytes(xp3({"a.ks": b"Readable[p]"}))
        self.out = self.root / "mixed"
        sample = self.cli("sample", self.game, self.out)
        self.assertIn("positions=1 decoded=1 issues=1", sample.stdout)
        self.assertIn("Hxv4", sample.stdout)
        self.assertEqual([row["text"] for row in self.read("precision.json")], ["Readable"])
        self.assertIn("--window", sample.stdout)
        self.review([])
        self.assertIn("--window", self.cli("score", self.game, self.out, status=2).stderr)

    def test_window_errors_and_bad_encoding_in_selected_script(self):
        (self.game / "data.xp3").write_bytes(xp3({"scenario/pro.ks": "Hi[p]\n".encode("utf-16")}))
        opening = "opening:scenario/pro.ks:1-1"
        for args, detail in (
            (["--window", "foo:scenario/pro.ks:1-1"], "未知窗口区域 foo"),
            (["--window", opening, "--window", opening], "窗口重名"),
            (["--window", "opening:scenario/missing.ks:1-1"], "未找到"),
            (["--window", "opening:Scenario/Pro.ks:1-1"], "大小写"),
            (["--window", "opening:scenario/pro.ks:99999-100000"], "行号越界"),
            (["--window", "opening:scenario/pro.ks:0-1"], "行号越界"),
            (["--window", "opening:scenario/pro.ks:2-1"], "行号越界"),
            (["--window", "bad"], "格式"),
            (["--window", opening, "--encoding", "cp932"], "BOM"),
        ):
            with self.subTest(args=args):
                failure = self.cli("sample", self.game, self.out, *args, status=2)
                self.assertIn(detail, failure.stderr)
                self.assertNotIn("窗口重名、脚本不可读或行号越界", failure.stderr)
                self.assertFalse(self.out.exists())

    def test_argument_errors_and_paths(self):
        file = self.game / "readme.txt"
        file.touch()
        for command, detail in (
            (["bogus"], "未知子命令 bogus"),
            (["sample", self.game, self.out, "--sample-size", "0"], "未知参数：--sample-size 0"),
            (["sample", self.game, self.out, "--window"], "--window"),
            (["sample", file, self.out], "不是目录"),
            (["sample", self.root / "missing", self.out], "游戏目录不存在"),
            (["sample", self.game, self.game / "out"], "游戏目录外"),
            (["score", self.game, self.out], "不存在"),
            (["score", self.game, file], "不是目录"),
        ):
            with self.subTest(command=command):
                self.assertIn(detail, self.cli(*command, status=2).stderr)
        self.out.mkdir()
        self.assertIn("已存在", self.cli("sample", self.game, self.out, status=2).stderr)
        self.assertIn("manifest.json", self.cli("score", self.game, self.out, status=2).stderr)

    def test_score_rejects_broken_json_missing_keys_and_empty_recall(self):
        (self.game / "data.xp3").write_bytes(xp3({"a.ks": b"Hi[p]"}))
        self.cli("sample", self.game, self.out, "--window", "opening:a.ks:1-1")
        score = ("score", self.game, self.out)
        self.assertIn("核验者", self.cli(*score, status=2).stderr)
        review = self.out / "review.json"
        original = review.read_bytes()
        template = self.read("review.json")
        del template["coverage_notes"]
        for raw, detail in ((b"{bad", "第 1 行"), (b"\xff", "UTF-8"), (b"[]", "JSON 对象"),
                            (json.dumps(template).encode(), "缺少字段：coverage_notes")):
            with self.subTest(raw=raw):
                review.write_bytes(raw)
                failure = self.cli(*score, status=2)
                self.assertIn("review.json", failure.stderr)
                self.assertIn(detail, failure.stderr)
        review.write_bytes(original)
        self.review([])
        self.assertIn("召回率分母为 0", self.cli(*score, status=2).stderr)
        self.review([{"region": "opening", "line": 1}])
        self.assertIn("缺少字段 part", self.cli(*score, status=2).stderr)
        self.review([{"region": "opening", "line": 1, "part": 1, "type": "narration", "text": "Hi"}])
        valid = review.read_bytes()
        for field, value, detail in (("precision", {}, "逐项判定"), ("precision", [], "逐项判定"),
                                     ("coverage_notes", None, "覆盖说明"), ("targets", [None], "JSON 对象")):
            with self.subTest(field=field, value=value):
                review.write_text(json.dumps({**json.loads(valid), field: value}), encoding="utf-8")
                self.assertIn(detail, self.cli(*score, status=2).stderr)
        review.write_bytes(valid)
        success = self.cli(*score)
        self.assertIn("不足 100", success.stderr)
        report = json.loads(success.stdout)
        for metric in ("precision", "recall"):
            self.assertEqual(report[metric]["overall"], {"hits": 1, "total": 1, "rate": 1.0})
            self.assertIsNone(report[metric]["choice"]["rate"])
        self.assertIn("无可抽位置", report["precision_coverage"]["choice"]["note"])

    def test_true_remembrance_report_windows_counts_and_wrong_encodings(self):
        root = Path(os.environ.get("KOTODECK_REAL_SAMPLES", "D:/download/KotoDeck测试"))
        exe = root / "kirikiri-true-remembrance" / "game" / "true.exe"
        if not exe.is_file():
            self.skipTest("需要库外 True Remembrance 实机样本")
        copy = self.game / exe.name
        shutil.copyfile(exe, copy)
        with copy.open("rb") as stream:
            before = hashlib.file_digest(stream, "sha256").hexdigest()
        self.assertEqual(before, "d25f9083d29461e7288e65abc2d3a05713f0605a2c31d372245bf86cef84bb9f")
        for encoding, detail in (("bogus", "不支持的脚本编码"), ("cp932", "BOM")):
            with self.subTest(encoding=encoding):
                self.out = self.root / encoding
                failure = self.cli("sample", self.game, self.out, "--encoding", encoding, status=2)
                self.assertIn("positions=0 decoded=0 issues=25", failure.stderr)
                self.assertIn(detail, failure.stderr)
                summary = self.read("summary.json")
                self.assertEqual(summary["resources"]["entries"], 695)
                self.assertTrue(all(detail in i["reason"] for i in summary["issues"]))
        self.out = self.root / "real"
        failure = self.cli("sample", self.game, self.out, "--window", "openning:scenario/pro.ks:1-10",
                           "--window", "foo:scenario/ichi.ks:1-10", status=2)
        self.assertIn("未知窗口区域 openning", failure.stderr)
        sample = self.cli("sample", self.game, self.out, "--window", "opening:scenario/pro.ks:1-90",
                          "--window", "middle:scenario/ichi.ks:100-190", "--window", "branch:scenario/last.ks:1-90")
        self.assertIn("positions=5418 decoded=25 issues=0", sample.stdout)
        self.assertIn("ui 1/37（分类型样本量不足", sample.stdout)
        self.assertIn("choice 0/0（无可抽位置", sample.stdout)
        self.assertEqual(self.read("summary.json")["unique"], 5157)
        source = self.read("source.json")
        self.assertEqual(set(source), {"opening", "middle", "branch"})
        rows = self.read("precision.json")
        self.assertEqual(Counter(row["type"] for row in rows), {"narration": 53, "dialogue": 46, "ui": 1})
        # 按报告的单条标注形态验证计分，从原文窗口读第 55 行第一段，独立于提取结果。
        raw = source["opening"]["lines"]["55"].split("[l]")[0]
        text = re.sub(r"\[wrap [^\]]+\]", "", raw).strip()
        self.review([{"region": "opening", "line": 55, "part": 1, "type": "narration", "text": text}])
        score = self.cli("score", self.game, self.out)
        self.assertIn("不足 100", score.stderr)
        report = json.loads(score.stdout)
        self.assertEqual(report["recall"]["overall"], {"hits": 1, "total": 1, "rate": 1.0})
        self.assertEqual(report["precision"]["overall"]["total"], 100)
        self.assertIn("仅供参考", report["precision_coverage"]["ui"]["note"])
        self.assertIn("无可抽位置", report["precision_coverage"]["choice"]["note"])
        with copy.open("rb") as stream:
            self.assertEqual(hashlib.file_digest(stream, "sha256").hexdigest(), before)
