"""通用本地游戏只读文本扫描器（当引擎被判为 generic 或未做专用适配时提供兜底提取）。"""
from __future__ import annotations

import csv
import io
import json
import os
import re

from core.common import validate
from core.library.text_evidence import classify_text

_SKIP_DIRS = {
    "save", "saves", "saved", "logs", "log", "cache", "gpucache", "code cache",
    "node_modules", "__pycache__", ".git", "swiftshader", "locales", "lib",
    "renpy", "bepinex", "mono", "il2cpp_data", "monobleedingedge", "shader", "shaders",
}
_SKIP_ROOT_FILES = {
    "readme", "notes", "note", "license", "licence", "copying", "changelog",
    "changes", "credits", "notice", "authors", "todo", "version", "install",
    "package.json", "package-lock.json", "tsconfig.json", "jsconfig.json",
    "steam_appid.json", "manifest.json", "composer.json", "settings.json",
    "config.json", "project.json", "global.json",
}
_TXT_ALLOW_DIR_HINTS = {
    "data", "text", "texts", "script", "scripts", "lang", "langs", "language",
    "languages", "locale", "locales", "dialog", "dialogs", "dialogue", "dialogues",
    "scenario", "scenarios", "story", "stories", "translation", "translations",
    "tl", "assets", "content", "msg", "messages", "strings", "localization", "i18n",
}
_JSON_TEXT_KEYS = {
    "text", "message", "msg", "dialogue", "dialog", "line", "lines", "speech",
    "caption", "title", "name", "description", "desc", "label", "choice",
    "choices", "option", "options", "content", "story", "prompt", "hint",
    "help", "subtitle", "header", "button", "summary", "profile", "nickname",
    "body", "value", "en", "ja", "jp", "ko", "zh", "gametitle", "displayname",
    "message1", "message2", "message3", "message4",
    "narration", "ui", "system",
}
_INI_SKIP_KEYS = {
    "path", "file", "dir", "folder", "url", "uri", "font", "color", "colour",
    "width", "height", "size", "volume", "fps", "resolution", "version", "id",
    "uuid", "guid", "hash", "exe", "icon", "cursor", "encoding", "lang", "locale",
    "fullscreen", "windowed", "vsync", "audio", "bgm", "se", "voice", "key", "hotkey",
    "language", "gamelanguage", "culture",
}

_RE_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
_RE_LATIN_WORD = re.compile(r"[A-Za-z]{2,}")
_RE_URL_OR_PATH = re.compile(
    r"^(?:https?://|file://|[A-Za-z]:\\|/?(?:[\w.-]+/)+[\w.-]+|[\w.-]+\.(?:png|jpg|jpeg|webp|gif|ogg|mp3|wav|mp4|webm|dll|exe|json|js|ts|css|html|xml|ttf|otf|ttc|rpa|pck|bin|dat|pak|sav))$",
    re.I,
)
_RE_HEX_OR_ID = re.compile(r"^(?:#?[0-9a-fA-F]{6,32}|[A-Za-z0-9_.-]+(?:_[A-Za-z0-9]+)+|[a-z]+[A-Z][A-Za-z0-9]*)$")
_RE_PO_MSGID = re.compile(r'^\s*msgid\s+"((?:\\.|[^"\\])*)"\s*$')
_RE_XML_TEXT = re.compile(r">([^<>]{2,400})<")

MAX_SCAN_DEPTH = 4
MAX_SCAN_FILES = 400
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TOTAL_ITEMS = 50000


