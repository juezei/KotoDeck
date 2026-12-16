"""三层游戏身份识别与批量扫盘引擎（解决跨版本、改目录名、改 EXE 名被误判为不同游戏的痛点）。

识别层次：
  L1（硬指纹）：引擎内部不变标识（Ren'Py save_directory/build.name、Unity app.info、RPG Maker gameId+Actors、Tyrano Config.tjs）
  L2（内容指纹）：毫秒级采样游戏开场脚本/词库前 80 句标准化哈希，计算 Jaccard 重合度
  L3（综合判定）：精确目录 -> L1 硬指纹 -> L2 内容相似度 >= 0.45 -> 给出“疑似新版本升级建议”
"""
import hashlib
import json
import os
import re

from adapters import detect_adapter
from core.common import load_json
from core.library.name_parser import normalize_title_key, parse_release_name

CONTENT_SIG_LIMIT = 80
CONTENT_SIM_THRESHOLD = 0.45

_RE_NORM_TOKEN = re.compile(r"[^a-z0-9\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+")
_RE_RENPY_LINE = re.compile(r'^\s*(?:[A-Za-z_]\w*\s+)?"((?:\\.|[^"\\]){4,200})"')
_RE_TYRANO_LINE = re.compile(r"^\s*[^@;*\[#\r\n].{3,200}$")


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
                    if tok:
                        return f"renpy:save:{tok}"
                m = re.search(r'build\.name\s*=\s*["\']([^"\']+)["\']', txt)
                if m:
                    tok = _norm_fp_token(m.group(1))
                    if tok:
                        return f"renpy:build:{tok}"
                m = re.search(r'config\.name\s*=\s*(?:_\()?\s*["\']([^"\']+)["\']', txt)
                if m:
                    tok = _norm_fp_token(m.group(1))
                    if tok:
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
            if title and actor_toks:
                return f"rpgmaker:ta:{title}:{'_'.join(actor_toks)}"
            if title:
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
                                if tok:
                                    return f"unity:app:{tok}"
                            elif lines:
                                tok = _norm_fp_token(lines[0])
                                if tok:
                                    return f"unity:app:{tok}"
                        except OSError:
                            pass
                    tok = _norm_fp_token(fn[:-5])
                    if tok:
                        return f"unity:data:{tok}"

    elif eng == "tyrano":
        for root in (gdir, os.path.join(gdir, "resources", "app")):
            cfg_p = os.path.join(root, "data", "system", "Config.tjs")
            if os.path.isfile(cfg_p):
                try:
                    with open(cfg_p, "r", encoding="utf-8", errors="ignore") as f:
                        txt = f.read()
                    m_id = re.search(r'projectID\s*=\s*["\']([^"\']+)["\']', txt)
                    if m_id:
                        tok = _norm_fp_token(m_id.group(1))
                        if tok:
                            return f"tyrano:pid:{tok}"
                    m_t = re.search(r'System\.title\s*=\s*["\']([^"\']+)["\']', txt)
                    if m_t:
                        tok = _norm_fp_token(m_t.group(1))
                        if tok:
                            return f"tyrano:title:{tok}"
                except OSError:
                    pass

    # 兜底：使用多段名称解析器剥离版本号/平台/渠道/括号噪声后的目录名
    base = os.path.basename(gdir)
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
                dirs.sort()
                for fn in sorted(files):
                    if fn.lower().endswith(".ks"):
                        ks_files.append(os.path.join(r, fn))
                if len(ks_files) >= 10:
                    break
            for fp in ks_files:
                try:
                    with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                        for ln in f:
                            s = ln.strip()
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
    """计算两份内容指纹的 Jaccard 重合度（取较小集合覆盖率与 Jaccard 折中，兼容新版本大幅增章）。"""
    if not sig_a or not sig_b:
        return 0.0
    sa, sb = set(sig_a), set(sig_b)
    inter = len(sa & sb)
    if inter == 0:
        return 0.0
    jacc = inter / len(sa | sb)
    overlap = inter / min(len(sa), len(sb))
    return round(0.5 * jacc + 0.5 * overlap, 4)


