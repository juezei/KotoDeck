"""KotoDeck source file size governance check (F3).

Rules:
- SIZE-001 (new-file-over-limit):
    Any source file in scope exceeding `max_lines` (500) that is not listed in
    `legacy_baselines` or `exceptions` fails the check.
    Positive example: `core/library/analytics.py` (<= 500 lines).
    Negative example: a new module `core/library/huge.py` (520 lines).

- SIZE-002 (legacy-file-growth):
    A legacy oversized file listed in `legacy_baselines` must NOT exceed its
    recorded line count.
    Positive example: `core/library/saves.py` stays at 696 lines.
    Negative example: `core/library/saves.py` grows to 705 lines.

- SIZE-003 (legacy-baseline-ratchet):
    When a legacy oversized file shrinks below its recorded baseline (or drops
    at/below `max_lines`), `scripts/file_size_baseline.json` must be manually
    lowered (or the entry removed) to lock in the improvement.
    Note: This script intentionally has NO auto-rewrite flag.

- SIZE-004 (invalid-exception-entry):
    Every entry in `exceptions` must specify non-empty `path`, `reason`, and
    `review_condition`.

Files exceeding `warn_lines` (400) and within limits emit a `[WARN]` notice.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

SKIP_DIRS = {
    "__pycache__",
    "node_modules",
    "dist",
    "target",
    ".git",
    ".venv",
    "venv",
}


def count_lines(path: Path) -> int:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    return len(text.splitlines())


def iter_scope_files(root: Path, scope_dirs: list[str], extensions: set[str]) -> list[tuple[str, Path]]:
    results: list[tuple[str, Path]] = []
    for scope in scope_dirs:
        base = root / scope
        if not base.exists():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file():
                continue
            if any(part in SKIP_DIRS for part in p.relative_to(root).parts):
                continue
            if p.suffix.lower() not in extensions:
                continue
            rel = p.relative_to(root).as_posix()
            results.append((rel, p))
    results.sort(key=lambda item: item[0])
    return results


def check_file_sizes(root: Path, baseline_path: Path) -> tuple[list[str], list[str], int]:
    config = json.loads(baseline_path.read_text(encoding="utf-8-sig"))
    warn_lines = int(config.get("warn_lines", 400))
    max_lines = int(config.get("max_lines", 500))
    scope_dirs = list(config.get("scope_dirs", []))
    extensions = {ext.lower() for ext in config.get("extensions", [])}
    legacy_baselines: dict[str, int] = {
        k.replace("\\", "/"): int(v) for k, v in config.get("legacy_baselines", {}).items()
    }
    raw_exceptions = config.get("exceptions", [])

    errors: list[str] = []
    warnings: list[str] = []
    exceptions: dict[str, dict] = {}

    for idx, item in enumerate(raw_exceptions):
        if not isinstance(item, dict):
            errors.append(
                f"[SIZE-004] {baseline_path.as_posix()} (exceptions[{idx}]): "
                "Exception entry must be a JSON object with path, reason, and review_condition."
            )
            continue
        ex_path = str(item.get("path", "")).replace("\\", "/").strip()
        reason = str(item.get("reason", "")).strip()
        review_cond = str(item.get("review_condition", "")).strip()
        if not ex_path or not reason or not review_cond:
            errors.append(
                f"[SIZE-004] {baseline_path.as_posix()} (exceptions[{idx}]): "
                "Every exception must provide non-empty 'path', 'reason', and 'review_condition'. "
                "Fix: document why this file is exempt and when it should be re-evaluated."
            )
            continue
        exceptions[ex_path] = item

    files = iter_scope_files(root, scope_dirs, extensions)
    seen_rels: set[str] = set()

    for rel, path in files:
        seen_rels.add(rel)
        lines = count_lines(path)

        if rel in exceptions:
            if lines > warn_lines:
                warnings.append(
                    f"[EXEMPT] {rel}: {lines} lines (reason: {exceptions[rel]['reason']}; "
                    f"review: {exceptions[rel]['review_condition']})"
                )
            continue

        if rel in legacy_baselines:
            baseline = legacy_baselines[rel]
            if lines > baseline:
                errors.append(
                    f"[SIZE-002] {rel}:1: {lines} lines exceeds legacy baseline {baseline} (+{lines - baseline}).\n"
                    f"  Rule   : Legacy oversized files must not grow beyond baseline.\n"
                    f"  Fix    : Extract new logic into a focused helper module (<= {max_lines} lines) "
                    f"instead of expanding {rel}. Do NOT raise the baseline."
                )
            elif lines <= max_lines:
                errors.append(
                    f"[SIZE-003] {rel}:1: {lines} lines is now within limit (<= {max_lines}; "
                    f"recorded legacy baseline: {baseline}).\n"
                    f"  Rule   : Legacy baseline must be ratcheted down when files shrink.\n"
                    f"  Fix    : Remove '{rel}' from legacy_baselines in scripts/file_size_baseline.json."
                )
            elif lines < baseline:
                errors.append(
                    f"[SIZE-003] {rel}:1: {lines} lines shrank below legacy baseline {baseline} "
                    f"(-{baseline - lines}).\n"
                    f"  Rule   : Legacy baseline must be ratcheted down when files shrink.\n"
                    f"  Fix    : Manually update '{rel}' in scripts/file_size_baseline.json from {baseline} to {lines}."
                )
            else:
                warnings.append(f"[LEGACY] {rel}: {lines}/{baseline} lines (tracked for F11 split)")
            continue

        if lines > max_lines:
            errors.append(
                f"[SIZE-001] {rel}:1: {lines} lines exceeds limit {max_lines} (+{lines - max_lines}).\n"
                f"  Rule   : Source files must stay within {max_lines} lines (warn > {warn_lines}).\n"
                f"  Fix    : Split {rel} into smaller single-responsibility modules."
            )
        elif lines > warn_lines:
            warnings.append(
                f"[WARN] {rel}: {lines} lines (> {warn_lines} warning threshold; limit {max_lines})"
            )

    for rel, baseline in sorted(legacy_baselines.items()):
        if rel not in seen_rels:
            errors.append(
                f"[SIZE-003] {rel}:1: legacy baseline entry ({baseline} lines) no longer exists in scope.\n"
                f"  Rule   : Remove stale entries from legacy_baselines.\n"
                f"  Fix    : Delete '{rel}' from scripts/file_size_baseline.json."
            )

    return errors, warnings, len(files)


def main(argv: list[str] | None = None) -> int:
    default_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Check KotoDeck source file line count limits.")
    parser.add_argument("--root", type=Path, default=default_root, help="Repository root directory")
    parser.add_argument(
        "--baseline",
        type=Path,
        default=None,
        help="Path to file_size_baseline.json (default: <root>/scripts/file_size_baseline.json)",
    )
    args = parser.parse_args(argv)

    root = args.root.resolve()
    baseline = (args.baseline or (root / "scripts" / "file_size_baseline.json")).resolve()
    if not baseline.is_file():
        print(f"[FAIL] Missing baseline config: {baseline}", file=sys.stderr)
        return 2

    errors, warnings, total_files = check_file_sizes(root, baseline)

    for msg in warnings:
        print(msg)

    if errors:
        print(f"\n[FAIL] File size governance check failed with {len(errors)} violation(s):", file=sys.stderr)
        for err in errors:
            print(err, file=sys.stderr)
        return 1

    print(f"[OK] File size check passed ({total_files} files scanned, {len(warnings)} notice(s)).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
