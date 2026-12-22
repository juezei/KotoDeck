# NextTrans 独立非侵入式 Ren'Py 挂载器（删掉本文件与 nexttrans_dict.zlib 即可彻底还原）
init -999 python:
    import atexit
    import json
    import os
    import re
    import threading
    import time
    import urllib.request
    import zlib

    _NT_CAPTURE = __CAPTURE_MISSED__
    _NT_LIVE_URL = "__LIVE_URL__"
    _NT_PROJECT_ID = "__PROJECT_ID__"
    _NT_TRANS = {}
    _NT_TPL_BY_PREF = {}
    _NT_MISSED = {}
    _NT_MISSED_LOCK = threading.Lock()
    _NT_MISSED_DIRTY = 0
    _NT_LAST_FLUSH = 0.0
    _NT_LIVE_LOCK = threading.Lock()
    _NT_LIVE_PENDING = []
    _NT_LIVE_ASKED = set()
    _NT_LIVE_BACKOFF_UNTIL = 0.0
    _NT_TRACE_PENDING = []
    _NT_OVERRIDE_SINCE = 0.0
    _NT_LAST_POLL_UPDATES = 0.0
    _NT_ALPHA = re.compile(r"[A-Za-z]{2,}")
    _NT_CJK = re.compile(r"[\u3400-\u9fff]")
    _NT_VAR_RE = re.compile(r"\[[^\[\]]+\]")
    _NT_NORM = {
        "\u2018": "'", "\u2019": "'", "`": "'", "\u00b4": "'",
        "\u201c": '"', "\u201d": '"', "\u2014": "--", "\u2013": "-", "\u2026": "...",
        "\u3000": " ", "\xa0": " ",
    }

    def _nt_norm(s):
        for a, b in _NT_NORM.items():
            if a in s:
                s = s.replace(a, b)
        return s

    def _nt_register_tpl(nk, nv):
        if "[" not in nk or "\n" in nk or len(nk) > 120:
            return
        vars_k = _NT_VAR_RE.findall(nk)
        if not (1 <= len(vars_k) <= 2):
            return
        if set(vars_k) != set(_NT_VAR_RE.findall(nv)):
            return
        parts = _NT_VAR_RE.split(nk)
        if len(parts[0]) < 3:
            return
        try:
            pat = "^" + "(.+?)".join(re.escape(p) for p in parts) + "$"
            rx = re.compile(pat)
            _NT_TPL_BY_PREF.setdefault(parts[0][:3], []).append((rx, vars_k, nv))
        except Exception:
            pass

    try:
        with renpy.loader.load("nexttrans_dict.zlib") as _f:
            _raw = json.loads(zlib.decompress(_f.read()).decode("utf-8"))
        for _k, _v in _raw.items():
            if isinstance(_k, str) and isinstance(_v, str) and _v:
                _nk = _nt_norm(_k)
                _NT_TRANS[_nk] = _v
                if "[" in _nk:
                    _nt_register_tpl(_nk, _v)
        del _raw
    except Exception:
        pass

    def _nt_lookup_single(s, allow_tpl=False):
        hit = _NT_TRANS.get(s)
        if hit is not None:
            return hit
        st = s.strip()
        if st and st != s:
            hit = _NT_TRANS.get(st)
            if hit is not None:
                lpad = s[:len(s) - len(s.lstrip())]
                rpad = s[len(s.rstrip()):]
                return lpad + hit + rpad
        if allow_tpl and len(st) >= 4:
            cands = _NT_TPL_BY_PREF.get(st[:3])
            if cands:
                for rx, vars_k, nv in cands:
                    m = rx.match(st)
                    if m:
                        out = nv
                        for idx, tok in enumerate(vars_k):
                            val = m.group(idx + 1)
                            tr_val = _NT_TRANS.get(val) or _NT_TRANS.get(val.strip())
                            out = out.replace(tok, tr_val if tr_val else val, 1)
                        if st != s:
                            lpad = s[:len(s) - len(s.lstrip())]
                            rpad = s[len(s.rstrip()):]
                            return lpad + out + rpad
                        return out
        return None

    def _nt_lookup(text, allow_tpl=False):
        nt = _nt_norm(text)
        hit = _nt_lookup_single(nt, allow_tpl=allow_tpl)
        if hit is not None:
            return hit
        if "\n" in nt:
            parts = nt.split("\n")
            out, changed = [], False
            for p in parts:
                h = _nt_lookup_single(p, allow_tpl=allow_tpl)
                if h is not None:
                    out.append(h)
                    changed = True
                else:
                    out.append(p)
            if changed:
                return "\n".join(out)
        return None
    def _nt_live_worker():
        global _NT_LIVE_BACKOFF_UNTIL, _NT_OVERRIDE_SINCE, _NT_LAST_POLL_UPDATES
        while True:
            time.sleep(0.35)
            if not _NT_LIVE_URL or not _NT_PROJECT_ID:
                return
            if time.time() < _NT_LIVE_BACKOFF_UNTIL:
                continue
            base_url = _NT_LIVE_URL.rstrip("/")
            # 1) 上报最近显示的局内对白（供「边玩边改」面板实时展示）
            trace_batch = []
            with _NT_LIVE_LOCK:
                if _NT_TRACE_PENDING:
                    trace_batch = _NT_TRACE_PENDING[-12:]
                    _NT_TRACE_PENDING[:] = []
            if trace_batch:
                try:
                    tp = json.dumps({"project_id": _NT_PROJECT_ID, "items": trace_batch}, ensure_ascii=False).encode("utf-8")
                    treq = urllib.request.Request(base_url + "/api/runtime/trace", data=tp, headers={"Content-Type": "application/json"}, method="POST")
                    with urllib.request.urlopen(treq, timeout=3):
                        pass
                except Exception:
                    pass
            # 2) 每 2 秒拉取用户在「边玩边改」中热修的译文并立刻刷新当前对话
            now = time.time()
            if now - _NT_LAST_POLL_UPDATES >= 2.0:
                _NT_LAST_POLL_UPDATES = now
                try:
                    u_url = f"{base_url}/api/runtime/updates?project_id={_NT_PROJECT_ID}&since={_NT_OVERRIDE_SINCE}"
                    with urllib.request.urlopen(u_url, timeout=3) as uresp:
                        udata = json.loads(uresp.read().decode("utf-8"))
                    ups = udata.get("updates") or []
                    if ups:
                        for _it in ups:
                            _k, _v = _it.get("src"), _it.get("dst")
                            if isinstance(_k, str) and isinstance(_v, str) and _v:
                                _NT_TRANS[_nt_norm(_k)] = _v
                        _NT_OVERRIDE_SINCE = float(udata.get("latest_ts") or now)
                        try:
                            if hasattr(renpy, "invoke_in_main_thread"):
                                renpy.invoke_in_main_thread(renpy.restart_interaction)
                        except Exception:
                            pass
                except Exception:
                    pass
            with _NT_LIVE_LOCK:
                if not _NT_LIVE_PENDING:
                    continue
                batch = _NT_LIVE_PENDING[:8]
                del _NT_LIVE_PENDING[:8]
            try:
                payload = json.dumps({"project_id": _NT_PROJECT_ID, "texts": batch}, ensure_ascii=False).encode("utf-8")
                req = urllib.request.Request(
                    base_url + "/api/runtime/translate",
                    data=payload,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=12) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                trans = data.get("translations") or {}
                if trans:
                    updated_any = False
                    for _k, _v in trans.items():
                        if isinstance(_k, str) and isinstance(_v, str) and _v:
                            _NT_TRANS[_nt_norm(_k)] = _v
                            with _NT_MISSED_LOCK:
                                _NT_MISSED.pop(_k, None)
                            updated_any = True
                    if updated_any:
                        try:
                            if hasattr(renpy, "invoke_in_main_thread"):
                                renpy.invoke_in_main_thread(renpy.restart_interaction)
                        except Exception:
                            pass
            except Exception:
                _NT_LIVE_BACKOFF_UNTIL = time.time() + 15.0

    if _NT_LIVE_URL and _NT_PROJECT_ID:
        try:
            _nt_t = threading.Thread(target=_nt_live_worker, daemon=True)
            _nt_t.start()
        except Exception:
            pass

    def _nt_save_missed():
        global _NT_MISSED_DIRTY, _NT_LAST_FLUSH
        with _NT_MISSED_LOCK:
            if not _NT_MISSED:
                return
            snapshot = dict(_NT_MISSED)
            _NT_MISSED_DIRTY = 0
            _NT_LAST_FLUSH = time.time()
        try:
            out_p = os.path.join(config.basedir, "nexttrans_missed.json")
            old = {}
            if os.path.exists(out_p):
                with open(out_p, "r", encoding="utf-8") as f:
                    old = json.load(f)
            old.update(snapshot)
            tmp_p = out_p + ".tmp"
            with open(tmp_p, "w", encoding="utf-8") as f:
                json.dump(old, f, ensure_ascii=False, indent=2)
            os.replace(tmp_p, out_p)
        except Exception:
            pass

    def _nt_record_miss(text):
        global _NT_MISSED_DIRTY
        if not _NT_CAPTURE:
            return
        if _NT_CJK.search(text) or not _NT_ALPHA.search(text):
            return
        if len(text) > 400 or "/" in text or text.startswith("renpy."):
            return
        need_flush = False
        with _NT_MISSED_LOCK:
            if len(_NT_MISSED) >= 2000:
                return
            if text not in _NT_MISSED:
                _NT_MISSED[text] = ""
                _NT_MISSED_DIRTY += 1
                if _NT_MISSED_DIRTY >= 20 or (time.time() - _NT_LAST_FLUSH) >= 30.0:
                    need_flush = True
        if need_flush:
            try:
                threading.Thread(target=_nt_save_missed, daemon=True).start()
            except Exception:
                pass
        if _NT_LIVE_URL and _NT_PROJECT_ID and time.time() >= _NT_LIVE_BACKOFF_UNTIL:
            with _NT_LIVE_LOCK:
                if text not in _NT_LIVE_ASKED and len(_NT_LIVE_PENDING) < 100:
                    _NT_LIVE_ASKED.add(text)
                    _NT_LIVE_PENDING.append(text)

    if _NT_CAPTURE:
        atexit.register(_nt_save_missed)

    _NT_ENABLED = True
    _NT_ORIG_SAY_FILTER = None
    _NT_ORIG_REPLACE_TEXT = None

    def _nt_toggle_lang():
        global _NT_ENABLED
        _NT_ENABLED = not _NT_ENABLED
        try:
            renpy.notify("NextTrans: 已恢复中文显示（F8 切换原文）" if _NT_ENABLED else "NextTrans: 已切换为原文（再按 F8 恢复中文）")
            renpy.restart_interaction()
        except Exception:
            pass

    def _nt_before_interp(text):
        """插值前整句匹配，串联原过滤器，保证 [mc]/{i} 整句命中且中文语序完全自然。"""
        if _NT_ORIG_SAY_FILTER is not None:
            try:
                text = _NT_ORIG_SAY_FILTER(text)
            except Exception:
                pass
        if not _NT_ENABLED or not text or not isinstance(text, str):
            return text
        hit = _nt_lookup(text)
        if hit is not None:
            if _NT_LIVE_URL and _NT_PROJECT_ID and len(text) <= 400:
                with _NT_LIVE_LOCK:
                    if len(_NT_TRACE_PENDING) < 40:
                        _NT_TRACE_PENDING.append({"src": text, "dst": hit})
            return hit
        _nt_record_miss(text)
        return text

    def _nt_after_interp(text):
        """处理 UI/档案/系统弹窗/角色名：串联原 replace_text，支持精确查表与插值模板匹配。"""
        if _NT_ORIG_REPLACE_TEXT is not None:
            try:
                text = _NT_ORIG_REPLACE_TEXT(text)
            except Exception:
                pass
        if not _NT_ENABLED or not text or not isinstance(text, str):
            return text
        hit = _nt_lookup(text, allow_tpl=True)
        if hit is not None:
            return hit
        _nt_record_miss(text)
        return text