def _project_title_keys(p) -> set[str]:
    """收集已有作品的中文译名、原名、显示名、别名及已关联目录的标准化标题键。"""
    m = p.meta
    keys = set()
    for field in ("name", "title_zh", "original_title"):
        val = m.get(field)
        if isinstance(val, str) and val.strip():
            k = normalize_title_key(val)
            if k:
                keys.add(k)
            pk = parse_release_name(val).get("normalized_key")
            if pk:
                keys.add(pk)
    for al in m.get("aliases") or []:
        if isinstance(al, str) and al.strip():
            k = normalize_title_key(al)
            if k:
                keys.add(k)
            pk = parse_release_name(al).get("normalized_key")
            if pk:
                keys.add(pk)
    dirs = [m.get("game_dir") or ""]
    for inst in (m.get("installations") or []):
        if isinstance(inst, dict) and inst.get("game_dir"):
            dirs.append(inst["game_dir"])
    for d in dirs:
        if d:
            pk = parse_release_name(os.path.basename(os.path.abspath(d))).get("normalized_key")
            if pk:
                keys.add(pk)
    return keys


def match_existing_project(game_dir: str, engine_name: str, projects: list) -> dict:
    """四层综合匹配：精确目录（含多版本安装）-> L1 硬指纹/RJ号 -> L2 内容指纹 -> L3 名称/别名标准化。"""
    abs_dir = os.path.abspath(game_dir)
    target_norm = os.path.normcase(abs_dir)
    parsed = parse_release_name(os.path.basename(abs_dir))
    hard_fp = compute_hard_fingerprint(game_dir, engine_name)
    dir_sig = compute_content_signature_from_dir(game_dir, engine_name)

    # L0: 精确目录匹配（同时检查顶层 game_dir 与 installations[]）
    for p in projects:
        m = p.meta
        cand_dirs = [m.get("game_dir", "")]
        for inst in (m.get("installations") or []):
            if isinstance(inst, dict) and inst.get("game_dir"):
                cand_dirs.append(inst["game_dir"])
        for pg in cand_dirs:
            if pg and os.path.normcase(os.path.abspath(pg)) == target_norm:
                return {
                    "matched": True,
                    "match_type": "exact_dir",
                    "confidence": 1.0,
                    "project": p,
                    "reason": "该游戏目录已在库中",
                    "fingerprint": hard_fp,
                    "content_sig": dir_sig,
                    "parsed": parsed,
                }

    # L0.5: DLsite RJ 号精确匹配
    if parsed.get("rj_code"):
        rj = parsed["rj_code"]
        for p in projects:
            pm = p.meta
            p_rj = str(pm.get("rj_code") or "").upper()
            p_aliases = [str(a).upper() for a in (pm.get("aliases") or [])]
            if p_rj == rj or rj in p_aliases or rj in str(pm.get("name") or "").upper():
                return {
                    "matched": True,
                    "match_type": "rj_code",
                    "confidence": 0.98,
                    "project": p,
                    "reason": f"命中作品编号 {rj}",
                    "fingerprint": hard_fp,
                    "content_sig": dir_sig,
                    "parsed": parsed,
                }

    # L1: 引擎内部硬指纹匹配（排除仅靠目录名兜底的 :dir: 类型）
    if hard_fp and ":dir:" not in hard_fp:
        for p in projects:
            pfp = p.meta.get("fingerprint") or ""
            if pfp and pfp == hard_fp:
                return {
                    "matched": True,
                    "match_type": "hard_fingerprint",
                    "confidence": 0.96,
                    "project": p,
                    "reason": f"命中引擎内部指纹（{hard_fp}）",
                    "fingerprint": hard_fp,
                    "content_sig": dir_sig,
                    "parsed": parsed,
                }

    # L2: 剧情/词条内容指纹匹配（哪怕文件夹名、标题、硬指纹全变也能识别）
    best_p, best_sim = None, 0.0
    if dir_sig:
        for p in projects:
            if engine_name and p.meta.get("engine") and p.meta.get("engine") != engine_name:
                continue
            psig = p.meta.get("content_sig")
            if not isinstance(psig, list) or not psig:
                psig = compute_content_signature_from_project(p)
            sim = content_similarity(dir_sig, psig)
            if sim > best_sim:
                best_sim = sim
                best_p = p

    if best_p is not None and best_sim >= CONTENT_SIM_THRESHOLD:
        return {
            "matched": True,
            "match_type": "content_similarity",
            "confidence": best_sim,
            "project": best_p,
            "reason": f"剧情内容重合度 {int(best_sim * 100)}%，疑似同一作品的其他版本",
            "fingerprint": hard_fp,
            "content_sig": dir_sig,
            "parsed": parsed,
        }

    # L3: 多段标准化作品名 / 别名匹配（保留续作号，防止 Game 与 Game 2 误合并）
    nkey = parsed.get("normalized_key") or ""
    if len(nkey) >= 3:
        for p in projects:
            if nkey in _project_title_keys(p):
                same_eng = bool(engine_name and p.meta.get("engine") == engine_name)
                return {
                    "matched": True,
                    "match_type": "title_alias",
                    "confidence": 0.88 if same_eng else 0.78,
                    "project": p,
                    "reason": f"作品名称标准化一致（{parsed['canonical_name']}）",
                    "fingerprint": hard_fp,
                    "content_sig": dir_sig,
                    "parsed": parsed,
                }

        # L3.5: 查询本地游戏名称库（game_catalog.db）通过中译名/原名/别名桥接匹配
        try:
            from core.library.catalog import get_default_catalog
            cat_hits = get_default_catalog().lookup_by_alias(parsed.get("canonical_name") or os.path.basename(abs_dir))
            if cat_hits:
                cat_keys = set()
                for item in cat_hits:
                    for al in [item.get("canonical_title"), item.get("title_zh"), *(item.get("aliases") or [])]:
                        if isinstance(al, str) and al.strip():
                            k = normalize_title_key(al)
                            if k:
                                cat_keys.add(k)
                for p in projects:
                    if cat_keys & _project_title_keys(p):
                        disp = cat_hits[0].get("title_zh") or cat_hits[0].get("canonical_title") or parsed["canonical_name"]
                        return {
                            "matched": True,
                            "match_type": "catalog_alias",
                            "confidence": 0.90,
                            "project": p,
                            "reason": f"命中本地游戏名称库别名关联（{disp}）",
                            "fingerprint": hard_fp,
                            "content_sig": dir_sig,
                            "parsed": parsed,
                        }
        except Exception:
            pass

    # 弱兜底：目录名去版本号后指纹一致
    if hard_fp and ":dir:" in hard_fp:
        for p in projects:
            if p.meta.get("fingerprint") == hard_fp:
                return {
                    "matched": True,
                    "match_type": "dir_name_normalized",
                    "confidence": 0.72,
                    "project": p,
                    "reason": "去除版本号后的目录名一致",
                    "fingerprint": hard_fp,
                    "content_sig": dir_sig,
                    "parsed": parsed,
                }

    return {
        "matched": False,
        "match_type": "none",
        "confidence": 0.0,
        "project": None,
        "reason": "",
        "fingerprint": hard_fp,
        "content_sig": dir_sig,
        "parsed": parsed,
    }


