"""Ren'Py .rpyc / .rpa 安全反序列化与提取单元测试（覆盖 Pickle v5、defaultdict、Revertable 容器与 PyExpr）。"""
from collections import OrderedDict, defaultdict
import os
import pickle
import struct
import tempfile
import types
import unittest
import zlib

from adapters.renpy.rpyc_reader import _unpickle_rpyc_stmts, extract_from_rpyc_and_rpa


def _build_rpc2_bytes(payload_obj, *, protocol: int = 5) -> bytes:
    """将对象按 Ren'Py RPC2 容器格式封装。"""
    compressed = zlib.compress(pickle.dumps(payload_obj, protocol=protocol))
    header = b"RENPY RPC2"
    # slot 1 starts after 10-byte magic + 24-byte slot table (slot 1 + terminator slot 0)
    start = len(header) + 24
    table = struct.pack("<III", 1, start, len(compressed)) + struct.pack("<III", 0, 0, 0)
    return header + table + compressed


def _write_rpa3(path: str, members: dict[str, bytes], *, key: int = 0x42424242) -> None:
    """写出标准 RPA-3.0 归档。"""
    header_placeholder = b"RPA-3.0 0000000000000000 00000000\n"
    index = {}
    with open(path, "wb") as f:
        f.write(header_placeholder)
        for rel, data in members.items():
            off = f.tell()
            f.write(data)
            index[rel] = [(off ^ key, len(data) ^ key, b"")]
        idx_off = f.tell()
        f.write(zlib.compress(pickle.dumps(index, protocol=2)))
        f.seek(0)
        f.write(f"RPA-3.0 {idx_off:016x} {key:08x}\n".encode("ascii"))


def _make_fake_renpy_pickle_bytes() -> bytes:
    """使用临时伪造模块构造真实 Ren'Py 8.x 风格的 .rpyc 字节（含 defaultdict/Revertable/PyExpr）。"""
    import sys

    mod_rev = types.ModuleType("renpy.revertable")
    mod_ast = types.ModuleType("renpy.ast")

    class RevertableDict(dict):
        pass

    class RevertableList(list):
        pass

    class RevertableSet(set):
        pass

    class PyExpr(str):
        def __new__(cls, s, filename="", linenumber=0):
            return str.__new__(cls, s)

        def __reduce__(self):
            return (PyExpr, (str(self), "script.rpy", 12))

    class PyCode:
        def __init__(self, source):
            self.source = source

    class Define:
        def __init__(self, varname, source, linenumber=1):
            self.varname = varname
            self.code = PyCode(source)
            self.linenumber = linenumber

    class Say:
        def __init__(self, who, what, linenumber=10):
            self.who = who
            self.what = what
            self.linenumber = linenumber
            self.arguments = RevertableDict({"voice": "v01.ogg"})
            self.tags = RevertableSet({"happy"})

    class Menu:
        def __init__(self, items, linenumber=15):
            self.items = RevertableList(items)
            self.linenumber = linenumber

    class SLDisplayable:
        def __init__(self, positional, linenumber=20):
            self.positional = positional
            self.children = []
            self.linenumber = linenumber

    class Label:
        def __init__(self, name, block, linenumber=5):
            self.name = name
            self.block = block
            self.linenumber = linenumber

    for name, cls in (
        ("RevertableDict", RevertableDict),
        ("RevertableList", RevertableList),
        ("RevertableSet", RevertableSet),
    ):
        cls.__module__ = "renpy.revertable"
        cls.__qualname__ = name
        setattr(mod_rev, name, cls)

    for name, cls in (
        ("PyExpr", PyExpr),
        ("PyCode", PyCode),
        ("Define", Define),
        ("Say", Say),
        ("Menu", Menu),
        ("SLDisplayable", SLDisplayable),
        ("Label", Label),
    ):
        cls.__module__ = "renpy.ast"
        cls.__qualname__ = name
        setattr(mod_ast, name, cls)

    saved = {k: sys.modules.get(k) for k in ("renpy", "renpy.revertable", "renpy.ast")}
    mod_root = types.ModuleType("renpy")
    mod_root.revertable = mod_rev
    mod_root.ast = mod_ast
    sys.modules["renpy"] = mod_root
    sys.modules["renpy.revertable"] = mod_rev
    sys.modules["renpy.ast"] = mod_ast
    try:
        meta = {
            "version": 5003000,
            "key": "abc",
            "index": defaultdict(list, {"ch1": ["a", "b"]}),
            "ordered": OrderedDict([("first", 1), ("second", 2)]),
        }
        stmts = [
            Define("e", 'Character("Eileen")', linenumber=2),
            Define("alias", "e", linenumber=3),
            Define("alternate", "alias", linenumber=4),
            Label(
                "start",
                [
                    Say("alternate", "Good morning, welcome to Scarlet Law.", linenumber=10),
                    Menu([("Go to the rooftop", "True", [Say("e", "The wind feels great!", linenumber=18)])], linenumber=15),
                    SLDisplayable([PyExpr('"Save Progress"', "script.rpy", 20)], linenumber=20),
                ],
                linenumber=5,
            ),
        ]
        return _build_rpc2_bytes((meta, stmts), protocol=5)
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


class TestRpycReader(unittest.TestCase):
    def test_unpickle_renpy8_pickle5_defaultdict_revertable_and_pyexpr(self):
        raw_rpyc = _make_fake_renpy_pickle_bytes()
        stmts = _unpickle_rpyc_stmts(raw_rpyc)
        self.assertEqual(len(stmts), 4)

        with tempfile.TemporaryDirectory() as tmp:
            rpa_path = os.path.join(tmp, "archive.rpa")
            _write_rpa3(rpa_path, {"01_intro.rpyc": raw_rpyc})
            res = extract_from_rpyc_and_rpa(tmp)

        self.assertEqual(res["rpyc_files"], 1)
        self.assertEqual(len(res["glossary"]), 1)
        self.assertEqual(res["glossary"][0]["name"], "Eileen")
        self.assertEqual(res["glossary"][0]["aliases"], ["alias", "alternate"])
        self.assertEqual(res["contexts"]["scenes"][0]["entries"][0]["speaker"], "Eileen")

        all_texts = [e["text"] for s in res["contexts"]["scenes"] for e in s["entries"]]
        self.assertIn("Good morning, welcome to Scarlet Law.", all_texts)
        self.assertIn("Go to the rooftop", all_texts)
        self.assertIn("The wind feels great!", all_texts)

        ui_texts = [u["text"] for u in res["ui"]["items"]]
        self.assertIn("Save Progress", ui_texts)

    def test_safe_unpickler_does_not_execute_os_system(self):
        class _Evil:
            def __reduce__(self):
                return (os.system, ("echo SHOULD_NOT_RUN",))

        raw_rpyc = _build_rpc2_bytes(({}, [_Evil()]), protocol=5)
        stmts = _unpickle_rpyc_stmts(raw_rpyc)
        self.assertEqual(len(stmts), 1)
        self.assertEqual(getattr(stmts[0], "_renpy_type", ""), "nt.system" if os.name == "nt" else "posix.system")


if __name__ == "__main__":
    unittest.main()
