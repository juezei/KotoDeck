"""Wolf RPG Editor 二进制数据（BasicData/*.dat / MapData/*.mps）纯 Python 只读解析器。

严格只读（绝不改写游戏文件），兼容 Wolf RPG Editor v2.x（CP932 / Shift-JIS）
与 v3.5+ Unicode 版（UTF-8，含 3.739 官方示例包 LZ4 压缩块）：
  1. Wolf v3 LZ4 raw block 自动解压（.mps 与 BasicData/*.dat）；
  2. 结构化事件指令扫描（.mps / CommonEvent.dat）：识别 101（显示文章）与 102（选项）指令；
  3. 长度前缀 NUL 结尾字符串提取（Game.dat / DataBase.dat / CDataBase.dat / SysDataBase.dat）。
"""
from __future__ import annotations

import re
import struct

from adapters.base import is_resource_path
from core.library.text_evidence import signed_message
from core.translation.engine_tokens import WOLF_RE
from .event_layout import EventReader, InvalidLayout

_MAX_STR_LEN = 8192
_MAX_DAT_STR_LEN = 4096
_MAX_DECOMPRESSED_BYTES = 64 * 1024 * 1024
_TEXT_COMMAND = re.compile(rb"[\x01-\x10][\x65\x66]\0\0\0")
_INITIALS_NAME = re.compile(r"(?:[A-Z]・){1,3}[ァ-ヺー]{2,12}")
_DECORATED_NAME = re.compile(r"([✨★☆†]{1,3})([^✨★☆†]+)([✨★☆†]{1,3})")

_RE_ASSET_EXT = re.compile(
    r"\.(?:png|jpg|jpeg|bmp|gif|webp|ogg|wav|mp3|mid|midi|mp4|avi|wmv|"
    r"ttf|otf|dat|mps|wolf|project|ini|dll|exe|txt|csv|json|db|bak)$",
    re.I | re.M,
)
_RE_ASSET_PREFIX = re.compile(
    r"^(?:CharaChip|MapChip|Picture|SystemGraphic|SystemFile|BGM|SE|Voice|Movie|"
    r"BattleEffect|EnemyGraphic|Data|BasicData|MapData|Save)[/\\]",
    re.I,
)
_RE_CJK_KANA = re.compile(r"[ぁ-ゖァ-ヺｦ-ﾝ\uac00-\ud7af\u3400-\u9fff]")
_RE_WORD = re.compile(r"(?<![A-Za-z0-9_/])[A-Za-z]{2,}(?![A-Za-z0-9_/])")
_RE_CODE_ID = re.compile(r"[a-z][A-Z]|[A-Za-z]\.[A-Za-z]")
_FONT_NAMES = {
    "ms gothic", "ms pgothic", "ms mincho", "ms pmincho",
    "meiryo", "meiryo ui", "yu gothic", "yu mincho",
    "arial", "arial black", "consolas", "tahoma", "verdana", "simsun", "simhei",
}


def decompress_lz4_block(src: bytes, expected_size: int) -> bytes:
    """纯 Python 解压 LZ4 raw block（零第三方依赖）。"""
    if expected_size < 0 or expected_size > _MAX_DECOMPRESSED_BYTES:
        raise ValueError(f"LZ4 expected_size out of range: {expected_size}")
    out = bytearray()
    i = 0
    n = len(src)
    while i < n:
        token = src[i]
        i += 1
        lit_len = token >> 4
        if lit_len == 15:
            while i < n:
                b = src[i]
                i += 1
                lit_len += b
                if b != 255:
                    break
        if i + lit_len > n:
            raise ValueError("LZ4 literal out of bounds")
        out.extend(src[i : i + lit_len])
        i += lit_len
        if i >= n:
            break
        if i + 2 > n:
            raise ValueError("LZ4 offset out of bounds")
        offset = src[i] | (src[i + 1] << 8)
        i += 2
        if offset == 0 or offset > len(out):
            raise ValueError(f"LZ4 invalid offset: {offset}")
        match_len = (token & 0x0F) + 4
        if (token & 0x0F) == 15:
            while i < n:
                b = src[i]
                i += 1
                match_len += b
                if b != 255:
                    break
        if len(out) + match_len > _MAX_DECOMPRESSED_BYTES:
            raise ValueError("LZ4 output exceeds max limit")
        start = len(out) - offset
        for k in range(match_len):
            out.append(out[start + k])
    if len(out) != expected_size:
        raise ValueError(f"LZ4 size mismatch: {len(out)} != {expected_size}")
    return bytes(out)


