"""KotoDeck v2.0 桌面端一键打包脚本：PyInstaller 后端 Sidecar + Tauri 2 桌面壳。"""
import argparse
import os
import platform
import shutil
import subprocess
import sys

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

ROOT = os.path.dirname(os.path.abspath(__file__))
DESKTOP_DIR = os.path.join(ROOT, "desktop")
BINARIES_DIR = os.path.join(DESKTOP_DIR, "src-tauri", "binaries")


def detect_target_triple() -> str:
    sys_name = platform.system().lower()
    machine = platform.machine().lower()
    if sys_name == "windows":
        return "aarch64-pc-windows-msvc" if "arm" in machine else "x86_64-pc-windows-msvc"
    if sys_name == "darwin":
        return "aarch64-apple-darwin" if "arm" in machine else "x86_64-apple-darwin"
    return "aarch64-unknown-linux-gnu" if "arm" in machine else "x86_64-unknown-linux-gnu"


def build_sidecar(console: bool = False) -> str:
    sep = ";" if os.name == "nt" else ":"
    codec_dir = os.path.join(ROOT, 'build', 'ue-blocks')
    subprocess.run(['cargo', 'build', '--release', '--locked', '--manifest-path', 'scripts/ue_blocks/Cargo.toml',
                    '--target-dir', codec_dir], cwd=ROOT, check=True)
    codec = os.path.join(codec_dir, 'release', 'ue_blocks.exe' if os.name == 'nt' else 'ue_blocks')
    icon_path = os.path.join(ROOT, "assets", "icon.ico")
    datas = [
        (os.path.join(ROOT, "adapters", "renpy", "loader_template.rpy"), os.path.join("adapters", "renpy")),
        (os.path.join(ROOT, "adapters", "rpgmaker", "loader_template.js"), os.path.join("adapters", "rpgmaker")),
        (os.path.join(ROOT, "adapters", "tyrano", "loader_template.js"), os.path.join("adapters", "tyrano")),
    ]

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--contents-directory", "_internal",
        "--specpath", os.path.join(ROOT, "build", "specs"),
        "--noupx",
        "--add-binary", f"{codec}{sep}.",
        "--collect-all", "zstandard",
        # UnityPy loads its schema via importlib.resources and fsspec resolves local files dynamically.
        "--collect-all", "UnityPy",
        "--hidden-import", "fsspec.implementations.local",
        "--collect-data", "archspec",
        "--name", "kotodeck-server",
        "--console" if console else "--windowed",
    ]
    if os.path.isfile(icon_path):
        cmd.extend(["--icon", icon_path])
    for src, dst in datas:
        if os.path.exists(src):
            cmd.extend(["--add-data", f"{src}{sep}{dst}"])
    for ex in ("unittest", "test", "pydoc", "doctest", "lib2to3", "idlelib", "xmlrpc", "tkinter", "_tkinter"):
        cmd.extend(["--exclude-module", ex])
    cmd.append(os.path.join(ROOT, "run_server.py"))

    print("==> [1/2] 正在使用 PyInstaller 打包 Python 后端 Sidecar...")
    subprocess.run(cmd, cwd=ROOT, check=True)

    ext = ".exe" if os.name == "nt" else ""
    built_dir = os.path.join(ROOT, "dist", "kotodeck-server")
    built_bin = os.path.join(built_dir, f"kotodeck-server{ext}")
    built_internal = os.path.join(built_dir, "_internal")
    if not os.path.isfile(built_bin):
        raise FileNotFoundError(f"未找到打包产物：{built_bin}")
    if not os.path.isdir(built_internal):
        raise FileNotFoundError(f"未找到 --onedir 依赖目录：{built_internal}")

    os.makedirs(BINARIES_DIR, exist_ok=True)
    triple = detect_target_triple()
    target_bin = os.path.join(BINARIES_DIR, f"kotodeck-server-{triple}{ext}")
    target_internal = os.path.join(BINARIES_DIR, "_internal")
    shutil.copy2(built_bin, target_bin)
    if os.path.exists(target_internal):
        shutil.rmtree(target_internal)
    shutil.copytree(built_internal, target_internal)

    total_bytes = os.path.getsize(target_bin)
    file_count = 1
    for dirpath, _, filenames in os.walk(target_internal):
        for fn in filenames:
            fp = os.path.join(dirpath, fn)
            total_bytes += os.path.getsize(fp)
            file_count += 1
    mb = total_bytes / (1024 * 1024)
    print(f"Sidecar (--onedir) 已就位：{target_bin} + _internal/ ({file_count} files, {mb:.1f} MB)")
    return target_bin


def build_tauri():
    if not shutil.which("cargo"):
        raise RuntimeError(
            "未检测到 Rust/Cargo，无法编译 Tauri 2 桌面端。\n"
            "请先安装 Rust (winget install Rustlang.Rustup) 与 Visual Studio C++ 生成工具后重试。"
        )
    npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
    print("==> [2/2] 正在编译 Tauri 2 桌面端安装包...")
    subprocess.run([npm_cmd, "run", "tauri", "build"], cwd=DESKTOP_DIR, check=True)
    print(f"\n桌面端打包完成！产物位于：{os.path.join(DESKTOP_DIR, 'src-tauri', 'target', 'release', 'bundle')}")


def main():
    ap = argparse.ArgumentParser(description="KotoDeck v2.0 桌面端打包脚本（Python Sidecar + Tauri 2）")
    ap.add_argument("--sidecar-only", action="store_true", help="仅打包 Python 后端 Sidecar，不编译 Tauri 2")
    ap.add_argument("--console", action="store_true", help="Sidecar 保留控制台输出（排查日志用）")
    args = ap.parse_args()

    build_sidecar(console=args.console)
    if not args.sidecar_only:
        build_tauri()


if __name__ == "__main__":
    main()
