"""Engine identifiers, content sampling and similarity scoring."""
import hashlib
import os
import re

from core.common import load_json
from core.library.name_parser import parse_release_name

CONTENT_SIG_LIMIT = 80
_RE_NORM_TOKEN = re.compile(r"[^a-z0-9\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+")
_RE_RENPY_LINE = re.compile(r'^\s*(?:[A-Za-z_]\w*\s+)?"((?:\\.|[^"\\]){4,200})"')
_RE_TYRANO_LINE = re.compile(r"^\s*[^@;*\[#\r\n].{3,200}$")
_RE_TYRANO_JS_START = re.compile(r"^\s*(?:\[\s*iscript\b|@iscript\b)", re.I)
_RE_TYRANO_JS_END = re.compile(r"^\s*(?:\[\s*endscript\b|@endscript\b)", re.I)
_TYRANO_SKIP_DIRS = {"system", "tyrano", "plugin", "plugins", "lib"}
_TYRANO_SKIP_FILES = {"macro.ks", "make.ks", "config.ks", "builder.ks", "title_screen.ks"}

# 各引擎新建工程的默认/模板占位标识，严禁当作跨版本归并的 L1 硬指纹
_GENERIC_HARD_FP_TOKENS: dict[str, set[str]] = {
    "renpy": {
        "renpy", "tutorial", "thequestion", "mygame", "game", "newproject",
        "default", "template", "project", "untitled", "sample", "test", "demo",
    },
    "rpgmaker": {
        "project1", "project", "game", "mygame", "newproject", "rpgmaker",
        "rpgmakermv", "rpgmakermz", "sample", "untitled", "default", "test", "demo",
    },
    "tyrano": {
        "tyranoscript", "tyranobuilder", "tyranoproject", "tyrano", "myproject",
        "newproject", "project", "project1", "default", "game", "mygame",
        "sample", "test", "demo", "untitled", "0", "1",
        "ティラノスクリプト", "ティラノビルダー", "サンプル", "テスト", "新規プロジェクト",
    },
    "unity": {
        "defaultcompany", "defaultcompany_myproject", "defaultcompany_newunityproject",
        "defaultcompany_game", "defaultcompany_template", "defaultcompany_project",
        "defaultcompany_test", "defaultcompany_sample", "unity_game", "game", "myproject",
    },
}


def _is_generic_hard_fp(engine: str, tok: str) -> bool:
    t = str(tok or "").strip().lower()
    if not t or len(t) <= 1:
        return True
    return t in _GENERIC_HARD_FP_TOKENS.get(engine, set())


def _norm_fp_token(s) -> str:
    return _RE_NORM_TOKEN.sub("", str(s or "").lower())


def _hash_sample_text(text: str) -> str:
    norm = _RE_NORM_TOKEN.sub("", str(text or "").lower())
    if len(norm) < 4:
        return ""
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]


