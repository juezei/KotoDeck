"""项目管理、扫盘识别、多版本安装、启动器与目录操作路由模块（从 server/app.py 解耦）。"""
import os

from adapters import detect_adapter
from core.identity import match_existing_project, scan_games_root
from core.library.cloud_storage import WebDAVError
from core.library.project_lifecycle import TrashInstallations, trash_records
from core.process_manager import GAME_PROCESSES
from core.project import (
    Project,
    find_project_by_dir,
    list_project_objects,
    list_projects,
    merge_project_data,
    open_or_create_project,
    project_dir_exists,
    relocate_project,
)
from core.saves import detect_save_dirs, sync_project_translation
from server.project_helpers import (
    ensure_auto_cover as _ensure_auto_cover,
    find_open_target_trash,
    resolve_game_open_target as _resolve_game_open_target,
)
from server.routes_project_media import handle_project_media_post


def handle_projects_get(handler, path, qs) -> bool:
    if path == "/api/projects":
        handler._send_json(200, {"projects": list_projects()})
        return True
    return False


def handle_project_meta_get(handler, proj: Project, sub: str, qs: str) -> bool:
    if sub == "save-dirs":
        handler._send_json(200, detect_save_dirs(proj))
        return True
    if sub == "cover":
        cp = proj.cover_path()
        if cp:
            handler._send_file(cp)
        else:
            handler._send_json(404, {"error": "no cover"})
        return True
    return False


def _directory_argument(body: dict, key: str) -> str:
    value = body.get(key)
    if value is None or value == "":
        value = body.get("path", "")
    if not isinstance(value, str):
        raise ValueError(f"目录路径 {key} 必须是字符串")
    return value.strip().strip('"')


