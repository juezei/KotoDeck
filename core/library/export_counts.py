"""按各格式实际导出的词条统计本作命中、额外词条与待翻模板。"""


def export_counts(proj, written: dict[str, str]) -> dict[str, int]:
    matched = sum(1 for src in proj.extracted_sources() if src and written.get(src, "").strip())
    return {
        "entries_count": len(written),
        "matched_extracted_count": matched,
        "extra_entries_count": len(written) - matched,
    }


def export_mtool(adapter, proj, *, out_path=None, template_path=None, include_empty=False):
    result = adapter.export_mtool(
        proj, out_path=out_path, template_path=template_path, include_empty=include_empty,
    )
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
