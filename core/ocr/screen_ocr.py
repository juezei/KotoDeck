"""截屏框选 OCR 与自由图片（粘贴/上传）双引擎识别翻译。"""
import base64
import ctypes
import io
import json
import logging
import time

from PIL import Image, ImageGrab

from core.common import google_translate, load_json
from core.image_ocr import render_translated_image, vision_ocr_translate, win_ocr_bytes
from core.ocr.native_bridge import native_capture_screen_box, native_pick_screen_region
from core.translator import translate_runtime_texts

_LOG = logging.getLogger("kotodeck.ocr.screen")

def _enable_dpi_aware():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _pick_screen_box_state():
    """弹出全屏半透明框选遮罩，返回 (shot, box, status)；status 为 ok / cancelled / too_small。"""
    try:
        import tkinter as tk
        from PIL import ImageTk
    except ImportError as e:
        raise RuntimeError(
            "当前运行环境未内置 tkinter 备用框选组件，请在 KotoDeck 桌面端中重启后使用原生框选"
        ) from e

    _enable_dpi_aware()
    time.sleep(0.18)
    try:
        shot = ImageGrab.grab()
    except Exception as e:
        _LOG.warning("screen grab failed: %s", e)
        raise RuntimeError(
            "无法截取当前屏幕（游戏可能处于独占全屏或受系统权限保护，请切换为无边框/窗口化后重试）"
        ) from e
    w, h = shot.size

    dim = Image.eval(shot, lambda p: int(p * 0.55))
    result = {"box": None, "status": "cancelled"}

    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.geometry(f"{w}x{h}+0+0")
    root.configure(cursor="cross")
    canvas = tk.Canvas(root, width=w, height=h, highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    tk_dim = ImageTk.PhotoImage(dim, master=root)
    canvas.create_image(0, 0, anchor="nw", image=tk_dim)
    cx = w // 2
    canvas.create_rectangle(cx - 310, 14, cx + 310, 56, fill="#0f172a", outline="#38bdf8", width=2)
    canvas.create_text(
        cx - 46, 35,
        text="拖拽框选要翻译的区域  ·  按 Esc 或右键取消",
        fill="#f8fafc",
        font=("Microsoft YaHei UI", 12, "bold"),
    )
    cancel_btn_box = (cx + 218, 21, cx + 298, 49)
    canvas.create_rectangle(*cancel_btn_box, fill="#e11d48", outline="#fda4af", width=1, tags="cancel_btn")
    canvas.create_text(
        (cancel_btn_box[0] + cancel_btn_box[2]) // 2, 35,
        text="取消", fill="#ffffff", font=("Microsoft YaHei UI", 11, "bold"), tags="cancel_btn",
    )

    state = {"x0": 0, "y0": 0, "rect": None}

    def on_cancel(_ev=None):
        result["box"] = None
        result["status"] = "cancelled"
        root.quit()

    def on_down(ev):
        bx1, by1, bx2, by2 = cancel_btn_box
        if bx1 <= ev.x <= bx2 and by1 <= ev.y <= by2:
            on_cancel()
            return
        state["x0"], state["y0"] = ev.x, ev.y
        if state["rect"]:
            canvas.delete(state["rect"])
        state["rect"] = canvas.create_rectangle(ev.x, ev.y, ev.x, ev.y, outline="#38bdf8", width=2)

    def on_move(ev):
        if state["rect"]:
            canvas.coords(state["rect"], state["x0"], state["y0"], ev.x, ev.y)

    def on_up(ev):
        if not state["rect"]:
            return
        x1, y1 = min(state["x0"], ev.x), min(state["y0"], ev.y)
        x2, y2 = max(state["x0"], ev.x), max(state["y0"], ev.y)
        if x2 - x1 >= 10 and y2 - y1 >= 10:
            result["box"] = (x1, y1, x2, y2)
            result["status"] = "ok"
        else:
            result["box"] = None
            result["status"] = "too_small"
        root.quit()

    canvas.bind("<ButtonPress-1>", on_down)
    canvas.bind("<B1-Motion>", on_move)
    canvas.bind("<ButtonRelease-1>", on_up)
    canvas.bind("<ButtonPress-3>", on_cancel)
    root.bind_all("<Escape>", on_cancel)
    root.protocol("WM_DELETE_WINDOW", on_cancel)
    root.update_idletasks()
    root.lift()
    root.focus_force()
    try:
        root.grab_set()
    except Exception:
        pass
    try:
        root.mainloop()
    finally:
        for fn in (root.grab_release, root.destroy):
            try:
                fn()
            except Exception:
                pass
    return shot, result["box"], result["status"]


def _pick_screen_box_with_shot():
    """弹出全屏半透明框选遮罩，返回 (shot, box)；按 Esc/右键取消返回 (shot, None)。"""
    shot, box, _ = _pick_screen_box_state()
    return shot, box


def pick_screen_box():
    """弹出框选遮罩仅返回屏幕坐标字典 {x1, y1, x2, y2}（取消返回 None；原生失败抛 RuntimeError）。"""
    native = native_pick_screen_region()
    if native is not None:
        if native.get("status") == "ok" and native.get("box"):
            x1, y1, x2, y2 = native["box"]
            return {"x1": int(x1), "y1": int(y1), "x2": int(x2), "y2": int(y2)}
        if native.get("status") == "error":
            raise RuntimeError(native.get("reason") or "原生框选截屏失败，请重试")
        return None
    _, box = _pick_screen_box_with_shot()
    if not box:
        return None
    x1, y1, x2, y2 = box
    return {"x1": int(x1), "y1": int(y1), "x2": int(x2), "y2": int(y2)}


def capture_screen_region_detailed() -> dict:
    """弹出框选遮罩截取区域并返回结构化状态，区分主动取消、框选过小与抓屏失败。"""
    native = native_pick_screen_region()
    if native is not None:
        return native
    try:
        shot, box, status = _pick_screen_box_state()
    except Exception as e:
        _LOG.warning("capture_screen_region failed: %s", e)
        return {"status": "error", "image_bytes": None, "box": None, "reason": str(e)}
    if status == "too_small" or (status != "ok" and not box):
        reason = (
            "框选区域过小（需至少 10×10 像素），请按住鼠标左键拖出一个矩形区域"
            if status == "too_small"
            else "已取消框选截屏"
        )
        return {"status": "too_small" if status == "too_small" else "cancelled", "image_bytes": None, "box": None, "reason": reason}
    cropped = shot.crop(box)
    buf = io.BytesIO()
    cropped.save(buf, format="PNG")
    return {"status": "ok", "image_bytes": buf.getvalue(), "box": list(box), "reason": ""}


def capture_screen_region():
    """弹出全屏半透明框选遮罩，让用户拖拽截取屏幕任意区域，返回 PNG 字节（取消返回 None）。"""
    cap = capture_screen_region_detailed()
    if cap["status"] == "error":
        raise RuntimeError(cap["reason"])
    return cap["image_bytes"]


def capture_screen_box(box) -> bytes:
    """无弹窗直接截取屏幕指定矩形区域 [x1, y1, x2, y2] 或 dict，返回 PNG 字节。"""
    _enable_dpi_aware()
    if isinstance(box, dict):
        x1, y1, x2, y2 = int(box["x1"]), int(box["y1"]), int(box["x2"]), int(box["y2"])
    else:
        x1, y1, x2, y2 = (int(v) for v in box)
    if x2 <= x1 or y2 <= y1:
        raise ValueError("无效的截屏区域坐标")
    native_png = native_capture_screen_box(x1, y1, x2, y2)
    if native_png is not None:
        return native_png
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
        exe_path = ""
        if pid_val:
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid_val)
            if hproc:
                try:
                    buf = ctypes.create_unicode_buffer(512)
                    size = ctypes.c_ulong(len(buf))
                    if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
                        exe_path = buf.value
                        exe_name = os.path.basename(exe_path).lower()
                finally:
                    kernel32.CloseHandle(hproc)
        return {"pid": pid_val, "exe_name": exe_name, "exe_path": exe_path}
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


