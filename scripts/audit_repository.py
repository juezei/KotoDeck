"""Inventory repository files without following links or changing source/data.

Writes metadata CSV and a JSON summary to an explicitly separate output directory.
Only tracked source files and local workspace Git metadata are read for analysis.
No file is recommended for deletion merely because Git does not track it.
"""
from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import json
import os
import stat
import subprocess
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

SOURCE_EXTENSIONS = {".py", ".ts", ".vue", ".rs"}
GENERATED = {"node_modules", "target", "build", "dist", "__pycache__", ".ruff_cache", "gen"}


def git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", "--no-optional-locks", "-C", str(root), *args], capture_output=True, check=False)
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", "replace").strip())
    return result.stdout.decode("utf-8", "replace")


def category(parts: tuple[str, ...]) -> str:
    if ".git" in parts:
        return "git_metadata"
    if parts[:2] == ("cache", "repository-cleanup"):
        return "archived_workspaces_and_evidence"
    if parts[:2] == ("cache", "repository-audit"):
        return "audit_inventory"
    if parts[0].startswith(".kd") and len(parts) > 1:
        return "local_workspace"
    if parts[:2] == ("cache", "official-comparison"):
        return "comparison_materials_review_before_archiving"
    if parts[:2] == ("cache", "document-cleanup"):
        return "document_backup_and_evidence"
    if parts[0] in {"config", "projects", "saves", "封面名字对照"} or parts[:2] == ("cache", "catalog"):
        return "local_data_keep"
    if any(part in GENERATED for part in parts) or parts[:3] == ("desktop", "src-tauri", "binaries"):
        return "generated_or_dependencies"
    if parts[0] in {"docs", "测试"} or Path(parts[-1]).suffix == ".md":
        return "documentation_and_reference"
    if parts[0] == "logs" or Path(parts[-1]).suffix == ".log":
        return "logs"
    return "source_and_other"


def scan_tree(root: Path, output: Path) -> tuple[list[dict], list[dict]]:
    """Use lstat metadata; never traverse junctions, symlinks or the output."""
    records, errors = [], []
    pending = [root]
    while pending:
        folder = pending.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    path = Path(entry.path)
                    if path == output:
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                        linked = stat.S_ISLNK(info.st_mode) or bool(
                            getattr(info, "st_file_attributes", 0)
                            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
                        )
                        directory = stat.S_ISDIR(info.st_mode)
                        kind = "link" if linked else "directory" if directory else "file"
                        relative = path.relative_to(root)
                        records.append({
                            "path": relative.as_posix(), "kind": kind,
                            "bytes": info.st_size if kind == "file" else 0,
                            "mtime_ns": info.st_mtime_ns, "category": category(relative.parts),
                        })
                        if directory and not linked:
                            pending.append(path)
                    except OSError as exc:
                        errors.append({"path": path.relative_to(root).as_posix(), "error": str(exc)})
        except OSError as exc:
            errors.append({"path": folder.relative_to(root).as_posix(), "error": str(exc)})
    return sorted(records, key=lambda row: row["path"]), errors


def tracked_analysis(root: Path, tracked: list[str]) -> dict:
    hashes, functions = defaultdict(list), defaultdict(list)
    source_files, large_files, shims, errors = [], [], [], []
    for relative in tracked:
        path = root / relative
        try:
            if not path.is_file() or path.is_symlink():
                continue
            data = path.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            if data:
                hashes[digest].append(relative)
            if path.suffix not in SOURCE_EXTENSIONS | {".md"}:
                continue
            text = data.decode("utf-8-sig", "replace")
            lines = len(text.splitlines())
            info = {"path": relative, "lines": lines, "bytes": len(data), "sha256": digest}
            source_files.append(info)
            if lines > 400:
                large_files.append(info)
            if relative.startswith("core/") and "sys.modules[__name__]" in text:
                shims.append(relative)
            if path.suffix != ".py" or not relative.startswith(("core/", "server/", "adapters/")):
                continue
            for node in ast.walk(ast.parse(text)):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.end_lineno - node.lineno >= 7:
                    key = ast.dump(node, include_attributes=False)
                    functions[key].append({
                        "path": relative, "line": node.lineno, "name": node.name,
                        "lines": node.end_lineno - node.lineno + 1,
                    })
        except (OSError, SyntaxError) as exc:
            errors.append({"path": relative, "error": str(exc)})
    return {
        "files": source_files, "large_files": sorted(large_files, key=lambda row: -row["lines"]),
        "identical_files": [{"sha256": k, "paths": v} for k, v in hashes.items() if len(v) > 1],
        "identical_python_functions": [v for v in functions.values() if len(v) > 1],
        "compatibility_shims": shims, "errors": errors,
    }


