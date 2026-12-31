"""三层游戏身份识别与批量扫盘引擎（解决跨版本、改目录名、改 EXE 名被误判为不同游戏的痛点）。

识别层次：
  L1（硬指纹）：引擎内部不变标识（Ren'Py save_directory/build.name、Unity app.info、RPG Maker gameId+Actors、Tyrano Config.tjs）
  L2（内容指纹）：毫秒级采样游戏开场脚本/词库前 80 句标准化哈希，计算 Jaccard 重合度
  L3（综合判定）：精确目录 -> L1 硬指纹 -> L2 内容相似度 >= 0.45 -> 给出“疑似新版本升级建议”
"""
import logging
import os
import stat
from dataclasses import dataclass

from adapters import detect_adapter
from core.library.import_hygiene import (
    detect_generic_game_signature,
    get_generic_signature_label,
    resolve_meaningful_dir_name,
)
from core.library.local_anchors import extract_local_game_anchors
from core.library.name_parser import normalize_title_key, parse_release_name
from .project_lifecycle import TrashInstallations, canonical_path
from .fingerprints import (
    CONTENT_SIG_LIMIT as CONTENT_SIG_LIMIT,
    _hash_sample_text as _hash_sample_text,
    _norm_fp_token as _norm_fp_token,
    compute_content_signature_from_dir,
    compute_content_signature_from_project,
    compute_hard_fingerprint,
    content_similarity,
)
from .merge_guard import (
    AUTO_MERGE_CONFIDENCE_THRESHOLD as AUTO_MERGE_CONFIDENCE_THRESHOLD,
    AUTO_MERGE_TITLE_THRESHOLD as AUTO_MERGE_TITLE_THRESHOLD,
    compute_title_path_similarity as compute_title_path_similarity,
    finalize_match as _finalize_match,
    match_store_ids,
)
from .work_identity import documented_title_key

_LOG = logging.getLogger("kotodeck.library.identity")
CONTENT_SIM_THRESHOLD = 0.45


def _safe_project_meta(p) -> dict:
    """安全读取项目元数据：单个项目 meta.json 被占用或损坏时记日志降级，避免阻断整次扫盘。"""
    try:
        m = p.meta
        return m if isinstance(m, dict) else {}
    except (OSError, ValueError) as exc:
        _LOG.warning("skip unreadable project meta during scan (%s): %s", getattr(p, "id", "?"), exc)
        return {}


def _release_titles(*names) -> dict[str, str]:
    """按作品名记录明确的版本号，保留续作编号。"""
    titles = {}
    for name in names:
        if isinstance(name, str) and name.strip():
            parsed = parse_release_name(name)
            key = parsed["normalized_key"]
            if key:
                titles[key] = parsed["version"] or titles.get(key, "")
            if documented_title_key(name):
                alias = 'documented:scarletlaw'
                titles[alias] = parsed['version'] or titles.get(alias, '')
    return titles


def _project_titles(meta: dict) -> dict[str, str]:
    names = [meta.get(field) for field in ("name", "title_zh", "original_title", "internal_title")]
    names.extend(meta.get("aliases") or [])
    dirs = [meta.get("game_dir")]
    for inst in meta.get("installations") or []:
        if isinstance(inst, dict):
            dirs.append(inst.get("game_dir"))
    titles = _release_titles(*names, *(resolve_meaningful_dir_name(d) for d in dirs if d))
    for name in names:
        if key := normalize_title_key(name):
            titles.setdefault(key, "")
    return titles


@dataclass
class _ScanProject:
    """同批候选仅供预览，正式入库时按用户选中的目录重新匹配。"""
    meta: dict
    id: str = ""


