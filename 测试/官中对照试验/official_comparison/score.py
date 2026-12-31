"""Compare an independent reference with the workbench API's exact source keys."""
from __future__ import annotations

import json
from collections import Counter, defaultdict

from reference import SCHEMA, fingerprint_id, now


def _address(row: dict, reference: bool) -> tuple[str, str] | None:
    file = row.get("file")
    position = row.get("api_position") if reference else row.get("position")
    if not file or position is None or position == "":
        return None
    address = json.dumps(position, ensure_ascii=False, separators=(",", ":")) if isinstance(position, list) else str(position)
    return str(file).replace("\\", "/"), address


def _attributes(expected: dict, at_position: list[dict]) -> dict:
    result = {}
    for key in ("kind", "speaker"):
        if key not in expected:
            continue
        field = "speaker_id" if key == "speaker" and expected.get("speaker_field") == "speaker_id" else key
        values = sorted({item[field] for item in at_position if item.get(field) not in (None, "", "unknown", "未知人物")})
        if not values:
            status = "unknown"
        elif len(values) > 1:
            status = "ambiguous"
        else:
            status = "match" if expected[key] == values[0] else "different"
        result[key] = {"status": status, "observed": values}
    return result


def _translation(expected: dict, actual: dict | None, variants: list[str]) -> str:
    if options := expected.get("dst_variants"):
        if actual is None:
            return "source_missing"
        if actual["dst"] in options or (expected["dst"] and actual["dst"] == expected["dst"]):
            return "matching_variant"
        return "different" if actual["dst"] else "variant_ambiguous"
    if not expected["dst"]:
        return "no_reference"
    if actual is None:
        return "source_missing"
    dst = actual["dst"]
    if dst == expected["dst"]:
        return "match"
    if len(variants) > 1 and (not dst or dst in variants):
        return "variant_ambiguous"
    return "different" if dst else "empty"


def _source_translation(actual: dict | None, variants: list[str]) -> str:
    if not variants:
        return "no_reference"
    if actual is None:
        return "source_missing"
    if actual["dst"] in variants:
        return "match" if len(variants) == 1 else "matching_variant"
    if not actual["dst"]:
        return "variant_ambiguous" if len(variants) > 1 else "empty"
    return "different"


def _row(expected: dict, actual: dict | None, variants: list[str], at_address: list[dict], positions_available: bool) -> dict:
    at_position = [item for item in at_address if item["src"] == expected["src"]]
    if at_position:
        position = "match"
    elif at_address:
        position = "source_different"
    elif positions_available and _address(expected, reference=True) is not None:
        position = "missing"
    else:
        position = "unknown"
    context = {item["context_dst"] for item in at_position if item.get("context_dst")}
    translated = _translation(expected, actual, variants)
    if len(context) == 1:
        translated = _translation(expected, {"dst": next(iter(context))}, [expected["dst"]])
    elif len(context) > 1 and (expected["dst"] or expected.get("dst_variants")):
        translated = "variant_ambiguous"
    return {
        **expected,
        "src_status": "missing" if actual is None else "match",
        "dst_status": translated,
        "observed_dst": next(iter(context)) if len(context) == 1 else actual["dst"] if actual is not None else None,
        "observed_context_dsts": sorted(context),
        "position_status": position,
        "observed_at_position": sorted({item["src"] for item in at_address}),
        "attributes": _attributes(expected, at_position),
    }


def _counts(values) -> dict:
    return dict(sorted(Counter(values).items()))


