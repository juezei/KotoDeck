"""Compatibility matrix schema, verification harness, and Markdown renderer (F13).

Supports:
- Structured validation of compatibility records (game, engine, KotoDeck version,
  plugin environment, tested date, display, save/load, uninstall).
- Enforcing explicit '待验证' status for untested entries without fabricating results.
- Running non-destructive engine smoke verification against external authorized game
  copies (outside the repository) and updating a local compatibility record file.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

SUPPORTED_ENGINES = ("renpy", "rpgmaker", "tyrano", "unity", "generic")
REQUIRED_FIELDS = (
    "id",
    "game_title",
    "engine",
    "engine_version",
    "kotodeck_version",
    "plugin_env",
    "tested_date",
    "display_status",
    "save_load_status",
    "unmount_status",
    "notes",
)
VALID_CHECK_VALUES = ("通过", "部分通过", "失败", "不适用", "待验证")


def validate_matrix_records(records: list[dict[str, Any]]) -> list[str]:
    """Validate structured compatibility matrix records."""
    errors: list[str] = []
    seen_ids: set[str] = set()
    for idx, rec in enumerate(records):
        if not isinstance(rec, dict):
            errors.append(f"records[{idx}]: must be an object")
            continue
        rid = str(rec.get("id") or "").strip()
        if not rid:
            errors.append(f"records[{idx}]: missing 'id'")
        elif rid in seen_ids:
            errors.append(f"records[{idx}]: duplicate id '{rid}'")
        else:
            seen_ids.add(rid)

        for field in REQUIRED_FIELDS:
            if field not in rec or not isinstance(rec[field], str) or not rec[field].strip():
                errors.append(f"records[{idx}] ({rid or '?'}): missing or empty field '{field}'")

        eng = str(rec.get("engine") or "").strip().lower()
        if eng and eng not in SUPPORTED_ENGINES:
            errors.append(f"records[{idx}] ({rid}): unsupported engine '{eng}'")

        for status_field in ("display_status", "save_load_status", "unmount_status"):
            val = str(rec.get(status_field) or "").strip()
            if val and val not in VALID_CHECK_VALUES:
                errors.append(
                    f"records[{idx}] ({rid}): invalid {status_field}={val!r}, allowed={VALID_CHECK_VALUES}"
                )

        # If any dimension is verified (not '待验证'), tested_date must be an ISO date YYYY-MM-DD
        statuses = [str(rec.get(f) or "").strip() for f in ("display_status", "save_load_status", "unmount_status")]
        tdate = str(rec.get("tested_date") or "").strip()
        if all(s == "待验证" for s in statuses):
            if tdate != "待验证":
                errors.append(f"records[{idx}] ({rid}): untested record must set tested_date='待验证'")
        else:
            try:
                date.fromisoformat(tdate)
            except ValueError:
                errors.append(f"records[{idx}] ({rid}): tested_date must be YYYY-MM-DD when verified, got {tdate!r}")

    return errors


def render_matrix_markdown(records: list[dict[str, Any]]) -> str:
    """Render structured compatibility records as a deterministic Markdown table."""
    lines = [
        "| 游戏 / 样本 | 引擎与版本 | 软件版本 | 插件 / 运行环境 | 实测日期 | 局内显示 | 存读档 | 卸载还原 | 备注 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in records:
        eng_cell = f"`{r['engine']}` ({r['engine_version']})"
        lines.append(
            f"| {r['game_title']} | {eng_cell} | {r['kotodeck_version']} | {r['plugin_env']} | "
            f"{r['tested_date']} | {r['display_status']} | {r['save_load_status']} | {r['unmount_status']} | {r['notes']} |"
        )
    return "\n".join(lines) + "\n"


def _snapshot_tree_hashes(root: Path) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            rel = p.relative_to(root).as_posix()
            with p.open('rb') as stream:
                hashes[rel] = hashlib.file_digest(stream, 'sha256').hexdigest()
    return hashes


def verify_external_game_copy(
    source_game_dir: Path,
    *,
    expected_engine: str | None = None,
    kotodeck_version: str = "",
) -> dict[str, Any]:
    """Copy an external authorized game directory into an isolated sandbox and verify detect -> extract -> mount -> unmount."""
    src = source_game_dir.resolve()
    if not src.is_dir():
        raise FileNotFoundError(f"External game directory not found: {src}")

    # Prevent running against directories inside the source repository
    if src.is_relative_to(ROOT_DIR):
        raise ValueError(f"Authorized real game copies must reside outside the repository: {src}")

    import core.common as _common
    from adapters import detect_adapter, get_adapter
    from core.library.project import Project

    with tempfile.TemporaryDirectory(prefix="kotodeck_f13_compat_") as tmp:
        tmp_path = Path(tmp)
        sandbox_game = tmp_path / "game_copy"
        sandbox_projects = tmp_path / "projects"
        shutil.copytree(src, sandbox_game)
        before_hashes = _snapshot_tree_hashes(sandbox_game)

        ad = detect_adapter(str(sandbox_game))
        if ad is None and expected_engine == 'generic':
            ad = get_adapter('generic')
        if ad is None:
            raise RuntimeError(f"Unable to detect game engine for {src}")
        if expected_engine and ad.name != expected_engine:
            raise RuntimeError(f"Detected engine {ad.name!r} != expected {expected_engine!r}")

        proj = Project("compat_probe", projects_dir=sandbox_projects)
        proj.save_meta(name=src.name, engine=ad.name, game_dir=str(sandbox_game))
        ad.extract(proj, str(sandbox_game))
        sources = list(_common.unique_source_texts(
            _common.load_json(proj.contexts_path, {}), _common.load_json(proj.ui_path, {})
        ))

        if ad.name != "generic":
            if not sources:
                raise RuntimeError(f'{ad.name}: no translatable text extracted')
            # Exercise a real extracted key without discarding engine placeholders.
            sample = sources[0]
            probe = '\u6d4b\u8bd5' + ''.join(_common.tokens(sample, ad.name))
            proj.update_cache({sample: probe}, source='manual', status='locked')
            mounted = ad.install_hook(proj, str(sandbox_game))
            if mounted.get('skipped') or not mounted.get('entries'):
                raise RuntimeError('No dictionary entries mounted')
            ad.uninstall_hook(proj, str(sandbox_game))
            after_hashes = _snapshot_tree_hashes(sandbox_game)
            if after_hashes != before_hashes:
                diff_keys = sorted(k for k in before_hashes.keys() | after_hashes.keys()
                                   if before_hashes.get(k) != after_hashes.get(k))
                raise RuntimeError(f"Unmount left file differences in sandbox copy: {diff_keys[:10]}")
            unmount_status = "通过"
        else:
            unmount_status = "不适用"

        return {
            "game_title": src.name,
            "engine": ad.name,
            "kotodeck_version": kotodeck_version or _common.APP_VERSION,
            "tested_date": date.today().isoformat(),
            "extracted_unique": len(sources),
            "unmount_status": unmount_status,
            "display_status": "待验证",
            "save_load_status": "待验证",
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate or update KotoDeck compatibility matrix records (F13).")
    parser.add_argument("--matrix-json", type=Path, default=None, help="Path to JSON compatibility matrix file")
    parser.add_argument("--verify-game-dir", type=Path, default=None, help="External authorized game copy to smoke-test")
    parser.add_argument("--expected-engine", type=str, default="", help="Expected engine name when verifying game dir")
    parser.add_argument("--render-md", action="store_true", help="Print rendered Markdown table for --matrix-json")
    args = parser.parse_args(argv)

    if args.matrix_json is not None:
        raw = json.loads(args.matrix_json.read_text(encoding="utf-8"))
        records = raw.get("records", raw) if isinstance(raw, dict) else raw
        if not isinstance(records, list):
            print("[FAIL] Compatibility matrix JSON must contain a list of records.", file=sys.stderr)
            return 1
        errs = validate_matrix_records(records)
        if errs:
            print(f"[FAIL] Compatibility matrix validation failed ({len(errs)} error(s)):", file=sys.stderr)
            for e in errs:
                print(f"  - {e}", file=sys.stderr)
            return 1
        if args.render_md:
            print(render_matrix_markdown(records))
        else:
            print(f"[OK] Compatibility matrix validated ({len(records)} record(s)).")

    if args.verify_game_dir is not None:
        res = verify_external_game_copy(
            args.verify_game_dir,
            expected_engine=args.expected_engine.strip() or None,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