def maybe_decompress_wolf_binary(data: bytes, *, is_map: bool = False) -> tuple[bytes, bool]:
    """检测并解压 Wolf v3.5+ LZ4 压缩的 .mps 或 BasicData/*.dat。

    返回 (bytes, was_decompressed)。未压缩或格式不匹配时原样返回 (data, False)。
    """
    n = len(data)
    if is_map:
        # WOLFM\x00 头位于偏移 10..16，LZ4 块头 (u_sz, c_sz) 位于偏移 25..33（flag byte 24）
        if n >= 34 and data[10:15] == b"WOLFM":
            u_sz, c_sz = struct.unpack_from("<II", data, 25)
            if 0 < c_sz <= n - 33 and c_sz < u_sz <= _MAX_DECOMPRESSED_BYTES:
                try:
                    return decompress_lz4_block(data[33 : 33 + c_sz], u_sz), True
                except ValueError:
                    pass
        return data, False

    # BasicData/*.dat（如 CommonEvent.dat / DataBase.dat / SysDatabase.dat）：
    # 头含 W..O..L..F，偏移 11..19 处常为 (u_sz, c_sz)
    if n >= 20 and n > 19:
        for off in (11, 10, 12):
            if off + 8 >= n:
                continue
            u_sz, c_sz = struct.unpack_from("<II", data, off)
            rem = n - (off + 8)
            if 0 < c_sz <= rem and c_sz >= rem - 8 and c_sz < u_sz <= _MAX_DECOMPRESSED_BYTES:
                try:
                    return decompress_lz4_block(data[off + 8 : off + 8 + c_sz], u_sz), True
                except ValueError:
                    pass
    return data, False


def _has_bad_control_bytes(raw: bytes) -> bool:
    for b in raw:
        if b < 0x20 and b not in (0x09, 0x0A, 0x0D):
            return True
        if b == 0x7F:
            return True
    return False


def _decode_wolf_cstr(raw: bytes) -> str:
    """解码 Wolf 二进制长度前缀字符串（不含末尾 NUL）：优先严格 UTF-8，回退严格 CP932。"""
    if not raw or _has_bad_control_bytes(raw):
        return ""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        try:
            text = raw.decode("cp932")
        except UnicodeDecodeError:
            return ""
    if "\ufffd" in text:
        return ""
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def is_meaningful_wolf_text(s: str) -> bool:
    if not isinstance(s, str):
        return False
    t = s.strip()
    if not t or len(t) > 2000 or "\ufffd" in t or "\x00" in t:
        return False
    low = t.lower()
    if low in _FONT_NAMES:
        return False
    if low.startswith(("http://", "https://", "//", "./", "../", "#")):
        return False
    if _RE_ASSET_PREFIX.match(t) or _RE_ASSET_EXT.search(t) or is_resource_path(t):
        return False
    plain = WOLF_RE.sub("", t).strip()
    if _RE_CJK_KANA.search(plain):
        return True
    # 保留 Yes、No、Go! 等短答，同时排除变量名、点分标识和素材路径。
    if not any(ch.isspace() for ch in plain) and (_RE_CODE_ID.search(plain) or "_" in plain):
        return False
    return bool(_RE_WORD.search(plain))


def _read_lp_cstr(data: bytes, pos: int, max_len: int) -> tuple[str, int] | None:
    """在 pos 处读取 `uint32_le slen` + `slen-1` 字节 + `0x00`；非法则返回 None。"""
    n = len(data)
    if pos + 5 > n:
        return None
    slen = struct.unpack_from("<I", data, pos)[0]
    if slen < 1 or slen > max_len:
        return None
    end = pos + 4 + slen
    if end > n or data[end - 1] != 0:
        return None
    raw = data[pos + 4 : end - 1]
    if slen == 1:
        return "", end
    text = _decode_wolf_cstr(raw)
    if not text:
        return None
    return text, end


