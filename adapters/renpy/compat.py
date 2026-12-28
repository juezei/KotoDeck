"""Ren'Py 运行时版本探测与挂载前兼容预检（防止 Python 3 语法/API 在 Ren'Py 7/6 Python 2 下崩溃）。"""
from __future__ import annotations

import ast
import os
import re
import textwrap

_INIT_PY_HDR_RE = re.compile(r"^(?P<indent>[ \t]*)(?:init(?:\s+-?\d+)?\s+)?python(?:\s+early)?\s*:\s*(?:#.*)?$")
_VC_VERSION_RE = re.compile(r"""^\s*version\s*=\s*['"](\d+)\.(\d+)(?:\.(\d+))?(?:\.(\d+))?['"]""", re.M)
_VER_TUPLE_RE = re.compile(r"version_tuple\s*=\s*(?:VersionTuple)?\(\s*(\d+)\s*,\s*(\d+)(?:\s*,\s*(\d+))?")
_OLD_VERSION_RE = re.compile(r"""^\s*version\s*=\s*['"]Ren'Py\s+(\d+)\.(\d+)(?:\.(\d+[a-z]*))?['"]""", re.M)
_PY2_DLL_RE = re.compile(r"python2([0-7])\.dll", re.I)
_BYTECODE_PY3_RE = re.compile(r"^bytecode-3\d+\.rpyb$", re.I)
_BYTECODE_PY2_RE = re.compile(r"^bytecode(?:-2\d+)?\.rpyb$", re.I)
_PY3_DLL_RE = re.compile(r"^python3\d*\.dll$", re.I)


def _read_text_head(path: str, max_bytes: int = 32768) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read(max_bytes)
    except OSError:
        return ""


def resolve_runtime_dirs(path: str) -> tuple[str, str]:
    p = os.path.abspath(path)
    sub = os.path.join(p, "game")
    # 旧发行包可能把运行库和脚本一起放在启动器下一层。
    if not os.path.isdir(os.path.join(p, "renpy")) and os.path.isdir(os.path.join(sub, "renpy")):
        return sub, os.path.join(sub, "game")
    if os.path.isdir(sub):
        return p, sub
    if os.path.basename(p).lower() == "game":
        return os.path.dirname(p), p
    return p, p


def _python_dll_version(directory: str) -> tuple[int, int | None]:
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                match = _PY2_DLL_RE.fullmatch(entry.name)
                if match and entry.is_file():
                    return 2, int(match[1])
                if _PY3_DLL_RE.fullmatch(entry.name) and entry.is_file():
                    return 3, None
    except OSError:
        pass
    return 0, None


