"""Unity 运行环境与 BepInEx / XUnity.AutoTranslator 安装状态探测与引导文案生成。

纯只读扫描游戏目录：识别 Mono / IL2CPP、x64 / x86（读取 PE 头）、BepInEx 与
XUnity.AutoTranslator 是否已就绪，输出结构化引导步骤，避免“已写入词典但未装插件”
导致玩家误以为挂载已生效。
"""
from __future__ import annotations

import os
import struct

_PE_MACHINE_MAP = {
    0x8664: "x64",
    0x014C: "x86",
    0xAA64: "arm64",
}
_SKIP_EXE_PREFIXES = ("unitycrashhandler", "unins", "crashreport")


def _detect_pe_arch(path: str) -> str:
    try:
        with open(path, "rb") as fp:
            mz = fp.read(64)
            if len(mz) < 64 or mz[:2] != b"MZ":
                return ""
            pe_off = struct.unpack_from("<I", mz, 0x3C)[0]
            if pe_off <= 0 or pe_off > 4 * 1024 * 1024:
                return ""
            fp.seek(pe_off)
            sig = fp.read(6)
            if len(sig) < 6 or sig[:4] != b"PE\x00\x00":
                return ""
            machine = struct.unpack_from("<H", sig, 4)[0]
            return _PE_MACHINE_MAP.get(machine, "")
    except OSError:
        return ""


def _detect_arch(root: str) -> str:
    player = os.path.join(root, "UnityPlayer.dll")
    if os.path.isfile(player):
        arch = _detect_pe_arch(player)
        if arch:
            return arch
    exes: list[tuple[int, str]] = []
    try:
        for fn in os.listdir(root):
            low = fn.lower()
            if not low.endswith(".exe") or low.startswith(_SKIP_EXE_PREFIXES):
                continue
            fp = os.path.join(root, fn)
            if os.path.isfile(fp):
                exes.append((os.path.getsize(fp), fp))
    except OSError:
        return ""
    for _, fp in sorted(exes, reverse=True):
        arch = _detect_pe_arch(fp)
        if arch:
            return arch
    return ""


def _detect_backend(root: str) -> str:
    if os.path.isfile(os.path.join(root, "GameAssembly.dll")):
        return "il2cpp"
    try:
        entries = os.listdir(root)
    except OSError:
        return "unknown"
    for fn in entries:
        if fn.endswith("_Data"):
            ddir = os.path.join(root, fn)
            if os.path.isdir(os.path.join(ddir, "il2cpp_data")):
                return "il2cpp"
            if os.path.isfile(os.path.join(ddir, "Managed", "Assembly-CSharp.dll")):
                return "mono"
    if os.path.isdir(os.path.join(root, "MonoBleedingEdge")) or os.path.isdir(os.path.join(root, "Mono")):
        return "mono"
    return "unknown"


def _detect_bepinex_installed(root: str) -> bool:
    core_dir = os.path.join(root, "BepInEx", "core")
    if not os.path.isdir(core_dir):
        return False
    has_core_dll = any(fn.lower().endswith(".dll") for fn in os.listdir(core_dir))
    if not has_core_dll:
        return False
    loader_markers = ("winhttp.dll", "doorstop_config.ini", "version.dll", "run_bepinex.sh")
    return any(os.path.isfile(os.path.join(root, m)) for m in loader_markers)


def _detect_xunity_installed(root: str) -> tuple[bool, str]:
    plugins_dir = os.path.join(root, "BepInEx", "plugins")
    if os.path.isdir(plugins_dir):
        for r, dirs, files in os.walk(plugins_dir):
            if any("xunity.autotranslator" in d.lower() for d in dirs):
                return True, "bepinex"
            if any("xunity.autotranslator" in f.lower() and f.lower().endswith(".dll") for f in files):
                return True, "bepinex"
    auto_dir = os.path.join(root, "AutoTranslator")
    if os.path.isfile(os.path.join(auto_dir, "Config.ini")):
        return True, "reipatcher"
    return False, "none"


def probe_unity_bepinex_env(game_dir: str) -> dict:
    """探测 Unity 游戏目录的脚本后端、架构与 BepInEx/XUnity 安装状态。"""
    root = os.path.abspath(game_dir)
    backend = _detect_backend(root)
    arch = _detect_arch(root)
    bepinex_installed = _detect_bepinex_installed(root)
    xunity_installed, xunity_mode = _detect_xunity_installed(root)
    ready = (bepinex_installed and xunity_installed) or (xunity_mode == "reipatcher")

    arch_tag = arch or "x64/x86"
    if backend == "il2cpp":
        backend_label = f"IL2CPP ({arch_tag})"
        rec_bep = f"BepInEx 6.x Bleeding Edge (Unity.IL2CPP win-{arch or 'x64'})"
        rec_xu = "XUnity.AutoTranslator-BepInEx-IL2CPP-5.x"
    elif backend == "mono":
        backend_label = f"Mono ({arch_tag})"
        rec_bep = f"BepInEx 5.4.x ({arch or 'x64'})"
        rec_xu = "XUnity.AutoTranslator-BepInEx-5.x"
    else:
        backend_label = f"Unity ({arch_tag})"
        rec_bep = f"BepInEx 5.4.x (Mono) 或 6.x (IL2CPP) [{arch_tag}]"
        rec_xu = "XUnity.AutoTranslator-BepInEx-5.x（IL2CPP 选 IL2CPP 版）"

    steps: list[str] = []
    warning = ""
    if not ready:
        if not bepinex_installed:
            steps.append(f"下载并解压 {rec_bep} 到游戏根目录（确保含 winhttp.dll 与 BepInEx/core/）")
        if not xunity_installed:
            steps.append(f"下载 {rec_xu} 并解压到游戏根目录（放入 BepInEx/plugins/）")
        steps.append("运行一次游戏生成 BepInEx/config/AutoTranslatorConfig.ini，再回到 KotoDeck 点击「提取文本」或「重新挂载」")
        if not bepinex_installed and not xunity_installed:
            warning = (
                f"当前游戏为 {backend_label}，尚未检测到 BepInEx 与 XUnity.AutoTranslator 本体。"
                f"KotoDeck 已预写入译文字典，但需先安装 {rec_bep} + {rec_xu} 后进游戏才会生效。"
            )
        elif not xunity_installed:
            warning = (
                f"已检测到 BepInEx（{backend_label}），但缺少 XUnity.AutoTranslator 插件。"
                f"请安装 {rec_xu} 到 BepInEx/plugins/ 后再运行游戏。"
            )
        else:
            warning = (
                f"检测到 XUnity 目录，但未找到 BepInEx 引导文件（winhttp.dll / BepInEx/core/）。"
                f"请补装 {rec_bep} 后再运行游戏。"
            )

    return {
        "backend": backend,
        "arch": arch,
        "backend_label": backend_label,
        "bepinex_installed": bepinex_installed,
        "xunity_installed": xunity_installed,
        "xunity_mode": xunity_mode,
        "ready_for_runtime_hook": ready,
        "recommended_bepinex": rec_bep,
        "recommended_xunity": rec_xu,
        "steps": steps,
        "warning": warning,
    }