def handle_projects_collection_post(handler, path, body, *, save_settings_fn) -> bool:
    if path == "/api/projects/identify":
        raw = _directory_argument(body, "game_dir")
        forced_eng = (body.get("engine") or "").strip()
        gdir, _, ad, _ = _resolve_game_open_target(raw, forced_eng, allow_generic=False)
        hints = find_open_target_trash(TrashInstallations(trash_records()), raw, gdir, ad.name if ad else "",
                                      reject_exact=False)
        if hints.get("trash_match") == "exact":
            record = hints["trash_projects"][0]
            handler._send_json(200, {
                "engine": ad.name if ad else "unknown", "engine_display": ad.display_name if ad else "未识别",
                "matched": True, "status": "trashed", "needs_confirm": False, "auto_merge": False,
                "candidate_projects": [], "match_type": "exact_dir", "confidence": 1.0, "fingerprint": "",
                "reason": "该安装已在回收站，请先恢复原项目", "matched_project": None,
                "matched_project_id": record["id"], "matched_project_name": record["title_zh"] or record["title"], **hints,
            })
            return True
        if not gdir or not os.path.isdir(gdir):
            handler._send_json(400, {"error": f"目录不存在：{gdir}"})
            return True
        if not ad or (ad.name == "generic" and forced_eng != "generic"):
            handler._send_json(400, {"error": "未识别出支持的游戏引擎"})
            return True
        m = match_existing_project(gdir, ad.name, list_project_objects())
        mp = m["project"]
        handler._send_json(200, {
            "engine": ad.name,
            "engine_display": ad.display_name,
            "matched": m["matched"],
            "needs_confirm": m["needs_confirm"],
            "auto_merge": m["auto_merge"],
            "candidate_projects": m.get("candidate_projects", []),
            "match_type": m["match_type"],
            "confidence": m["confidence"],
            "reason": m["reason"],
            "fingerprint": m["fingerprint"],
            "matched_project": mp.stats() if mp else None,
            **hints,
        })
        return True

    if path == "/api/projects/scan":
        root_dir = _directory_argument(body, "root_dir")
        if not root_dir:
            handler._send_json(400, {"error": f"扫描目录不存在：{root_dir}"})
            return True
        depth = body.get("max_depth", 5)
        try:
            if type(depth) not in (str, int):
                raise ValueError
            depth = int(depth)
        except ValueError:
            handler._send_json(400, {"error": "扫描深度 max_depth 必须是整数"})
            return True
        skipped = []
        try:
            found = scan_games_root(root_dir, list_project_objects(), max_depth=depth, skipped=skipped,
                                    trash=TrashInstallations(trash_records()))
        except (TypeError, ValueError) as exc:
            handler._send_json(400, {"error": str(exc)})
            return True
        warning = ""
        if skipped:
            first = skipped[0]
            warning = f"已跳过 {len(skipped)} 个无法访问的路径，请检查读取权限。{first['path']}（{first['reason']}）"
        handler._send_json(200, {
            "root_dir": os.path.abspath(root_dir), "count": len(found), "games": found,
            "skipped": skipped, "warning": warning,
        })
        return True

    if path == "/api/projects/open":
        raw = body.get("game_dir") or body.get("path") or ""
        gdir, exe_path, ad, err_msg = _resolve_game_open_target(
            raw,
            body.get("engine") or "",
            allow_generic=bool(body.get("allow_generic", True)),
        )
        hints = find_open_target_trash(TrashInstallations(trash_records()), raw, gdir, ad.name if ad else "")
        if err_msg or not ad:
            handler._send_json(400, {"error": err_msg or "未识别出支持的游戏引擎"})
            return True
        attach_id = (body.get("attach_to_project_id") or "").strip()
        reloc_id = (body.get("relocate_project_id") or "").strip()
        target_id = attach_id or reloc_id
        if target_id and not project_dir_exists(target_id):
            handler._send_json(404, {"error": "选择的项目已不存在，请重新入库"})
            return True
        if target_id and 'candidate_revision' in body:
            from core.library.installation_review import check_selection
            check_selection(body, gdir, ad.name, target_id, list_project_objects())
        if attach_id:
            proj = Project(attach_id)
            inst = proj.add_or_update_installation(
                gdir,
                exe_path=exe_path,
                engine=ad.name,
                version=str(body.get("version") or "").strip(),
                edition=str(body.get("edition") or "").strip(),
                platform=str(body.get("platform") or "").strip(),
                activate=bool(body.get("activate", True)),
            )
            _ensure_auto_cover(proj, gdir)
            save_settings_fn({"last_project_id": proj.id})
            handler._send_json(200, {"project": proj.stats(), "attached": True, "installation": inst, **hints})
            return True
        if reloc_id:
            proj = Project(reloc_id, must_exist=True)
            relocate_project(proj, gdir, new_engine=ad.name, exe_path=exe_path, replace_active=True)
            _ensure_auto_cover(proj, proj.meta['game_dir'])
            save_settings_fn({"last_project_id": proj.id})
            handler._send_json(200, {"project": proj.stats(), "relocated": True, **hints})
            return True
        if not body.get("force_new") and not find_project_by_dir(gdir):
            m = match_existing_project(gdir, ad.name, list_project_objects())
            if m["matched"] and m["match_type"] != "exact_dir":
                matched = m["project"]
                handler._send_json(200, {
                    "need_confirm": True,
                    "fingerprint": m["fingerprint"],
                    "match_type": m["match_type"],
                    "confidence": m["confidence"],
                    "reason": m["reason"],
                    "parsed": m.get("parsed") or {},
                    "new_game_dir": os.path.abspath(gdir),
                    "new_exe_path": exe_path,
                    "engine": ad.name,
                    "matched_project": matched.stats() if matched else None,
                    "candidate_projects": m.get("candidate_projects", []),
                    **hints,
                })
                return True
        proj = open_or_create_project(gdir, ad.name, exe_path=exe_path)
        _ensure_auto_cover(proj, gdir, auto_scrape=bool(body.get("auto_scrape", False)),
                           cover_portrait=body.get('cover_portrait') is True)
        save_settings_fn({"last_project_id": proj.id})
        handler._send_json(200, {"project": proj.stats(), **hints})
        return True

    return False