def compute_hard_fingerprint(game_dir: str, engine_name: str) -> str:
    """L1 引擎内部硬指纹：尽可能独立于文件夹名、版本号与可执行文件名。"""
    gdir = os.path.abspath(game_dir)
    eng = (engine_name or "").strip().lower()

    if eng == "renpy":
        opt = os.path.join(gdir, "game", "options.rpy")
        if os.path.isfile(opt):
            try:
                with open(opt, "r", encoding="utf-8", errors="ignore") as f:
                    txt = f.read()
                m = re.search(r'config\.save_directory\s*=\s*["\']([^"\']+)["\']', txt)
                if m:
                    raw = re.sub(r"-\d{6,}$", "", m.group(1).strip())
                    tok = _norm_fp_token(raw)
                    if tok and not _is_generic_hard_fp("renpy", tok):
                        return f"renpy:save:{tok}"
                m = re.search(r'build\.name\s*=\s*["\']([^"\']+)["\']', txt)
                if m:
                    tok = _norm_fp_token(m.group(1))
                    if tok and not _is_generic_hard_fp("renpy", tok):
                        return f"renpy:build:{tok}"
                m = re.search(r'config\.name\s*=\s*(?:_\()?\s*["\']([^"\']+)["\']', txt)
                if m:
                    tok = _norm_fp_token(m.group(1))
                    if tok and not _is_generic_hard_fp("renpy", tok):
                        return f"renpy:name:{tok}"
            except OSError:
                pass

    elif eng == "rpgmaker":
        for data_dir in (os.path.join(gdir, "www", "data"), os.path.join(gdir, "data")):
            sys_p = os.path.join(data_dir, "System.json")
            if not os.path.isfile(sys_p):
                continue
            sys_d = load_json(sys_p, {})
            if not isinstance(sys_d, dict):
                continue
            adv = sys_d.get("advanced") if isinstance(sys_d.get("advanced"), dict) else {}
            gid = adv.get("gameId")
            title = _norm_fp_token(sys_d.get("gameTitle") or "")
            # 读取前 4 个主角名增强跨版本辨识度（MV 常无 gameId）
            actors_p = os.path.join(data_dir, "Actors.json")
            actor_toks = []
            if os.path.isfile(actors_p):
                acts = load_json(actors_p, [])
                if isinstance(acts, list):
                    for a in acts[1:6]:
                        if isinstance(a, dict) and a.get("name"):
                            at = _norm_fp_token(a["name"])
                            if at:
                                actor_toks.append(at)
                            if len(actor_toks) >= 3:
                                break
            if gid and str(gid) not in ("0", ""):
                return f"rpgmaker:gid:{gid}"
            if title and not _is_generic_hard_fp("rpgmaker", title) and actor_toks:
                return f"rpgmaker:ta:{title}:{'_'.join(actor_toks)}"
            if title and not _is_generic_hard_fp("rpgmaker", title):
                return f"rpgmaker:title:{title}"

    elif eng == "unity":
        # 优先读取 *_Data/app.info（标准 Unity 构建产物，第一行 CompanyName，第二行 ProductName）
        if os.path.isdir(gdir):
            for fn in sorted(os.listdir(gdir)):
                if fn.lower().endswith("_data") and os.path.isdir(os.path.join(gdir, fn)):
                    app_info = os.path.join(gdir, fn, "app.info")
                    if os.path.isfile(app_info):
                        try:
                            with open(app_info, "r", encoding="utf-8", errors="ignore") as f:
                                lines = [ln.strip() for ln in f.readlines() if ln.strip()]
                            if len(lines) >= 2:
                                c, p = _norm_fp_token(lines[0]), _norm_fp_token(lines[1])
                                tok = f"{c}_{p}".strip("_")
                                if tok and not _is_generic_hard_fp("unity", tok):
                                    return f"unity:app:{tok}"
                            elif lines:
                                tok = _norm_fp_token(lines[0])
                                if tok and not _is_generic_hard_fp("unity", tok):
                                    return f"unity:app:{tok}"
                        except OSError:
                            pass
                    tok = _norm_fp_token(fn[:-5])
                    if tok and not _is_generic_hard_fp("unity", tok):
                        return f"unity:data:{tok}"

    elif eng == "tyrano":
        cfg_txt = ""
        for root in (gdir, os.path.join(gdir, "resources", "app")):
            cfg_p = os.path.join(root, "data", "system", "Config.tjs")
            if os.path.isfile(cfg_p):
                try:
                    with open(cfg_p, "r", encoding="utf-8", errors="ignore") as f:
                        cfg_txt = f.read()
                    break
                except OSError:
                    pass
        if not cfg_txt:
            from core.library.asar_probe import read_asar_tyrano_config
            cfg_txt = read_asar_tyrano_config(gdir)
        if cfg_txt:
            m_id = re.search(r'projectID\s*=\s*["\']([^"\']+)["\']', cfg_txt)
            if m_id:
                tok = _norm_fp_token(m_id.group(1))
                if tok and not _is_generic_hard_fp("tyrano", tok):
                    return f"tyrano:pid:{tok}"
            m_t = re.search(r'System\.title\s*=\s*["\']([^"\']+)["\']', cfg_txt)
            if m_t:
                tok = _norm_fp_token(m_t.group(1))
                if tok and not _is_generic_hard_fp("tyrano", tok):
                    return f"tyrano:title:{tok}"

    # 兜底：使用多段名称解析器剥离版本号/平台/渠道/括号噪声后的有意义目录名
    from core.library.import_hygiene import resolve_meaningful_dir_name
    base = resolve_meaningful_dir_name(gdir)
    parsed = parse_release_name(base)
    tok = parsed.get("normalized_key") or _norm_fp_token(base)
    return f"{eng or 'game'}:dir:{tok}" if tok else ""