def _build_vision_lines(ocr_text: str, translated: str) -> list[dict]:
    """将 Vision 返回的整段原文/译文规整为前后端一致的 lines 结构。"""
    src = str(ocr_text or "").strip()
    dst = str(translated or "").strip()
    if not src and not dst:
        return []
    return [{"src": src, "text": src, "dst": dst}]


def _translate_generic_texts(texts: list[str], cfg: dict, has_llm: bool) -> tuple[dict[str, str], str]:
    """通用模式（未绑定项目）截屏翻译：优先使用已配置大模型，失败时回退免费 Google 并返回错误原因。"""
    tr_map: dict[str, str] = {}
    last_err = ""
    if has_llm:
        try:
            from core.llm import call_llm
            from core.translation_protocol import build_system_prompt, parse_json_array

            payload = [{"id": str(i), "text": s} for i, s in enumerate(texts)]
            msgs = [
                {"role": "system", "content": build_system_prompt(cfg, "auto")},
                {"role": "user", "content": (
                    "请将下面 JSON 数组中的 text 翻译为自然简体中文，保留所有占位符和格式标签。"
                    '严格返回等长 JSON 数组 [{"id":"0","dst":"译文"}]，不要输出多余解释：\n'
                    + json.dumps(payload, ensure_ascii=False)
                )},
            ]
            rt_cfg = dict(cfg)
            rt_cfg["timeout"] = min(int(cfg.get("timeout") or 45), 60)
            by_id = parse_json_array(call_llm(rt_cfg, msgs))
            for i, src in enumerate(texts):
                dst = str(by_id.get(str(i)) or "").strip()
                if dst:
                    tr_map[src] = dst
        except Exception as e:
            last_err = str(e)
            _LOG.warning("screen OCR generic LLM translate failed: %s", e)

    if len(tr_map) < len(texts) and cfg.get("google_fallback", True):
        for t in texts:
            if t in tr_map:
                continue
            try:
                g = google_translate(t)
                if g:
                    tr_map[t] = g
            except Exception as e:
                if not last_err:
                    last_err = str(e)
                _LOG.warning("screen OCR google fallback failed: %s", e)
    return tr_map, last_err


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
        (cfg.get("protocol") or "openai").lower() == "ollama" or bool(str(cfg.get("api_key") or "").strip())
    )
    pref_lang = str(
        (proj.meta.get("source_lang") if proj is not None else "") or cfg.get("source_lang") or "auto"
    ).strip().lower()

    if eng_mode == "vision":
        if not has_llm:
            warn_msg = "已选择大模型识图，但尚未配置大模型 API Key，请在「设置 → 大模型配置」填写后重试"
            _LOG.warning("screen OCR vision blocked: %s", warn_msg)
            return {
                "ok": False, "engine": "vision", "reason_code": "no_api_key",
                "error": warn_msg, "warning": warn_msg, "ocr_text": "", "translated": "",
                "lines": [], "orig_b64": base64.b64encode(img_bytes).decode("ascii"), "preview_b64": "",
            }
        try:
            vres = vision_ocr_translate(img_bytes, cfg, glossary_hint=glossary_hint)
            ocr_t = vres.get("ocr_text", "")
            tr_t = vres.get("translated", "")
            return {
                "ok": True, "engine": "vision", "reason_code": "ok",
                "ocr_text": ocr_t, "translated": tr_t,
                "lines": _build_vision_lines(ocr_t, tr_t),
                "orig_b64": base64.b64encode(img_bytes).decode("ascii"), "preview_b64": "",
            }
        except Exception as e:
            _LOG.warning("screen OCR vision mode failed: %s", e)
            raise RuntimeError(f"大模型识图失败：{e}") from e

    # Windows 原生离线 OCR（拿精确坐标框 + 原文）
    wres = win_ocr_bytes(img_bytes, preferred_lang=pref_lang) if pref_lang not in ("", "auto") else win_ocr_bytes(img_bytes)
    win_ocr_err = str(wres.get("error") or "").strip()
    win_lang = str(wres.get("lang") or "").strip()
    avail_langs = [str(x) for x in (wres.get("available_langs") or []) if x]
    lines = wres.get("lines") or []
    texts = [ln["text"].strip() for ln in lines if (ln.get("text") or "").strip()]

    # 若离线 OCR 未识出文字（如艺术字/竖排日文）且配置了 LLM，自动回退 Vision 大模型（限制交互超时防长时间卡死）
    vision_err = ""
    if not texts and eng_mode == "auto" and has_llm:
        try:
            vres = vision_ocr_translate(
                img_bytes, cfg, glossary_hint=glossary_hint,
                timeout=min(int(cfg.get("timeout") or 35), 35), retries=1,
            )
            ocr_t = vres.get("ocr_text", "")
            tr_t = vres.get("translated", "")
            if ocr_t or tr_t:
                return {
                    "ok": True, "engine": "vision", "reason_code": "ok",
                    "ocr_text": ocr_t, "translated": tr_t,
                    "lines": _build_vision_lines(ocr_t, tr_t),
                    "orig_b64": base64.b64encode(img_bytes).decode("ascii"), "preview_b64": "",
                }
        except Exception as e:
            vision_err = str(e)
            _LOG.warning("screen OCR vision fallback failed: %s", e)

    if not texts:
        reasons = [r for r in (win_ocr_err, vision_err) if r]
        if reasons:
            reason_code = "ocr_failed"
            warn_msg = f"OCR 识别失败：{'；'.join(reasons)}"
        else:
            reason_code = "ocr_empty"
            has_ja = any(t.lower().startswith("ja") for t in avail_langs)
            if avail_langs and not has_ja and not has_llm:
                warn_msg = (
                    f"未识别到文字（系统离线 OCR 仅检测到 {', '.join(avail_langs)}，缺少日语语言包且未配置大模型 API Key）；"
                    "请放大框选范围、安装 Windows 日语语言包或在设置中配置大模型"
                )
            elif avail_langs and not has_ja:
                warn_msg = f"未识别到文字（系统离线 OCR 仅检测到 {', '.join(avail_langs)}，缺少日语语言包）；请放大框选范围或切换大模型识图"
            else:
                warn_msg = "未识别到外文文字，请放大框选范围或切换大模型识图再试"
        _LOG.warning("screen OCR no text: reason_code=%s lang=%s avail=%s msg=%s", reason_code, win_lang, avail_langs, warn_msg)
        return {
            "ok": True, "engine": "winocr", "ocr_lang": win_lang, "reason_code": reason_code,
            "ocr_text": "", "translated": f"（{warn_msg}）", "warning": warn_msg, "lines": [],
            "orig_b64": base64.b64encode(img_bytes).decode("ascii"), "preview_b64": "",
        }

    # 翻译识别出的文本行
    tr_map: dict[str, str] = {}
    tr_err = ""
    tr_no_key = not has_llm
    if proj is not None:
        tr_res = translate_runtime_texts(proj, texts, cfg, source="ocr") or {}
        tr_map = tr_res.get("translations") or {}
        tr_err = str(tr_res.get("error") or "").strip()
        if "no_api_key" in tr_res:
            tr_no_key = bool(tr_res.get("no_api_key"))
    else:
        tr_map, tr_err = _translate_generic_texts(texts, cfg, has_llm)

    out_lines = []
    for ln in lines:
        t = (ln.get("text") or "").strip()
        if not t:
            continue
        dst = tr_map.get(t, "")
        out_lines.append({"src": t, "text": t, "dst": dst, "box": ln.get("box")})

    warning = ""
    reason_code = "ok"
    if not any(x["dst"] for x in out_lines):
        if tr_no_key:
            reason_code = "no_api_key"
            warning = (
                f"已识别原文，但尚未配置大模型 API Key（免费翻译不可用：{tr_err}），请在「设置 → 大模型配置」填写后重试"
                if tr_err else
                "已识别原文，但尚未配置大模型 API Key 且免费翻译不可用，请在「设置 → 大模型配置」填写后重试"
            )
        elif tr_err:
            reason_code = "translate_failed"
            warning = f"已识别原文，但翻译失败：{tr_err}"
        else:
            reason_code = "translate_failed"
            warning = "已识别原文，但翻译未返回结果，请检查大模型配置或网络后重试"
        _LOG.warning("screen OCR translation empty: reason_code=%s warning=%s", reason_code, warning)

    preview_b64 = ""
    if any(x["dst"] for x in out_lines):
        try:
            png = render_translated_image(img_bytes, out_lines, mode=redraw_mode)
            preview_b64 = base64.b64encode(png).decode("ascii")
        except Exception:
            pass

    res = {
        "ok": True, "engine": "winocr", "ocr_lang": win_lang, "reason_code": reason_code,
        "ocr_text": "\n".join(x["text"] for x in out_lines),
        "translated": "\n".join(x["dst"] or x["text"] for x in out_lines),
        "lines": out_lines,
        "orig_b64": base64.b64encode(img_bytes).decode("ascii"),
        "preview_b64": preview_b64,
    }
    if warning:
        res["warning"] = warning
    return res
