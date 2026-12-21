"""RPG Maker XP/VX/VX Ace（RGSS）适配器单测：detect、Marshal v4.8 离线提取与加密归档审计兜底。"""
import json
import os
import tempfile
import unittest

from adapters import detect_adapter
from adapters.rpgmaker_rgss.adapter import RPGMakerRGSSAdapter


def _m_long(n: int) -> bytes:
    if n == 0:
        return b"\x00"
    if 0 < n < 123:
        return bytes([n + 5])
    if -123 < n < 0:
        return bytes([(n - 5) & 0xFF])
    if n > 0:
        byte_len = (n.bit_length() + 7) // 8
        return bytes([byte_len]) + n.to_bytes(byte_len, "little", signed=False)
    raise NotImplementedError


def _m_sym(s: str) -> bytes:
    raw = s.encode("utf-8")
    return b":" + _m_long(len(raw)) + raw


def _m_str(s: str) -> bytes:
    raw = s.encode("utf-8")
    return b'I"' + _m_long(len(raw)) + raw + _m_long(1) + _m_sym("E") + b"T"


def _m_arr(items: list[bytes]) -> bytes:
    return b"[" + _m_long(len(items)) + b"".join(items)


def _m_obj(cname: str, ivars: dict[str, bytes]) -> bytes:
    out = b"o" + _m_sym(cname) + _m_long(len(ivars))
    for k, v in ivars.items():
        out += _m_sym(k) + v
    return out


def _m_dump(body: bytes) -> bytes:
    return b"\x04\x08" + body


class _FakeProj:
    def __init__(self, root: str):
        self.dir = root
        self.glossary_path = os.path.join(root, "glossary.json")
        self.contexts_path = os.path.join(root, "contexts.json")
        self.ui_path = os.path.join(root, "ui.json")
        self.audit_path = os.path.join(root, "audit.json")


class TestRPGMakerRGSSAdapter(unittest.TestCase):
    def test_detect_and_extract_rvdata2(self):
        with tempfile.TemporaryDirectory() as td:
            gdir = os.path.join(td, "game")
            pdir = os.path.join(td, "proj")
            data_dir = os.path.join(gdir, "Data")
            os.makedirs(data_dir)
            os.makedirs(pdir)

            sys_obj = _m_obj("RPG::System", {
                "@game_title": _m_str("Dragon Trial"),
                "@elements": _m_arr([b"0", _m_str("Fire"), _m_str("Ice")]),
            })
            with open(os.path.join(data_dir, "System.rvdata2"), "wb") as f:
                f.write(_m_dump(sys_obj))

            cmd_101 = _m_obj("RPG::EventCommand", {"@code": b"i" + _m_long(101), "@parameters": _m_arr([_m_str(""), b"i\x00"])})
            cmd_401 = _m_obj("RPG::EventCommand", {"@code": b"i" + _m_long(401), "@parameters": _m_arr([_m_str("Hello hero!")])})
            cmd_102 = _m_obj("RPG::EventCommand", {"@code": b"i" + _m_long(102), "@parameters": _m_arr([_m_arr([_m_str("Yes"), _m_str("No")])])})
            page = _m_obj("RPG::Event::Page", {"@list": _m_arr([cmd_101, cmd_401, cmd_102])})
            ev = _m_obj("RPG::Event", {"@pages": _m_arr([page])})
            mp = _m_obj("RPG::Map", {
                "@display_name": _m_str("Ancient Village"),
                "@events": b"{" + _m_long(1) + b"i" + _m_long(1) + ev,
            })
            with open(os.path.join(data_dir, "Map001.rvdata2"), "wb") as f:
                f.write(_m_dump(mp))

            ad = detect_adapter(gdir)
            self.assertIsInstance(ad, RPGMakerRGSSAdapter)

            proj = _FakeProj(pdir)
            res = ad.extract(proj, gdir)
            self.assertEqual(res["failed_count"], 0)
            self.assertEqual(res["scenes"], 1)

            with open(proj.ui_path, "r", encoding="utf-8") as f:
                ui_texts = {it["text"] for it in json.load(f)["items"]}
            self.assertIn("Dragon Trial", ui_texts)
            self.assertIn("Ancient Village", ui_texts)
            self.assertIn("Fire", ui_texts)

            with open(proj.contexts_path, "r", encoding="utf-8") as f:
                ev_texts = {e["text"] for s in json.load(f)["scenes"] for e in s["entries"]}
            self.assertIn("Hello hero!", ev_texts)
            self.assertIn("Yes", ev_texts)
            self.assertIn("No", ev_texts)

    def test_encrypted_archive_only_records_audit(self):
        with tempfile.TemporaryDirectory() as td:
            gdir = os.path.join(td, "game")
            pdir = os.path.join(td, "proj")
            os.makedirs(gdir)
            os.makedirs(pdir)
            with open(os.path.join(gdir, "Game.rgss3a"), "wb") as f:
                f.write(b"RGSSAD\x00\x03")

            ad = detect_adapter(gdir)
            self.assertIsInstance(ad, RPGMakerRGSSAdapter)

            proj = _FakeProj(pdir)
            res = ad.extract(proj, gdir)
            self.assertTrue(res["encrypted_only"])
            self.assertEqual(res["failed_count"], 1)
            with open(proj.audit_path, "r", encoding="utf-8") as f:
                audit = json.load(f)
            self.assertEqual(audit["missed_count"], 1)


if __name__ == "__main__":
    unittest.main()
