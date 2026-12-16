"""KotoDeck Python architecture & dependency boundary check (F3).

Rules:
- ARCH-001 (no-core-import-server):
    Modules under `core/` must never import `server` or `server.*` (absolute or
    relative). Business logic must stay transport-agnostic.
    Positive example: `server/routes_translate.py` -> `from core.translation import qa`.
    Negative example: `core/translation/qa.py` -> `from server import tasks` or
                      `from ...server import tasks`.

- ARCH-002 (no-adapter-import-server):
    Modules under `adapters/` must never import `server` or `server.*` (absolute
    or relative). Engine adapters must stay independent of HTTP/SSE routing.
    Positive example: `server/routes_projects.py` -> `import adapters`.
    Negative example: `adapters/renpy/adapter.py` -> `import server.app`.

- ARCH-003 (no-adapter-cross-engine-import):
    An engine adapter under `adapters/<engine>/` must not import internal
    modules of another engine `adapters/<other_engine>.*` (absolute or relative).
    Allowed shared imports: `adapters` (registry), `adapters.base`, and its own
    package `adapters.<engine>.*`.
    Positive example: `adapters/tyrano/adapter.py` -> `from adapters.base import GameAdapter`.
    Negative example: `adapters/tyrano/adapter.py` -> `from ..renpy import adapter`.

- ARCH-004 (no-new-core-import-adapter-internal):
    Modules under `core/` may depend on `adapters` (registry) or `adapters.base`,
    but must not introduce new direct imports of `adapters.<engine>.*` internals.
    Existing legacy couplings are explicitly listed in `LEGACY_CORE_ADAPTER_EXCEPTIONS`
    with reason and F11 review condition.
    Positive example: `core/translation/pipeline.py` -> `import adapters`.
    Negative example: `core/library/new_mod.py` -> `from adapters.unity import adapter`.

Static analysis limitation:
    Dynamic imports (`importlib.import_module`, `__import__`,
    `importlib.util.spec_from_file_location`) cannot be fully resolved by AST
    inspection. Any occurrences are reported as `[NOTE]` for manual visibility.
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

SKIP_DIRS = {"__pycache__", ".git", ".venv", "venv"}
SCAN_ROOTS = ("core", "adapters", "server")
SHARED_ADAPTER_MODULES = {"base"}

# Explicit legacy exceptions for ARCH-004: (file_rel, imported_module) -> metadata
LEGACY_CORE_ADAPTER_EXCEPTIONS: dict[tuple[str, str], dict[str, str]] = {
    ("core/library/packaging.py", "adapters.renpy.builtin_ui"): {
        "reason": "Ren'Py tl/schinese export reuses Ren'Py builtin UI translation map.",
        "review_condition": "Extract shared UI string table or adapter hook during F11.",
    },
    ("core/ocr/image_ocr.py", "adapters.renpy.adapter"): {
        "reason": "Legacy OCR helper calls Ren'Py adapter extraction helpers directly.",
        "review_condition": "Move engine-specific image discovery behind adapter interface in F11.",
    },
    ("core/ocr/image_ocr.py", "adapters.renpy.rpyc_reader"): {
        "reason": "Legacy OCR helper inspects Ren'Py rpyc files directly.",
        "review_condition": "Encapsulate inside adapters/renpy during F11 image_ocr.py split.",
    },
    ("core/ocr/image_ocr.py", "adapters.rpgmaker.adapter"): {
        "reason": "Legacy OCR helper calls RPG Maker adapter helpers directly.",
        "review_condition": "Encapsulate inside adapters/rpgmaker during F11 image_ocr.py split.",
    },
}


def resolve_relative_import(file_rel: str, level: int, module: str | None) -> tuple[str, bool]:
    """Resolve a relative import to a dotted module path relative to repo root.

    Returns `(resolved_module, escaped_root)`.
    """
    parts = Path(file_rel).with_suffix("").parts
    pkg_parts = list(parts[:-1])  # works for both pkg/mod.py and pkg/__init__.py
    up = level - 1
    if up > len(pkg_parts):
        return (module or ""), True
    base = pkg_parts[: len(pkg_parts) - up] if up > 0 else pkg_parts
    if module:
        return ".".join(base + module.split(".")), False
    return ".".join(base), False


def extract_imports(file_rel: str, tree: ast.AST) -> tuple[list[tuple[int, str, bool]], list[tuple[int, str]]]:
    """Return (imports, dynamic_imports) from an AST."""
    imports: list[tuple[int, str, bool]] = []
    dynamic: list[tuple[int, str]] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append((node.lineno, alias.name, False))
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                resolved, _ = resolve_relative_import(file_rel, node.level, node.module)
                if node.module:
                    imports.append((node.lineno, resolved, True))
                else:
                    for alias in node.names:
                        if alias.name == "*":
                            if resolved:
                                imports.append((node.lineno, resolved, True))
                        else:
                            full = f"{resolved}.{alias.name}" if resolved else alias.name
                            imports.append((node.lineno, full, True))
            elif node.module:
                imports.append((node.lineno, node.module, False))
        elif isinstance(node, ast.Call):
            fn = node.func
            call_name = ""
            if isinstance(fn, ast.Name):
                call_name = fn.id
            elif isinstance(fn, ast.Attribute):
                call_name = fn.attr
            if call_name in ("import_module", "__import__", "spec_from_file_location"):
                dynamic.append((node.lineno, call_name))

    return imports, dynamic


def check_architecture(root: Path) -> tuple[list[str], list[str], int]:
    errors: list[str] = []
    notes: list[str] = []
    scanned = 0

    for top in SCAN_ROOTS:
        base = root / top
        if not base.exists():
            continue
        for path in sorted(base.rglob("*.py")):
            if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
                continue
            rel = path.relative_to(root).as_posix()
            scanned += 1
            src = path.read_text(encoding="utf-8-sig", errors="replace")
            try:
                tree = ast.parse(src, filename=rel)
            except SyntaxError as exc:
                errors.append(
                    f"[ARCH-PARSE] {rel}:{exc.lineno or 1}: SyntaxError: {exc.msg}\n"
                    "  Fix    : Fix the Python syntax error so architecture boundaries can be verified."
                )
                continue

            imports, dynamic = extract_imports(rel, tree)
            for lineno, call_name in dynamic:
                notes.append(
                    f"[NOTE] {rel}:{lineno}: dynamic import '{call_name}(...)' "
                    "(not statically verifiable; review manually if crossing layer boundaries)"
                )

            rel_parts = Path(rel).parts
            adapter_engine = rel_parts[1] if top == "adapters" and len(rel_parts) >= 3 else None

            for lineno, target, is_rel in imports:
                rel_tag = " (relative import)" if is_rel else ""

                if top == "core" and (target == "server" or target.startswith("server.")):
                    errors.append(
                        f"[ARCH-001] {rel}:{lineno}: forbidden import '{target}'{rel_tag}.\n"
                        "  Rule   : Business modules in core/ must not depend on server/.\n"
                        "  Fix    : Invert the dependency (pass callbacks/data from server/ into core/ "
                        "or move shared models into core/models.py)."
                    )
                    continue

                if top == "adapters" and (target == "server" or target.startswith("server.")):
                    errors.append(
                        f"[ARCH-002] {rel}:{lineno}: forbidden import '{target}'{rel_tag}.\n"
                        "  Rule   : Engine adapters in adapters/ must not depend on server/.\n"
                        "  Fix    : Keep HTTP/SSE orchestration in server/ and pass needed config into the adapter."
                    )
                    continue

                if adapter_engine and target.startswith("adapters."):
                    t_parts = target.split(".")
                    if len(t_parts) >= 2 and t_parts[1] not in SHARED_ADAPTER_MODULES and t_parts[1] != adapter_engine:
                        errors.append(
                            f"[ARCH-003] {rel}:{lineno}: forbidden cross-engine import '{target}'{rel_tag}.\n"
                            f"  Rule   : Engine '{adapter_engine}' must not import internals of engine '{t_parts[1]}'.\n"
                            "  Fix    : Move shared logic into adapters/base.py or core/common.py."
                        )
                        continue

                if top == "core" and target.startswith("adapters."):
                    t_parts = target.split(".")
                    if len(t_parts) >= 2 and t_parts[1] not in SHARED_ADAPTER_MODULES:
                        if (rel, target) in LEGACY_CORE_ADAPTER_EXCEPTIONS:
                            continue
                        errors.append(
                            f"[ARCH-004] {rel}:{lineno}: forbidden direct adapter internal import '{target}'{rel_tag}.\n"
                            "  Rule   : core/ may only import adapters (registry) or adapters.base, "
                            "not engine-specific internals.\n"
                            "  Fix    : Route through adapters.get_adapter()/detect_engine() or add a method on GameAdapter."
                        )

    return errors, notes, scanned


def main(argv: list[str] | None = None) -> int:
    default_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Check KotoDeck Python architecture dependency boundaries.")
    parser.add_argument("--root", type=Path, default=default_root, help="Repository root directory")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    errors, notes, scanned = check_architecture(root)

    for note in notes:
        print(note)

    if errors:
        print(f"\n[FAIL] Architecture boundary check failed with {len(errors)} violation(s):", file=sys.stderr)
        for err in errors:
            print(err, file=sys.stderr)
        return 1

    print(
        f"[OK] Architecture boundary check passed "
        f"({scanned} Python files scanned, {len(LEGACY_CORE_ADAPTER_EXCEPTIONS)} documented legacy exception(s), "
        f"{len(notes)} dynamic import note(s))."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
