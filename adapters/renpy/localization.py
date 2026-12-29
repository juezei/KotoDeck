"""Read recognizable Ren'Py translation pairs from loose scripts."""
import os
import re
from pathlib import Path

from adapters.base import CHINESE_LANGUAGE_KEYS

_LITERAL = r'"((?:\\.|[^"\\])*)"'
_OLD = re.compile(r'^\s*old\s+' + _LITERAL + r'\s*$')
_NEW = re.compile(r'^\s*new\s+' + _LITERAL + r'\s*$')
string_pattern = r'(?:[\w.]+(?:\s+[\w.]+)*\s+)?' + _LITERAL + r'\s*$'
_DIALOGUE_ORIGINAL = re.compile(r'^\s*#\s*' + string_pattern)
_DIALOGUE_TRANSLATED = re.compile(r'^\s*' + string_pattern)
_BLOCK = re.compile(r'^translate\s+\w+\s+(\w+)\s*:')


def _decode(text):
    return re.sub(r'\\([\\"nt])', lambda m: {"n": "\n", "t": "\t"}.get(m[1], m[1]), text)


def _pairs(script):
    block, old = "", None
    for line_no, line in enumerate(script, 1):
        if line and not line[0].isspace():
            head = _BLOCK.match(line)
            block, old = head[1] if head else "", None
            continue
        if not block or not line.strip():
            continue
        src_re, dst_re = (_OLD, _NEW) if block == "strings" else (_DIALOGUE_ORIGINAL, _DIALOGUE_TRANSLATED)
        if match := src_re.match(line):
            old = _decode(match[1])
            continue
        if old is None:
            continue
        if match := dst_re.match(line):
            new = _decode(match[1])
            if old.strip() and new.strip() and old != new:
                yield old, new, line_no
        old = None


def preview(game_dir, *, offset, limit):
    tl = Path(game_dir, "tl")
    rows, skipped, hits = [], False, 0
    if tl.is_dir():
        for root, dirs, files in os.walk(tl):
            base = Path(root)
            if base == tl:
                dirs[:] = sorted(d for d in dirs if d.lower() in CHINESE_LANGUAGE_KEYS)
                continue
            dirs.sort()
            for filename in sorted(files):
                if not filename.lower().endswith(".rpy") or filename.lower().startswith("00_nexttrans"):
                    continue
                path = base / filename
                try:
                    if path.stat().st_size > 16 << 20:
                        skipped = True
                        continue
                    with path.open(encoding="utf-8-sig", errors="replace") as stream:
                        for src, dst, line in _pairs(stream):
                            hits += 1
                            if hits <= offset:
                                continue
                            if len(rows) == limit:
                                return {"rows": rows, "has_more": True, "reason": ""}
                            rows.append(dict(src=src, dst=dst, line=line, file=path.relative_to(game_dir).as_posix()))
                except OSError:
                    skipped = True
    reason = "未找到可配对的中文明文译句（编译或归档语言包需另行核验）" if not hits else ""
    if skipped:
        reason = "部分脚本无法读取或超过预览上限"
    return {"rows": rows, "has_more": False, "reason": reason}
