"""Read-only engine detection checks against locally available real game samples."""
import os
import unittest
from pathlib import Path

from adapters import detect_adapter

SAMPLES = {
    "renpy-butterfly-soup": "renpy",
    "renpy-old-digital": "renpy",
    "renpy8-charlies-trial": "renpy",
    "rpgmv-3dcube": "rpgmaker",
    "rpgmz-nothing": "rpgmaker",
    "rpgvx-witchhouse": "rpgmaker_rgss",
    "tyrano-christmas-eve": "tyrano",
    "tyrano-sky-above": "tyrano",
    "unity-il2cpp-untrust-us": "unity",
    "unity-mono-karlson": "unity",
    "godot-pong": "godot",
    "godot4-survivor-wuxia": "godot",
    "wolf-madfather": "wolf",
    "kirikiri-true-remembrance": "kirikiri",
    "nscripter-maysky": "nscripter",
}

class RealGameSampleDetection(unittest.TestCase):
    def test_real_sample_engine_detection_is_read_only(self):
        root_value = os.environ.get("KOTODECK_REAL_SAMPLES")
        root = Path(root_value) if root_value else next(Path("D:/download").glob("KotoDeck*"), Path("D:/download/KotoDeckTests"))
        if not root.is_dir():
            self.skipTest(f"real sample directory is unavailable: {root}")
        for name, expected in SAMPLES.items():
            with self.subTest(sample=name):
                path = root / name
                self.assertTrue(path.is_dir(), f"missing real sample: {path}")
                candidates = [path]
                for _ in range(3):
                    candidates.extend(child for parent in candidates[-200:] for child in parent.iterdir() if child.is_dir())
                    if len(candidates) > 2000:
                        break
                detected = [(candidate, detect_adapter(str(candidate))) for candidate in candidates]
                matched = [(candidate, adapter) for candidate, adapter in detected if adapter and adapter.name == expected]
                self.assertTrue(matched, f"no {expected} adapter detected below {path}")
