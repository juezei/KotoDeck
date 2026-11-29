"""Runtime 与 XUnity 实时翻译路由模块（从 server/app.py 解耦）。"""
import time
import urllib.parse

from core.common import load_json, validate
from core.project import Project
from core.runtime_guard import RUNTIME_METRICS
from core.translator import translate_runtime_texts


def handle_runtime_get(handler, path, qs, *, load_settings_fn, live_lock, live_overrides) -> bool:
    if path == "/api/xunity/translate":
        params = urllib.parse.parse_qs(qs)
        text = (params.get("text") or [""])[0]
        pid = (params.get("project_id") or [""])[0].strip()
        src_lang = (params.get("from") or ["auto"])[0].strip().lower()
        if not text:
            body = b""
        else:
            if not pid:
                st = load_settings_fn()
                pid = st.get("last_project_id") or "_xunity_default"
            try:
                proj = Project(pid)
            except ValueError as e:
                handler._send_json(400, {"error": str(e)})
                return True
            cfg = load_settings_fn()
            res = translate_runtime_texts(proj, [text], cfg, source="xunity", source_lang=src_lang)
            translated = (res.get("translations") or {}).get(text) or text
            body = translated.encode("utf-8")
        handler.send_response(200)
        handler.send_header("Content-Type", "text/plain; charset=utf-8")
        handler.send_header("Content-Length", str(len(body)))
        handler.send_header("Access-Control-Allow-Origin", "*")
        handler.end_headers()
        handler.wfile.write(body)
        return True

    if path == "/api/runtime/updates":
        params = urllib.parse.parse_qs(qs)
        pid = (params.get("project_id") or [""])[0].strip()
        try:
            since = float((params.get("since") or ["0"])[0] or 0)
        except ValueError:
            since = 0.0
        with live_lock:
            all_u = live_overrides.get(pid) or []
            ups = [x for x in all_u if x["ts"] > since]
            latest_ts = max((x["ts"] for x in ups), default=since)
        handler._send_json(200, {"ok": True, "updates": ups, "latest_ts": latest_ts})
        return True

    if path == "/api/runtime/dict":
        params = urllib.parse.parse_qs(qs)
        pid = (params.get("project_id") or [""])[0].strip()
        if not pid:
            handler._send_json(400, {"error": "missing project_id"})
            return True
        try:
            proj = Project(pid)
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
            return True
        merged = {s: d for s, d in proj.load_cache().items() if not validate(s, d)}
        for ch in load_json(proj.glossary_path, []):
            nm, zh = ch.get("name", ""), (ch.get("zh") or "").strip()
            if nm and zh and nm not in merged:
                merged[nm] = zh
        handler._send_json(200, {"ok": True, "count": len(merged), "dict": merged})
        return True

    if path == "/api/runtime/stats":
        handler._send_json(200, {"ok": True, "stats": RUNTIME_METRICS.snapshot()})
        return True

    return False


def handle_runtime_post(handler, path, body, *, load_settings_fn, live_lock, live_recent) -> bool:
    if path == "/api/runtime/trace":
        pid = (body.get("project_id") or "").strip()
        items = body.get("items") or []
        if pid and isinstance(items, list):
            now = time.time()
            with live_lock:
                lst = live_recent.setdefault(pid, [])
                for it in items:
                    if isinstance(it, dict) and isinstance(it.get("src"), str) and it["src"].strip():
                        s = it["src"]
                        lst[:] = [x for x in lst if x["src"] != s]
                        lst.append({"src": s, "dst": str(it.get("dst") or ""), "ts": now})
                if len(lst) > 60:
                    del lst[:-60]
        handler._send_json(200, {"ok": True})
        return True

    if path == "/api/runtime/translate":
        pid = (body.get("project_id") or "").strip()
        texts = body.get("texts")
        if texts is None and isinstance(body.get("text"), str):
            texts = [body["text"]]
        if not pid or not isinstance(texts, list):
            handler._send_json(400, {"error": "missing project_id or texts"})
            return True
        proj = Project(pid)
        cfg = load_settings_fn()
        res = translate_runtime_texts(proj, texts, cfg)
        handler._send_json(200, {"ok": True, **res})
        return True

    return False