init 999 python:
    if config.say_menu_text_filter is not _nt_before_interp:
        _NT_ORIG_SAY_FILTER = config.say_menu_text_filter
        config.say_menu_text_filter = _nt_before_interp
    if config.replace_text is not _nt_after_interp:
        _NT_ORIG_REPLACE_TEXT = config.replace_text
        config.replace_text = _nt_after_interp
    try:
        if hasattr(config, "underlay") and isinstance(config.underlay, list) and hasattr(renpy, "Keymap"):
            config.underlay.append(renpy.Keymap(K_F8=_nt_toggle_lang))
    except Exception:
        pass
    if __AUTO_FONT__:
        try:
            _nt_font = None
            for _fp in (
                "C:/Windows/Fonts/msyh.ttc",
                "C:/Windows/Fonts/msyh.ttf",
                "C:/Windows/Fonts/simhei.ttf",
                "/System/Library/Fonts/PingFang.ttc",
                "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            ):
                if os.path.exists(_fp):
                    _nt_font = _fp.replace("\\", "/")
                    break
            if _nt_font:
                style.default.font = _nt_font
                for _gattr in ("text_font", "name_text_font", "interface_text_font"):
                    if hasattr(gui, _gattr):
                        setattr(gui, _gattr, _nt_font)
        except Exception:
            pass
