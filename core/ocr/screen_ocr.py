"""截屏框选 OCR 与自由图片（粘贴/上传）双引擎识别翻译。"""
import base64
import ctypes
import io
import time

from PIL import Image, ImageGrab, ImageTk

from core.common import google_translate, load_json
from core.image_ocr import render_translated_image, vision_ocr_translate, win_ocr_bytes
from core.translator import translate_runtime_texts


def _enable_dpi_aware():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _pick_screen_box_with_shot():
    """弹出全屏半透明框选遮罩，返回 (shot, box)；按 Esc/右键取消返回 (shot, None)。"""
    import tkinter as tk

    _enable_dpi_aware()
    time.sleep(0.18)
    shot = ImageGrab.grab()
    w, h = shot.size

    dim = Image.eval(shot, lambda p: int(p * 0.55))
    result = {"box": None}

    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.geometry(f"{w}x{h}+0+0")
    root.configure(cursor="cross")

    canvas = tk.Canvas(root, width=w, height=h, highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    tk_dim = ImageTk.PhotoImage(dim, master=root)
    canvas.create_image(0, 0, anchor="nw", image=tk_dim)
    canvas.create_text(
        w // 2, 34,
        text="拖拽框选要翻译的图片/文字区域  ·  Esc 或右键取消",
        fill="#f8fafc",
        font=("Microsoft YaHei UI", 13, "bold"),
    )

    state = {"x0": 0, "y0": 0, "rect": None}

    def on_down(ev):
        state["x0"], state["y0"] = ev.x, ev.y
        if state["rect"]:
            canvas.delete(state["rect"])
        state["rect"] = canvas.create_rectangle(ev.x, ev.y, ev.x, ev.y, outline="#38bdf8", width=2)

    def on_move(ev):
        if state["rect"]:
            canvas.coords(state["rect"], state["x0"], state["y0"], ev.x, ev.y)

    def on_up(ev):
        x1, y1 = min(state["x0"], ev.x), min(state["y0"], ev.y)
        x2, y2 = max(state["x0"], ev.x), max(state["y0"], ev.y)
        if x2 - x1 >= 10 and y2 - y1 >= 10:
            result["box"] = (x1, y1, x2, y2)
        root.quit()

    def on_cancel(_ev=None):
        result["box"] = None
        root.quit()

    canvas.bind("<ButtonPress-1>", on_down)
    canvas.bind("<B1-Motion>", on_move)
    canvas.bind("<ButtonRelease-1>", on_up)
    canvas.bind("<ButtonPress-3>", on_cancel)
    root.bind("<Escape>", on_cancel)
    root.focus_force()
    root.mainloop()
    root.destroy()
    return shot, result["box"]


def pick_screen_box():
    """弹出框选遮罩仅返回屏幕坐标字典 {x1, y1, x2, y2}（取消返回 None）。"""
    _, box = _pick_screen_box_with_shot()
    if not box:
        return None
    x1, y1, x2, y2 = box
    return {"x1": int(x1), "y1": int(y1), "x2": int(x2), "y2": int(y2)}


def capture_screen_region():
    """弹出全屏半透明框选遮罩，让用户拖拽截取屏幕任意区域，返回 PNG 字节（按 Esc/右键取消返回 None）。"""
    shot, box = _pick_screen_box_with_shot()
    if not box:
        return None
    cropped = shot.crop(box)
    buf = io.BytesIO()
    cropped.save(buf, format="PNG")
    return buf.getvalue()


def capture_screen_box(box) -> bytes:
    """无弹窗直接截取屏幕指定矩形区域 [x1, y1, x2, y2] 或 dict，返回 PNG 字节。"""
    _enable_dpi_aware()
    if isinstance(box, dict):
        x1, y1, x2, y2 = int(box["x1"]), int(box["y1"]), int(box["x2"]), int(box["y2"])
    else:
        x1, y1, x2, y2 = (int(v) for v in box)
    if x2 <= x1 or y2 <= y1:
        raise ValueError("无效的截屏区域坐标")
    cropped = ImageGrab.grab(bbox=(x1, y1, x2, y2))
    buf = io.BytesIO()
    cropped.save(buf, format="PNG")
    return buf.getvalue()


def get_foreground_process_info() -> dict:
    """获取当前 Windows 前台窗口的 PID 与进程名（非 Windows 返回空字典）。"""
    import os
    import sys

    if sys.platform != "win32":
        return {"pid": 0, "exe_name": ""}
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return {"pid": 0, "exe_name": ""}
        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        pid_val = int(pid.value)
        exe_name = ""
        if pid_val:
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid_val)
            if hproc:
                try:
                    buf = ctypes.create_unicode_buffer(512)
                    size = ctypes.c_ulong(len(buf))
                    if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
                        exe_name = os.path.basename(buf.value).lower()
                finally:
                    kernel32.CloseHandle(hproc)
        return {"pid": pid_val, "exe_name": exe_name}
    except Exception:
        return {"pid": 0, "exe_name": ""}


