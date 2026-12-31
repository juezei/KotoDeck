"""Build independent references and compare them with the local KotoDeck HTTP API."""
from __future__ import annotations

import argparse
import hashlib
import importlib
import subprocess
import sys
from pathlib import Path

from reference import check_reference, load_cases, load_json, make_reference, write_json
from score import compare, delta

HERE = Path(__file__).resolve().parent
STUDY = HERE.parent
REPO = STUDY.parents[1]


READERS = {
    "butterfly": "gold_renpy",
    "rpgmv-3dcube": "gold_rpgmaker",
    "fallen": "gold_unity",
    "ria": "gold_unity",
    "historical-csv": "gold_unity",
}


def _git(repo: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def _build(repo: Path) -> dict:
    commit = _git(repo, "rev-parse", "HEAD")
    tracked = _git(repo, "status", "--porcelain", "--untracked-files=no") if commit else None
    try:
        top = Path(_git(repo, "rev-parse", "--show-toplevel") or "").resolve() if commit else None
    except OSError:
        top = None
    # A source export can sit inside a different checkout. It has no Git identity of its own.
    if top != repo:
        commit, tracked = None, None
    digest = hashlib.sha256()
    roots = ("adapters", "core", "server")
    files = [repo / "run_server.py", *(path for name in roots for path in (repo / name).rglob("*.py"))]
    for path in sorted(files):
        with path.open("rb") as stream:
            digest.update(path.relative_to(repo).as_posix().encode("utf-8") + b"\0")
            digest.update(hashlib.file_digest(stream, "sha256").digest())
    return {"git_head": commit, "tracked_changes": bool(tracked) if tracked is not None else None,
            "python_source_sha256": digest.hexdigest()}


def _generate(case: dict, references: Path) -> dict:
    module = READERS.get(case["reader"])
    if module is None:
        raise ValueError(f"unknown reference reader: {case['reader']}")
    reference = make_reference(case, importlib.import_module(module).read)
    path = references / f"{case['id']}.json"
    write_json(path, reference)
    print(f"{case['id']}: {len(reference['rows'])} reference rows -> {path}", flush=True)
    return reference


def _validate_paths(args, cases: dict):
    for case in cases.values():
        game = Path(case["game_dir"])
        for output in (args.references, args.out):
            if output.is_relative_to(game):
                raise ValueError(f"output must be outside the game copy: {output}")
    if args.references == args.out:
        raise ValueError("put references and per-run reports in different directories")
    if args.previous == args.out:
        raise ValueError("use a new output directory when comparing against a prior run")


def _summary(report: dict, path: Path):
    counts = report["counts"]
    matched = counts["source"].get("match", 0)
    dst = counts["dst_unique_source"]
    print(f"{report['case']['id']} [{report['case']['mode']}, {report['case']['scope']}] "
          f"sources {matched}/{counts['reference_unique_sources']}, outside reference {counts['outside_reference']}, "
          f"dst exact {dst.get('match', 0)}, variant matched {dst.get('matching_variant', 0)}, "
          f"dst empty {dst.get('empty', 0)}, dst different {dst.get('different', 0)}, "
          f"dst ambiguous {dst.get('variant_ambiguous', 0)} -> {path}", flush=True)
    if "delta" in report:
        changes = report["delta"]["change_counts"]
        print(f"  fixed {changes.get('fixed', 0)}, regressed {changes.get('regressed', 0)}, "
              f"other changes {changes.get('changed', 0)} (reference row × field)", flush=True)


def _run(args, cases: dict) -> bool:
    from comparison_api import ComparisonAPI

    build = _build(args.repo)
    failed = False
    for key, case in cases.items():
        try:
            reference = load_json(args.references / f"{key}.json")
            check_reference(case, reference)
            previous = load_json(args.previous / f"{key}.json") if args.previous else None
            with ComparisonAPI(args.repo, args.timeout) as api:
                observed = api.extract(Path(case["game_dir"]), case["engine"])
            check_reference(case, reference)
            version = observed["api_version"]
            report = compare(reference, observed, {**build, "api_version": version})
            if previous is not None:
                report["delta"] = delta(previous, report)
            path = args.out / f"{key}.json"
            write_json(path, report)
            _summary(report, path)
        except (OSError, ValueError, RuntimeError, KeyError) as exc:
            print(f"{key}: {exc}", file=sys.stderr, flush=True)
            failed = True
    return failed


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("list", "reference", "run"))
    parser.add_argument("--manifest", type=Path, default=HERE / "cases.json")
    parser.add_argument("--case", action="append", dest="case_ids", help="repeat to select multiple case IDs")
    parser.add_argument("--inputs", type=Path, help="root directory of authorized isolated game copies")
    parser.add_argument("--materials", type=Path, default=STUDY, help="root for local historical CSVs")
    parser.add_argument("--references", type=Path, default=REPO / "cache/official-comparison/references")
    parser.add_argument("--out", type=Path, default=REPO / "cache/official-comparison/current")
    parser.add_argument("--previous", type=Path, help="previous run report directory using the same references")
    parser.add_argument("--repo", type=Path, default=REPO, help="KotoDeck checkout or source export under test")
    parser.add_argument("--timeout", type=float, default=180, help="startup/extraction timeout in seconds")
    args = parser.parse_args(argv)
    if args.action != "list" and (not args.case_ids or not args.inputs):
        parser.error("reference and run require --inputs and at least one --case")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    for field in ("inputs", "references", "materials", "out", "previous", "repo"):
        value = getattr(args, field)
        if value is not None:
            setattr(args, field, value.resolve())
    try:
        all_cases = load_cases(args.manifest, args.inputs or Path.cwd(), args.materials)
        unknown = set(args.case_ids or ()) - all_cases.keys()
        if unknown:
            raise ValueError(f"unknown case(s): {', '.join(sorted(unknown))}")
        cases = {key: all_cases[key] for key in (args.case_ids or all_cases)}
        if args.action == "list":
            for key, case in cases.items():
                print(f"{key}: {case['title']} [{case['mode']}, {case['scope']}] {case['scope_note']}")
            return 0
        _validate_paths(args, cases)
        if args.action == "run":
            if not (args.repo / "run_server.py").is_file():
                raise ValueError(f"missing Sidecar entrypoint: {args.repo}")
            return int(_run(args, cases))
        failed = False
        for key, case in cases.items():
            try:
                _generate(case, args.references)
            except (OSError, ValueError, RuntimeError, KeyError, ImportError) as exc:
                print(f"{key}: {exc}", file=sys.stderr, flush=True)
                failed = True
        return int(failed)
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        print(f"comparison: {exc}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
