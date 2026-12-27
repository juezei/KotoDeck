"""Wolf 文件覆盖率与本次提取来源。语言仅按目录名识别，按实际入选的 UI 归属计数。"""
from __future__ import annotations

from dataclasses import asdict, dataclass

_LANGUAGE_DIRS = {
    "zh": ("chinese", "zh", "zh-cn", "zh-tw", "zh-hans", "zh-hant", "中文", "简体中文", "繁體中文"),
    "ja": ("japanese", "ja", "jp", "ja-jp", "日本語"),
    "en": ("english", "en", "en-us", "en-gb"),
    "ko": ("korean", "ko", "ko-kr", "한국어"),
}
_LANGUAGES = {alias: code for code, aliases in _LANGUAGE_DIRS.items() for alias in aliases}
_LANGUAGE_NAMES = {"zh": "中文", "ja": "日文", "en": "英文", "ko": "韩文"}
_LABELS = {"mtool": "MTool 词典", "text": "明文", "map": "地图", "common_event": "公共事件", "database": "数据库"}


def directory_language(relative_dir: str) -> str | None:
    for part in reversed(relative_dir.split("/")):
        code = _LANGUAGES.get(part.lower().replace("_", "-"))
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
class LanguageCoverage:
    total: int = 0
    scanned: int = 0
    ui_items: int = 0


def extraction_report(coverage: dict[str, FileCoverage], languages: dict[str, LanguageCoverage],
                      scenes: list[dict], ui_items: list[dict], archives: list[str]) -> dict:
    # 事件按位置计数，UI 沿用提取时的跨文件去重和优先顺序。
    sources = dict.fromkeys(_LABELS, 0)
    scene_counts = {"map": 0, "common_event": 0}
    unique = {item["text"] for item in ui_items}
    choices = 0
    for scene in scenes:
        kind = "map" if scene["file"].lower().endswith(".mps") else "common_event"
        scene_counts[kind] += 1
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
    for kind, count in scene_counts.items():
        scanned = coverage[kind].scanned
        if scanned > count:
            reasons.append(f"已扫描 {scanned} 个{_LABELS[kind]}文件，其中 {scanned - count} 个未解析出对白或选项")

    mixed_items = sum(lang.ui_items > 0 for lang in languages.values()) > 1
    if languages:
        label = "检测到多语言目录" if len(languages) > 1 else "检测到语言目录"
        if mixed_items:
            label = "提取结果混合了多语言目录的文本"
        counts = []
        for code, lang in languages.items():
            amount = f"{lang.ui_items} 条" if lang.scanned else "未扫描"
            counts.append(f"{_LANGUAGE_NAMES[code]}{amount}")
        reasons.append(f"{label}（{'、'.join(counts)}），可能包含现成译文")
    for key, group in coverage.items():
        skips = []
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
