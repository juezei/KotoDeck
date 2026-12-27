"""D3 抽验采用从原脚本标注的分母，重放须绑定相同证据。"""
import json
import tempfile
import unittest
from pathlib import Path

from scripts.audit_kirikiri import read, replay, sample, snapshot, source_windows


class KirikiriAuditTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.game = self.root / "game"
        data = self.game / "data"
        data.mkdir(parents=True)
        (data / "story.ks").write_text(
            "*intro\nHi[l]Hi[p]\n[link target=*go]Go[endlink]\n; comments stay in the source\n",
            encoding="utf-8",
        )
        (data / "menu.ks").write_text('[button hint="Back"]\n', encoding="utf-8")
        (self.game / "ManualTransFile.json").write_text('{"Hi":"Hi", "Extra":"Extra"}', encoding="utf-8")
        self.out = self.root / "audit"
        self.windows = ["opening:story.ks:1-4", "ui:menu.ks:1-1"]

    def review(self):
        review = read(self.out / "review.json")
        review["reviewer"] = "AI"
        review["targets"] = [
            {"region": "opening", "line": 2, "part": i, "type": "narration", "text": "Hi"}
            for i in range(1, 4)
        ] + [{"region": "ui", "line": 1, "part": 1, "type": "ui", "text": "Back"}]
        review["precision"] = dict.fromkeys(review["precision"], "correct")
        review["coverage_notes"] = dict.fromkeys(review["coverage_notes"], "fixture")
        return review

    def save_review(self, review):
        (self.out / "review.json").write_text(json.dumps(review), encoding="utf-8")

    def test_denominators_duplicate_positions_and_dictionary_counts(self):
        sample(self.game, self.out, self.windows, "D3", "auto")
        self.save_review(self.review())
        report = replay(self.game, self.out)
        self.assertEqual(report["recall"]["overall"], {"hits": 3, "total": 4, "rate": 0.75})
        self.assertEqual(report["recall"]["ui"]["hits"], 1)
        self.assertIsNone(report["recall"]["choice"]["rate"])
        self.assertEqual(report["precision"]["overall"]["total"], 4)
        self.assertEqual(report["precision"]["ui"]["total"], 1)
        self.assertTrue(report["recall_below_100"] and report["precision_below_100"])
        self.assertEqual(report["regions_without_targets"], ["middle", "branch"])
        self.assertEqual(report["summary"]["duplicates"], 1)
        self.assertEqual(report["summary"]["dictionary_keys"], 2)
        self.assertEqual(report["summary"]["dictionary_only"], 1)
        self.assertEqual(report["summary"]["decoded"], 2)

    def test_replay_rejects_mismatched_review_and_source_changes(self):
        sample(self.game, self.out, self.windows, "D3", "auto")
        review = self.review()
        del review["precision"][next(iter(review["precision"]))]
        self.save_review(review)
        with self.assertRaisesRegex(ValueError, "逐项判定"):
            replay(self.game, self.out)
        (self.game / "data" / "story.ks").write_text("*intro\nHi[l]Hi[p]\n[link]Go[endlink]\n; edited", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "已变化"):
            replay(self.game, self.out)

    def test_fixed_precision_sample_and_read_only_source_windows(self):
        path = self.game / "data" / "long.ks"
        path.write_text("*a\n" + "Same[p]\n" * 120, encoding="utf-8")
        a, rows = snapshot(self.game, self.windows, "seed", "auto")
        b, _ = snapshot(self.game, [], "seed", "auto")
        self.assertEqual(a["precision"], b["precision"])
        self.assertEqual(len(rows), 124)
        self.assertEqual(len({row["id"] for row in a["precision"]}), 100)
        self.assertIn("hint", a["source"]["ui"]["lines"]["1"])
        with self.assertRaisesRegex(ValueError, "游戏目录外"):
            sample(self.game, self.game / "audit", self.windows, "seed", "auto")
        self.assertFalse((self.game / "audit").exists())
        with self.assertRaisesRegex(ValueError, "重叠"):
            source_windows({"a": ["x", "y"]}, ["opening:a:1-1", "middle:a:1-2"])