def inspect_renpy_runtime(game_dir: str) -> dict:
    """只读探测引擎版本与随游戏分发的 Python，判断能否使用当前 Loader。"""
    root, gdir = resolve_runtime_dirs(game_dir)
    renpy_major = 0
    renpy_minor = 0
    renpy_version = ""

    # 1. 读取 renpy/vc_version.py 或 renpy/__init__.py
    vc_path = os.path.join(root, "renpy", "vc_version.py")
    if os.path.isfile(vc_path):
        m = _VC_VERSION_RE.search(_read_text_head(vc_path, 8192))
        if m:
            renpy_major, renpy_minor = int(m.group(1)), int(m.group(2))
            parts = [p for p in m.groups() if p is not None]
            renpy_version = ".".join(parts[:3])

    if not renpy_major:
        init_path = os.path.join(root, "renpy", "__init__.py")
        if os.path.isfile(init_path):
            source = _read_text_head(init_path)
            m = _VER_TUPLE_RE.search(source) or _OLD_VERSION_RE.search(source)
            if m:
                renpy_major, renpy_minor = int(m.group(1)), int(m.group(2))
                parts = [p for p in m.groups() if p is not None]
                renpy_version = ".".join(parts)

    # 2. Python 2.5 时代的 Windows 发行包将 DLL 直接放在启动器旁边。
    python_major, python_minor = _python_dll_version(root)
    lib_dir = os.path.join(root, "lib")
    if not python_major and os.path.isdir(lib_dir):
        try:
            entries = os.listdir(lib_dir)
        except OSError:
            entries = []
        python_major, python_minor = _python_dll_version(lib_dir)
        if not python_major:
            for e in entries:
                sub = os.path.join(lib_dir, e)
                if not os.path.isdir(sub):
                    continue
                python_major, python_minor = _python_dll_version(sub)
                if python_major:
                    break
        if not python_major:
            if any(e.lower().startswith("py3-") for e in entries):
                python_major = 3
            elif any(e.lower().startswith("py2-") for e in entries):
                python_major = 2

    # 3. 探测 game/cache/bytecode*.rpyb
    if not python_major:
        cache_dir = os.path.join(gdir, "cache")
        if os.path.isdir(cache_dir):
            try:
                cfiles = os.listdir(cache_dir)
            except OSError:
                cfiles = []
            if any(_BYTECODE_PY3_RE.match(fn) for fn in cfiles):
                python_major = 3
            elif any(_BYTECODE_PY2_RE.match(fn) for fn in cfiles):
                python_major = 2

    # 4. 按 Ren'Py 主版本补推 Python 版本（Ren'Py 8+ 为 Py3，Ren'Py <=7 为 Py2）
    if not python_major and renpy_major:
        python_major = 3 if renpy_major >= 8 else 2

    reason = ""
    old_engine = renpy_major > 0 and (renpy_major, renpy_minor) < (6, 99)
    old_python = python_major == 2 and python_minor is not None and python_minor < 7
    if old_engine or old_python:
        runtime = f"Ren'Py {renpy_version}" if renpy_version else "Ren'Py"
        if python_minor is not None:
            runtime += f"（Python 2.{python_minor}）"
        reason = f"{runtime}版本过旧，无法挂载汉化补丁。仅支持原版启动，可使用局内 OCR 翻译。"

    return {
        "renpy_version": renpy_version,
        "renpy_major": renpy_major,
        "renpy_minor": renpy_minor,
        "python_major": python_major,
        "python_minor": python_minor,
        "is_legacy_py2": python_major == 2 or (0 < renpy_major <= 7),
        "mount_block_reason": reason,
        "warnings": [reason] if reason else [],
    }


def extract_renpy_python_blocks(code: str) -> list[tuple[int, str]]:
    """提取 .rpy 文件中所有 init/python 代码块，返回 [(起始行号, dedent 后 Python 源码)]。"""
    lines = code.splitlines()
    blocks: list[tuple[int, str]] = []
    i = 0
    total = len(lines)
    while i < total:
        m = _INIT_PY_HDR_RE.match(lines[i])
        if not m:
            i += 1
            continue
        base_indent = len(m.group("indent").expandtabs(4))
        start_line = i + 2
        i += 1
        body: list[str] = []
        while i < total:
            ln = lines[i]
            if not ln.strip():
                body.append("")
                i += 1
                continue
            cur_indent = len(ln.expandtabs(4)) - len(ln.expandtabs(4).lstrip(" "))
            if cur_indent <= base_indent:
                break
            body.append(ln)
            i += 1
        if any(x.strip() for x in body):
            blocks.append((start_line, textwrap.dedent("\n".join(body))))
    return blocks


def _has_kwarg(call: ast.Call, name: str) -> bool:
    return any(kw.arg == name for kw in call.keywords)


