"""全自动一键汉化流水线 & 新版本一键升级一条龙编排。"""
from contextlib import nullcontext
import os

from adapters import detect_adapter, get_adapter
from core.common import load_json, unique_source_texts
from core.library.dict_preview import read_cache_readonly, read_extracted_sources_readonly
from core.library.upgrade_diff import compute_upgrade_diff
from core.library.text_updates import upgrading_from
from core.profiler import build_profiles
from core.project import relocate_project
from core.saves import _dir_stats, create_backup, detect_save_dirs, get_vault_dir, restore_backup
from core.term_extractor import extract_terms
from core.translator import translate_project
from .translation_scope import checked_scope


def _has_llm(cfg):
    eng = (cfg.get("engine") or "llm").strip().lower()
    proto = (cfg.get("protocol") or "openai").strip().lower()
    return eng != "google" and (proto == "ollama" or bool((cfg.get("api_key") or "").strip()))


def _mount_adapter(adapter, proj, game_dir, capture_missed=True, auto_font=True):
    kw = {"capture_missed": capture_missed}
    if adapter.name == "renpy":
        kw["auto_font"] = auto_font
    return adapter.install_hook(proj, game_dir, **kw)


def _try_pipeline_mount(adapter, proj, directory, summary, capture_missed, auto_font):
    try:
        return _mount_adapter(adapter, proj, directory, capture_missed=capture_missed, auto_font=auto_font)
    except Exception as exc:
        summary['stages']['mount_error'] = str(exc)[:240]
        summary['mount_status'] = 'failed'
        summary['partial_failure'] = True
        return None


def run_auto_pipeline(
    proj,
    cfg,
    adapter=None,
    game_dir="",
    force_extract=False,
    auto_profiles=True,
    auto_terms=True,
    auto_mount=True,
    mount_on_partial_failure=True,
    auto_font=True,
    capture_missed=True,
    progress_cb=None,
    stop_event=None,
):
    """一键串联：提取原文 -> 抽人设卡 -> 抽术语表 -> 增量精翻 -> 一键挂载。"""
    gdir = (game_dir or proj.meta.get("game_dir") or "").strip()
    if not gdir or not os.path.isdir(gdir):
        raise ValueError("游戏目录不存在，请先确认游戏路径")
    ad = adapter or get_adapter(proj.meta.get("engine", "renpy"))
    summary = {"partial_failure": False, "cancelled": False, "mount_status": "not_mounted", "stages": {}}

    def _cancelled_return():
        summary["cancelled"] = True
        summary["mount_status"] = "cancelled"
        return summary

    def emit(stage, done, total, extra=None):
        if progress_cb:
            payload = {"phase": stage, "stage": stage, "done_jobs": done, "total_jobs": total}
            if extra:
                payload.update(extra)
            progress_cb(payload)

    if stop_event and stop_event.is_set():
        return _cancelled_return()

    guard = cfg.get('_pipeline_guard')
    if guard:
        guard('start')

    # 1. 静态提取
    from core.library.extraction import fingerprint
    from core.library.installations import _make_install_id
    reports = proj.meta.get('text_extractions', {})
    report = reports.get(_make_install_id(gdir))
    stale = report and report['fingerprint'] != fingerprint(gdir, ad.name)
    need_extract = force_extract or stale or not os.path.isfile(proj.contexts_path)
    if need_extract:
        if guard:
            guard('extract')
        emit("extract", 0, 5)
        if stop_event and hasattr(ad, 'extract_with_progress'):
            result = ad.extract_with_progress(proj, gdir, lambda _: None, stop_event)
        else:
            result = ad.extract(proj, gdir)
        summary["stages"]["extract"] = result
        if guard:
            cfg = dict(cfg, translation_snapshot=guard('extracted'))
        if result.get('review_budget'):
            summary.update(partial_failure=True, paused_by_budget=True, pause_reason='新增原文较多，请核对更新后的预算再继续翻译')
            return summary
    if stop_event and stop_event.is_set():
        return _cancelled_return()

    if guard:
        cfg = dict(cfg, translation_snapshot=guard('translate'))
    has_llm = _has_llm(cfg)
    # 2. 自动生成空白角色人设卡
    if auto_profiles and has_llm:
        if guard:
            guard('translate')
        gloss = load_json(proj.glossary_path, [])
        if any(isinstance(c, dict) and not (c.get("style") and c.get("relations")) for c in gloss):
            emit("profiles", 1, 5)
            try:
                summary["stages"]["profiles"] = build_profiles(proj, cfg, force=False)
            except Exception as e:
                summary["stages"]["profiles_error"] = str(e)[:160]
    if stop_event and stop_event.is_set():
        return _cancelled_return()

    # 3. 自动抽取高频术语
    if auto_terms and has_llm:
        if guard:
            guard('translate')
        terms = load_json(proj.terms_path, {})
        if not terms:
            emit("extract_terms", 2, 5)
            try:
                summary["stages"]["terms"] = extract_terms(proj, cfg)
            except Exception as e:
                summary["stages"]["terms_error"] = str(e)[:160]
    if stop_event and stop_event.is_set():
        return _cancelled_return()

    # 4. 增量上下文精翻
    emit("translate", 3, 5)
    tr_res = translate_project(
        proj, cfg, progress_cb=progress_cb, stop_event=stop_event
    )
    summary["stages"]["translate"] = tr_res
    if isinstance(tr_res, dict) and tr_res.get("paused_by_budget"):
        summary["paused_by_budget"] = True
        summary["pause_reason"] = tr_res.get("pause_reason", "")
        summary["actual_cost_cny"] = tr_res.get("actual_cost_cny", 0.0)
        summary["partial_failure"] = True
        summary["mount_status"] = "skipped_on_failure"
        return summary
    if stop_event and stop_event.is_set():
        return _cancelled_return()

    tr_has_failure = False
    if isinstance(tr_res, dict):
        tr_done = int(tr_res.get("translated") or 0)
        tr_failed = int(tr_res.get("failed") or 0)
        tr_werr = len(tr_res.get("worker_errors") or [])
        if tr_done == 0 and (tr_failed > 0 or tr_werr > 0):
            raise RuntimeError(f"翻译全部失败（失败 {tr_failed} 句，异常 {tr_werr} 批）")
        if tr_res.get("partial_failure") or tr_failed > 0 or tr_werr > 0:
            summary["partial_failure"] = True
            tr_has_failure = True

    # 5. 一键挂载（支持部分失败后是否继续挂载的明确选择）
    if auto_mount:
        if tr_has_failure and not mount_on_partial_failure:
            summary["stages"]["mount_skipped"] = "partial_failure_policy"
            summary["mount_status"] = "skipped_on_failure"
        else:
            emit("mount", 4, 5)
            scope = checked_scope(proj, cfg) if guard else nullcontext()
            with scope:
                mount_res = _try_pipeline_mount(ad, proj, gdir, summary, capture_missed, auto_font)
            if mount_res is not None:
                summary["stages"]["mount"] = mount_res
                summary["mount_status"] = (
                    "skipped" if isinstance(mount_res, dict) and mount_res.get("skipped") else "mounted"
                )
    emit("done", 5, 5)
    return summary


