"""Regressions in the independent official-text comparison workflow."""
import tempfile
import unittest
from pathlib import Path

from comparison_api import ComparisonAPI
from reference import check_reference, make_reference, normalize_rows
from score import compare, delta


REPO = Path(__file__).resolve().parents[3]


def _case(root):
    return dict(id="fixture", title="Fixture", edition="1", source="official", mode="original",
                scope="reference_subset", scope_note="sample table", provenance="fixture data", reader="test",
                engine="unity", game_dir=str(root), watch=["*.json"])


def _reference(rows):
    return dict(schema=1, case=_case(Path("fixture")), fingerprint={}, rows=rows)


def _observed(entries, **fields):
    return dict(engine="unity", project={}, entries=entries, **fields)


class OfficialComparisonTests(unittest.TestCase):
    def test_renpy_compiled_address_only_when_source_file_is_absent(self):
        reference = _reference([dict(position="line", src="Hi", dst="", file="s.rpy", api_position=1)])
        observed = _observed([dict(src="Hi", dst="")], positions=[dict(src="Hi", dst="", file="s.rpyc", position=1)])
        observed['engine'] = 'renpy'
        self.assertEqual(compare(reference, observed, {})['counts']['position'], {'match': 1})
        observed['positions'].append(dict(src="Hi", dst="", file="s.rpy", position=2))
        self.assertEqual(compare(reference, observed, {})['counts']['position'], {'missing': 1})

    def test_variant_conflict_and_exact_position_are_separate(self):
        reference = _reference([
            dict(position="row-1", src="Hi", dst="你好", file="story.rpy", api_position="10", kind="dialogue", speaker="A"),
            dict(position="row-2", src="Hi", dst="您好", file="story.rpy", api_position="20", kind="dialogue", speaker="B"),
        ])
        observed = _observed([dict(src="Hi", dst="你好"), dict(src="Other", dst="")], positions=[
            dict(src="Hi", dst="你好", file="story.rpy", position=10, kind="choice", speaker="A"),
            dict(src="Other", dst="", file="story.rpy", position=20),
        ])
        report = compare(reference, observed, {})
        counts = report["counts"]
        self.assertEqual(counts["reference_rows"], 2)
        self.assertEqual(counts["source"], {"match": 1})
        self.assertEqual(counts["dst_unique_source"], {"matching_variant": 1})
        self.assertEqual(counts["dst_reference_row"], {"match": 1, "variant_ambiguous": 1})
        self.assertEqual(counts["position"], {"match": 1, "source_different": 1})
        self.assertEqual(counts["kind"], {"different": 1, "unknown": 1})
        self.assertEqual(counts["speaker"], {"match": 1, "unknown": 1})
        self.assertEqual([row["src"] for row in report["outside_reference"]], ["Other"])

    def test_delta_disambiguates_fixed_and_regressed_and_rejects_new_reference(self):
        rows = [dict(position="one", src="One", dst="一"), dict(position="two", src="Two", dst="二")]
        reference = _reference(rows)
        before = compare(reference, _observed([dict(src="One", dst=""), dict(src="Two", dst="二")]), {})
        after = compare(reference, _observed([dict(src="One", dst="一"), dict(src="Extra", dst="")]), {})
        changes = delta(before, after)
        self.assertEqual(changes["change_counts"], {"fixed": 1, "regressed": 2})
        self.assertEqual(changes["new_outside_reference"], ["Extra"])
        different_reference = _reference([dict(rows[0], dst="壹"), rows[1]])
        different = compare(different_reference, _observed([]), {})
        with self.assertRaisesRegex(ValueError, "different reference"):
            delta(before, different)

    def test_changed_game_bytes_and_duplicate_reference_positions_are_rejected(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch).resolve()
            asset = root / "dialogue.json"
            asset.write_text("abc", encoding="utf-8")
            case = _case(root)
            rows = [dict(position="1", src="Hi", dst="你好")]
            reference = make_reference(case, lambda case, path: (rows, [asset]))
            check_reference(case, reference)
            asset.write_text("def", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "game inputs changed"):
                check_reference(case, reference)
            with self.assertRaisesRegex(ValueError, "duplicate reference position"):
                normalize_rows(rows * 2)

    def test_mtool_mix_is_flagged(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch).resolve()
            (root / "ManualTransFile.json").write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "MTool dictionary"):
                make_reference(_case(root), lambda case, path: ([], []))

    def test_context_override_uses_the_matching_physical_address(self):
        rows = [dict(position="one", src="Same", dst="译文", file="table", api_position=["group", 1])]
        entries = [dict(src="Same", dst="全局")]
        observed = _observed(entries, positions=[
            dict(src="Same", dst="译文", context_dst="译文", file="table", position=["group", 1]),
            dict(src="Same", dst="另一版", context_dst="另一版", file="table", position=["group", 2]),
        ])
        counts = compare(_reference(rows), observed, {})["counts"]
        self.assertEqual(counts["dst_unique_source"], {"different": 1})
        self.assertEqual(counts["dst_reference_row"], {"match": 1})

    def test_real_sidecar_reads_every_entry_and_position_page(self):
        with tempfile.TemporaryDirectory() as scratch:
            game = Path(scratch)
            scripts = game / "game"
            scripts.mkdir()
            source = scripts / "script.rpy"
            lines = ["label start:"] + [f'    "Example line number {index}."' for index in range(231)]
            lines.append(lines[-1])
            original = "\n".join(lines) + "\n"
            source.write_text(original, encoding="utf-8")

            with ComparisonAPI(REPO, 30) as api:
                response = api.extract(game, "renpy")

            self.assertEqual(response["engine"], "renpy")
            self.assertEqual(len(response["entries"]), 231)
            self.assertEqual(len(response["positions"]), 232)
            self.assertEqual(source.read_text(encoding="utf-8"), original)