def is_meaningful_generic_text(text: str) -> bool:
    """判断字符串是否为可翻译的自然语言游戏文本，过滤路径、标识符、配置值与纯符号。"""
    if not isinstance(text, str):
        return False
    s = text.strip()
    if not s or len(s) > 1200:
        return False
    if _RE_URL_OR_PATH.match(s):
        return False
    if _RE_CJK.search(s):
        return len(s) >= 2 or len(re.findall(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", s)) >= 1
    if not _RE_LATIN_WORD.search(s):
        return False
    if " " not in s:
        if len(s) < 3 or _RE_HEX_OR_ID.match(s):
            return False
        if not s[0].isalpha():
            return False
    if s.startswith(("{", "[", "<", "function(", "var ", "const ", "let ", "import ", "return ")):
        return False
    return True


def _is_document_or_config(rel_posix: str) -> bool:
    low = os.path.basename(rel_posix).lower()
    stem = os.path.splitext(low)[0]
    if low.endswith(".txt") and stem.startswith(("readme", "read_me", "read me", "license", "licence", "changelog")):
        return True
    if low.endswith(".txt") and re.fullmatch(r"(?:manual|说明书|說明書|取扱説明書|お読みください)(?:[-_ ].*)?", stem):
        return True
    if "/" in rel_posix:
        return False
    if low in _SKIP_ROOT_FILES or stem in _SKIP_ROOT_FILES:
        return True
    return any(stem.startswith(pref) for pref in ("readme", "license", "licence", "changelog", "notes", "credits"))


def _read_text_file(path: str) -> str:
    try:
        if os.path.getsize(path) > MAX_FILE_BYTES:
            return ""
        with open(path, "rb") as f:
            raw = f.read(MAX_FILE_BYTES)
    except OSError:
        return ""
    if b"\x00" in raw[:4096]:
        return ""
    for enc in ("utf-8-sig", "utf-8", "cp932", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _extract_json_texts(obj, out: list, *, parent_key: str = "", path=(), speaker=None) -> None:
    if len(out) >= MAX_TOTAL_ITEMS:
        return
    if isinstance(obj, dict):
        # 兼容 RPG Maker 事件指令结构（code 401/405 对白、102 选项）
        code = obj.get("code")
        params = obj.get("parameters")
        if code in (401, 405) and isinstance(params, list) and params and isinstance(params[0], str):
            if is_meaningful_generic_text(params[0]):
                out.append(dict(text=params[0].strip(), node=(*path, 'parameters', 0), raw_type=f'generic_{code}',
                                **classify_text(params[0], speaker=obj.get('speaker'), kind='dialogue')))
        elif code == 102 and isinstance(params, list) and params and isinstance(params[0], list):
            for index, ch in enumerate(params[0]):
                if isinstance(ch, str) and is_meaningful_generic_text(ch):
                    out.append(dict(text=ch.strip(), kind='choice', node=(*path, 'parameters', 0, index),
                                    raw_type='generic_102'))
        for k, v in obj.items():
            kl = str(k or "").strip().lower()
            if isinstance(v, str):
                if kl in _JSON_TEXT_KEYS and is_meaningful_generic_text(v):
                    out.append(dict(text=v.strip(), node=(*path, k),
                                    **classify_text(v, key=kl, speaker=obj.get('speaker'))))
            elif isinstance(v, (dict, list)):
                _extract_json_texts(v, out, parent_key=kl, path=(*path, k), speaker=obj.get('speaker'))
    elif isinstance(obj, list):
        for index, it in enumerate(obj):
            if isinstance(it, str):
                if parent_key in _JSON_TEXT_KEYS and is_meaningful_generic_text(it):
                    out.append(dict(text=it.strip(), node=(*path, index),
                                    **classify_text(it, key=parent_key, speaker=speaker)))
            elif isinstance(it, (dict, list)):
                _extract_json_texts(it, out, parent_key=parent_key, path=(*path, index), speaker=speaker)


def _extract_from_file(fp: str, rel: str, ext: str, *, in_text_dir: bool) -> tuple[list, dict[str, str]]:
    raw = _read_text_file(fp)
    if not raw.strip():
        return [], {}
    texts: list = []
    pre_tr: dict[str, str] = {}
    low_name = os.path.basename(fp).lower()

    if ext == ".json":
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f'JSON 第 {exc.lineno} 行无法解析') from exc
        if low_name.startswith("manualtransfile") and isinstance(data, dict):
            for k, v in data.items():
                if not isinstance(k, str) or k.startswith("MTool_Meta_DO_NOT_REMOVE"):
                    continue
                if is_meaningful_generic_text(k):
                    texts.append(dict(text=k, kind="unknown", raw_type="generic_mtool"))
                    if isinstance(v, str) and v.strip() != k.strip() and not validate(k, v, engine="generic"):
                        pre_tr[k] = v.strip()
            return texts, pre_tr
        _extract_json_texts(data, texts)
        return texts, pre_tr

    if ext == ".po":
        for line in raw.splitlines():
            m = _RE_PO_MSGID.match(line)
            if m:
                val = m.group(1).replace('\\"', '"').replace("\\n", "\n")
                if is_meaningful_generic_text(val):
                    texts.append(val)
        return texts, pre_tr

    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        try:
            reader = csv.reader(io.StringIO(raw), delimiter=delim)
            for row_i, row in enumerate(reader):
                if row_i == 0 and len(row) >= 2 and all(len(c.strip()) <= 20 and " " not in c.strip() for c in row if c.strip()):
                    continue
                for cell in row:
                    if is_meaningful_generic_text(cell):
                        texts.append(cell.strip())
        except Exception:
            pass
        return texts, pre_tr

    if ext in (".ini", ".cfg", ".yaml", ".yml"):
        sep = "=" if ext in (".ini", ".cfg") else ":"
        for line in raw.splitlines():
            st = line.strip()
            if not st or st.startswith(("#", ";", "//", "[")) or sep not in st:
                continue
            k, v = st.split(sep, 1)
            kl = k.strip().lower()
            val = v.strip().strip('"').strip("'")
            if kl in _INI_SKIP_KEYS or not is_meaningful_generic_text(val):
                continue
            texts.append(val)
        return texts, pre_tr

    if ext == ".xml":
        for m in _RE_XML_TEXT.finditer(raw):
            val = m.group(1).strip()
            if is_meaningful_generic_text(val):
                texts.append(val)
        return texts, pre_tr

    if ext == ".txt" and in_text_dir:
        for line_no, line in enumerate(raw.splitlines(), 1):
            st = line.strip()
            if not st or st.startswith(("#", ";", "//", "/*")):
                continue
            if "=" in st and not st.startswith("="):
                k, v = st.split("=", 1)
                if is_meaningful_generic_text(k) and is_meaningful_generic_text(v):
                    texts.append(dict(text=k.strip(), line=line_no, **classify_text(k)))
                    continue
            if is_meaningful_generic_text(st):
                texts.append(dict(text=st, line=line_no, **classify_text(st)))
        return texts, pre_tr

    return [], {}


def message_lines(scenes):
    """Generic MTool consumers also look up each 401/405 command separately."""
    known = {entry['text'] for scene in scenes for entry in scene['entries']}
    for scene in scenes:
        rows = []
        for entry in scene['entries']:
            if entry['type'] not in ('dialogue', 'narration') or not isinstance(entry.get('node'), int):
                continue
            for index, text in enumerate(entry['text'].split('\n'), 1):
                if text in known or not is_meaningful_generic_text(text):
                    continue
                known.add(text)
                code = entry.get('raw_type', '401')
                rows.append(dict(id=f"{entry['id']}:line{index}", node=[entry['node'], index],
                                 type=entry['type'], raw_type=f'generic_{code}', text=text,
                                 speaker=entry.get('speaker'), speaker_id=entry.get('speaker_id'), dst=''))
        if rows:
            yield dict(scene_id=scene['scene_id'] + '::lines', file=scene['file'],
                       label=scene['label'] + ' · 分行', entries=rows, count=len(rows))


def scan_generic_game_texts(game_dir: str) -> dict:
    """只读扫描通用游戏目录下的常见明文文本资源，返回 scenes / ui_items / pre_translations / scanned_files。"""
    root = os.path.abspath(game_dir)
    if not os.path.isdir(root):
        return {"scenes": [], "ui_items": [], "pre_translations": {}, "scanned_files": 0}

    scenes: list[dict] = []
    ui_items: list[dict] = []
    pre_translations: dict[str, str] = {}
    scanned_files = 0
    counts, skipped, failures = {}, [], []
    unreal_files = []
    total_count = 0
    supported_exts = {".json", ".csv", ".tsv", ".po", ".ini", ".yaml", ".yml", ".xml", ".txt"}

    for cur_dir, dirs, files in os.walk(root):
        rel_dir = os.path.relpath(cur_dir, root)
        depth = 0 if rel_dir == "." else rel_dir.count(os.sep) + 1
        dirs[:] = [
            d for d in sorted(dirs)
            if not d.startswith(".") and d.lower() not in _SKIP_DIRS
        ]
        if depth >= MAX_SCAN_DEPTH:
            dirs[:] = []

        folder = "/" + rel_dir.replace("\\", "/").lower() + "/"
        dir_parts = set(folder.split("/"))
        in_text_dir = bool(dir_parts & _TXT_ALLOW_DIR_HINTS)

        for fn in sorted(files):
            ext = os.path.splitext(fn)[1].lower()
            if (
                ("/content/paks/" in folder and ext in (".utoc", ".ucas", ".pak"))
                or ("/content/localization/" in folder and ext == ".locres")
            ):
                unreal_files.append(f"{rel_dir}/{fn}".replace("\\", "/"))
            if ext not in supported_exts:
                continue
            fp = os.path.join(cur_dir, fn)
            rel = os.path.relpath(fp, root).replace("\\", "/")
            if _is_document_or_config(rel):
                continue
            if ext == ".txt" and not in_text_dir:
                continue
            group = counts.setdefault(ext, dict(found=0, read=0, oversized=0, limited=0, failed=0))
            group['found'] += 1
            file_texts = None
            try:
                if scanned_files >= MAX_SCAN_FILES or total_count >= MAX_TOTAL_ITEMS:
                    group['limited'] += 1
                elif os.path.getsize(fp) > MAX_FILE_BYTES:
                    group['oversized'] += 1
                else:
                    scanned_files += 1
                    file_texts, file_tr = _extract_from_file(fp, rel, ext, in_text_dir=in_text_dir)
                    group['read'] += 1
                    if file_tr:
                        pre_translations.update(file_tr)
                    if not file_texts:
                        continue
            except (OSError, ValueError) as exc:
                group['failed'] += 1
                failures.append(dict(file=rel, reason=str(exc)))
            if file_texts is None:
                if len(skipped) < 20:
                    skipped.append(rel)
                continue
            entries = []
            for idx, row in enumerate(file_texts, 1):
                if total_count >= MAX_TOTAL_ITEMS:
                    group['limited'] += 1
                    break
                if isinstance(row, str):
                    row = dict(text=row, **classify_text(row))
                if row.get('raw_type') in ('generic_401', 'generic_405'):
                    row['context_speaker'] = '未知人物'
                elif 'raw_type' not in row and row['kind'] != 'unknown':
                    row['context_speaker'] = '未判定'
                total_count += 1
                entries.append({
                    "id": f"{rel}:{idx}",
                    "type": "generic_text",
                    "node": None,
                    "raw_type": 'generic_text',
                    "speaker_var": None,
                    "speaker": None,
                    **row,
                    "dst": "",
                })
            if entries:
                scenes.append({
                    "scene_id": f"{rel}::scan",
                    "file": rel,
                    "label": os.path.basename(rel),
                    "count": len(entries),
                    "entries": entries,
                })

    return {
        "scenes": scenes,
        "ui_items": ui_items,
        "pre_translations": pre_translations,
        "scanned_files": scanned_files, "failed_files": failures,
        "scan": {"types": counts, "skipped": skipped, "unreal_files": unreal_files},
    }