def workspace_analysis(root: Path) -> list[dict]:
    workspaces = []
    candidates = [*root.glob(".kd*"), *root.glob("cache/repository-cleanup/*/workspaces/.kd*")]
    for path in sorted(candidates):
        if not path.is_dir() or path.is_symlink():
            continue
        marker = path / ".git"
        record = {"path": path.relative_to(root).as_posix(), "kind": "copy", "dirty_entries": []}
        if marker.exists():
            record["kind"] = "worktree" if marker.is_file() else "clone"
            try:
                record["head"] = git(path, "rev-parse", "HEAD").strip()
                # Porcelain -z can add a second path for renames; keep raw entries.
                record["dirty_entries"] = [
                    value for value in git(path, "status", "--porcelain=v1", "-z", "--untracked-files=all").split("\0")
                    if value
                ]
                alternates = marker / "objects/info/alternates"
                if marker.is_dir() and alternates.is_file():
                    record["alternates"] = alternates.read_text(encoding="utf-8").splitlines()
            except RuntimeError as exc:
                record["error"] = str(exc)
        workspaces.append(record)
    return workspaces


def summarize(records: list[dict], key) -> list[dict]:
    groups = defaultdict(lambda: {"files": 0, "bytes": 0, "directories": 0, "links": 0})
    for record in records:
        group = groups[key(record)]
        group[{"file": "files", "directory": "directories", "link": "links"}[record["kind"]]] += 1
        group["bytes"] += record["bytes"]
    return sorted(({"path": path, **values} for path, values in groups.items()), key=lambda row: -row["bytes"])


def validate_output(root: Path, output: Path) -> None:
    """Keep generated inventories inside the ignored audit cache."""
    allowed = (root / "cache/repository-audit").resolve()
    if not allowed.is_relative_to(root) or allowed == root:
        raise ValueError("Audit cache must remain inside the repository")
    if not output.is_relative_to(allowed):
        raise ValueError(f"Output must be inside {allowed}")
    if output.is_file():
        raise ValueError("Output must be a directory")


def build_report(root: Path, output: Path) -> dict:
    validate_output(root, output)
    tracked = [path for path in git(root, "ls-files", "-z").split("\0") if path]
    records, errors = scan_tree(root, output)
    tracked_set = set(tracked)
    for record in records:
        record["tracked"] = record["path"] in tracked_set
    report = {
        "created_at": datetime.now(timezone.utc).isoformat(), "root": str(root),
        "head": git(root, "rev-parse", "HEAD").strip(),
        "status": git(root, "status", "--short", "--untracked-files=normal"),
        "tracked_count": len(tracked),
        "totals": summarize(records, lambda _: "all"),
        "by_top_directory": summarize(records, lambda row: row["path"].split("/")[0] if "/" in row["path"] else "(root files)"),
        "by_category": summarize(records, lambda row: row["category"]),
        "by_directory_depth_3": summarize(records, lambda row: "/".join(row["path"].split("/")[:3]) if "/" in row["path"] else "(root files)"),
        "links": [row["path"] for row in records if row["kind"] == "link"],
        "scan_errors": errors,
        "analysis": tracked_analysis(root, tracked),
        "local_workspaces": workspace_analysis(root),
        "registered_worktrees": git(root, "worktree", "list", "--porcelain"),
        "scope": "All accessible file metadata; links and this output are excluded from traversal. Sizes are logical bytes, not allocated disk space. Tracked text only is analyzed for duplication; dependencies, local data and Git blobs are not interpreted.",
    }
    output.mkdir(parents=True, exist_ok=True)
    with (output / "files.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["path", "kind", "bytes", "mtime_ns", "category", "tracked"])
        writer.writeheader()
        writer.writerows(records)
    (output / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("cache/repository-audit/latest"))
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output = (root / args.out).resolve()
    report = build_report(root, output)
    print(json.dumps({"output": str(output), "tracked": report["tracked_count"],
                      "totals": report["totals"], "scan_errors": len(report["scan_errors"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