def handle_project_meta_post(handler, proj: Project, ad, gdir: str, action: str, body, *, load_settings_fn, save_settings_fn) -> bool:
    if handle_project_media_post(handler, proj, gdir, action, body):
        return True

    if action == "relocate":
        raw = _directory_argument(body, "game_dir")
        new_dir, exe_path, detected, error = _resolve_game_open_target(raw)
        if not new_dir or not os.path.isdir(new_dir):
            handler._send_json(400, {"error": error or "请选择新版游戏目录或主程序 .exe"})
            return True
        find_open_target_trash(TrashInstallations(trash_records()), raw, new_dir, detected.name if detected else "")
        new_eng = detected.name if detected else proj.meta.get("engine", "renpy")
        relocate_project(proj, new_dir, new_engine=new_eng, exe_path=exe_path, replace_active=True)
        new_dir = proj.meta["game_dir"]
        _ensure_auto_cover(proj, new_dir)
        save_settings_fn({"last_project_id": proj.id})
        handler._send_json(200, {"result": {"relocated_to": new_dir, "engine": new_eng}, "project": proj.stats()})
        return True

    if action == "merge-from":
        src_id = (body.get("source_project_id") or "").strip()
        if not src_id or src_id == proj.id:
            handler._send_json(400, {"error": "请选择另一个来源游戏"})
            return True
        res = merge_project_data(proj, Project(src_id), overwrite=bool(body.get("overwrite", False)))
        handler._send_json(200, {"result": res, "project": proj.stats()})
        return True

    if action == "installations":
        sub_act = (body.get("action") or "").strip().lower()
        if sub_act == "add":
            raw = (body.get("game_dir") or body.get("path") or "").strip().strip('"')
            if not raw:
                handler._send_json(400, {"error": "请选择新版本游戏目录或主程序"})
                return True
            exe_path = ""
            if os.path.isfile(raw):
                exe_path = os.path.abspath(raw)
                new_dir = os.path.dirname(exe_path)
            else:
                new_dir = raw
            if not os.path.isdir(new_dir):
                handler._send_json(400, {"error": f"目录不存在：{new_dir}"})
                return True
            det = detect_adapter(new_dir)
            new_eng = det.name if det else proj.meta.get("engine", "generic")
            inst = proj.add_or_update_installation(
                new_dir,
                exe_path=exe_path,
                engine=new_eng,
                version=str(body.get("version") or "").strip(),
                edition=str(body.get("edition") or "").strip(),
                platform=str(body.get("platform") or "").strip(),
                label=str(body.get("label") or "").strip(),
                activate=bool(body.get("activate", True)),
            )
            _ensure_auto_cover(proj, new_dir)
            handler._send_json(200, {"result": {"added": inst}, "project": proj.stats()})
            return True
        if sub_act == "activate":
            iid = (body.get("install_id") or "").strip()
            inst = proj.activate_installation(iid)
            handler._send_json(200, {"result": {"activated": inst}, "project": proj.stats()})
            return True
        if sub_act == "rename":
            inst = proj.rename_installation((body.get("install_id") or "").strip(), body.get("custom_label", ""))
            handler._send_json(200, {"result": {"renamed": inst}, "project": proj.stats()})
            return True
        if sub_act == "remove":
            iid = (body.get("install_id") or "").strip()
            try:
                res = proj.remove_installation(iid)
            except ValueError as e:
                handler._send_json(400, {"error": str(e)})
                return True
            handler._send_json(200, {"result": res, "project": proj.stats()})
            return True
        handler._send_json(400, {"error": f"不支持的版本操作：{sub_act}"})
        return True

    if action == "cloud-sync":
        st = load_settings_fn()
        cfg = {**st, **{k: v for k, v in body.items() if v is not None}}
        try:
            res = sync_project_translation(proj, cfg, direction=body.get("direction") or "both")
        except WebDAVError as exc:
            handler._send_json(400, {"error": str(exc)})
            return True
        handler._send_json(200, {"result": res, "project": proj.stats()})
        return True

    if action == "launch":
        from core.runtime.launch_service import launch_game_project
        from core.runtime.process_manager import GameLaunchError
        st = load_settings_fn()
        try:
            res = launch_game_project(proj, settings=st, body=body, process_manager=GAME_PROCESSES)
        except GameLaunchError as e:
            handler._send_json(422, {
                "error": str(e),
                "launch_failed": True,
                "exit_code": e.exit_code,
                "log_path": e.log_path,
                "stderr": e.stderr_snippet,
                "project": proj.stats(),
            })
            return True
        except LookupError as e:
            handler._send_json(404, {"error": str(e)})
            return True
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
            return True
        save_settings_fn({"last_project_id": proj.id})
        handler._send_json(200, {"result": res, "project": proj.stats()})
        return True

    if action == "save-dir":
        sd = (body.get("save_dir") or "").strip()
        proj.save_meta(save_dir=os.path.abspath(sd) if sd else "")
        handler._send_json(200, {"result": detect_save_dirs(proj), "project": proj.stats()})
        return True

    if action == "open-dir":
        which = body.get("which")
        if which == "project":
            target = proj.dir
        elif which == "save":
            target = (body.get("path") or "").strip() or detect_save_dirs(proj).get("primary", "")
        elif which == "logs":
            from core.runtime.diagnostics import get_logs_dir
            target = get_logs_dir()
        else:
            target = gdir
        if target and os.path.isdir(target):
            os.startfile(target)
        handler._send_json(200, {"result": {"opened": target}})
        return True

    return False
