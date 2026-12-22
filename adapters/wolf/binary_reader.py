"""Wolf RPG Editor 二进制数据（BasicData/*.dat / MapData/*.mps）纯 Python 只读解析器。

严格只读（绝不改写游戏文件），兼容 Wolf RPG Editor v2.x（CP932 / Shift-JIS）
与 v3.5+ Unicode 版（UTF-8，含 3.739 官方示例包）：
  1. 结构化事件指令扫描（.mps / CommonEvent.dat）：识别 101（显示文章）与 102（选项）指令；
  2. 长度前缀 NUL 结尾字符串提取（Game.dat / DataBase.dat / CDataBase.dat / SysDataBase.dat）。
"""
from __future__ import annotations

import re
import struct

_MAX_STR_LEN = 8192
_MAX_DAT_STR_LEN = 4096
_TEXT_CMD_IDS = (101, 102)

_RE_WOLF_CTRL = re.compile(
    r"\\(?:cself|self|cdb|udb|sdb|sys|f|s|c|v|i|font|space|ax|ay|r|n)\[[^\]]*\]"
    r"|\\[@!<>E\-\\]",
    re.I,
)
_RE_ASSET_EXT = re.compile(
    r"\.(?:png|jpg|jpeg|bmp|gif|webp|ogg|wav|mp3|mid|midi|mp4|avi|wmv|"
    r"ttf|otf|dat|mps|wolf|project|ini|dll|exe|txt|csv|json|db|bak)$",
    re.I,
)
_RE_ASSET_PREFIX = re.compile(
    r"^(?:CharaChip|MapChip|Picture|SystemGraphic|BGM|SE|Voice|Movie|"
    r"BattleEffect|EnemyGraphic|Data|BasicData|MapData|Save)[/\\]",
    re.I,
)
_RE_CODE_ID = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-/]*$")
_RE_WORDS = re.compile(r"[A-Za-z]{2,}\s+[A-Za-z]{2,}")
_RE_CJK_KANA = re.compile(r"[\u3040-\u30ff\uac00-\ud7af\u4e00-\u9fff]")
_RE_HALFWIDTH_KATA = re.compile(r"[\uff61-\uff9f]")
_FONT_NAMES = {
    "ms gothic", "ms pgothic", "ms mincho", "ms pmincho",
    "meiryo", "meiryo ui", "yu gothic", "yu mincho",
    "arial", "consolas", "tahoma", "verdana", "simsun", "simhei",
}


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
        from_cp932 = False
    except UnicodeDecodeError:
        try:
            text = raw.decode("cp932")
            from_cp932 = True
        except UnicodeDecodeError:
            return ""
    if "\ufffd" in text:
        return ""
    if from_cp932 and _RE_HALFWIDTH_KATA.search(text):
        # 误把随机二进制字节解成半角片假名的典型噪音，直接过滤
        return ""
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def is_meaningful_wolf_text(s: str) -> bool:
    if not isinstance(s, str):
        return False
    t = s.strip()
    if len(t) < 2 or len(t) > 2000:
        return False
    low = t.lower()
    if low in _FONT_NAMES:
        return False
    if low.startswith(("http://", "https://", "//", "./", "../")):
        return False
    if _RE_ASSET_PREFIX.match(t) or _RE_ASSET_EXT.search(t):
        return False
    plain = _RE_WOLF_CTRL.sub("", t).strip()
    if len(plain) < 2:
        return False
    if _RE_CODE_ID.match(plain) or re.fullmatch(r"[\d\s\W_]+", plain):
        return False
    return bool(_RE_CJK_KANA.search(plain) or _RE_WORDS.search(plain))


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
    max_entries: int = 10000,
) -> list[dict]:
    """扫描 .mps 或 CommonEvent.dat 中的 Wolf 事件指令（101 文章 / 102 选项）。"""
    n = len(data)
    entries: list[dict] = []
    pos = 0
    idx = 0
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
                            if cmd_id == 101:
                                msg = parsed[0]
                                if is_meaningful_wolf_text(msg):
                                    idx += 1
                                    entries.append({
                                        "id": f"{scene_id}:{idx}",
                                        "type": "narration",
                                        "speaker_var": None,
                                        "speaker": None,
                                        "text": msg,
                                        "dst": "",
                                    })
                            else:
                                for ci, ch in enumerate(parsed):
                                    if is_meaningful_wolf_text(ch):
                                        idx += 1
                                        entries.append({
                                            "id": f"{scene_id}:{idx}#c{ci}",
                                            "type": "choice",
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
    """扫描 BasicData/*.dat 中的长度前缀 NUL 结尾有效文本（去重保序）。"""
    n = len(data)
    found: list[str] = []
    seen: set[str] = set()
    pos = 0
    while pos + 6 < n and len(found) < max_items:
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
