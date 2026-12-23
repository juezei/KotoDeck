"""Generate KotoDeck Release `latest.json` manifest with published-release changelog anchoring.

Anchors `notes` to the latest previously *published* GitHub Release tag (skipping
failed/orphan git tags that never produced a Release), with graceful fallback to
`git describe --tags` if GitHub CLI is unavailable.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.runtime.updater import _semver_key  # noqa: E402

TAG_RE = re.compile(r"^v\d+\.\d+\.\d+(?:-[A-Za-z]+\.\d+)?$")
BUMP_LINE_RE = re.compile(r"^-\s*chore\(release\):\s*bump\s+v?\d+\.\d+\.\d+", re.I)


def _run_cmd(args: list[str], *, cwd: Path, timeout: int = 20) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            args,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout
    except Exception:
        return 1, ""


def list_local_tags(repo_dir: Path = ROOT_DIR) -> set[str]:
    rc, out = _run_cmd(["git", "tag", "-l"], cwd=repo_dir)
    if rc != 0:
        return set()
    return {line.strip() for line in out.splitlines() if line.strip()}


def fetch_published_releases(repo_dir: Path = ROOT_DIR, *, limit: int = 100) -> list[dict[str, Any]]:
    """Query non-draft GitHub Releases via `gh` CLI; returns [] on any error."""
    rc, out = _run_cmd(
        [
            "gh",
            "release",
            "list",
            "--exclude-drafts",
            "--limit",
            str(limit),
            "--json",
            "tagName,isPrerelease,isDraft",
        ],
        cwd=repo_dir,
    )
    if rc != 0 or not out.strip():
        return []
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def select_previous_published_tag(
    current_tag: str,
    published_releases: list[dict[str, Any]],
    *,
    existing_tags: set[str] | None = None,
) -> str:
    """Pick the highest-SemVer published Release tag older than `current_tag`.

    For stable releases, prefers the latest older published stable release (and falls
    back to older published prereleases only if no stable release exists). For
    prereleases, considers all older published releases. Drafts and tags missing from
    `existing_tags` (when provided) are ignored.
    """
    cur = str(current_tag or "").strip()
    if not cur:
        return ""
    cur_key = _semver_key(cur)
    cur_is_pre = "-" in cur

    stable_cands: list[tuple[tuple[int, ...], str]] = []
    any_cands: list[tuple[tuple[int, ...], str]] = []

    for item in published_releases or []:
        if not isinstance(item, dict) or item.get("isDraft"):
            continue
        tag = str(item.get("tagName") or item.get("tag_name") or "").strip()
        if not TAG_RE.fullmatch(tag):
            continue
        if existing_tags is not None and tag not in existing_tags:
            continue
        key = _semver_key(tag)
        if key >= cur_key:
            continue
        is_pre = bool(item.get("isPrerelease") or item.get("prerelease") or ("-" in tag))
        any_cands.append((key, tag))
        if not is_pre:
            stable_cands.append((key, tag))

    pool = any_cands if cur_is_pre else (stable_cands or any_cands)
    if not pool:
        return ""
    pool.sort(key=lambda pair: pair[0], reverse=True)
    return pool[0][1]


def resolve_previous_tag(
    current_tag: str,
    *,
    repo_dir: Path = ROOT_DIR,
    published_releases: list[dict[str, Any]] | None = None,
) -> tuple[str, str]:
    """Return `(prev_tag, source)` preferring published GitHub Releases over git describe."""
    local_tags = list_local_tags(repo_dir)
    releases = fetch_published_releases(repo_dir) if published_releases is None else published_releases
    picked = select_previous_published_tag(current_tag, releases, existing_tags=local_tags)
    if picked:
        return picked, "github_release"

    rc, out = _run_cmd(["git", "describe", "--tags", "--abbrev=0", f"{current_tag}^"], cwd=repo_dir)
    if rc == 0:
        fallback = next((ln.strip() for ln in out.splitlines() if ln.strip()), "")
        if fallback:
            return fallback, "git_describe"
    return "", "none"


def collect_release_notes(
    prev_tag: str,
    *,
    repo_dir: Path = ROOT_DIR,
    rev: str = "HEAD",
    max_commits: int = 20,
) -> str:
    """Collect commit subject bullets since `prev_tag`, dropping routine bump noise."""
    if prev_tag:
        cmd = ["git", "log", f"{prev_tag}..{rev}", "--no-merges", "--pretty=format:- %s", "-n", str(max_commits)]
    else:
        cmd = ["git", "log", rev, "-n", "5", "--no-merges", "--pretty=format:- %s"]
    rc, out = _run_cmd(cmd, cwd=repo_dir)
    if rc != 0:
        return ""
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    filtered = [ln for ln in lines if not BUMP_LINE_RE.match(ln)]
    chosen = filtered or lines
    return "\n".join(chosen).strip()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


def _find_installer(nsis_dir: Path) -> Path:
    setup_matches = sorted(nsis_dir.glob("*-setup.exe"))
    if setup_matches:
        return setup_matches[0]
    exe_matches = sorted(nsis_dir.glob("*.exe"))
    if exe_matches:
        return exe_matches[0]
    raise FileNotFoundError(f"No NSIS installer found in {nsis_dir} to generate latest.json")


def build_latest_manifest(
    *,
    tag: str,
    repo: str,
    server_url: str,
    nsis_dir: Path,
    repo_dir: Path = ROOT_DIR,
    published_releases: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], str, str]:
    """Build `latest.json` payload and return `(manifest, prev_tag, anchor_source)`."""
    installer = _find_installer(nsis_dir)
    version = tag.lstrip("vV")
    is_prerelease = "-" in tag
    prev_tag, source = resolve_previous_tag(tag, repo_dir=repo_dir, published_releases=published_releases)
    notes = collect_release_notes(prev_tag, repo_dir=repo_dir)
    base_url = server_url.rstrip("/")
    manifest = {
        "schema_version": 1,
        "version": version,
        "tag_name": tag,
        "channel": "beta" if is_prerelease else "stable",
        "prerelease": is_prerelease,
        "asset_name": installer.name,
        "asset_kind": "nsis_installer",
        "download_url": f"{base_url}/{repo}/releases/download/{tag}/{installer.name}",
        "sha256": _sha256_file(installer),
        "release_url": f"{base_url}/{repo}/releases/tag/{tag}",
        "published_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "notes": notes,
    }
    return manifest, prev_tag, source


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate KotoDeck Release latest.json manifest.")
    parser.add_argument("--tag", default=os.environ.get("GITHUB_REF_NAME", ""), help="Release tag (e.g. v0.20.10)")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""), help="GitHub repo owner/name")
    parser.add_argument("--server-url", default=os.environ.get("GITHUB_SERVER_URL", "https://github.com"))
    parser.add_argument(
        "--nsis-dir",
        type=Path,
        default=ROOT_DIR / "desktop" / "src-tauri" / "target" / "release" / "bundle" / "nsis",
    )
    parser.add_argument("--repo-dir", type=Path, default=ROOT_DIR)
    args = parser.parse_args(argv)

    if not args.tag:
        parser.error("Missing --tag (or GITHUB_REF_NAME)")
    if not args.repo:
        parser.error("Missing --repo (or GITHUB_REPOSITORY)")

    manifest, prev_tag, source = build_latest_manifest(
        tag=args.tag,
        repo=args.repo,
        server_url=args.server_url,
        nsis_dir=args.nsis_dir,
        repo_dir=args.repo_dir,
    )
    out_path = args.nsis_dir / "latest.json"
    out_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    anchor_desc = f"{prev_tag} ({source})" if prev_tag else "none (recent commits fallback)"
    print(f"Generated {out_path} for {args.tag} ({manifest['asset_name']}); changelog anchor: {anchor_desc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
