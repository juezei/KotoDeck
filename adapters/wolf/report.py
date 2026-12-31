"""Wolf 文件覆盖率与本次提取来源。语言仅按目录名识别，按实际入选的 UI 归属计数。"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

_LANGUAGE_DIRS = {
    "zh": ("chinese", "chs", "cht", "zho", "chi", "schinese", "tchinese", "zh", "中文", "简体中文", "繁體中文"),
    "ja": ("japanese", "ja", "jp", "jpn", "日本語"),
    "en": ("english", "en", "eng"),
    "ko": ("korean", "ko", "kor", "한국어"),
}
_LANGUAGES = {alias: code for code, aliases in _LANGUAGE_DIRS.items() for alias in aliases}
_LANGUAGE_NAMES = {"zh": "中文", "ja": "日文", "en": "英文", "ko": "韩文"}
SOURCE_LANGUAGES = ("auto", *_LANGUAGE_NAMES, "unlocalized")
_LABELS = {"mtool": "MTool 词典", "text": "明文", "map": "地图", "common_event": "公共事件", "database": "数据库"}


_LOCALE_SUFFIX = re.compile(r"(?:[-_ ]+|\s*\()(?:us|uk|gb|jp|kr|cn|tw|hk|hans|hant|simplified|traditional)\)?$")
_BACKUP_SUFFIX = re.compile(r"(?:^|[._ -]+|\s*\()(?:backup|bak|old|备份)\)?[._ 0-9-]*$")


def _language(part: str) -> str | None:
    return _LANGUAGES.get(_LOCALE_SUFFIX.sub("", part.lower()))


def is_language_backup(part: str) -> bool:
    name = part.lower()
    match = _BACKUP_SUFFIX.search(name)
    return bool(match and (not match.start() or _language(name[:match.start()])))


def directory_language(relative_dir: str) -> str | None:
    for part in reversed(relative_dir.replace("\\", "/").split("/")):
        code = _language(part)
        if code:
            return code
    return None


@dataclass
class FileCoverage:
    total: int = 0
    scanned: int = 0
    skipped_size: int = 0
    skipped_file_limit: int = 0
    skipped_item_limit: int = 0
    failed: int = 0
    truncated: int = 0  # 已读取但条目达到上限的文件，包含在 scanned 中


@dataclass
class TextCoverage(FileCoverage):
    skipped_language: int = 0


@dataclass
class LanguageCoverage:
    total: int = 0
    scanned: int = 0
    ui_items: int = 0


def select_language(requested: str, languages: dict[str, LanguageCoverage]) -> str:
    if requested == "auto":
        return next((code for code in ("ja", "en", "ko", "zh") if code in languages), "unlocalized")
    return requested if requested in languages else "unlocalized"


def extraction_report(coverage: dict[str, FileCoverage], languages: dict[str, LanguageCoverage],
                      scenes: list[dict], ui_items: list[dict], archives: list[str],
                      source_language: str, effective_language: str) -> dict:
    # 事件按位置计数，UI 沿用提取时的跨文件去重和优先顺序。
    sources = dict.fromkeys(_LABELS, 0)
    files_with_text = {"map": set(), "common_event": set()}
    unique = {item["text"] for item in ui_items}
    choices = 0
    for scene in scenes:
        kind = "map" if scene["file"].lower().endswith(".mps") else "common_event"
        files_with_text[kind].add(scene["file"])
        sources[kind] += scene["count"]
        for entry in scene["entries"]:
            unique.add(entry["text"])
            if entry["type"] == "choice":
                choices += 1
    ui_types = {"wolf_mtool": "mtool", "wolf_text": "text", "wolf_dat": "database"}
    for item in ui_items:
        sources[ui_types[item["type"]]] += 1
    sources["localized"] = sum(lang.ui_items for lang in languages.values())
    sources["text"] -= sources["localized"]

    reasons = []
    if archives and not any(group.total for group in coverage.values()):
        reasons.append("仅检测到 .wolf 封包，未发现可扫描的散文件或 MTool 词典")
    elif not scenes and not ui_items:
        reasons.append("未从 Wolf 散文件或 MTool 词典中提取到文本")
    elif not scenes:
        parts = [f"{_LABELS[key]} {sources[key]} 条" for key in ("mtool", "text", "database") if sources[key]]
        if sources["localized"]:
            parts.append(f"语言目录 {sources['localized']} 条")
        reasons.append(f"仅提取到{'、'.join(parts)}，未解析出剧情场景")
    for kind, files in files_with_text.items():
        count = len(files)
        scanned = coverage[kind].scanned
        if scanned > count:
            reasons.append(f"已扫描 {scanned} 个{_LABELS[kind]}文件，其中 {scanned - count} 个未解析出对白或选项")

    mixed_items = sum(lang.ui_items > 0 for lang in languages.values()) > 1
    if effective_language == "unlocalized":
        if source_language in _LANGUAGE_NAMES:
            reasons.append(f"未发现{_LANGUAGE_NAMES[source_language]}目录的明文，仅扫描通用项")
        elif languages:
            reasons.append("仅扫描通用项")
    else:
        mode = "自动选择" if source_language == "auto" else "已选择"
        reasons.append(f"{mode}{_LANGUAGE_NAMES[effective_language]}目录及通用项")
        if effective_language == "zh":
            reasons.append("中文目录可能已有汉化，请避免重复付费翻译")
    if languages:
        label = "多语言目录" if len(languages) > 1 else "语言目录"
        counts = [f"{_LANGUAGE_NAMES[code]} {lang.scanned}/{lang.total} 个文件、{lang.ui_items} 条"
                  for code, lang in languages.items()]
        reasons.append(f"{label}（{'、'.join(counts)}）")
    for key, group in coverage.items():
        skips = []
        if isinstance(group, TextCoverage) and group.skipped_language:
            skips.append(f"按语言跳过 {group.skipped_language} 个")
        if group.skipped_file_limit:
            skips.append(f"达到文件数上限，扫描截断，跳过 {group.skipped_file_limit} 个")
        if group.skipped_size:
            skips.append(f"超出大小限制跳过 {group.skipped_size} 个")
        if group.skipped_item_limit:
            skips.append(f"条目上限跳过 {group.skipped_item_limit} 个")
        if group.truncated:
            skips.append(f"{group.truncated} 个文件达到条目上限，内容可能截断")
        if group.failed:
            skips.append(f"读取失败 {group.failed} 个")
        if skips:
            reasons.append(f"{_LABELS[key]}已扫描 {group.scanned}/{group.total} 个文件（{'、'.join(skips)}）")
    if archives:
        reasons.append(f"未读取 {len(archives)} 个 .wolf 封包（{', '.join(archives[:3])}）")
    if archives or not scenes:
        reasons.append("可使用局内 OCR 伴随窗")
    positions = sources["map"] + sources["common_event"]
    return {
        "source_language": source_language,
        "effective_language": effective_language,
        "source_counts": sources,
        "unique_sources": len(unique),
        "duplicate_positions": positions + len(ui_items) - len(unique),
        "dialogue_count": positions - choices,
        "choice_count": choices,
        "coverage": {key: asdict(group) for key, group in coverage.items()},
        "languages": {code: asdict(lang) for code, lang in languages.items()},
        "mixed_languages": len(languages) > 1,
        "mixed_language_items": mixed_items,
        "truncated": any(group.skipped_file_limit or group.skipped_size or group.skipped_item_limit or group.truncated
                         for group in coverage.values()),
        "reason": "；".join(reasons),
    }