def compute_content_signature_from_dir(game_dir: str, engine_name: str, limit: int = CONTENT_SIG_LIMIT) -> list[str]:
    """L2 内容指纹：毫秒级采样游戏前 N 句开场台词/核心词条哈希，用于跨改名/跨版本内容比对。"""
    gdir = os.path.abspath(game_dir)
    eng = (engine_name or "").strip().lower()
    sigs = []
    seen = set()

    def _add(txt: str):
        h = _hash_sample_text(txt)
        if h and h not in seen:
            seen.add(h)
            sigs.append(h)

    if eng == "renpy":
        script_root = os.path.join(gdir, "game")
        if os.path.isdir(script_root):
            rpy_files = []
            for r, dirs, files in os.walk(script_root):
                dirs[:] = [d for d in sorted(dirs) if d not in ("tl", "cache", "saves", "renpy")]
                for fn in sorted(files):
                    if fn.lower().endswith(".rpy") and not fn.startswith("00_nexttrans"):
                        rpy_files.append(os.path.join(r, fn))
                if len(rpy_files) >= 12:
                    break
            for fp in rpy_files:
                try:
                    with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                        for ln in f:
                            m = _RE_RENPY_LINE.match(ln)
                            if m:
                                _add(m.group(1))
                                if len(sigs) >= limit:
                                    return sigs
                except OSError:
                    continue

    elif eng == "rpgmaker":
        for data_dir in (os.path.join(gdir, "www", "data"), os.path.join(gdir, "data")):
            if not os.path.isdir(data_dir):
                continue
            cand_files = ["Actors.json", "Items.json", "CommonEvents.json"] + [
                fn for fn in sorted(os.listdir(data_dir)) if re.fullmatch(r"Map\d{3}\.json", fn)
            ][:8]
            for fn in cand_files:
                fp = os.path.join(data_dir, fn)
                if not os.path.isfile(fp):
                    continue
                data = load_json(fp, None)
                if fn in ("Actors.json", "Items.json") and isinstance(data, list):
                    for obj in data:
                        if isinstance(obj, dict):
                            for k in ("name", "description", "profile"):
                                if obj.get(k):
                                    _add(obj[k])
                                    if len(sigs) >= limit:
                                        return sigs
                elif isinstance(data, dict) and isinstance(data.get("events"), list):
                    for ev in data["events"]:
                        if not isinstance(ev, dict):
                            continue
                        for pg in ev.get("pages") or []:
                            for cmd in (pg.get("list") or []) if isinstance(pg, dict) else []:
                                if isinstance(cmd, dict) and cmd.get("code") in (401, 102):
                                    params = cmd.get("parameters") or []
                                    if cmd["code"] == 401 and params and isinstance(params[0], str):
                                        _add(params[0])
                                    elif cmd["code"] == 102 and params and isinstance(params[0], list):
                                        for c in params[0]:
                                            if isinstance(c, str):
                                                _add(c)
                                    if len(sigs) >= limit:
                                        return sigs
            break

    elif eng == "tyrano":
        for root in (gdir, os.path.join(gdir, "resources", "app")):
            sc_dir = os.path.join(root, "data", "scenario")
            if not os.path.isdir(sc_dir):
                continue
            ks_files = []
            for r, dirs, files in os.walk(sc_dir):
                dirs[:] = [d for d in sorted(dirs) if d.lower() not in _TYRANO_SKIP_DIRS]
                for fn in sorted(files):
                    low_fn = fn.lower()
                    if low_fn.endswith(".ks") and low_fn not in _TYRANO_SKIP_FILES:
                        ks_files.append(os.path.join(r, fn))
                if len(ks_files) >= 10:
                    break
            for fp in ks_files:
                try:
                    in_script = False
                    with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                        for ln in f:
                            s = ln.strip()
                            if _RE_TYRANO_JS_START.match(s):
                                in_script = True
                                continue
                            if _RE_TYRANO_JS_END.match(s):
                                in_script = False
                                continue
                            if in_script or s.startswith("//") or s.startswith("/*"):
                                continue
                            if _RE_TYRANO_LINE.match(s):
                                _add(s)
                                if len(sigs) >= limit:
                                    return sigs
                except OSError:
                    continue
            break

    elif eng == "unity":
        tr_dir = os.path.join(gdir, "BepInEx", "Translation")
        if os.path.isdir(tr_dir):
            for r, dirs, files in os.walk(tr_dir):
                dirs.sort()
                for fn in sorted(files):
                    if fn.lower().endswith(".txt") and fn != "NextTrans.txt":
                        try:
                            with open(os.path.join(r, fn), "r", encoding="utf-8", errors="ignore") as f:
                                for ln in f:
                                    if "=" in ln and not ln.lstrip().startswith("//"):
                                        _add(ln.split("=", 1)[0])
                                        if len(sigs) >= limit:
                                            return sigs
                        except OSError:
                            continue
    return sigs


def compute_content_signature_from_project(proj, limit: int = CONTENT_SIG_LIMIT) -> list[str]:
    """从已有项目的已提取上下文/UI 或词库中计算内容指纹（用于历史项目自动补齐）。"""
    sigs, seen = [], set()

    def _add(txt: str):
        h = _hash_sample_text(txt)
        if h and h not in seen:
            seen.add(h)
            sigs.append(h)

    dc = load_json(proj.contexts_path, {"scenes": []})
    for sc in dc.get("scenes") or []:
        for e in sc.get("entries") or []:
            if isinstance(e, dict) and e.get("text"):
                _add(e["text"])
                if len(sigs) >= limit:
                    return sigs
    ui = load_json(proj.ui_path, {"items": []})
    for it in ui.get("items") or []:
        if isinstance(it, dict) and it.get("text"):
            _add(it["text"])
            if len(sigs) >= limit:
                return sigs
    gdir = proj.meta.get("game_dir", "")
    eng = proj.meta.get("engine", "")
    if not sigs and gdir and os.path.isdir(gdir):
        return compute_content_signature_from_dir(gdir, eng, limit=limit)
    return sigs


def content_similarity(sig_a: list[str], sig_b: list[str]) -> float:
    """计算两份内容指纹的 Jaccard 重合度（要求至少 3 句重合，防止少量公共引擎菜单词触发误配）。"""
    if not sig_a or not sig_b:
        return 0.0
    sa, sb = set(sig_a), set(sig_b)
    inter = len(sa & sb)
    if inter < 3:
        return 0.0
    jacc = inter / len(sa | sb)
    overlap = inter / min(len(sa), len(sb))
    return round(0.5 * jacc + 0.5 * overlap, 4)