def _wolf_signature(text: str) -> dict | None:
    signature = signed_message(text)
    if signature:
        return signature
    # In W3 the name occupies a line by itself. The message window often
    # ends the quotation without a closing glyph. Never modify the cache key.
    header, _, body = text.partition("\n")
    body = body.lstrip()
    closing = {"「": "」", "『": "』", "（": "）"}.get(body[:1])
    if not closing or not body[1:].strip() or len(header) > 32:
        return None
    # Parenthesized thoughts need both delimiters. Reject a quoted item
    # followed by narration, e.g. the party acquiring an item in Dungeon.
    if closing == "）" and not body.endswith(closing):
        return None
    content = body[1:].removesuffix(closing)
    if not content.strip() or closing in content or body[0] in content:
        return None
    name = header.strip().replace("･", "・")
    decoration = _DECORATED_NAME.fullmatch(name)
    if decoration and decoration[1] == decoration[3][::-1]:
        name = decoration[2]
    if _INITIALS_NAME.fullmatch(name):
        return dict(speaker=name, speaker_raw=header, dialogue_text=body)
    signature = signed_message(f"{name}\n「{content}」")
    if signature:
        signature.update(speaker_raw=header, dialogue_text=body)
    return signature


def _read_text_command(data: bytes, pos: int):
    int_end = pos + 1 + data[pos] * 4
    if int_end + 2 >= len(data):
        return None
    indent, count = data[int_end:int_end + 2]
    if indent > 32 or not 1 <= count <= 16:
        return None
    cursor = int_end + 2
    strings = []
    for _ in range(count):
        item = _read_lp_cstr(data, cursor, _MAX_STR_LEN)
        if item is None:
            return None
        value, cursor = item
        strings.append(value)
    return data[pos + 1], indent, strings, cursor


def _event_entries(data: bytes, scene_id: str, positions, max_entries: int) -> list[dict]:
    entries = []
    end = 0
    text_command = 0
    for pos, location in positions:
        if len(entries) >= max_entries:
            if not location:
                break
            # Finish validating the structured file, including its final marker.
            continue
        if pos < end:
            continue
        parsed = _read_text_command(data, pos)
        if parsed is None:
            continue
        command, indent, strings, end = parsed
        text_command += 1
        dialogue = command == 101
        for parameter, text in enumerate(strings[:1] if dialogue else strings):
            if len(entries) >= max_entries:
                break
            if not is_meaningful_wolf_text(text):
                continue
            source = dict(command=command, text_command=text_command, parameter=parameter,
                          event_id=None, page=None)
            source.update(location)
            suffix = "" if dialogue else f"#c{parameter}"
            entry = dict(id=f"{scene_id}:{len(entries) + 1}{suffix}", node=pos, indent=indent,
                         type="dialogue" if dialogue else "choice", raw_type=f"wolf_{command}",
                         speaker_var=None, speaker=None, source=source, text=text, dst="")
            if dialogue:
                entry["context_speaker"] = "未知人物"
                entry.update(_wolf_signature(text) or {})
            entries.append(entry)
    return entries


def extract_wolf_event_entries(
    data: bytes,
    scene_id: str,
    *,
    is_map: bool | None = None,
    max_entries: int = 10000,
) -> list[dict]:
    """Read verified commands or recover file-local 101/102 strings on unknown layouts."""
    if is_map is None:
        is_map = scene_id.lower().endswith(".mps")
    data, _ = maybe_decompress_wolf_binary(data, is_map=is_map)
    try:
        positions = EventReader(data).text_commands(is_map)
        return _event_entries(data, scene_id, positions, max_entries)
    except InvalidLayout:
        # Discard all tentative owners, including those before the broken record.
        candidates = ((match.start(), {}) for match in _TEXT_COMMAND.finditer(data))
        return _event_entries(data, scene_id, candidates, max_entries)


def extract_wolf_dat_positions(data: bytes, *, max_items: int = 5000) -> list[tuple[int, str]]:
    """Return every text occurrence at its length prefix in the decompressed file."""
    data, _ = maybe_decompress_wolf_binary(data, is_map=False)
    n = len(data)
    found: list[tuple[int, str]] = []
    pos = 0
    while pos + 6 <= n and len(found) < max_items:
        item = _read_lp_cstr(data, pos, _MAX_DAT_STR_LEN)
        if item is not None:
            text, end = item
            if text and is_meaningful_wolf_text(text):
                found.append((pos, text))
                pos = end
                continue
        pos += 1
    return found


def extract_wolf_dat_strings(data: bytes, *, max_items: int = 5000) -> list[str]:
    return [text for _, text in extract_wolf_dat_positions(data, max_items=max_items)]