def scan_games_root(root_dir: str, existing_projects: list, max_depth: int = 3) -> list[dict]:
    """递归扫描本地游戏根目录，自动发现四引擎游戏并标注新游戏/已在库/疑似版本升级。"""
    root = os.path.abspath(root_dir)
    if not os.path.isdir(root):
        raise ValueError(f"扫描目录不存在：{root}")
    max_depth = max(0, min(5, int(max_depth)))
    results = []
    seen_dirs = set()

    def _walk(cur_dir: str, depth: int):
        norm = os.path.normcase(os.path.abspath(cur_dir))
        if norm in seen_dirs:
            return
        ad = detect_adapter(cur_dir)
        if ad is not None:
            seen_dirs.add(norm)
            m = match_existing_project(cur_dir, ad.name, existing_projects)
            matched_p = m["project"]
            status = "new"
            if m["matched"]:
                status = "installed" if m["match_type"] == "exact_dir" else "upgrade_candidate"
            results.append({
                "game_dir": cur_dir,
                "name": os.path.basename(cur_dir),
                "engine": ad.name,
                "engine_display": ad.display_name,
                "status": status,
                "match_type": m["match_type"],
                "confidence": m["confidence"],
                "reason": m["reason"],
                "matched_project_id": matched_p.id if matched_p else "",
                "matched_project_name": (matched_p.meta.get("name", matched_p.id) if matched_p else ""),
                "fingerprint": m["fingerprint"],
            })
            return  # 已命中游戏根目录，不再下钻其内部子目录
        if depth >= max_depth:
            return
        try:
            entries = sorted(os.listdir(cur_dir))
        except OSError:
            return
        for fn in entries:
            if fn.startswith(".") or fn.lower() in ("$recycle.bin", "system volume information", "node_modules", "__pycache__"):
                continue
            sub = os.path.join(cur_dir, fn)
            if os.path.isdir(sub):
                _walk(sub, depth + 1)

    _walk(root, 0)
    return results