def match_existing_project(game_dir: str, engine_name: str, projects: list, *, scan_versions: dict | None = None) -> dict:
    """四层综合匹配：精确目录（含多版本安装）-> L1 硬指纹/RJ号 -> L2 内容指纹 -> L3 名称/别名标准化。"""
    abs_dir = os.path.abspath(game_dir)
    target_norm = os.path.normcase(abs_dir)
    meaningful_name = resolve_meaningful_dir_name(abs_dir)
    parsed = parse_release_name(meaningful_name)
    hard_fp = compute_hard_fingerprint(game_dir, engine_name)
    dir_sig = compute_content_signature_from_dir(game_dir, engine_name)

    # L0: 精确目录匹配（同时检查顶层 game_dir 与 installations[]）
    for p in projects:
        m = _safe_project_meta(p)
        cand_dirs = [m.get("game_dir", "")]
        for inst in (m.get("installations") or []):
            if isinstance(inst, dict) and inst.get("game_dir"):
                cand_dirs.append(inst["game_dir"])
        for pg in cand_dirs:
            if pg and os.path.normcase(os.path.abspath(pg)) == target_norm:
                return _finalize_match({
                    "matched": True,
                    "match_type": "exact_dir",
                    "confidence": 1.0,
                    "project": p,
                    "reason": "该游戏目录已在库中",
                    "fingerprint": hard_fp,
                    "content_sig": dir_sig,
                    "parsed": parsed,
                }, abs_dir, parsed)

    # L0.5: 先比较安装内编号，再尝试指纹或别名。
    anchors = {**extract_local_game_anchors(abs_dir, engine_name), 'engine': engine_name}
    from .id_evidence import conflicts
    conflict = conflicts(anchors)
    if conflict:
        return {"matched": True, "match_type": "ambiguous_ids", "confidence": 0.0, "project": None,
                "reason": conflict, "fingerprint": hard_fp, "parsed": parsed, "content_sig": dir_sig,
                "auto_merge": False, "needs_confirm": True, "id_evidence": anchors["id_evidence"]}
    match = _match_candidates(projects, abs_dir, engine_name, parsed, anchors, hard_fp, dir_sig)
    if not match and scan_versions is not None:
        titles = _release_titles(meaningful_name, anchors.get("internal_title"))
        candidates = {}
        for key, version in titles.items():
            for previous_version, previous in scan_versions.get((engine_name, key), []):
                if previous_version != version or key == 'documented:scarletlaw':
                    candidates[previous.meta["game_dir"]] = previous
        if candidates:
            match = _match_candidates(list(candidates.values()), abs_dir, engine_name, parsed, anchors, hard_fp, dir_sig)
        if not match:
            preview = _ScanProject({
                **anchors, "name": meaningful_name, "original_title": parsed["canonical_name"],
                "game_dir": abs_dir, "engine": engine_name, "fingerprint": hard_fp, "content_sig": dir_sig,
            })
            for key, version in titles.items():
                if len(key) >= 3:
                    scan_versions.setdefault((engine_name, key), []).append((version, preview))
    if match:
        return match
    return _finalize_match({
        "matched": False, "match_type": "none", "confidence": 0.0, "project": None,
        "reason": "", "fingerprint": hard_fp, "content_sig": dir_sig, "parsed": parsed,
    }, abs_dir, parsed, anchors)


