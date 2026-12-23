# NextTrans 独立非侵入式 Ren'Py 挂载器（兼容 Ren'Py 6.99/7 Python 2.7 与 Ren'Py 8 Python 3；删掉本文件与 nexttrans_dict.zlib 即可彻底还原）
init -999 python:
    import atexit
    import io
    import json
    import os
    import re
    import threading
    import time
    import zlib

    try:
        import urllib.request as _nt_urlreq
    except ImportError:
        try:
            import urllib2 as _nt_urlreq
        except ImportError:
            _nt_urlreq = None

    try:
        from urllib.parse import quote as _nt_url_quote
    except ImportError:
        try:
            from urllib import quote as _nt_url_quote
        except ImportError:
            def _nt_url_quote(s, safe=""):
                return s

    try:
        _NT_STR_TYPES = (basestring,)
    except NameError:
        _NT_STR_TYPES = (str,)

    _NT_CAPTURE = __CAPTURE_MISSED__
    _NT_LIVE_URL = "__LIVE_URL__"
    _NT_PROJECT_ID = "__PROJECT_ID__"
    _NT_TRANS = {}
    _NT_TPL_BY_PREF = {}
    _NT_MISSED = {}
    _NT_MISSED_LOCK = threading.Lock()
    _NT_FLUSH_LOCK = threading.Lock()
    _NT_MISSED_DIRTY = 0
    _NT_LAST_FLUSH = 0.0
    _NT_LIVE_LOCK = threading.Lock()
    _NT_LIVE_PENDING = []
    _NT_LIVE_ASKED = set()
    _NT_LIVE_BACKOFF_UNTIL = 0.0
    _NT_TRACE_PENDING = []
    _NT_OVERRIDE_SINCE = 0.0
    _NT_LAST_POLL_UPDATES = 0.0
    _NT_ALPHA = re.compile(u"[A-Za-z]{2,}")
    _NT_CJK = re.compile(u"[\u3400-\u9fff]")
    _NT_VAR_RE = re.compile(u"\\[[^\\[\\]]+\\]")
    _NT_NORM = {
        u"\u2018": u"'", u"\u2019": u"'", u"`": u"'", u"\u00b4": u"'",
        u"\u201c": u'"', u"\u201d": u'"', u"\u2014": u"--", u"\u2013": u"-", u"\u2026": u"...",
        u"\u3000": u" ", u"\xa0": u" ",
    }

    def _nt_to_text(s):
        if isinstance(s, _NT_STR_TYPES):
            if isinstance(s, bytes):
                try:
                    return s.decode("utf-8")
                except Exception:
                    return s.decode("utf-8", "replace")
            return s
        return u""

    def _nt_json_bytes(obj):
        raw = json.dumps(obj, ensure_ascii=False)
        if not isinstance(raw, bytes):
            return raw.encode("utf-8")
        return raw

    def _nt_http_read(url, data=None, headers=None, timeout=3):
        if _nt_urlreq is None:
            return b""
        req = _nt_urlreq.Request(url, data=data, headers=headers or {})
        resp = _nt_urlreq.urlopen(req, timeout=timeout)
        try:
            return resp.read()
        finally:
            try:
                resp.close()
            except Exception:
                pass

    def _nt_spawn(fn):
        t = threading.Thread(target=fn)
        t.daemon = True
        t.start()

    def _nt_atomic_replace(src_p, dst_p):
        repl = getattr(os, "replace", None)
        if repl is not None:
            repl(src_p, dst_p)
            return
        if os.path.exists(dst_p):
            try:
                os.remove(dst_p)
            except Exception:
                pass
        os.rename(src_p, dst_p)

    def _nt_norm(s):
        s = _nt_to_text(s)
        for a, b in _NT_NORM.items():
            if a in s:
                s = s.replace(a, b)
        return s

    def _nt_register_tpl(nk, nv):
        if u"[" not in nk or u"\n" in nk or len(nk) > 120:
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
            pat = u"^" + u"(.+?)".join(re.escape(p) for p in parts) + u"$"
            rx = re.compile(pat)
            _NT_TPL_BY_PREF.setdefault(parts[0][:3], []).append((rx, vars_k, nv))
        except Exception:
            pass

    try:
        _f = renpy.loader.load("nexttrans_dict.zlib")
        try:
            _blob = _f.read()
        finally:
            try:
                _f.close()
            except Exception:
                pass
        _raw = json.loads(zlib.decompress(_blob).decode("utf-8"))
        for _k, _v in _raw.items():
            if isinstance(_k, _NT_STR_TYPES) and isinstance(_v, _NT_STR_TYPES) and _v:
                _nk = _nt_norm(_k)
                _nv = _nt_to_text(_v)
                _NT_TRANS[_nk] = _nv
                if u"[" in _nk:
                    _nt_register_tpl(_nk, _nv)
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
        if u"\n" in nt:
            parts = nt.split(u"\n")
            out, changed = [], False
            for p in parts:
                h = _nt_lookup_single(p, allow_tpl=allow_tpl)
                if h is not None:
                    out.append(h)
                    changed = True
                else:
                    out.append(p)
            if changed:
                return u"\n".join(out)
        return None

    def _nt_live_worker():
        global _NT_LIVE_BACKOFF_UNTIL, _NT_OVERRIDE_SINCE, _NT_LAST_POLL_UPDATES
        while True:
            time.sleep(0.35)
            if not _NT_LIVE_URL or not _NT_PROJECT_ID or _nt_urlreq is None:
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
                    tp = _nt_json_bytes({"project_id": _NT_PROJECT_ID, "items": trace_batch})
                    _nt_http_read(base_url + "/api/runtime/trace", data=tp, headers={"Content-Type": "application/json"}, timeout=3)
                except Exception:
                    pass
            # 2) 每 2 秒拉取用户在「边玩边改」中热修的译文并立刻刷新当前对话
            now = time.time()
            if now - _NT_LAST_POLL_UPDATES >= 2.0:
                _NT_LAST_POLL_UPDATES = now
                try:
                    _pid_raw = _NT_PROJECT_ID.encode("utf-8") if not isinstance(_NT_PROJECT_ID, bytes) else _NT_PROJECT_ID
                    u_url = "%s/api/runtime/updates?project_id=%s&since=%s" % (
                        base_url,
                        _nt_url_quote(_pid_raw, safe=""),
                        _NT_OVERRIDE_SINCE,
                    )
                    udata = json.loads(_nt_http_read(u_url, timeout=3).decode("utf-8"))
                    ups = udata.get("updates") or []
                    if ups:
                        for _it in ups:
                            _k, _v = _it.get("src"), _it.get("dst")
                            if isinstance(_k, _NT_STR_TYPES) and isinstance(_v, _NT_STR_TYPES) and _v:
                                _NT_TRANS[_nt_norm(_k)] = _nt_to_text(_v)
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
                payload = _nt_json_bytes({"project_id": _NT_PROJECT_ID, "texts": batch})
                raw_resp = _nt_http_read(
                    base_url + "/api/runtime/translate",
                    data=payload,
                    headers={"Content-Type": "application/json"},
                    timeout=12,
                )
                data = json.loads(raw_resp.decode("utf-8"))
                trans = data.get("translations") or {}
                if trans:
                    updated_any = False
                    for _k, _v in trans.items():
                        if isinstance(_k, _NT_STR_TYPES) and isinstance(_v, _NT_STR_TYPES) and _v:
                            _NT_TRANS[_nt_norm(_k)] = _nt_to_text(_v)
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

    if _NT_LIVE_URL and _NT_PROJECT_ID and _nt_urlreq is not None:
        try:
            _nt_spawn(_nt_live_worker)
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
            with _NT_FLUSH_LOCK:
                out_p = os.path.join(config.basedir, "nexttrans_missed.json")
                old = {}
                if os.path.exists(out_p):
                    with io.open(out_p, "rb") as f:
                        old = json.loads(f.read().decode("utf-8"))
                old.update(snapshot)
                tmp_p = out_p + ".tmp"
                raw_json = json.dumps(old, ensure_ascii=False, indent=2)
                if not isinstance(raw_json, bytes):
                    raw_json = raw_json.encode("utf-8")
                with io.open(tmp_p, "wb") as f:
                    f.write(raw_json)
                _nt_atomic_replace(tmp_p, out_p)
        except Exception:
            pass

    def _nt_record_miss(text):
        global _NT_MISSED_DIRTY
        if not _NT_CAPTURE:
            return
        t = _nt_to_text(text)
        if _NT_CJK.search(t) or not _NT_ALPHA.search(t):
            return
        if len(t) > 400 or u"/" in t or t.startswith(u"renpy."):
            return
        need_flush = False
        with _NT_MISSED_LOCK:
            if len(_NT_MISSED) >= 2000:
                return
            if t not in _NT_MISSED:
                _NT_MISSED[t] = u""
                _NT_MISSED_DIRTY += 1
                if _NT_MISSED_DIRTY >= 20 or (time.time() - _NT_LAST_FLUSH) >= 30.0:
                    need_flush = True
        if need_flush:
            try:
                _nt_spawn(_nt_save_missed)
            except Exception:
                pass
        if _NT_LIVE_URL and _NT_PROJECT_ID and time.time() >= _NT_LIVE_BACKOFF_UNTIL:
            with _NT_LIVE_LOCK:
                if t not in _NT_LIVE_ASKED and len(_NT_LIVE_PENDING) < 100:
                    _NT_LIVE_ASKED.add(t)
                    _NT_LIVE_PENDING.append(t)

    if _NT_CAPTURE:
        atexit.register(_nt_save_missed)

    _NT_ENABLED = True
    _NT_ORIG_SAY_FILTER = None
    _NT_ORIG_REPLACE_TEXT = None

    def _nt_toggle_lang():
        global _NT_ENABLED
        _NT_ENABLED = not _NT_ENABLED
        try:
            renpy.notify(
                u"NextTrans: 已恢复中文显示（F8 切换原文）"
                if _NT_ENABLED
                else u"NextTrans: 已切换为原文（再按 F8 恢复中文）"
            )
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
        if not _NT_ENABLED or not text or not isinstance(text, _NT_STR_TYPES):
            return text
        hit = _nt_lookup(text)
        if hit is not None:
            if _NT_LIVE_URL and _NT_PROJECT_ID and len(text) <= 400:
                with _NT_LIVE_LOCK:
                    if len(_NT_TRACE_PENDING) < 40:
                        _NT_TRACE_PENDING.append({"src": _nt_to_text(text), "dst": hit})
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
        if not _NT_ENABLED or not text or not isinstance(text, _NT_STR_TYPES):
            return text
        hit = _nt_lookup(text, allow_tpl=True)
        if hit is not None:
            return hit
        _nt_record_miss(text)
        return text

init 999 python:
    if hasattr(config, "say_menu_text_filter") and config.say_menu_text_filter is not _nt_before_interp:
        _NT_ORIG_SAY_FILTER = config.say_menu_text_filter
        config.say_menu_text_filter = _nt_before_interp
    if hasattr(config, "replace_text") and config.replace_text is not _nt_after_interp:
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
                if hasattr(style, "default"):
                    style.default.font = _nt_font
                _nt_gui = globals().get("gui")
                if _nt_gui is not None:
                    for _gattr in ("text_font", "name_text_font", "interface_text_font"):
                        if hasattr(_nt_gui, _gattr):
                            setattr(_nt_gui, _gattr, _nt_font)
        except Exception:
            pass
