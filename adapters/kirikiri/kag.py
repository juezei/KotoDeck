"""只读 KAG 场景提取。正文用于 OCR 精确匹配，控制信息单独留在上下文中。"""
import re
from collections import Counter
from pathlib import PurePosixPath

from .decoding import decode_script

__all__ = ["decode_script", "parse_script"]

# 引号内允许 ] 和表达式下标。KAG 属性以反引号转义，兼容反斜杠转义引号。
_TAG = re.compile(r'''\[(?:[^\[\]"'\x60]|\x60.|"(?:[^"\x60\\]|[\x60\\].)*"|'(?:[^'\x60\\]|[\x60\\].)*')*\]''', re.DOTALL)
_NAME = re.compile(r"[\w.-]+")
_CODE_LINE = re.compile(
    r"^[ \t]*(?:(?:var|const|function|class|return)[ \t]+[^\n]*[;{}]|"
    r"(?:f|sf|tf|mp|kag)\.\w+[ \t]*=[^\n]*|[\w.]+\([^\n]*\);)[ \t]*$", re.MULTILINE
)
_SCRIPT_TOKEN = re.compile(
    r'''//[^\n]*|/\*.*?\*/|"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|'''
    r"(?P<end>^[ \t]*@endscript\b[^\n]*|\[endscript\s*\])",
    re.IGNORECASE | re.MULTILINE | re.DOTALL,
)
_LINE = re.compile(r"^[ \t]*(?:;|//|\*|@)[^\n]*", re.MULTILINE)
_TEXT = re.compile(r"[^\[\n]+")
_SPEAKER = re.compile(r"＜([^＜＞\n]{1,40})＞")
_NON_TEXT = re.compile(
    r"^(?:(?:ver\.?|version)\s*\d[\w.]*|\S+\.(?:ks|tjs|xp3|png|jpe?g|ogg|wav|bmp))$", re.IGNORECASE
)
_BREAK = {
    "l", "lr", "p", "er", "cm", "ct", "clear", "waitclick", "s", "jump", "call", "return", "goto",
    "startanchor",
}
_INLINE = {
    "r", "ruby", "font", "resetfont", "deffont", "style", "resetstyle", "defstyle", "nowait",
    "endnowait", "delay", "resetdelay", "locate", "indent", "endindent", "emb", "graph", "emoji",
    "wrap", "wait", "resetwait", "ch", "animstart", "animstop",
}
_COMMAND = {
    "eval", "image", "pimage", "freeimage", "layopt", "laycount", "backlay", "trans", "wt",
    "move", "wm", "position", "current", "playbgm", "stopbgm", "fadeinbgm", "fadeoutbgm",
    "fadebgm", "bgmopt", "wbgm", "playse", "stopse", "seopt", "fadese", "fadeinse", "fadeoutse",
    "wse", "button", "clickskip", "cancelskip", "rclick", "history", "video", "openvideo",
    "playvideo", "wv", "title", "loadplugin", "nextskip", "cancelautomode", "gotostart",
    "mappfont", "hidemessage", "locksnapshot", "unlocksnapshot", "waittrig", "save", "load",
    "record", "store", "restore", "showhistory",
}
_CONDITION = {"if", "elsif", "elseif", "else", "endif"}
_BLOCKS = {"macro": "endmacro", "ignore": "endignore"}


def _tokens(text: str):
    """按原文件行号扫描；在 TJS 块中不解释方括号、标签、注释等 KAG 语法。"""
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    pos = 0
    line = 1
    while pos < len(text):
        if text[pos] == "\n":
            if pos and text[pos - 1] != "\\":
                yield "newline", "", line
            line += 1
            pos += 1
            continue
        command = _LINE.match(text, pos)
        if command:
            pos = command.end()
            raw = command[0].strip().removesuffix("\\")
            if raw.startswith("*"):
                yield "label", raw, line
                continue
            if not raw.startswith("@"):
                continue
        elif code := _CODE_LINE.match(text, pos):
            pos = code.end()
            continue
        elif text.startswith("[[", pos):
            yield "text", "[", line
            pos += 2
            continue
        elif text[pos] == "[":
            tag = _TAG.match(text, pos)
            if not tag:
                yield "invalid", "", line
                return
            raw = tag[0]
            pos = tag.end()
        else:
            part = _TEXT.match(text, pos)
            pos = part.end()
            chunk = part[0]
            if pos == len(text) or text[pos] == "\n":
                chunk = chunk.removesuffix("\\")
            yield "text", chunk, line
            continue
        yield "tag", raw, line
        line += raw.count("\n")
        if re.match(r"[\[@]\s*iscript\b", raw, re.IGNORECASE):
            end = next((m for m in _SCRIPT_TOKEN.finditer(text, pos) if m["end"]), None)
            if not end:
                yield "invalid", "", line
                return
            line += text.count("\n", pos, end.end())
            pos = end.end()


class _Segment:
    """随正文记录标签在规范化文本中的字符偏移（从零开始）。"""

    def __init__(self):
        self.parts = []
        self.tags = []
        self.size = 0
        self.line = 0
        self.line_break = False

    def add(self, chunk, line):
        chunk = re.sub(r"\s+", " ", chunk)
        if not self.parts or self.parts[-1].endswith(" "):
            chunk = chunk.lstrip()
        if not chunk:
            return
        if self.line_break and self.parts:
            pair = self.parts[-1][-1] + chunk[0]
            if pair.isascii() and pair.isalnum():
                chunk = " " + chunk
        self.line_break = False
        self.line = self.line or line
        self.parts.append(chunk)
        self.size += len(chunk)

    def tag(self, name, raw, line):
        self.tags.append({"name": name, "raw": raw, "line": line, "offset": self.size})
        if name == "r":
            self.line_break = True

    def visible(self):
        return "".join(self.parts).rstrip()