def _match_candidates(projects, abs_dir, engine_name, parsed, anchors, hard_fp, dir_sig) -> dict | None:
    """已有项目和同批候选共用编号冲突、指纹及标题归并门槛。"""
    if not projects:
        return None

    def _ret(payload: dict) -> dict:
        from .installation_review import stamp_candidates
        if payload.get('candidate_projects'):
            stamp_candidates(payload, abs_dir, anchors, projects_by_id)
        return _finalize_match(payload, abs_dir, parsed, anchors)

    def review(hits, reason):
        from .merge_guard import candidate_summary
        return _ret({
            'matched': True, 'match_type': 'ambiguous_candidates', 'confidence': 0.0, 'project': None,
            'reason': f'{reason}，匹配多个项目，请核对编号和安装目录',
            'candidate_projects': [candidate_summary(p, _safe_project_meta(p)) for p in hits],
            'fingerprint': hard_fp, 'content_sig': dir_sig, 'parsed': parsed,
        })

    projects_by_id = {p.id: p for p in projects if getattr(p, 'id', '')}

    rj = anchors.get("rj_code") or parsed.get("rj_code") or ""
    app_id = anchors.get("steam_app_id") or ""
    if rj or app_id:
        match, projects = match_store_ids(rj, app_id, ((p, _safe_project_meta(p)) for p in projects))
        if match:
            return _ret({
                **match, "matched": True, "fingerprint": hard_fp, "content_sig": dir_sig, "parsed": parsed,
            })
        if not projects:
            return None

    # L1: 引擎内部硬指纹匹配（排除仅靠目录名兜底的 :dir: 类型）
    if hard_fp and ":dir:" not in hard_fp:
        hits = [p for p in projects if _safe_project_meta(p).get('fingerprint') == hard_fp]
        reason = f'命中引擎内部指纹（{hard_fp}）'
        if len(hits) > 1:
            return review(hits, reason)
        if hits:
            return _ret({
                'matched': True, 'match_type': 'hard_fingerprint', 'confidence': 0.96, 'project': hits[0],
                'reason': reason, 'fingerprint': hard_fp, 'content_sig': dir_sig, 'parsed': parsed,
            })

    # L2: 剧情/词条内容指纹匹配（哪怕文件夹名、标题、硬指纹全变也能识别）
    similar = []
    best_p, best_sim = None, 0.0
    if dir_sig:
        for p in projects:
            pm = _safe_project_meta(p)
            if engine_name and pm.get("engine") and pm.get("engine") != engine_name:
                continue
            psig = pm.get("content_sig")
            if not isinstance(psig, list) or not psig:
                if isinstance(p, _ScanProject):
                    continue
                psig = compute_content_signature_from_project(p)
            sim = content_similarity(dir_sig, psig)
            if sim >= CONTENT_SIM_THRESHOLD:
                similar.append(p)
            if sim > best_sim:
                best_sim = sim
                best_p = p

    if len(similar) > 1:
        return review(similar, '剧情内容相似')
    if best_p is not None and best_sim >= CONTENT_SIM_THRESHOLD:
        return _ret({
            "matched": True,
            "match_type": "content_similarity",
            "confidence": best_sim,
            "project": best_p,
            "reason": f"剧情内容重合度 {int(best_sim * 100)}%，疑似同一作品的其他版本",
            "fingerprint": hard_fp,
            "content_sig": dir_sig,
            "parsed": parsed,
        })

    # L3: 多段标准化作品名 / 别名匹配（保留续作号，防止 Game 与 Game 2 误合并）
    nkey = parsed.get("normalized_key") or ""
    # 带社团的内部原名可跨目录召回同名作品，避免把模板标题作为唯一线索。
    internal_key = parse_release_name(anchors.get('internal_title'))['normalized_key'] if anchors.get('developer') else ''
    title_keys = {key for key in (internal_key, nkey) if len(key) >= 3}
    internal = parse_release_name(anchors.get("internal_title") or "")
    release_key = internal["normalized_key"]
    title_hits, version_hits = [], []
    known_title = (documented_title_key(anchors.get('internal_title')) or documented_title_key(parsed['raw_name'])
                   if engine_name == 'renpy' else '')
    known_projects = []
    if title_keys or len(release_key) >= 3 or known_title:
        for p in projects:
            meta = _safe_project_meta(p)
            titles = _project_titles(meta)
            same_eng = bool(engine_name and meta.get("engine") == engine_name)
            if title_keys & titles.keys():
                title_hits.append(p)
            if known_title and same_eng and 'documented:scarletlaw' in titles:
                known_projects.append(p)
            # 无社团的内部原名仅在明确的版本差异下补召回，不抢占目录名的直接命中。
            if (same_eng and len(release_key) >= 3
                    and release_key in titles and titles[release_key] != internal["version"]):
                version_hits.append(p)

        hits = title_hits or version_hits or known_projects
        if len(hits) > 1:
            return review(hits, '作品名称或别名一致')
        if title_hits:
            same = engine_name and _safe_project_meta(title_hits[0]).get('engine') == engine_name
            return _ret({
                'matched': True, 'match_type': 'title_alias', 'confidence': 0.88 if same else 0.78,
                'project': title_hits[0], 'reason': '作品名称或别名一致',
                'fingerprint': hard_fp, 'content_sig': dir_sig, 'parsed': parsed,
            })
        if version_hits:
            return _ret({
                "matched": True, "match_type": "title_alias", "confidence": 0.78,
                "project": version_hits[0], "reason": f"去除版本号后原名「{internal['canonical_name']}」一致",
                "fingerprint": hard_fp, "content_sig": dir_sig, "parsed": parsed,
            })

    if title_keys:
        # L3.5: 查询本地游戏名称库（game_catalog.db）通过中译名/原名/别名桥接匹配
        try:
            from core.library.catalog import get_default_catalog
            cat_hits = get_default_catalog().lookup_by_alias(parsed.get("canonical_name") or parsed["raw_name"])
            if cat_hits:
                cat_keys = set()
                for item in cat_hits:
                    for al in [item.get("canonical_title"), item.get("title_zh"), *(item.get("aliases") or [])]:
                        if isinstance(al, str) and al.strip():
                            k = normalize_title_key(al)
                            if k:
                                cat_keys.add(k)
                for p in projects:
                    if cat_keys & _project_titles(_safe_project_meta(p)).keys():
                        disp = cat_hits[0].get("title_zh") or cat_hits[0].get("canonical_title") or parsed["canonical_name"]
                        return _ret({
                            "matched": True,
                            "match_type": "catalog_alias",
                            "confidence": 0.90,
                            "project": p,
                            "reason": f"命中本地游戏名称库别名关联（{disp}）",
                            "fingerprint": hard_fp,
                            "content_sig": dir_sig,
                            "parsed": parsed,
                        })
        except Exception:
            pass

    if known_projects:
        return _ret({
            'matched': True, 'match_type': 'title_alias', 'confidence': 0.78, 'project': known_projects[0],
            'reason': '命中历史 Scarlet Law 中英文作品名，请核对安装',
            'fingerprint': hard_fp, 'content_sig': dir_sig, 'parsed': parsed,
        })

    # L3.8: 通用引擎同名特征主程序 + 标题前缀包含（如 清掃員伝説 与 清掃員伝説EX 共享 Cleaner_Densetsu.exe）
    if (engine_name or "").strip().lower() == "generic" and len(nkey) >= 3:
        from core.library.import_hygiene import find_best_game_exe
        import re as _re

        _generic_stems = {
            "game", "nw", "index", "start", "launcher", "play", "run", "main",
            "app", "client", "setup", "config", "unityplayer", "ue4game", "ue5game",
            "godot", "krkr", "tyrano", "renpy", "rpg_rt",
        }
        cur_exe = find_best_game_exe(abs_dir, "generic")
        cur_stem = os.path.splitext(os.path.basename(cur_exe))[0].lower() if cur_exe else ""
        if cur_stem and len(cur_stem) >= 5 and cur_stem not in _generic_stems:
            for p in projects:
                pm = _safe_project_meta(p)
                if str(pm.get("engine") or "").strip().lower() != "generic":
                    continue
                p_exes = [pm.get("exe_path") or ""]
                for inst in (pm.get("installations") or []):
                    if isinstance(inst, dict) and inst.get("exe_path"):
                        p_exes.append(inst["exe_path"])
                p_stems = {
                    os.path.splitext(os.path.basename(str(e)))[0].lower()
                    for e in p_exes
                    if e
                }
                if cur_stem not in p_stems:
                    continue
                for pk in _project_titles(pm):
                    if len(pk) < 3:
                        continue
                    short_k, long_k = (nkey, pk) if len(nkey) <= len(pk) else (pk, nkey)
                    if long_k.startswith(short_k):
                        suffix = long_k[len(short_k) :]
                        # 排除纯数字续作号（如 game 与 game2）
                        if suffix and not _re.fullmatch(r"\d+", suffix):
                            return _ret({
                                "matched": True,
                                "match_type": "generic_exe_title",
                                "confidence": 0.85,
                                "project": p,
                                "reason": f"通用引擎主程序一致（{os.path.basename(cur_exe)}）且标题为衍生版本",
                                "fingerprint": hard_fp,
                                "content_sig": dir_sig,
                                "parsed": parsed,
                            })

    # 弱兜底：目录名去版本号后指纹一致
    if hard_fp and ":dir:" in hard_fp:
        for p in projects:
            if _safe_project_meta(p).get("fingerprint") == hard_fp:
                return _ret({
                    "matched": True,
                    "match_type": "dir_name_normalized",
                    "confidence": 0.72,
                    "project": p,
                    "reason": "去除版本号后的目录名一致",
                    "fingerprint": hard_fp,
                    "content_sig": dir_sig,
                    "parsed": parsed,
                })

    return None


