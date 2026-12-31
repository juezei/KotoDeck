"""Offline regressions against the external W3 example from WOLF RPG Editor 3.739."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from adapters.wolf.adapter import WolfAdapter
from adapters.wolf.binary_reader import extract_wolf_event_entries, maybe_decompress_wolf_binary
from core.cache_store import compute_context_hash
from core.library.project import Project
from server.workbench_queries import get_scene_entries, list_project_scenes


SAMPLE = Path(os.environ.get("TEMP", "")) / "wolf_official_sample/extracted_full/WOLF_RPG_Editor3"
MAP = "Data/MapData/SampleMapA.mps"
COMMON = "Data/BasicData/CommonEvent.dat"


@unittest.skipUnless((SAMPLE / MAP).is_file(), "需要 WOLF 3.739 官方示例 SampleMapA.mps")
class WolfEventTests(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.game = tmp / "game"
        self.project = Project("wolf_events", projects_dir=str(tmp / "projects"))
        self.project.save_meta(engine="wolf", game_dir=str(self.game))
        self.raw = (SAMPLE / MAP).read_bytes()

    def write_copy(self, rel, data):
        path = self.game / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def extract(self):
        result = WolfAdapter().extract(self.project, str(self.game))
        scenes = json.loads(Path(self.project.contexts_path).read_text(encoding="utf-8"))["scenes"]
        self.assertEqual(result["scenes"], len({scene["scene_id"] for scene in scenes}))
        return result, scenes

    def test_map_zero_choice_and_speaker_changes_in_one_event(self):
        self.write_copy(MAP, self.raw)
        self.write_copy("Data/MapData/Empty.mps", b"")
        result, scenes = self.extract()
        self.assertEqual((result["scenes"], result["source_counts"]["map"]), (24, 185))
        self.assertIn("其中 1 个未解析出对白或选项", result["reason"])
        self.assertEqual(result["coverage_summary"]["gaps"], [])
        first, second = scenes[:2]
        self.assertEqual((first["scene_id"], first["event_name"], first["page"]),
                         (MAP + "::ev0_p0", "夕一（ゆういち）", 0))
        rows = first["entries"]
        self.assertEqual(len(rows), 8)
        self.assertIn("何か食べ", rows[1]["text"])
        self.assertEqual(rows[1]["speaker_id"], "name:夕一")
        self.assertEqual(rows[1]["dialogue_text"], rows[1]["text"].split("\n", 1)[1])
        self.assertEqual(rows[-1]["speaker_id"], "name:ウルファール")
        self.assertIsNone(rows[5]["speaker_id"])
        self.assertEqual(second["event_name"], "宿屋の人")
        self.assertIsNone(second["entries"][0]["speaker_id"])
        for parameter, entry in enumerate(rows[2:4]):
            self.assertIsNone(entry["speaker_id"])
            src = entry["source"]
            self.assertEqual((src["event_id"], src["page"], src["command"], src["parameter"]),
                             (0, 0, 102, parameter))
            self.assertEqual((src["node"], src["indent"], src["command_index"], src["text_command"]),
                             (15082, 1, 8, 3))

    def test_workbench_speaker_lookup_and_legacy_context_at_boundary(self):
        self.write_copy(MAP, self.raw)
        _, scenes = self.extract()
        result = list_project_scenes(self.project, speaker_id="name:夕一")
        first = result["scenes"][0]
        self.assertEqual((first["event_id"], first["page"], first["event_name"]), (0, 0, "夕一（ゆういち）"))
        options = get_scene_entries(self.project, 0, kind='choice', reading=True)["items"]
        self.assertEqual({row['display_group'] for row in options}, {'choice:15082'})
        self.assertEqual([s["id"] for s in result["scenes"]], [MAP + "::ev0_p0", MAP + "::ev13_p0"])
        items = get_scene_entries(self.project, 0, actor_scenes=True, speaker_id="name:P・G・エディ")["items"]
        self.assertEqual(len(items), 5)
        self.assertEqual({row["speaker_raw"] for row in items}, {"P・G・エディ", "P･G･エディ"})
        rows = scenes[0]["entries"]
        following = scenes[1]["entries"][0]["text"]
        old_hash = compute_context_hash(rows[-1]["text"], speaker="未知人物", scene_id=MAP,
                                        prev_src=rows[-2]["text"], next_src=following, engine="wolf")
        last = get_scene_entries(self.project, 0)["items"][-1]
        self.assertEqual((last["context_hash"], last["next_src"]), (old_hash, ""))

    def test_real_second_page_and_sparse_event_id(self):
        # W3 event 12 (宝箱) has a message on page 0 and an empty page 1.
        # Swap its two complete page records in memory and change only the ID.
        data, compressed = maybe_decompress_wolf_binary(self.raw, is_map=True)
        self.assertTrue(compressed)
        self.assertEqual(data[30536:30545], b"\x6f\x39\x30\0\0\x0c\0\0\0")
        self.assertEqual((data[30572], data[31076], data[31158]), (0x79, 0x79, 0x70))
        modified = (data[:30541] + (91).to_bytes(4, "little") + data[30545:30572]
                    + data[31076:31158] + data[30572:31076] + data[31158:])
        rel = "Data/MapData/Map017.mps"
        self.write_copy(rel, modified)
        result, scenes = self.extract()
        self.assertEqual(result["source_counts"]["map"], 185)
        chest, = [s for s in scenes if s["event_name"] == "宝箱"]
        self.assertNotIn("map_id", chest)
        self.assertEqual((chest["scene_id"], chest["page"]), (rel + "::ev91_p1", 1))
        self.assertIn("第 2 页", chest["label"])
        entry, = chest["entries"]
        self.assertIn("ダンジョンのカギ", entry["text"])
        self.assertEqual((entry["source"]["event_id"], entry["source"]["page"]), (91, 1))

    def test_duplicate_id_and_truncated_map_discard_unverified_owners(self):
        data, _ = maybe_decompress_wolf_binary(self.raw, is_map=True)
        duplicate = data[:16108] + bytes(4) + data[16112:]  # event 1 reuses ID 0
        for damaged in (duplicate, data[:-1]):
            entries = extract_wolf_event_entries(damaged, MAP, max_entries=3)
            self.assertEqual(len(entries), 3)
            self.assertTrue(all(row["source"]["event_id"] is None for row in entries))
        self.write_copy(MAP, duplicate)
        result, scenes = self.extract()
        self.assertEqual(len(scenes), 1)
        gap, = result["coverage_summary"]["gaps"]
        self.assertEqual((gap["kind"], gap["count"]), ("unknown_event_page", 185))

    @unittest.skipUnless((SAMPLE / COMMON).is_file(), "需要 W3 官方示例 CommonEvent.dat")
    def test_common_event_ids_have_no_page_or_implicit_speaker(self):
        self.write_copy(COMMON, (SAMPLE / COMMON).read_bytes())
        result, scenes = self.extract()
        self.assertEqual((result["scenes"], result["source_counts"]["common_event"]), (35, 63))
        self.assertEqual(result["coverage_summary"]["gaps"], [])
        self.assertEqual(scenes[0]["event_id"], 0)
        self.assertIsNone(scenes[0]["entries"][0]["speaker_id"])
        talk, = [s for s in scenes if s["event_id"] == 212]
        summary, = list_project_scenes(self.project, q="相談コマンド")["scenes"]
        self.assertEqual((summary["event_id"], summary["page"]), (212, None))
        self.assertEqual((talk["scene_id"], talk["event_name"]), (COMMON + "::ce212", "相談コマンド"))
        for row in talk["entries"]:
            self.assertIsNone(row["source"]["page"])
            self.assertEqual((row["source"]["event_id"], row["speaker_id"]), (212, "name:ウルファール"))
