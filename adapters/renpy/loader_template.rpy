# NextTrans 独立非侵入式 Ren'Py 挂载器（删掉本文件与 nexttrans_dict.zlib 即可彻底还原）
init -999 python:
    import atexit
    import json
    import os
    import re
    import zlib

    _NT_CAPTURE = __CAPTURE_MISSED__
    _NT_TRANS = {}
    _NT_MISSED = {}
    _NT_ALPHA = re.compile(r"[A-Za-z]{2,}")
    _NT_CJK = re.compile(r"[\u3400-\u9fff]")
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

    try:
        with renpy.loader.load("nexttrans_dict.zlib") as _f:
            _raw = json.loads(zlib.decompress(_f.read()).decode("utf-8"))
        for _k, _v in _raw.items():
            if isinstance(_k, str) and isinstance(_v, str) and _v:
                _NT_TRANS[_nt_norm(_k)] = _v
        del _raw
    except Exception:
        pass

    def _nt_lookup(text):
        nt = _nt_norm(text)
        hit = _NT_TRANS.get(nt)
        if hit is not None:
            return hit
        if "\n" in nt:
            parts = nt.split("\n")
            out, changed = [], False
            for p in parts:
                h = _NT_TRANS.get(p)
                if h is not None:
                    out.append(h)
                    changed = True
                else:
                    out.append(p)
            if changed:
                return "\n".join(out)
        return None

    def _nt_record_miss(text):
        if not _NT_CAPTURE or len(_NT_MISSED) >= 2000:
            return
        if _NT_CJK.search(text) or not _NT_ALPHA.search(text):
            return
        if len(text) > 400 or "/" in text or text.startswith("renpy."):
            return
        _NT_MISSED[text] = ""

    def _nt_save_missed():
        if not _NT_MISSED:
            return
        try:
            out_p = os.path.join(config.basedir, "nexttrans_missed.json")
            old = {}
            if os.path.exists(out_p):
                with open(out_p, "r", encoding="utf-8") as f:
                    old = json.load(f)
            old.update(_NT_MISSED)
            with open(out_p, "w", encoding="utf-8") as f:
                json.dump(old, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    if _NT_CAPTURE:
        atexit.register(_nt_save_missed)

    def _nt_before_interp(text):
        """插值前整句匹配，保证 [mc]/{i} 整句命中且中文语序完全自然。"""
        if not text or not isinstance(text, str):
            return text
        hit = _nt_lookup(text)
        if hit is not None:
            return hit
        _nt_record_miss(text)
        return text

    def _nt_after_interp(text):
        """处理 UI/系统弹窗/角色名；不做短语遍历和单词盲替。"""
        if not text or not isinstance(text, str):
            return text
        hit = _nt_lookup(text)
        if hit is not None:
            return hit
        return text

    config.say_menu_text_filter = _nt_before_interp
    config.replace_text = _nt_after_interp

    if __AUTO_FONT__:
        try:
            for _fp in (
                r"C:\Windows\Fonts\msyh.ttc",
                r"C:\Windows\Fonts\msyh.ttf",
                r"C:\Windows\Fonts\simhei.ttf",
            ):
                if os.path.exists(_fp):
                    style.default.font = _fp
                    break
        except Exception:
            pass
