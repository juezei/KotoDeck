"""KotoDeck Windows .exe 一键打包与发布 ZIP 生成脚本（基于 PyInstaller）。"""
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import zipfile


for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
from core.common import APP_VERSION

ROOT = os.path.dirname(os.path.abspath(__file__))


def make_release_zip(folder_dir, zip_path):
    skip_dirs = {"projects", "_app_profile", "__pycache__"}
    skip_files = {".env"}
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for root, dirs, files in os.walk(folder_dir):
            dirs[:] = [d for d in dirs if d not in skip_dirs]
            for fn in files:
                if fn in skip_files:
                    continue
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, os.path.dirname(folder_dir)).replace("\\", "/")
                zf.write(full, rel)


def main():
    ap = argparse.ArgumentParser(description="打包 KotoDeck.exe 与发布压缩包")
    ap.add_argument("--onefile", action="store_true", help="打包为单文件 exe（默认推荐绿色目录版 --onedir）")
    ap.add_argument("--console", action="store_true", help="保留控制台窗口（默认无黑框）")
    ap.add_argument("--no-zip", action="store_true", help="跳过生成发布 ZIP 包")
    args = ap.parse_args()

    sep = ";" if os.name == "nt" else ":"
    icon_path = os.path.join(ROOT, "web", "icon.ico")
    datas = [
        (os.path.join(ROOT, "web"), "web"),
        (os.path.join(ROOT, "adapters", "renpy", "loader_template.rpy"), os.path.join("adapters", "renpy")),
        (os.path.join(ROOT, "adapters", "rpgmaker", "loader_template.js"), os.path.join("adapters", "rpgmaker")),
        (os.path.join(ROOT, "adapters", "tyrano", "loader_template.js"), os.path.join("adapters", "tyrano")),
    ]

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--name", "KotoDeck",
        "--onefile" if args.onefile else "--onedir",
        "--console" if args.console else "--windowed",
    ]
    if os.path.isfile(icon_path):
        cmd.extend(["--icon", icon_path])
    for src, dst in datas:
        cmd.extend(["--add-data", f"{src}{sep}{dst}"])
    for hi in ("tkinter", "tkinter.filedialog", "webview", "webview.platforms.edgechromium", "clr"):
        cmd.extend(["--hidden-import", hi])
    for pkg in ("webview", "pythonnet", "clr_loader"):
        try:
            __import__(pkg)
            cmd.extend(["--collect-all", pkg])
        except Exception:
            pass
    cmd.append(os.path.join(ROOT, "start_desktop.py"))
    subprocess.run(cmd, cwd=ROOT, check=True)

    out_dir = os.path.join(ROOT, "dist") if args.onefile else os.path.join(ROOT, "dist", "KotoDeck")
    env_example = os.path.join(ROOT, ".env.example")
    if os.path.isfile(env_example) and os.path.isdir(out_dir):
        shutil.copy2(env_example, os.path.join(out_dir, ".env.example"))

    exe_path = os.path.join(out_dir, "KotoDeck.exe")
    print(f"\n打包完成！可执行文件：{exe_path}")

    if not args.onefile and not args.no_zip and os.path.isdir(out_dir):
        zip_path = os.path.join(ROOT, "dist", f"KotoDeck-v{APP_VERSION}-win64.zip")
        make_release_zip(out_dir, zip_path)
        mb = os.path.getsize(zip_path) / (1024 * 1024)
        h = hashlib.sha256()
        with open(zip_path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        sha = h.hexdigest()
        with open(os.path.join(ROOT, "dist", "SHA256SUMS.txt"), "w", encoding="utf-8") as sf:
            sf.write(f"{sha}  {os.path.basename(zip_path)}\n")
        print(f"已生成干净分发包：{zip_path} ({mb:.1f} MB，已自动排除 projects 与 .env)")
        print(f"SHA256: {sha}")


if __name__ == "__main__":
    main()
