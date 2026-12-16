"""Offline prompt versioning, provenance tracking, and quality/cost evaluation tests (F10)."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import core.common as _common
from core.library import project as _project_mod
from core.library.project import Project
from core.translation import translator as _translator
from core.translation.prompt_registry import (
    PROMPT_VERSIONS,
    build_run_provenance,
    compare_eval_runs,
    evaluate_project_quality,
    get_prompt_spec,
)


class TestPromptVersioningAndEval(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.projects_dir = Path(self._tmp.name) / "projects"
        self.projects_dir.mkdir(parents=True, exist_ok=True)
        self._patches = [
            mock.patch.object(_common, "PROJECTS_DIR", str(self.projects_dir)),
            mock.patch.object(_project_mod, "PROJECTS_DIR", str(self.projects_dir)),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        self._tmp.cleanup()

    def _seed_fixed_project(self, pid: str = "eval_sample") -> Project:
        proj = Project(pid)
        proj.save_meta(name="Eval Sample", engine="renpy", source_lang="ja")
        (Path(proj.dir) / "dialogue_contexts.json").write_text(
            json.dumps(
                {
                    "scenes": [
                        {
                            "scene_id": "sc1",
                            "file": "script.rpy",
                            "entries": [
                                {"id": "1", "speaker": "misaki", "text": "美咲が待ってるよ。"},
                                {"id": "2", "speaker": "misaki", "text": "おはよう、[mc]！"},
                                {"id": "3", "speaker": "narrator", "text": "緋色の掟は破られた。"},
                            ],
                        }
                    ]
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (Path(proj.dir) / "ui_texts.json").write_text(json.dumps({"count": 0, "items": []}), encoding="utf-8")
        (Path(proj.dir) / "glossary.json").write_text(
            json.dumps([{"var": "misaki", "name": "美咲", "zh": "美崎"}], ensure_ascii=False),
            encoding="utf-8",
        )
        (Path(proj.dir) / "terms.json").write_text(
            json.dumps({"美咲": "美崎", "緋色の掟": "绯红之律"}, ensure_ascii=False),
            encoding="utf-8",
        )
        return proj

    def test_prompt_versions_and_provenance_recorded_on_translate(self):
        for kind in ("translate", "profiles", "extract_terms", "retranslate", "proofread"):
            self.assertIn(kind, PROMPT_VERSIONS)
            spec = get_prompt_spec(kind)
            self.assertTrue(spec["version"])
            self.assertEqual(len(spec["digest"]), 12)

        proj = self._seed_fixed_project()
        cfg = {
            "engine": "llm",
            "protocol": "openai",
            "api_base": "https://api.example.com/v1",
            "api_key": "sk-test",
            "model": "gpt-4o-mini",
            "temperature": 0.2,
            "batch_size": 20,
        }

        def _fake_llm_usage(_cfg, _msgs):
            raw = json.dumps(
                [
                    {"id": "1", "dst": "美崎在等你呢。"},
                    {"id": "2", "dst": "早上好，[mc]！"},
                    {"id": "3", "dst": "绯红之律已被打破。"},
                ],
                ensure_ascii=False,
            )
            return raw, {"prompt_tokens": 1200, "completion_tokens": 300, "cached_tokens": 400}

        with mock.patch.object(_translator, "call_llm_with_usage", side_effect=_fake_llm_usage):
            res = _translator.translate_project(proj, cfg)

        self.assertEqual(res["translated"], 3)
        prov = res["provenance"]
        self.assertEqual(prov["prompt"]["kind"], "translate")
        self.assertEqual(prov["prompt"]["version"], PROMPT_VERSIONS["translate"]["version"])
        self.assertEqual(prov["model"]["name"], "gpt-4o-mini")
        self.assertEqual(prov["parameters"]["temperature"], 0.2)
        self.assertEqual(prov["glossary_version"]["glossary_count"], 1)
        self.assertEqual(prov["glossary_version"]["terms_count"], 2)

        runs_file = Path(proj.dir) / "prompt_runs.json"
        self.assertTrue(runs_file.is_file())
        runs = json.loads(runs_file.read_text(encoding="utf-8"))
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["metrics"]["usage"]["prompt_tokens"], 1200)

    def test_model_entry_points_record_actual_prompts(self):
        from core.translation import profiler, term_extractor
        from core.runtime import runtime_translator as live
        proj = self._seed_fixed_project()
        cfg = {'model': 'offline', 'protocol': 'ollama', 'google_fallback': False}
        with mock.patch.object(profiler, 'sample_lines', return_value=['a', 'b', 'c']), \
             mock.patch.object(profiler, 'call_llm', return_value='{}'), \
             mock.patch.object(term_extractor, 'call_llm', return_value='{}'):
            profiler.build_profiles(proj, cfg)
            term_extractor.extract_terms(proj, cfg)
        llm = mock.Mock(return_value='[{"id":"0","dst":"\u4f60\u597d"}]')
        live.translate_runtime_texts(proj, ['Hello there!'], cfg, _call_llm=llm)
        for kind in ('retranslate', 'proofread'):
            live.retranslate_single_line(proj, 'Hello there!', dict(cfg, prompt_kind=kind), _call_llm=llm)
        records = json.loads((Path(proj.dir) / 'prompt_runs.json').read_text(encoding='utf-8'))
        self.assertEqual([r['prompt']['kind'] for r in records],
                         ['profiles', 'extract_terms', 'runtime', 'retranslate', 'proofread'])
        for record, call in zip(records[2:], llm.call_args_list, strict=True):
            self.assertEqual(record['prompt'], get_prompt_spec(record['prompt']['kind'], call.args[1][0]['content']))
        self.assertNotIn('Hello there!', json.dumps(records))

    def test_fixed_sample_comparison_names_tokens_rework_and_cost(self):
        proj = self._seed_fixed_project("eval_compare")

        # Baseline run: wrong character name '美咲' instead of '美崎' and wrong term
        proj.update_cache(
            {
                "美咲が待ってるよ。": "美咲在等你呢。",
                "おはよう、[mc]！": "早上好，[mc]！",
                "緋色の掟は破られた。": "红色规矩被打破了。",
            },
            source="llm",
            status="auto",
        )
        base_prov = build_run_provenance(proj, {"engine": "llm", "model": "model-a", "temperature": 0.5}, source_lang="ja")
        base_cache = proj.load_cache()
        base_eval = evaluate_project_quality(
            proj,
            usage={"prompt_tokens": 2000, "completion_tokens": 500, "cached_tokens": 0},
            provenance=base_prov,
        )
        self.assertEqual(base_eval["name_consistency_issues"], 2)
        self.assertEqual(base_eval["token_issues"], 0)

        # Candidate run: fixes both character name and term, 2 of 3 lines changed (66.67% changed)
        proj.update_cache(
            {
                "美咲が待ってるよ。": "美崎在等你呢。",
                "おはよう、[mc]！": "早上好，[mc]！",
                "緋色の掟は破られた。": "绯红之律被打破了。",
            },
            source="llm",
            status="auto",
        )
        cand_prov = build_run_provenance(proj, {"engine": "llm", "model": "model-b", "temperature": 0.2}, source_lang="ja")
        cand_eval = evaluate_project_quality(
            proj,
            baseline_cache=base_cache,
            usage={"prompt_tokens": 1500, "completion_tokens": 400, "cached_tokens": 500},
            provenance=cand_prov,
        )
        self.assertEqual(cand_eval["name_consistency_issues"], 0)
        self.assertEqual(cand_eval["token_preservation_pct"], 100.0)
        self.assertEqual(cand_eval["change_count"], 2)
        self.assertIsNone(cand_eval['rework_rate_pct'])
        reviewed = dict(proj.load_cache())
        reviewed[next(iter(reviewed))] = 'manual edit'
        manual = evaluate_project_quality(proj, reviewed_cache=reviewed)
        self.assertEqual(manual['rework_count'], 1)
        self.assertAlmostEqual(manual['rework_rate_pct'], 33.33)
        self.assertAlmostEqual(cand_eval["change_rate_pct"], 66.67, places=2)

        delta = compare_eval_runs(base_eval, cand_eval)
        self.assertGreater(delta["score_delta"], 0)
        self.assertEqual(delta["name_issues_delta"], -2)
        self.assertEqual(delta["token_issues_delta"], 0)
        self.assertLess(delta["cost_delta_usd"], 0)


if __name__ == "__main__":
    unittest.main()
