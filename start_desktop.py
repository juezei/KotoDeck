"""桌面端一键启动器：启动本地服务并自动打开无地址栏桌面窗口（PyWebView / Edge / Chrome / 默认浏览器）。"""
import os
import shutil
import socket
import subprocess
import threading
import time
import webbrowser

from server.app import run_server


def find_free_port(start=8765):
    for p in range(start, start + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    return start


def open_app_window(url):
    try:
        import webview  # 可选：若安装了 pywebview，则直接用原生窗口
        webview.create_window("NextTrans", url, width=1080, height=760)
        webview.start()
        return True
    except Exception:
        pass

    # 优先使用系统自带 Edge / Chrome 的 --app 模式（无地址栏，体验接近原生桌面端）
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        shutil.which("msedge"),
        shutil.which("chrome"),
    ]
    for exe in candidates:
        if exe and os.path.exists(exe):
            subprocess.Popen([exe, f"--app={url}", "--window-size=1080,760"])
            return False
    webbrowser.open(url)
    return False


def get_lan_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


def main():
    import argparse
    ap = argparse.ArgumentParser(description="NextTrans 桌面启动器")
    ap.add_argument("--lan", action="store_true", help="允许局域网手机/平板通过浏览器访问")
    args = ap.parse_args()
    host = "0.0.0.0" if args.lan else "127.0.0.1"
    port = find_free_port(8765)
    url = f"http://127.0.0.1:{port}"
    t = threading.Thread(target=run_server, args=(host, port), daemon=True)
    t.start()
    time.sleep(0.5)
    if args.lan:
        print(f"手机/平板局域网访问地址：http://{get_lan_ip()}:{port}")
    blocking = open_app_window(url)
    if not blocking:
        print(f"已在桌面窗口打开 {url}，关闭本终端将停止后台服务。")
        try:
            while t.is_alive():
                time.sleep(1)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
