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
                "@currency_unit": _m_str("G"),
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
            self.assertIn("G", ui_texts)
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
            self.assertIsNone(audit["missed_count"])
            self.assertEqual(len(audit["failed_files"]), 1)

    def test_extract_from_encrypted_rgss3a_v3(self):
        import struct

        def _xor_payload(raw: bytes, key: int) -> bytes:
            out = bytearray(len(raw))
            k = key & 0xFFFFFFFF
            pos = 0
            while pos + 4 <= len(raw):
                v = struct.unpack_from("<I", raw, pos)[0] ^ k
                struct.pack_into("<I", out, pos, v)
                k = (k * 7 + 3) & 0xFFFFFFFF
                pos += 4
            if pos < len(raw):
                kb = struct.pack("<I", k)
                for i in range(len(raw) - pos):
                    out[pos + i] = raw[pos + i] ^ kb[i]
            return bytes(out)

        def _pack_rgss3a(files: list[tuple[str, bytes]], seed: int = 0x12345678) -> bytes:
            key = (seed * 9 + 3) & 0xFFFFFFFF
            kb = struct.pack("<I", key)
            # 计算头部长度：8 magic + 4 seed + 每条目 (16 + name_len) + 16 终止项
            hdr_len = 12 + sum(16 + len(p.encode("utf-8")) for p, _ in files) + 16
            offset = hdr_len
            hdr_parts = [b"RGSSAD\x00\x03", struct.pack("<I", seed)]
            payloads = []
            for idx, (rel, raw) in enumerate(files, 1):
                nb = rel.encode("utf-8")
                ekey = (0x55AA0000 + idx) & 0xFFFFFFFF
                hdr_parts.append(struct.pack(
                    "<4I",
                    offset ^ key,
                    len(raw) ^ key,
                    ekey ^ key,
                    len(nb) ^ key,
                ))
                hdr_parts.append(bytes(b ^ kb[i & 3] for i, b in enumerate(nb)))
                payloads.append(_xor_payload(raw, ekey))
                offset += len(raw)
            hdr_parts.append(struct.pack("<4I", 0 ^ key, 0 ^ key, 0 ^ key, 0 ^ key))
            return b"".join(hdr_parts) + b"".join(payloads)

        with tempfile.TemporaryDirectory() as td:
            gdir = os.path.join(td, "game")
            pdir = os.path.join(td, "proj")
            os.makedirs(gdir)
            os.makedirs(pdir)

            sys_bytes = _m_dump(_m_obj("RPG::System", {"@game_title": _m_str("Sealed Kingdom")}))
            cmd_401 = _m_obj("RPG::EventCommand", {"@code": b"i" + _m_long(401), "@parameters": _m_arr([_m_str("Welcome from rgss3a!")])})
            page = _m_obj("RPG::Event::Page", {"@list": _m_arr([cmd_401])})
            ev = _m_obj("RPG::Event", {"@pages": _m_arr([page])})
            mp_bytes = _m_dump(_m_obj("RPG::Map", {
                "@display_name": _m_str("Hidden Town"),
                "@events": b"{" + _m_long(1) + b"i" + _m_long(1) + ev,
            }))
            arch_bytes = _pack_rgss3a([
                ("Data\\System.rvdata2", sys_bytes),
                ("Data\\Map001.rvdata2", mp_bytes),
            ])
            with open(os.path.join(gdir, "Game.rgss3a"), "wb") as f:
                f.write(arch_bytes)

            ad = detect_adapter(gdir)
            self.assertIsInstance(ad, RPGMakerRGSSAdapter)
            proj = _FakeProj(pdir)
            res = ad.extract(proj, gdir)
            self.assertEqual(res["failed_count"], 0)
            self.assertTrue(res["from_archive"])
            self.assertEqual(res["scenes"], 1)
            self.assertEqual(os.listdir(gdir), ["Game.rgss3a"])

            with open(proj.ui_path, "r", encoding="utf-8") as f:
                ui_texts = {it["text"] for it in json.load(f)["items"]}
            self.assertIn("Sealed Kingdom", ui_texts)
            self.assertIn("Hidden Town", ui_texts)

            with open(proj.contexts_path, "r", encoding="utf-8") as f:
                ev_texts = {e["text"] for s in json.load(f)["scenes"] for e in s["entries"]}
            self.assertIn("Welcome from rgss3a!", ev_texts)

    def test_extract_from_encrypted_rgssad_v1(self):
        import struct

        def _pack_rgssad(files: list[tuple[str, bytes]]) -> bytes:
            out = bytearray(b"RGSSAD\x00\x01")
            key = 0xDEADCAFE
            for rel, raw in files:
                nb = rel.encode("utf-8")
                out += struct.pack("<I", len(nb) ^ key)
                key = (key * 7 + 3) & 0xFFFFFFFF
                for b in nb:
                    out.append(b ^ (key & 0xFF))
                    key = (key * 7 + 3) & 0xFFFFFFFF
                out += struct.pack("<I", len(raw) ^ key)
                key = (key * 7 + 3) & 0xFFFFFFFF
                dk = key
                pos = 0
                while pos + 4 <= len(raw):
                    out += struct.pack("<I", struct.unpack_from("<I", raw, pos)[0] ^ dk)
                    dk = (dk * 7 + 3) & 0xFFFFFFFF
                    pos += 4
                if pos < len(raw):
                    kb = struct.pack("<I", dk)
                    for i in range(len(raw) - pos):
                        out.append(raw[pos + i] ^ kb[i])
            return bytes(out)

        with tempfile.TemporaryDirectory() as td:
            gdir = os.path.join(td, "game")
            pdir = os.path.join(td, "proj")
            os.makedirs(gdir)
            os.makedirs(pdir)

            sys_bytes = _m_dump(_m_obj("RPG::System", {"@game_title": _m_str("Classic XP")}))
            with open(os.path.join(gdir, "Game.rgssad"), "wb") as f:
                f.write(_pack_rgssad([("Data\\System.rxdata", sys_bytes)]))

            proj = _FakeProj(pdir)
            res = RPGMakerRGSSAdapter().extract(proj, gdir)
            self.assertEqual(res["failed_count"], 0)
            self.assertTrue(res["from_archive"])
            with open(proj.ui_path, "r", encoding="utf-8") as f:
                ui_texts = {it["text"] for it in json.load(f)["items"]}
            self.assertIn("Classic XP", ui_texts)


if __name__ == "__main__":
    unittest.main()