class _Parser:
    def __init__(self, path):
        self.path = path
        self.scenes = []
        self.label = "start"
        self.label_line = 0
        self.scene = None
        self.labels = Counter()
        self.scene_ids = set()
        self.line_ids = Counter()
        self.segment = _Segment()
        self.speaker = None
        self.choice = False
        self.branches = []
        self.blocks = []
        self.unknown = Counter()
        self.stats = {"entries": 0, "choices": 0, "macros": 0, "scripts": 0, "malformed": 0}

    def new_scene(self):
        base = f"{self.path}::{self.label}"
        scene_id = base
        while scene_id in self.scene_ids:
            self.labels[self.label] += 1
            scene_id = f"{base}:{self.labels[self.label] + 1}"
        self.scene_ids.add(scene_id)
        self.scene = {
            "scene_id": scene_id, "file": self.path,
            "label": self.label, "line": self.label_line, "count": 0, "entries": [],
        }
        self.scenes.append(self.scene)

    def flush(self, *, endlink=False):
        part = self.segment
        self.segment = _Segment()
        choice = self.choice
        self.choice = False
        if choice != endlink:
            self.stats["malformed"] += 1
            return
        text = part.visible()
        if not any(c.isalpha() for c in text) or _NON_TEXT.fullmatch(text):
            return
        if self.scene is None:
            self.new_scene()
        self.line_ids[part.line] += 1
        speaker = None if choice else self.speaker
        for tag in part.tags:
            tag["offset"] = min(tag["offset"], len(text))
        entry = {
            "id": f"{self.path}:{part.line}#{self.line_ids[part.line]}", "line": part.line,
            "type": "choice" if choice else ("dialogue" if speaker else "narration"),
            "speaker_var": speaker, "speaker": speaker, "text": text, "dst": "", "tags": part.tags,
        }
        if self.branches:
            entry["branch"] = "/".join(f"{b['name']}@{b['line']}" for b in self.branches)
            entry["conditions"] = self.branches.copy()
        self.scene["entries"].append(entry)
        self.scene["count"] += 1
        self.stats["entries"] += 1
        self.stats["choices"] += int(choice)

    def tag(self, raw, line):
        match = _NAME.match(raw[1:].lstrip())
        if not match:
            self.stats["malformed"] += 1
            return
        name = match[0].lower()
        if name in _BLOCKS:
            if not self.blocks:
                self.flush()
            self.blocks.append(_BLOCKS[name])
            self.stats["macros"] += int(name == "macro")
            return
        if self.blocks:
            if name == self.blocks[-1]:
                self.blocks.pop()
            return
        if name == "iscript":
            self.flush()
            self.stats["scripts"] += 1
        elif name in _CONDITION:
            self.flush()
            if name != "if" and self.branches:
                self.branches.pop()
            if name != "endif":
                self.branches.append({"name": name, "line": line, "raw": raw, "offset": 0})
        elif name == "link":
            self.flush()
            self.choice = True
            self.segment.tag(name, raw, line)
        elif name == "endlink":
            self.segment.tag(name, raw, line)
            self.flush(endlink=True)
        elif name in _BREAK:
            if name not in {"jump", "call", "return", "goto"}:
                self.segment.tag(name, raw, line)
            self.flush()
            if name not in ("l", "lr", "waitclick"):
                self.speaker = None
        elif (
            name == "endnowait" and not self.choice and self.segment.tags
            and self.segment.tags[0]["name"] == "nowait"
        ):
            # K1 在独立 nowait 块中显示全角尖括号姓名，wrap 属性重复了实际文字。
            speaker = _SPEAKER.fullmatch(self.segment.visible())
            if speaker:
                self.speaker = speaker[1].strip()
                self.segment = _Segment()
            else:
                self.segment.tag(name, raw, line)
        elif name not in _COMMAND:
            if name not in _INLINE:
                self.unknown[name] += 1
            self.segment.tag(name, raw, line)

    def parse(self, text):
        for kind, raw, line in _tokens(text):
            if kind == "tag":
                self.tag(raw, line)
            elif kind == "invalid":
                self.stats["malformed"] += 1
                self.segment = _Segment()
            elif self.blocks:
                continue
            elif kind == "newline":
                self.segment.line_break = True
            elif kind == "label":
                self.flush()
                self.label = raw[1:].partition("|")[0].strip() or f"line-{line}"
                self.label_line = line
                self.scene = None
                self.speaker = None
            else:
                self.segment.add(raw, line)
        self.flush()
        self.stats["malformed"] += len(self.blocks) + len(self.branches)


def parse_script(text: str, path: str) -> tuple[list[dict], dict]:
    """解析一个逻辑路径，返回 Tyrano 兼容场景和可直接写入 JSON 的统计。"""
    parser = _Parser(path)
    source = PurePosixPath(path.replace("\\", "/").lower())
    if source.suffix != ".ks":
        kind = "unsupported"
    elif set(source.parts[:-1]) & {"system", "plugin", "plugins"} or source.stem in {
        "system", "config", "settings", "setting", "menu", "gallery", "about", "rclick",
    }:
        kind = "system"
    else:
        if re.search(r"(?:^|[\r\n])[ \t]*[*@]|\[\w+", text.lstrip("\ufeff")):
            parser.parse(text)
        kind = "story" if parser.scenes else ("macro" if parser.stats["macros"] else "system")
    parser.stats.update(kind=kind, scenes=len(parser.scenes), unknown_tags=dict(parser.unknown))
    return parser.scenes, parser.stats
