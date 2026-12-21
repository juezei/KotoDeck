"""轻量只读 Ruby Marshal v4.8 解析器（零外部依赖，专用于提取 RPG Maker XP/VX/VX Ace 数据文本）。"""
from __future__ import annotations

import io
from typing import Any


class RubyObject:
    """Ruby 对象占位容器：仅保留类名与实例变量字典，绝不执行任意代码。"""

    def __init__(self, class_name: str, ivars: dict[str, Any] | None = None):
        self.class_name = class_name
        self.ivars: dict[str, Any] = ivars or {}

    def get(self, name: str, default: Any = None) -> Any:
        return self.ivars.get(name, default)


class RubyUserDef:
    """Ruby _dump/_load 用户定义二进制对象占位（如 Table/Color/Tone）。"""

    def __init__(self, class_name: str, raw: bytes):
        self.class_name = class_name
        self.raw = raw


class _MarshalReader:
    def __init__(self, data: bytes):
        self._buf = io.BytesIO(data)
        self._symbols: list[str] = []
        self._objects: list[Any] = []

    def _byte(self) -> int:
        b = self._buf.read(1)
        if not b:
            raise EOFError("unexpected EOF in Ruby Marshal stream")
        return b[0]

    def _read(self, n: int) -> bytes:
        raw = self._buf.read(n)
        if len(raw) != n:
            raise EOFError(f"expected {n} bytes, got {len(raw)}")
        return raw

    def _read_long(self) -> int:
        c = self._byte()
        if c == 0:
            return 0
        if c >= 128:
            c -= 256
        if 4 < c <= 127:
            return c - 5
        if -128 <= c < -4:
            return c + 5
        if 1 <= c <= 4:
            return int.from_bytes(self._read(c), "little", signed=False)
        n = -c
        raw = self._read(n)
        val = int.from_bytes(raw, "little", signed=False)
        return val - (1 << (8 * n))

    def _read_bytes(self) -> bytes:
        length = self._read_long()
        return self._read(length) if length > 0 else b""

    def _read_symbol(self) -> str:
        t = self._byte()
        if t == ord(":"):
            sym = self._read_bytes().decode("utf-8", errors="replace")
            self._symbols.append(sym)
            return sym
        if t == ord(";"):
            idx = self._read_long()
            return self._symbols[idx]
        raise ValueError(f"expected symbol tag, got {chr(t)!r}")

    def _decode_str(self, raw: bytes, ivars: dict[str, Any] | None = None) -> str:
        enc = "utf-8"
        if ivars:
            e_val = ivars.get("E")
            if e_val is False:
                enc = "cp932"
            elif isinstance(ivars.get("encoding"), bytes):
                enc = ivars["encoding"].decode("ascii", errors="ignore") or "utf-8"
        try:
            return raw.decode(enc)
        except Exception:
            return raw.decode("utf-8", errors="replace")

    def _register(self, obj: Any) -> Any:
        self._objects.append(obj)
        return obj

    def load(self) -> Any:
        major, minor = self._byte(), self._byte()
        if (major, minor) != (4, 8):
            raise ValueError(f"unsupported Ruby Marshal version: {major}.{minor}")
        return self._read_value()

    def _read_value(self) -> Any:
        t = self._byte()
        if t == ord("0"):
            return None
        if t == ord("T"):
            return True
        if t == ord("F"):
            return False
        if t == ord("i"):
            return self._read_long()
        if t == ord(":"):
            sym = self._read_bytes().decode("utf-8", errors="replace")
            self._symbols.append(sym)
            return sym
        if t == ord(";"):
            return self._symbols[self._read_long()]
        if t == ord("@"):
            return self._objects[self._read_long()]
        if t == ord('"'):
            raw = self._read_bytes()
            return self._register(raw)
        if t == ord("I"):
            val = self._read_value()
            count = self._read_long()
            ivars: dict[str, Any] = {}
            for _ in range(count):
                k = self._read_symbol()
                ivars[k] = self._read_value()
            if isinstance(val, bytes):
                return self._decode_str(val, ivars)
            if isinstance(val, RubyObject):
                val.ivars.update(ivars)
            return val
        if t == ord("["):
            n = self._read_long()
            arr: list[Any] = []
            self._register(arr)
            for _ in range(n):
                arr.append(self._read_value())
            return arr
        if t == ord("{"):
            n = self._read_long()
            d: dict[Any, Any] = {}
            self._register(d)
            for _ in range(n):
                k = self._read_value()
                v = self._read_value()
                d[k] = v
            return d
        if t == ord("o"):
            cname = self._read_symbol()
            obj = RubyObject(cname)
            self._register(obj)
            count = self._read_long()
            for _ in range(count):
                k = self._read_symbol()
                obj.ivars[k] = self._read_value()
            return obj
        if t == ord("u"):
            cname = self._read_symbol()
            raw = self._read_bytes()
            return self._register(RubyUserDef(cname, raw))
        if t == ord("f"):
            raw = self._read_bytes().split(b"\x00", 1)[0]
            try:
                val = float(raw.decode("ascii"))
            except Exception:
                val = 0.0
            return self._register(val)
        if t == ord("l"):
            sign = 1 if self._byte() == ord("+") else -1
            n = self._read_long()
            raw = self._read(n * 2)
            val = sign * int.from_bytes(raw, "little", signed=False)
            return self._register(val)
        raise ValueError(f"unsupported Ruby Marshal tag: 0x{t:02x} ({chr(t)!r})")


def load_ruby_marshal(data: bytes) -> Any:
    """反序列化 Ruby Marshal v4.8 字节流。"""
    return _MarshalReader(data).load()


def to_text(val: Any) -> str:
    """将解析出的 str/bytes 安全转为文本。"""
    if isinstance(val, str):
        return val
    if isinstance(val, (bytes, bytearray)):
        for enc in ("utf-8", "cp932"):
            try:
                return val.decode(enc)
            except Exception:
                continue
        return val.decode("utf-8", errors="replace")
    return ""