def scan_games_root(
    root_dir: str,
    existing_projects: list,
    max_depth: int = 5,
    *,
    include_generic: bool = True,
    skipped: list[dict] | None = None,
    trash: TrashInstallations | None = None,
) -> list[dict]:
    """递归扫描本地游戏根目录，自动发现四引擎与常见通用引擎游戏并标注新游戏/已在库/疑似版本升级。"""
    root = os.path.abspath(root_dir)
    def record_skip(path: str, error: OSError):
        reason = "没有读取权限" if isinstance(error, PermissionError) else "目录无法读取"
        if skipped is not None:
            skipped.append({"path": path, "reason": reason})
        else:
            logging.warning("扫盘跳过 %s：%s", path, error)

    try:
        if not stat.S_ISDIR(os.stat(root).st_mode):
            raise ValueError(f"扫描目录不存在：{root}")
    except (FileNotFoundError, NotADirectoryError) as exc:
        raise ValueError(f"扫描目录不存在：{root}") from exc
    except OSError as exc:
        record_skip(root, exc)
        return []
    max_depth = max(0, min(6, int(max_depth)))
    results = []
    seen_dirs = set()
    scan_versions = {}
    _skip_dirs = {
        "$recycle.bin", "system volume information", "node_modules", "__pycache__",
        "mtool", "save", "saves", "cache", "gpucache", "code cache", "logs",
    }

    def _emit_game(cur_dir: str, eng_name: str, eng_display: str):
        from core.library.path_normalizer import normalize_game_root_dir
        hints = trash.match(cur_dir, exact_only=True) if trash else {}
        if not hints:
            cur_dir = normalize_game_root_dir(cur_dir, eng_name)
            hints = trash.match(cur_dir, eng_name) if trash else {}
        norm = canonical_path(cur_dir)
        if norm in seen_dirs:
            return
        seen_dirs.add(norm)
        if hints.get("trash_match") == "exact":
            record = hints["trash_projects"][0]
            results.append({
                "game_dir": cur_dir, "name": resolve_meaningful_dir_name(cur_dir), "engine": eng_name,
                "engine_display": eng_display, "matched": True, "status": "trashed", "match_type": "exact_dir",
                "confidence": 1.0, "auto_merge": False, "needs_confirm": False, "candidate_projects": [],
                "reason": "该安装已在回收站，请先恢复原项目", "matched_project_id": record["id"],
                "matched_project_name": record["title_zh"] or record["title"], "fingerprint": "", **hints,
            })
            return
        m = match_existing_project(cur_dir, eng_name, existing_projects, scan_versions=scan_versions)
        matched_p = m["project"]
        status = "new"
        if m["matched"]:
            status = "installed" if m["match_type"] == "exact_dir" else "upgrade_candidate"
        results.append({
            "game_dir": cur_dir,
            "name": resolve_meaningful_dir_name(cur_dir),
            "engine": eng_name,
            "engine_display": eng_display,
            "matched": bool(m["matched"]),
            "status": status,
            "match_type": m["match_type"],
            "confidence": m["confidence"],
            "title_similarity": m.get("title_similarity", 0.0),
            "auto_merge": bool(m.get("auto_merge", False)),
            "needs_confirm": bool(m.get("needs_confirm", False)),
            "candidate_projects": m.get("candidate_projects", []),
            "reason": m["reason"],
            "matched_project_id": matched_p.id if matched_p else "",
            "matched_project_name": (_safe_project_meta(matched_p).get("name", matched_p.id) if matched_p else ""),
            "fingerprint": m["fingerprint"],
            **hints,
        })

    def _walk(cur_dir: str, depth: int):
        norm = canonical_path(cur_dir)
        if norm in seen_dirs:
            return
        try:
            entries = os.listdir(cur_dir)
            ad = detect_adapter(cur_dir)
        except OSError as exc:
            record_skip(cur_dir, exc)
            return
        if ad is not None:
            _emit_game(cur_dir, ad.name, ad.display_name)
            return  # 已命中游戏根目录，不再下钻其内部子目录
        if trash and norm in trash.by_path:
            _emit_game(cur_dir, "unknown", "未识别")
            return
        if include_generic:
            gsig = detect_generic_game_signature(cur_dir)
            if gsig:
                _emit_game(cur_dir, "generic", f"通用 ({get_generic_signature_label(gsig)})")
                return
        if depth >= max_depth:
            return
        for fn in sorted(entries):
            if fn.startswith(".") or fn.lower() in _skip_dirs:
                continue
            sub = os.path.join(cur_dir, fn)
            try:
                is_dir = stat.S_ISDIR(os.stat(sub).st_mode)
            except OSError as exc:
                record_skip(sub, exc)
                continue
            if is_dir:
                _walk(sub, depth + 1)

    _walk(root, 0)
    return results
