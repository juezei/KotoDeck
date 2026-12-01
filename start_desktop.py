"""桌面端一键启动器：启动本地服务并自动打开无地址栏桌面窗口（PyWebView / Edge / Chrome / 默认浏览器）。"""
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser

# --windowed 无控制台模式下 stdout/stderr 可能为 None，统一重定向避免 print 报错
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

from core.common import PROJECTS_DIR, RESOURCE_DIR
import server.app as srv_app

def find_free_port(start=8765):
    for p in range(start, start + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    return start


def wait_port_ready(port, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(0.1)
    return False


def open_app_window(url):
    try:
        import webview  # 原生桌面窗口（Windows WebView2，不启动浏览器）
        from core.desktop_native import TrayController, WinHotkeyManager

        win = webview.create_window(
            "KotoDeck — 本地游戏启动器 & 智能翻译管理器",
            url,
            width=1260,
            height=840,
            min_size=(920, 620),
            background_color="#07101f",
        )
        icon_path = os.path.join(RESOURCE_DIR, "web", "icon.ico")
        st = srv_app._load_settings()
        hk = WinHotkeyManager()
        tray = None

        def _trigger_ocr():
            try:
                win.evaluate_js("window.triggerScreenOcr && window.triggerScreenOcr()")
            except Exception:
                pass

        def _show_win():
            try:
                win.show()
                win.restore()
            except Exception:
                pass

        if st.get("hotkey_ocr"):
            hk.register(st.get("hotkey_ocr", "Alt+Q"), _trigger_ocr)
            hk.start()

        tray = TrayController(
            title="KotoDeck",
            icon_path=icon_path,
            on_show=_show_win,
            on_ocr=_trigger_ocr,
            on_quit=lambda: win.destroy(),
        )
        tray.start()
        try:
            try:
                webview.start(icon=icon_path if os.path.isfile(icon_path) else None)
            except TypeError:
                webview.start()
        finally:
            hk.stop()
            if tray:
                tray.stop()
        return "blocking"
    except Exception:
        pass
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    ]
    profile_dir = os.path.join(PROJECTS_DIR, "_app_profile")
    os.makedirs(profile_dir, exist_ok=True)
    for exe in candidates:
        if exe and os.path.exists(exe):
            subprocess.Popen([
                exe,
                f"--app={url}",
                "--window-size=1180,820",
                f"--user-data-dir={profile_dir}",
                "--no-first-run",
                "--no-default-browser-check",
            ])
            return "heartbeat"
    webbrowser.open(url)
    return "heartbeat"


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
    ap.add_argument("--port", type=int, default=0, help="指定监听端口（默认自动寻找 8765 起空闲端口）")
    ap.add_argument("--server-only", action="store_true", help="仅启动本地 HTTP 服务，不打开桌面窗口")
    args = ap.parse_args()
    host = "0.0.0.0" if args.lan else "127.0.0.1"
    port = args.port or find_free_port(8765)
    if args.server_only:
        srv_app.run_server(host, port)
        return
    url = f"http://127.0.0.1:{port}"
    t = threading.Thread(target=srv_app.run_server, args=(host, port), daemon=True)
    t.start()
    wait_port_ready(port, timeout=8.0)
    if args.lan:
        print(f"手机/平板局域网访问地址：http://{get_lan_ip()}:{port}/?token={srv_app.API_TOKEN}")
    mode = open_app_window(url)
    if mode == "heartbeat":
        # 等待窗口加载并发出心跳；窗口打开期间持续保活，关闭窗口超过 10 秒后自动静默退出
        started = time.time()
        try:
            while t.is_alive():
                time.sleep(1.5)
                now = time.time()
                if srv_app.LAST_PING > 0:
                    if now - srv_app.LAST_PING > 10.0:
                        break
                elif now - started > 60.0:
                    break
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
