"""Synchronize KotoDeck release version across all 6 Python / Node / Tauri / Rust files.

Usage:
    python scripts/bump_version.py 0.20.9
    python scripts/bump_version.py 0.20.9-beta.1 --dry-run
    python scripts/bump_version.py --check
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[A-Za-z]+\.\d+)?$")

COMMON_PY_RE = re.compile(r'^(APP_VERSION\s*=\s*")([^"]+)(")', re.MULTILINE)
JSON_TOP_VERSION_RE = re.compile(r'(\A\{[^{}]*?"version"\s*:\s*")([^"]+)(")', re.DOTALL)
LOCK_ROOT_PKG_RE = re.compile(
    r'("packages"\s*:\s*\{\s*""\s*:\s*\{[^{}]*?"version"\s*:\s*")([^"]+)(")',
    re.DOTALL,
)
CARGO_TOML_PKG_RE = re.compile(
    r'(\[package\][^\[]*?^version\s*=\s*")([^"]+)(")',
    re.MULTILINE | re.DOTALL,
)


def normalize_version(raw: str) -> str:
    """Validate and normalize target SemVer version (optional leading 'v')."""
    text = str(raw or "").strip()
    if text.startswith(("v", "V")):
        text = text[1:]
    if not VERSION_RE.fullmatch(text):
        raise ValueError(
            f"Invalid version '{raw}'. Expected 'X.Y.Z' or 'X.Y.Z-beta.N' (e.g. 0.20.9 or 0.20.9-beta.1)."
        )
    return text


def _read_text_preserve_eol(path: Path) -> tuple[str, str]:
    raw = path.read_bytes()
    eol = "\r\n" if b"\r\n" in raw else "\n"
    text = raw.decode("utf-8").replace("\r\n", "\n")
    return text, eol


def _write_text_preserve_eol(path: Path, text: str, eol: str) -> None:
    encoded = text.replace("\n", eol).encode("utf-8")
    path.write_bytes(encoded)


def _replace_once(pattern: re.Pattern[str], text: str, new_version: str, label: str) -> tuple[str, str]:
    match = pattern.search(text)
    if not match:
        raise RuntimeError(f"Could not locate version field in {label}")
    old_version = match.group(2)
    updated = text[: match.start(2)] + new_version + text[match.end(2) :]
    return old_version, updated


def read_all_versions(root: Path = ROOT_DIR) -> dict[str, str]:
    """Read versions from all 6 canonical files (mirrors tests/test_build_versions.py)."""
    common_text, _ = _read_text_preserve_eol(root / "core" / "common.py")
    common_m = COMMON_PY_RE.search(common_text)
    if not common_m:
        raise RuntimeError("Could not locate APP_VERSION in core/common.py")

    desktop = root / "desktop"
    pkg_json = json.loads((desktop / "package.json").read_text(encoding="utf-8"))
    lock_json = json.loads((desktop / "package-lock.json").read_text(encoding="utf-8"))
    tauri_json = json.loads((desktop / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))

    rust = desktop / "src-tauri"
    cargo_toml = tomllib.loads((rust / "Cargo.toml").read_text(encoding="utf-8"))
    pkg_name = cargo_toml["package"]["name"]
    cargo_lock = tomllib.loads((rust / "Cargo.lock").read_text(encoding="utf-8"))
    locked_versions = [p["version"] for p in cargo_lock.get("package", []) if p.get("name") == pkg_name]
    if len(locked_versions) != 1:
        raise RuntimeError(f"Expected exactly 1 '{pkg_name}' entry in Cargo.lock, found {len(locked_versions)}")

    return {
        "core/common.py": common_m.group(2),
        "desktop/package.json": str(pkg_json["version"]),
        "desktop/package-lock.json (root)": str(lock_json["version"]),
        'desktop/package-lock.json (packages[""])': str(lock_json["packages"][""]["version"]),
        "desktop/src-tauri/tauri.conf.json": str(tauri_json["version"]),
        "desktop/src-tauri/Cargo.toml": str(cargo_toml["package"]["version"]),
        "desktop/src-tauri/Cargo.lock": str(locked_versions[0]),
    }


def bump_version(new_version: str, *, root: Path = ROOT_DIR, dry_run: bool = False) -> list[tuple[str, str, str]]:
    """Update version across all 6 files. Returns list of (rel_path, old_version, new_version)."""
    target = normalize_version(new_version)
    cargo_toml_data = tomllib.loads((root / "desktop" / "src-tauri" / "Cargo.toml").read_text(encoding="utf-8"))
    pkg_name = cargo_toml_data["package"]["name"]
    cargo_lock_re = re.compile(
        rf'(\[\[package\]\]\s*name\s*=\s*"{re.escape(pkg_name)}"\s*version\s*=\s*")([^"]+)(")',
        re.MULTILINE,
    )

    plan: list[tuple[Path, str, str, str, str]] = []

    def stage(rel_path: str, transform) -> None:
        path = root / rel_path
        text, eol = _read_text_preserve_eol(path)
        old_ver, updated = transform(text, rel_path)
        plan.append((path, rel_path, old_ver, updated, eol))

    stage("core/common.py", lambda t, lbl: _replace_once(COMMON_PY_RE, t, target, lbl))
    stage("desktop/package.json", lambda t, lbl: _replace_once(JSON_TOP_VERSION_RE, t, target, lbl))

    def _update_package_lock(text: str, lbl: str) -> tuple[str, str]:
        old_top, updated = _replace_once(JSON_TOP_VERSION_RE, text, target, f"{lbl} (top-level)")
        _, updated = _replace_once(LOCK_ROOT_PKG_RE, updated, target, f'{lbl} (packages[""])')
        return old_top, updated

    stage("desktop/package-lock.json", _update_package_lock)
    stage("desktop/src-tauri/tauri.conf.json", lambda t, lbl: _replace_once(JSON_TOP_VERSION_RE, t, target, lbl))
    stage("desktop/src-tauri/Cargo.toml", lambda t, lbl: _replace_once(CARGO_TOML_PKG_RE, t, target, lbl))
    stage("desktop/src-tauri/Cargo.lock", lambda t, lbl: _replace_once(cargo_lock_re, t, target, lbl))

    if not dry_run:
        for path, _, _, updated, eol in plan:
            _write_text_preserve_eol(path, updated, eol)
        verified = read_all_versions(root)
        mismatches = {k: v for k, v in verified.items() if v != target}
        if mismatches:
            raise RuntimeError(f"Post-write version verification failed: {mismatches}")

    return [(rel, old_ver, target) for _, rel, old_ver, _, _ in plan]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Synchronize KotoDeck release version across Python/Node/Tauri/Rust manifests.",
    )
    parser.add_argument("version", nargs="?", help="Target version, e.g. 0.20.9 or 0.20.9-beta.1")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without modifying files")
    parser.add_argument("--check", action="store_true", help="Verify all 6 files share the same version")
    parser.add_argument("--root", type=Path, default=ROOT_DIR, help="Repository root directory")
    args = parser.parse_args(argv)

    root = args.root.resolve()

    if args.check:
        versions = read_all_versions(root)
        unique = set(versions.values())
        for label, ver in versions.items():
            print(f"  {label}: {ver}")
        if len(unique) != 1:
            print(f"[FAIL] Version mismatch detected: {sorted(unique)}", file=sys.stderr)
            return 1
        print(f"[OK] All version files match: {next(iter(unique))}")
        return 0

    if not args.version:
        parser.error("Provide a target version (e.g. 0.20.9) or pass --check.")

    try:
        changes = bump_version(args.version, root=root, dry_run=args.dry_run)
    except (ValueError, RuntimeError, FileNotFoundError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2

    target = changes[0][2]
    prefix = "[DRY-RUN] " if args.dry_run else ""
    print(f"{prefix}Synchronized KotoDeck version -> {target}")
    for rel, old_ver, new_ver in changes:
        print(f"  {rel}: {old_ver} -> {new_ver}")

    if not args.dry_run:
        print("\nNext steps (manual review & push):")
        print("  1. Update PROGRESS.md current baseline version")
        print("  2. Review `git diff` and run `.\\scripts\\check.ps1`")
        print(f'  3. Commit: git commit -am "chore(release): bump v{target}"')
        print(f"  4. Tag & push: git tag v{target} && git push origin main v{target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