def compare(reference: dict, observed: dict, build: dict) -> dict:
    expected = [row for row in reference["rows"] if row.get("reference_group") != "target_only"]
    actual = {item["src"]: item for item in observed["entries"]}
    if len(actual) != len(observed["entries"]):
        raise ValueError("unique-row API returned duplicate source keys")
    positions = defaultdict(list)
    files = set()
    for row in observed.get("positions", []):
        address = _address(row, reference=False)
        if address is not None:
            files.add(address[0])
            positions[address].append(row)
    by_src = defaultdict(set)
    for row in expected:
        variants = by_src[row["src"]]
        if row["dst"]:
            variants.add(row["dst"])
        variants.update(row.get("dst_variants", ()))
    sources = [
        {
            "src": src, "expected_dsts": sorted(variants),
            "src_status": "match" if src in actual else "missing",
            "dst_status": _source_translation(actual.get(src), sorted(variants)),
        }
        for src, variants in sorted(by_src.items())
    ]
    rows = []
    for row in expected:
        address = _address(row, reference=True)
        # Ren'Py translation blocks cite .rpy even in bytecode-only installations.
        # Match only the same file and line, never a shadowed script or a different source key.
        if (observed['engine'] == 'renpy' and address and address[0].endswith('.rpy')
                and address[0] not in files and address[0] + 'c' in files):
            address = address[0] + 'c', address[1]
        rows.append(_row(row, actual.get(row["src"]), sorted(by_src[row["src"]]), positions.get(address, []),
                         positions_available="positions" in observed))
    outside = [actual[src] for src in sorted(actual.keys() - by_src.keys())]
    project = observed["project"]
    return {
        "schema": SCHEMA, "run_at": now(), "case": reference["case"], "reference_id": fingerprint_id(reference),
        "build": build, "engine": observed["engine"],
        "project": {key: project[key] for key in (
            "total_unique", "translated", "missing", "has_chinese", "existing_chinese_count", "pending_count",
            "chinese_localization", "existing_chinese", "last_extract_reason",
            "extraction_summary", "coverage_summary", "source_language",
        ) if key in project},
        "counts": {
            "reference_rows": len(expected), "reference_unique_sources": len(by_src),
            "reference_rows_by_group": _counts(row.get("reference_group", "game") for row in expected),
            "api_unique_sources": len(actual), "api_positions": len(observed.get("positions", [])),
            "api_rows_with_dst": sum(bool(row["dst"]) for row in actual.values()),
            "source": _counts(row["src_status"] for row in sources),
            "dst_unique_source": _counts(row["dst_status"] for row in sources),
            "dst_reference_row": _counts(row["dst_status"] for row in rows),
            "position": _counts(row["position_status"] for row in rows),
            "kind": _counts(row["attributes"]["kind"]["status"] for row in rows if "kind" in row["attributes"]),
            "speaker": _counts(row["attributes"]["speaker"]["status"] for row in rows if "speaker" in row["attributes"]),
            "outside_reference": len(outside),
        },
        "sources": sources, "rows": rows, "outside_reference": outside,
    }


def _delta_status(before: str, after: str) -> str:
    good = {"match", "matching_variant"}
    bad = {"missing", "source_missing", "source_different", "empty", "different"}
    if before in bad and after in good:
        return "fixed"
    if before in good and after in bad:
        return "regressed"
    return "changed"


def _assessments(row: dict) -> dict:
    values = {key: (row[key], None) for key in ("src_status", "dst_status", "position_status")}
    values["dst_status"] = (row["dst_status"], (row["observed_dst"], row.get("observed_context_dsts", [])))
    values["position_status"] = (row["position_status"], row["observed_at_position"])
    values.update({key: (value["status"], value["observed"]) for key, value in row["attributes"].items()})
    return values


def delta(previous: dict, current: dict) -> dict:
    if previous.get("schema") != SCHEMA or previous.get("reference_id") != current["reference_id"]:
        raise ValueError("previous report uses a different reference or game input fingerprint")
    old_rows = {row["position"]: row for row in previous["rows"]}
    changes = []
    remaining = Counter()
    for row in current["rows"]:
        key = row["position"]
        before = _assessments(old_rows[key])
        for field, (status, value) in _assessments(row).items():
            old_status, old_value = before[field]
            if (old_status, old_value) != (status, value):
                changes.append({
                    "position": key, "field": field, "status": _delta_status(old_status, status),
                    "before": old_status, "after": status, "old_value": old_value, "new_value": value,
                })
            elif status in {"missing", "source_missing", "source_different", "empty", "different", "variant_ambiguous"}:
                remaining[field] += 1
    old_outside = {row["src"] for row in previous["outside_reference"]}
    new_outside = {row["src"] for row in current["outside_reference"]}
    return {
        "previous_build": previous["build"], "previous_run_at": previous["run_at"],
        "changes": changes, "change_counts": _counts(row["status"] for row in changes),
        "unchanged_issues_by_field": dict(remaining),
        "new_outside_reference": sorted(new_outside - old_outside),
        "removed_outside_reference": sorted(old_outside - new_outside),
    }
