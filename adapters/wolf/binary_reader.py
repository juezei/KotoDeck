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

from core.library.text_evidence import signed_message
from core.translation.engine_tokens import WOLF_RE

_MAX_STR_LEN = 8192
_MAX_DAT_STR_LEN = 4096
_MAX_DECOMPRESSED_BYTES = 64 * 1024 * 1024
_TEXT_CMD_IDS = (101, 102)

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
    "arial", "consolas", "tahoma", "verdana", "simsun", "simhei",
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
    if _RE_ASSET_PREFIX.match(t) or _RE_ASSET_EXT.search(t):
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


def extract_wolf_event_entries(
    data: bytes,
    scene_id: str,
    *,
    is_map: bool | None = None,
    max_entries: int = 10000,
) -> list[dict]:
    """扫描 .mps 或 CommonEvent.dat 中的 Wolf 事件指令（101 文章 / 102 选项），自动解压 v3 LZ4 块。"""
    if is_map is None:
        is_map = scene_id.lower().endswith(".mps")
    data, _ = maybe_decompress_wolf_binary(data, is_map=is_map)
    n = len(data)
    entries: list[dict] = []
    pos = 0
    idx = 0
    text_command = 0
    while pos + 12 < n and len(entries) < max_entries:
        n_int = data[pos]
        if 1 <= n_int <= 16:
            int_end = pos + 1 + n_int * 4
            if int_end + 2 < n:
                cmd_id = struct.unpack_from("<I", data, pos + 1)[0]
                if cmd_id in _TEXT_CMD_IDS:
                    indent = data[int_end]
                    n_str = data[int_end + 1]
                    if indent <= 32 and 1 <= n_str <= 16:
                        cur = int_end + 2
                        parsed: list[str] = []
                        ok = True
                        for _ in range(n_str):
                            item = _read_lp_cstr(data, cur, _MAX_STR_LEN)
                            if item is None:
                                ok = False
                                break
                            sval, cur = item
                            parsed.append(sval)
                        if ok and parsed:
                            # The scanner sees only 101/102 commands. This ordinal is
                            # file-local, distinct from an event or page number.
                            text_command += 1
                            source = dict(command=cmd_id, text_command=text_command,
                                          event_id=None, page=None, parameter=0)
                            if cmd_id == 101:
                                msg = parsed[0]
                                if is_meaningful_wolf_text(msg):
                                    idx += 1
                                    signature = signed_message(msg)
                                    entries.append({
                                        "id": f"{scene_id}:{idx}", "node": pos, "indent": indent,
                                        "type": "dialogue", "raw_type": "wolf_101",
                                        "speaker_var": None, "speaker": None, "source": source,
                                        "context_speaker": "未知人物",
                                        **(signature or {}),
                                        "text": msg,
                                        "dst": "",
                                    })
                            else:
                                for ci, ch in enumerate(parsed):
                                    if len(entries) >= max_entries:
                                        break
                                    if is_meaningful_wolf_text(ch):
                                        idx += 1
                                        entries.append({
                                            "id": f"{scene_id}:{idx}#c{ci}", "node": pos, "indent": indent,
                                            "type": "choice", "raw_type": "wolf_102",
                                            "source": dict(source, parameter=ci),
                                            "speaker_var": None,
                                            "speaker": None,
                                            "text": ch,
                                            "dst": "",
                                        })
                            pos = cur
                            continue
        pos += 1
    return entries


def extract_wolf_dat_strings(
    data: bytes,
    *,
    max_items: int = 5000,
) -> list[str]:
    """扫描 BasicData/*.dat 中的长度前缀 NUL 结尾有效文本（自动解压 v3 LZ4 块，去重保序）。"""
    data, _ = maybe_decompress_wolf_binary(data, is_map=False)
    n = len(data)
    found: list[str] = []
    seen: set[str] = set()
    pos = 0
    while pos + 6 <= n and len(found) < max_items:
        item = _read_lp_cstr(data, pos, _MAX_DAT_STR_LEN)
        if item is not None:
            text, end = item
            if text and is_meaningful_wolf_text(text) and text not in seen:
                seen.add(text)
                found.append(text)
                pos = end
                continue
        pos += 1
    return found