def upgrade_project_version(
    proj,
    new_game_dir,
    cfg,
    vault_dir="",
    migrate_saves=True,
    auto_translate=None,
    auto_mount=None,
    auto_font=True,
    capture_missed=True,
    translate_only_added=False,
    auto_extract=None,
    progress_cb=None,
    stop_event=None,
):
    """新版本一键升级一条龙：保留旧版本可启动记录 -> 备份老存档 -> 迁移并计算五类差异 -> 按需仅补译新增 -> 挂载。"""
    ndir = os.path.abspath((new_game_dir or "").strip())
    if not ndir or not os.path.isdir(ndir):
        raise ValueError("新版本游戏目录不存在")

    ad = detect_adapter(ndir)
    if not ad:
        raise ValueError("未能识别新版本目录的游戏引擎")

    old_meta = dict(proj.meta or {})
    old_game_dir = (old_meta.get("game_dir") or "").strip()
    old_engine = (old_meta.get("engine") or "").strip()
    old_exe_path = (old_meta.get("exe_path") or "").strip()
    has_real_storage = hasattr(proj, "cache_db_path") and hasattr(proj, "ui_path")
    old_sources = read_extracted_sources_readonly(proj) if has_real_storage else []
    old_files = (proj.contexts_path, proj.ui_path) if has_real_storage else None
    has_old_snapshot = bool(old_sources or (old_files and any(load_json(path, {}) for path in old_files)))
    old_cache_rows, old_ctx_rows = read_cache_readonly(proj) if has_real_storage else ({}, [])

    old_save_dir = ""
    backup_snap = None
    vdir = get_vault_dir(vault_dir)

    if migrate_saves:
        try:
            old_det = detect_save_dirs(proj)
            old_save_dir = old_det.get("primary", "")
            if old_save_dir and os.path.isdir(old_save_dir) and _dir_stats(old_save_dir)[0]:
                backup_snap = create_backup(
                    proj, vdir, save_dir=old_save_dir, note="新版本升级前自动备份", auto=True
                )
        except Exception as exc:
            raise RuntimeError(f"升级前存档备份失败：{exc}") from exc

    # 保留旧版本在 installations 列表中，确保升级后旧版本仍可启动
    preserved_old_install_id = ""
    if hasattr(proj, "add_or_update_installation") and old_game_dir:
        old_inst = proj.add_or_update_installation(
            old_game_dir, exe_path=old_exe_path, engine=old_engine or ad.name, activate=False
        )
        preserved_old_install_id = old_inst.get("id", "")

    relocate_project(proj, ndir, new_engine=ad.name)

    new_install_id = ""
    if hasattr(proj, "add_or_update_installation"):
        new_inst = proj.add_or_update_installation(ndir, engine=ad.name, activate=True)
        new_install_id = new_inst.get("id", "")
        if new_install_id and proj.meta.get("active_installation_id") != new_install_id and hasattr(proj, "activate_installation"):
            proj.activate_installation(new_install_id)
        proj.save_meta(hook_installed=False)

    migrated_saves = None
    if migrate_saves and backup_snap:
        try:
            new_det = detect_save_dirs(proj)
            new_save_dir = new_det.get("primary", "")
            if not new_save_dir:
                raise ValueError('新版存档目录未识别，已保留旧版快照')
            if os.path.abspath(new_save_dir).lower() != os.path.abspath(old_save_dir).lower():
                migrated_saves = restore_backup(
                    vdir, backup_snap["id"], proj, target_dir=new_save_dir, safety_backup=True
                )
        except Exception as e:
            migrated_saves = {"error": str(e)[:160]}

    if auto_translate is None:
        auto_translate = auto_extract is not False
    auto_mount = auto_mount is not False
    auto_extract = auto_extract is not False or auto_translate
    if not auto_extract:
        return {
            "partial_failure": bool((migrated_saves or {}).get("error")),
            "new_game_dir": ndir, "engine": ad.name,
            "old_installation_id": preserved_old_install_id, "new_installation_id": new_install_id,
            "upgrade_diff": None, "backup_snap": backup_snap["id"] if backup_snap else "",
            "migrated_saves": migrated_saves, "pipeline": {"stages": {}},
        }

    # 先提取新版文本并计算可复用/新增/变更/失效/冲突差异
    with upgrading_from(proj, old_files) if old_files else nullcontext():
        if stop_event and hasattr(ad, 'extract_with_progress'):
            extract_res = ad.extract_with_progress(proj, ndir, lambda _: None, stop_event)
        else:
            extract_res = ad.extract(proj, ndir)
    upgrade_diff = None
    if has_real_storage:
        new_dc = load_json(proj.contexts_path, {"scenes": []}) if os.path.isfile(proj.contexts_path) else {"scenes": []}
        new_ui = load_json(proj.ui_path, {"items": []}) if os.path.isfile(proj.ui_path) else {"items": []}
        new_sources = unique_source_texts(new_dc, new_ui)
        upgrade_diff = compute_upgrade_diff(
            old_sources, new_sources, old_cache_rows, old_ctx_rows,
            engine=ad.name, source_lang=(old_meta.get("source_lang") or "auto"),
        )

    pipe_res = {}
    if auto_translate and not extract_res.get("review_budget"):
        run_cfg = dict(cfg or {})
        # 首次提取没有更新标签，沿用默认补缺范围。
        if translate_only_added and has_old_snapshot:
            run_cfg["translation_scope"] = "added"
        pipe_res = run_auto_pipeline(
            proj,
            run_cfg,
            adapter=ad,
            game_dir=ndir,
            force_extract=False,
            auto_profiles=True,
            auto_terms=False,
            auto_mount=auto_mount,
            auto_font=auto_font,
            capture_missed=capture_missed,
            progress_cb=progress_cb,
            stop_event=stop_event,
        )
        pipe_res.setdefault("stages", {})["extract"] = extract_res
    else:
        pipe_res["stages"] = {"extract": extract_res}
        if extract_res.get('review_budget'):
            pipe_res.update(partial_failure=True, paused_by_budget=True, pause_reason='请核对新增原文预算')
        elif auto_mount and not (stop_event and stop_event.is_set()):
            try:
                pipe_res["stages"]["mount"] = _mount_adapter(
                    ad, proj, ndir, capture_missed=capture_missed, auto_font=auto_font
                )
            except Exception as exc:
                pipe_res['stages']['mount_error'] = str(exc)[:240] or type(exc).__name__
                pipe_res['partial_failure'] = True

    return {
        'partial_failure': bool(pipe_res.get('partial_failure') or (migrated_saves or {}).get('error')),
        "new_game_dir": ndir,
        "engine": ad.name,
        "old_installation_id": preserved_old_install_id,
        "new_installation_id": new_install_id,
        "upgrade_diff": {
            "counts": upgrade_diff["counts"],
            "reuse_rate": upgrade_diff["reuse_rate"],
        } if upgrade_diff else None,
        "backup_snap": backup_snap["id"] if backup_snap else "",
        "migrated_saves": migrated_saves,
        "pipeline": pipe_res,
    }
