"""Wolf 外置文本按语言相对路径对照，保留原文、控制符和文件位置。"""
import os
import re
from collections import defaultdict

from core.common import CJK_RE, load_json, validate
from core.library.chinese_detector import is_confirmed_local_chinese_title
from core.translation.engine_tokens import WOLF_RE
from .binary_reader import _wolf_signature, is_meaningful_wolf_text
from .report import language_path


_STORY = re.compile(r"(?:mainScenario|scenario|story|bath|event|scene|answer|choice|dialogue)", re.I)
_CHOICE = re.compile(r"(?:answer|choice)", re.I)
_NUMBERED = re.compile(r'\d[^/]*\.txt$', re.I)
_COUNTER = re.compile(r'(?:×\s*\\v\[\d+\]|\\v\[\d+\]%)', re.I)
_FOREIGN = re.compile(r"[ぁ-ゖァ-ヺｦ-ﾝ가-힣�]")
_LANGUAGE_FILE_LIMIT = 50000
_TRADITIONAL = re.compile(r"(?:^|/)(?:cht|tchinese|繁體中文|[^/]+[-_](?:tw|hant))(?:/|$)", re.I)


def chinese(text, *, localized=False):
    plain = WOLF_RE.sub("", text)
    if _FOREIGN.search(plain) or not CJK_RE.search(plain):
        return False
    return localized or is_confirmed_local_chinese_title(plain.replace("ー", "").replace("・", ""))


def _inventory(folders, requested, selected, coverage):
    files = []
    targets = defaultdict(list)
    for folder, code, names in sorted(folders, key=lambda item: item[0].count("/")):
        if code and code != selected and (code != "zh" or selected == "unlocalized"):
            coverage.skipped_language += len(names)
            continue
        for name in names:
            rel = f"{folder}/{name}"
            key = language_path(folder, name) if code else None
            if code == "zh" and selected != "zh":
                targets[key].append(rel)
            else:
                files.append((rel, code, key))
    # 同语言的重复键没有足够证据配对。中文有简繁两个版本时优先简体。
    counts = defaultdict(int)
    for _, _, key in files:
        counts[key] += 1
    for rel, code, key in files:
        matches = targets.get(key)
        target = None
        if matches and counts[key] == 1:
            target = min(matches, key=lambda path: (bool(_TRADITIONAL.search(path)), path))
            coverage.skipped_language += len(targets.pop(key)) - 1
        yield rel, code, target
    for paths in targets.values():
        if requested == "auto":
            for rel in paths:
                yield rel, "zh", None
        else:
            coverage.skipped_language += len(paths)


def _json_rows(value, path=()):
    if isinstance(value, str):
        yield path, value.strip()
    elif isinstance(value, (list, dict)):
        pairs = value.items() if isinstance(value, dict) else enumerate(value)
        for key, child in pairs:
            yield from _json_rows(child, (*path, key))


def _read(path, code):
    if path.lower().endswith(".json"):
        return dict(_json_rows(load_json(path)))
    with open(path, "rb") as stream:
        raw = stream.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("gb18030" if code == "zh" else "cp932")
    return dict(enumerate(text.splitlines(), 1))


def _block(rows):
    return "\n".join(rows.values()).strip()


def _story_entry(item, name, text):
    plain = WOLF_RE.sub("", text).strip()
    signature = _wolf_signature(text) or _wolf_signature(plain)
    if _CHOICE.match(name):
        kind = "choice"
    elif signature or plain.startswith(("「", "『", "“", '"')) or re.match(r"mainScenario", name, re.I):
        kind = "dialogue"
        item.update(signature or {})
    else:
        kind = "narration"
    item.update(type=kind, raw_type="wolf_text", line=1)
    if plain != text:
        item.setdefault("dialogue_text", plain)
    return dict(scene_id=item["file"], file=item["file"], label=os.path.splitext(name)[0], count=1, entries=[item])


def scan_plain(root, folders, requested, selected, coverage, languages, record_failure,
               stop, *, max_bytes, max_general, max_items):
    general = localized = 0
    emitted = {True: 0, False: 0}

    def read(rel, code):
        nonlocal general, localized
        if (code and localized >= _LANGUAGE_FILE_LIMIT) or (not code and general >= max_general):
            coverage.skipped_file_limit += 1
            return {}
        try:
            path = os.path.join(root, rel)
            if os.path.getsize(path) > max_bytes:
                coverage.skipped_size += 1
                return {}
            rows = _read(path, code)
        except (OSError, ValueError, RecursionError) as exc:
            record_failure(coverage, rel, exc)
            return {}
        coverage.scanned += 1
        if code:
            localized += 1
            languages[code].scanned += 1
        else:
            general += 1
        return rows

    for rel, code, target in _inventory(folders, requested, selected, coverage):
        if stop and stop.is_set():
            return
        localized_file = bool(code)
        if emitted[localized_file] >= max_items:
            coverage.skipped_item_limit += 2 if target else 1
            continue
        rows = read(rel, code)
        translations = read(target, "zh") if target else {}
        name = os.path.basename(rel)
        if code and name.lower().endswith(".txt"):
            block = _block(rows)
            story = bool(_STORY.match(name) or _wolf_signature(block)
                         or block.startswith(("「", "『", "“", r"\E")))
            if len(block) <= 2000 and (story or (target and _NUMBERED.search(name) and len(rows) > 1)):
                rows = {1: block}
                translations = {1: _block(translations)}
            else:
                story = False
                if len(rows) != len(translations):
                    translations = {}
        else:
            story = False
        idx = 0
        for key, value in rows.items():
            text = value.strip()
            display = target and (_COUNTER.search(text) or (text.startswith(r'\E') and re.search(r'[…！？♪]', text)))
            if (text.startswith('/') or (not code and len(text) > 500)
                    or not (is_meaningful_wolf_text(text) or (display and len(text) <= 2000))):
                continue
            if emitted[localized_file] >= max_items:
                coverage.truncated += 1
                break
            idx += 1
            emitted[localized_file] += 1
            item = dict(id=f"{rel}:{idx}", file=rel, type="wolf_text", text=text, dst="")
            if isinstance(key, int):
                item["line"] = key
            if code:
                item["language"] = code
            dst = translations.get(key, "").strip()
            if dst and chinese(dst, localized=True) and not validate(text, dst, engine="wolf"):
                item.update(dst=dst, translation_source="builtin", translation_file=target)
            elif code == "zh" and chinese(text, localized=True) and not validate(text, text, engine="wolf"):
                item.update(dst=text, translation_source="builtin")
            yield item, _story_entry(item, name, text) if story else None