def _exe_basename(path: str) -> str:
    """跨平台提取可执行文件名（兼容 Windows 反斜杠路径在 Linux/macOS 单测中解析）。"""
    raw = str(path or "").strip()
    if not raw:
        return ""
    return raw.replace("\\", "/").rsplit("/", 1)[-1].lower()


def is_project_window_focused(proj, running_map: dict | None = None, fg_info: dict | None = None) -> bool:
    """判断指定游戏窗口当前是否处于前台聚焦状态。"""
    info = fg_info if isinstance(fg_info, dict) else get_foreground_process_info()
    fg_pid = int(info.get("pid") or 0)
    fg_exe = _exe_basename(str(info.get("exe_name") or ""))
    if not fg_pid and not fg_exe:
        return False

    if running_map is None:
        try:
            from core.process_manager import GAME_PROCESSES
            running_map = GAME_PROCESSES.list_running()
        except Exception:
            running_map = {}

    rec = (running_map or {}).get(proj.id)
    if isinstance(rec, dict):
        if rec.get("pid") and int(rec["pid"]) == fg_pid:
            return True
        rec_exe = _exe_basename(str(rec.get("exe_path") or ""))
        if rec_exe and fg_exe and rec_exe == fg_exe:
            return True

    meta_exe = _exe_basename(str((proj.meta or {}).get("exe_path") or ""))
    if meta_exe and fg_exe and meta_exe == fg_exe:
        return True
    return False


def ocr_and_translate_image(img_bytes, cfg, proj=None, engine="auto", redraw_mode="erase"):
    """统一图片 OCR + 翻译（支持 auto / winocr / vision），并尽可能返回重绘后的中文预览图。"""
    eng_mode = (engine or "auto").lower()
    glossary_hint = ""
    if proj is not None:
        gs = load_json(proj.glossary_path, [])
        pairs = [f"{g['name']}={g['zh']}" for g in gs if isinstance(g, dict) and g.get("name") and g.get("zh")][:30]
        if pairs:
            glossary_hint = "参考角色译名：" + "，".join(pairs) + "\n"

    has_llm = (cfg.get("engine") or "llm").lower() != "google" and (
        (cfg.get("protocol") or "openai").lower() == "ollama" or bool(cfg.get("api_key"))
    )

    if eng_mode == "vision" and has_llm:
        try:
            vres = vision_ocr_translate(img_bytes, cfg, glossary_hint=glossary_hint)
            return {
                "ok": True,
                "engine": "vision",
                "ocr_text": vres.get("ocr_text", ""),
                "translated": vres.get("translated", ""),
                "lines": [],
                "orig_b64": base64.b64encode(img_bytes).decode("ascii"),
                "preview_b64": "",
            }
        except Exception as e:
            if eng_mode == "vision":
                raise RuntimeError(f"Vision 识图失败：{e}") from e

    # Windows 原生离线 OCR（拿精确坐标框 + 原文）
    wres = win_ocr_bytes(img_bytes)
    lines = wres.get("lines") or []
    texts = [ln["text"] for ln in lines if (ln.get("text") or "").strip()]

    # 若离线 OCR 未识出文字（如艺术字/竖排日文）且配置了 LLM，自动回退 Vision 大模型
    if not texts and eng_mode == "auto" and has_llm:
        try:
            vres = vision_ocr_translate(img_bytes, cfg, glossary_hint=glossary_hint)
            return {
                "ok": True,
                "engine": "vision",
                "ocr_text": vres.get("ocr_text", ""),
                "translated": vres.get("translated", ""),
                "lines": [],
                "orig_b64": base64.b64encode(img_bytes).decode("ascii"),
                "preview_b64": "",
            }
        except Exception:
            pass

    if not texts:
        return {
            "ok": True,
            "engine": "winocr",
            "ocr_text": "",
            "translated": "（未识别到外文文字，可切换为 Vision 大模型识图再试）",
            "lines": [],
            "orig_b64": base64.b64encode(img_bytes).decode("ascii"),
            "preview_b64": "",
        }

    # 翻译识别出的文本行
    tr_map = {}
    if proj is not None:
        tr_map = (translate_runtime_texts(proj, texts, cfg, source="ocr") or {}).get("translations") or {}
    else:
        for t in texts:
            try:
                tr_map[t] = google_translate(t) or t
            except Exception:
                tr_map[t] = t

    out_lines = []
    for ln in lines:
        t = (ln.get("text") or "").strip()
        dst = tr_map.get(t, "")
        out_lines.append({"text": t, "dst": dst, "box": ln.get("box")})

    preview_b64 = ""
    if any(x["dst"] for x in out_lines):
        try:
            png = render_translated_image(img_bytes, out_lines, mode=redraw_mode)
            preview_b64 = base64.b64encode(png).decode("ascii")
        except Exception:
            pass

    return {
        "ok": True,
        "engine": "winocr",
        "ocr_text": "\n".join(x["text"] for x in out_lines),
        "translated": "\n".join(x["dst"] or x["text"] for x in out_lines),
        "lines": out_lines,
        "orig_b64": base64.b64encode(img_bytes).decode("ascii"),
        "preview_b64": preview_b64,
    }
