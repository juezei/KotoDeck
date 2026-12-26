"""A3 多套译文包管理与 A4 跨版本升级差异预览 HTTP 路由模块。"""
from core.library.translation_packs import (
    activate_translation_pack,
    deactivate_translation_pack,
    delete_translation_pack,
    list_translation_packs,
    register_pack_from_file,
    save_current_as_pack,
    update_translation_pack,
)
from core.library.upgrade_diff import preview_upgrade_diff
from core.project import Project


def handle_project_packs_get(handler, proj: Project, sub: str, _qs: str) -> bool:
    if sub == "packs":
        handler._send_json(200, list_translation_packs(proj))
        return True
    return False


def handle_project_packs_post(handler, proj: Project, action: str, body: dict, *, load_settings_fn=None) -> bool:
    def _st():
        return load_settings_fn() if callable(load_settings_fn) else None

    if action == "upgrade-preview":
        new_dir = str(body.get("new_game_dir") or "").strip()
        try:
            res = preview_upgrade_diff(proj, new_dir, sample_limit=int(body.get("sample_limit") or 80))
            handler._send_json(200, {"preview": res})
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if action == "packs-add":
        mode = str(body.get("mode") or ("workspace" if not (body.get("path") or "").strip() else "file")).strip().lower()
        try:
            if mode == "workspace":
                res = save_current_as_pack(
                    proj,
                    name=str(body.get("name") or ""),
                    author=str(body.get("author") or ""),
                    source=str(body.get("source") or "自主翻译"),
                    target_version=str(body.get("target_version") or ""),
                    note=str(body.get("note") or ""),
                    activate=bool(body.get("activate", True)),
                    settings=_st(),
                )
            else:
                res = register_pack_from_file(
                    proj,
                    str(body.get("path") or ""),
                    name=str(body.get("name") or ""),
                    author=str(body.get("author") or ""),
                    source=str(body.get("source") or ""),
                    target_version=str(body.get("target_version") or ""),
                    note=str(body.get("note") or ""),
                    activate=bool(body.get("activate", False)),
                    settings=_st(),
                )
            handler._send_json(200, {"result": res, "project": proj.stats()})
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if action == "packs-activate":
        try:
            res = activate_translation_pack(proj, str(body.get("pack_id") or ""), settings=_st())
            handler._send_json(200, {"result": res, "project": proj.stats()})
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if action == "packs-deactivate":
        try:
            res = deactivate_translation_pack(proj, settings=_st(), expected_pack_id=str(body.get("pack_id") or ""))
            handler._send_json(200, {"result": res, "project": proj.stats()})
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if action == "packs-update":
        try:
            pack = update_translation_pack(
                proj,
                str(body.get("pack_id") or ""),
                name=body.get("name") if "name" in body else None,
                author=body.get("author") if "author" in body else None,
                source=body.get("source") if "source" in body else None,
                target_version=body.get("target_version") if "target_version" in body else None,
                note=body.get("note") if "note" in body else None,
            )
            handler._send_json(200, {"pack": pack, "project": proj.stats()})
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if action == "packs-delete":
        try:
            res = delete_translation_pack(proj, str(body.get("pack_id") or ""), settings=_st())
            handler._send_json(200, {"result": res, "project": proj.stats()})
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    return False