def _attr_chain(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _attr_chain(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return ""


def validate_renpy_loader_code(code: str, *, target_python_major: int = 2) -> list[str]:
    """静态预检 Ren'Py loader 代码：校验语法，并在目标为 Python 2/未知版本时拦截 Py3 专属语法与 API。"""
    blocks = extract_renpy_python_blocks(code)
    if not blocks:
        return ["loader 模板中未找到可执行的 Ren'Py python 代码块"]

    check_py2 = target_python_major in (0, 2)
    issues: list[str] = []

    for start_line, src in blocks:
        try:
            tree = ast.parse(src)
        except SyntaxError as exc:
            ln = start_line + (exc.lineno or 1) - 1
            issues.append(f"第 {ln} 行存在 Python 语法错误：{exc.msg}")
            continue

        if not check_py2:
            continue

        # 收集被 try/except ImportError 保护的导入节点
        guarded_imports: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Try):
                for sub in node.body:
                    for inner in ast.walk(sub):
                        if isinstance(inner, (ast.Import, ast.ImportFrom)):
                            guarded_imports.add(id(inner))

        for node in ast.walk(tree):
            ln = start_line + getattr(node, "lineno", 1) - 1
            if isinstance(node, ast.JoinedStr):
                issues.append(f"第 {ln} 行使用了 f-string，不兼容 Ren'Py 7 (Python 2)")
            elif isinstance(node, ast.NamedExpr):
                issues.append(f"第 {ln} 行使用了海象运算符 (:=)，不兼容 Python 2")
            elif isinstance(node, ast.AnnAssign):
                issues.append(f"第 {ln} 行使用了变量类型注解，不兼容 Python 2")
            elif isinstance(node, ast.Nonlocal):
                issues.append(f"第 {ln} 行使用了 nonlocal，不兼容 Python 2")
            elif isinstance(node, (ast.AsyncFunctionDef, ast.AsyncFor, ast.AsyncWith, ast.Await)):
                issues.append(f"第 {ln} 行使用了 async/await 语法，不兼容 Python 2")
            elif isinstance(node, ast.Raise) and node.cause is not None:
                issues.append(f"第 {ln} 行使用了 raise ... from 语法，不兼容 Python 2")
            elif isinstance(node, ast.FunctionDef):
                if node.returns is not None or any(a.annotation is not None for a in node.args.args):
                    issues.append(f"第 {ln} 行函数使用了类型注解，不兼容 Python 2")
                if node.args.kwonlyargs:
                    issues.append(f"第 {ln} 行函数使用了仅关键字参数，不兼容 Python 2")
            elif isinstance(node, ast.Import) and id(node) not in guarded_imports:
                for alias in node.names:
                    if alias.name == "urllib.request" or alias.name.startswith("urllib.parse"):
                        issues.append(f"第 {ln} 行直接导入 {alias.name}，未做 Python 2 兼容兜底")
            elif isinstance(node, ast.ImportFrom) and id(node) not in guarded_imports:
                mod = node.module or ""
                if mod.startswith("urllib.request") or mod.startswith("urllib.parse"):
                    issues.append(f"第 {ln} 行直接从 {mod} 导入，未做 Python 2 兼容兜底")
            elif isinstance(node, ast.Call):
                callee = _attr_chain(node.func)
                if callee == "threading.Thread" and _has_kwarg(node, "daemon"):
                    issues.append(f"第 {ln} 行 threading.Thread(..., daemon=...) 不兼容 Python 2")
                elif callee.endswith("Request") and _has_kwarg(node, "method"):
                    issues.append(f"第 {ln} 行 Request(..., method=...) 不兼容 Python 2 urllib2")
                elif callee == "os.replace":
                    issues.append(f"第 {ln} 行直接调用 os.replace，不兼容 Python 2")
                elif callee == "open" and _has_kwarg(node, "encoding"):
                    issues.append(f"第 {ln} 行内置 open(..., encoding=...) 不兼容 Python 2（请使用 io.open）")
                elif callee == "isinstance" and len(node.args) == 2 and _attr_chain(node.args[1]) == "str":
                    issues.append(f"第 {ln} 行直接使用 isinstance(..., str)，在 Python 2 下会漏掉 unicode")

    return issues
