"""桌面端原生交互增强：纯标准库 ctypes Win32 全局热键监听 + 可选系统托盘（零强制外部依赖）。"""
import ctypes
from ctypes import wintypes
import os
import sys
import threading

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012


def parse_hotkey(spec: str):
    """将 'Alt+Q' / 'Ctrl+Shift+O' 解析为 (modifiers, vk_code)；无效则返回 None。"""
    if not isinstance(spec, str) or not spec.strip():
        return None
    parts = [p.strip().upper() for p in spec.split("+") if p.strip()]
    if not parts:
        return None
    mods = 0
    key_tok = parts[-1]
    for p in parts[:-1]:
        if p in ("ALT", "MENU"):
            mods |= MOD_ALT
        elif p in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif p == "SHIFT":
            mods |= MOD_SHIFT
        elif p in ("WIN", "META", "SUPER"):
            mods |= MOD_WIN
        else:
            return None
    if len(key_tok) == 1 and ("A" <= key_tok <= "Z" or "0" <= key_tok <= "9"):
        vk = ord(key_tok)
    elif key_tok.startswith("F") and key_tok[1:].isdigit():
        fn = int(key_tok[1:])
        if not (1 <= fn <= 12):
            return None
        vk = 0x70 + (fn - 1)
    else:
        return None
    return mods | MOD_NOREPEAT, vk


class WinHotkeyManager:
    """基于 Win32 RegisterHotKey 的后台全局热键管理器（非 Windows 环境自动静默降级）。"""

    def __init__(self):
        self._bindings = {}  # id -> (mods, vk, callback)
        self._next_id = 1
        self._thread = None
        self._thread_id = None
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def register(self, hotkey_spec: str, callback) -> int | None:
        parsed = parse_hotkey(hotkey_spec)
        if not parsed or not callable(callback):
            return None
        mods, vk = parsed
        with self._lock:
            hid = self._next_id
            self._next_id += 1
            self._bindings[hid] = (mods, vk, callback)
        return hid

    def start(self) -> bool:
        if sys.platform != "win32" or not self._bindings:
            return False
        if self._thread and self._thread.is_alive():
            return True
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return True

    def _loop(self):
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = kernel32.GetCurrentThreadId()
        registered = []
        with self._lock:
            items = list(self._bindings.items())
        for hid, (mods, vk, _cb) in items:
            try:
                if user32.RegisterHotKey(None, hid, mods, vk):
                    registered.append(hid)
            except Exception:
                pass
        if not registered:
            return
        msg = wintypes.MSG()
        try:
            while not self._stop.is_set():
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                if msg.message == WM_HOTKEY:
                    hid = int(msg.wParam)
                    with self._lock:
                        item = self._bindings.get(hid)
                    if item:
                        cb = item[2]
                        threading.Thread(target=self._safe_invoke, args=(cb,), daemon=True).start()
        finally:
            for hid in registered:
                try:
                    user32.UnregisterHotKey(None, hid)
                except Exception:
                    pass

    @staticmethod
    def _safe_invoke(cb):
        try:
            cb()
        except Exception:
            pass

    def stop(self):
        self._stop.set()
        if sys.platform == "win32" and self._thread_id:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass


class TrayController:
    """可选系统托盘控制器（若本机安装了 pystray + Pillow 则启用，否则静默降级）。"""

    def __init__(self, title: str = "KotoDeck", icon_path: str = "", on_show=None, on_ocr=None, on_quit=None):
        self.title = title
        self.icon_path = icon_path
        self.on_show = on_show
        self.on_ocr = on_ocr
        self.on_quit = on_quit
        self._icon = None

    def start(self) -> bool:
        try:
            import pystray
            from PIL import Image
        except Exception:
            return False
        try:
            if self.icon_path and os.path.isfile(self.icon_path):
                img = Image.open(self.icon_path)
            else:
                img = Image.new("RGBA", (64, 64), (14, 165, 233, 255))
            menu = pystray.Menu(
                pystray.MenuItem("显示 KotoDeck", lambda _i, _m: self.on_show and self.on_show(), default=True),
                pystray.MenuItem("截屏 OCR 翻译", lambda _i, _m: self.on_ocr and self.on_ocr()),
                pystray.MenuItem("退出", lambda _i, _m: self._handle_quit()),
            )
            self._icon = pystray.Icon("KotoDeck", img, self.title, menu)
            threading.Thread(target=self._icon.run, daemon=True).start()
            return True
        except Exception:
            return False

    def _handle_quit(self):
        self.stop()
        if self.on_quit:
            self.on_quit()

    def stop(self):
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                pass
            self._icon = None
