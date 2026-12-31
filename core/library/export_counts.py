"""按各格式实际导出的词条统计本作命中、额外词条与待翻模板。"""
from pathlib import Path

from core.common import save_json, validate


def export_counts(proj, written: dict[str, str]) -> dict[str, int]:
    matched = sum(1 for src in proj.extracted_sources() if src and written.get(src, "").strip())
    return {
        "entries_count": len(written),
        "matched_extracted_count": matched,
        "extra_entries_count": len(written) - matched,
    }


def export_mtool(adapter, proj, *, out_path=None, template_path=None, include_empty=False):
    # This is a dictionary conversion, not an in-place change to a game's MTool files.
    game_dir = getattr(proj, 'meta', {}).get('game_dir')
    if out_path and game_dir and Path(out_path).resolve().is_relative_to(Path(game_dir).resolve()):
        raise ValueError('请将 MTool JSON 导出到游戏目录之外')
    result = adapter.export_mtool(
        proj, out_path=out_path, template_path=template_path, include_empty=include_empty,
    )
    if isinstance(result, dict) and result.get('skipped') and adapter.name in ('godot', 'rpgmaker_rgss'):
        result = _export_literal_mtool(proj, adapter.name, out_path, include_empty)
    if not isinstance(result, dict) or result.get("skipped"):
        return result
    # 适配器已按提取原文去重和校验。模板原文、角色名、元数据与占位符碎片均不能算已译。
    total = result["total"]
    matched = result["translated"]
    untranslated = result["missing"] if include_empty else 0
    return {
        **result,
        "entries_count": total,
        "matched_extracted_count": matched,
        "untranslated_count": untranslated,
        "extra_entries_count": total - matched - untranslated,
    }


def _export_literal_mtool(proj, engine, out_path, include_empty):
    sources = proj.extracted_sources()
    cached = proj.get_cached_many(sources)
    output = {src: dst for src, dst in cached.items() if not validate(src, dst, engine=engine)}
    translated = len(output)
    if include_empty:
        for src in sources:
            output.setdefault(src, src)
    target = out_path or proj.mtool_path
    if output:
        save_json(target, output, indent=4)
    return dict(out=target, total=len(output), translated=translated, missing=len(sources) - translated)
