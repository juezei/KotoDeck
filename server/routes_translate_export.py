"""导出（补丁 ZIP / Ren'Py tl / .ntpack / MTool / CSV）与词典导入回滚路由辅助（从 routes_translate.py 解耦）。"""
import os

from core.library.dict_import import (
    StalePreviewError,
    apply_dict_import,
    preview_dict_import,
    rollback_dict_import,
)
from core.library.export_counts import export_mtool
from core.packaging import (
    export_ntpack,
    export_renpy_tl,
    export_standalone_patch,
    import_ntpack,
)
from core.qa import export_review_csv, import_review_csv
from server.project_helpers import import_any_dict as _import_any_dict


def handle_project_export_and_dict_post(handler, proj, ad, action: str, body: dict, *, load_settings_fn) -> bool:
    if action == "export-csv":
        out_csv = os.path.join(proj.dir, "review.csv")
        src_j = proj.google_path if body.get("source") == "google" else proj.qa_path
        n = export_review_csv(proj, src_j, out_csv, category=body.get("category") or None)
        handler._send_json(200, {"result": {"csv": out_csv, "rows": n}})
        return True

    if action == "export-patch":
        try:
            res = export_standalone_patch(proj, out_zip=(body.get("out_path") or "").strip() or None)
            handler._send_json(200, {"result": res})
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if action == "export-renpy-tl":
        if (proj.meta.get("engine") or "").strip().lower() != "renpy":
            handler._send_json(400, {"error": "导出 tl/schinese 仅支持 Ren'Py 引擎"})
            return True
        if not proj.load_cache(exclude_sources=("ocr",)):
            handler._send_json(400, {"error": "当前词库为空（0 条译文），请先完成翻译后再导出 tl/schinese"})
            return True
        res = export_renpy_tl(
            proj,
            lang=(body.get("lang") or "schinese").strip(),
            out_dir=(body.get("out_dir") or "").strip() or None,
        )
        handler._send_json(200, {"result": res})
        return True

    if action == "export-ntpack":
        try:
            res = export_ntpack(
                proj,
                out_path=(body.get("out_path") or "").strip() or None,
                allow_empty=False,
            )
            handler._send_json(200, {"result": res})
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if action == "import-ntpack":
        res = import_ntpack(
            proj, (body.get("path") or "").strip(),
            overwrite=body.get("overwrite") is True,
            mode=body.get("mode"),
            confirm_restore=body.get("confirm_restore") is True,
        )
        handler._send_json(200, {"result": res, "project": proj.stats()})
        return True

    if action == "import-csv":
        cp = (body.get("path") or "").strip() or os.path.join(proj.dir, "review.csv")
        if not os.path.exists(cp):
            handler._send_json(400, {"error": f"CSV 不存在：{cp}"})
            return True
        handler._send_json(200, {"result": import_review_csv(proj, cp), "project": proj.stats()})
        return True

    if action == "export-mtool":
        res = export_mtool(
            ad, proj,
            out_path=(body.get("out_path") or "").strip() or None,
            template_path=body.get("template_path") or None,
            include_empty=bool(body.get("include_empty", False)),
        )
        if not isinstance(res, dict) or res.get("skipped") or int(res.get("total") or 0) == 0:
            reason = (res.get("reason") if isinstance(res, dict) else "") or (
                "当前没有可导出的词条（0 条），请先提取并翻译文本，或勾选「包含未翻译原文」"
            )
            handler._send_json(400, {"error": reason})
            return True
        handler._send_json(200, {"result": res})
        return True

    if action == "import-dict-preview":
        sp = (body.get("path") or "").strip()
        try:
            res = preview_dict_import(
                proj, sp,
                mode=(body.get("mode") or "fill_blank").strip(),
                category=(body.get("category") or "").strip(),
                reuse_mtool=body.get('reuse_mtool') is True,
                offset=int(body.get("offset") or 0),
                limit=int(body.get("limit")) if body.get("limit") is not None else 200,
            )
            handler._send_json(200, {"preview": res})
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if action == "import-dict":
        sp = (body.get("path") or "").strip()
        if not sp or not os.path.exists(sp):
            handler._send_json(400, {"error": f"词库文件不存在：{sp}"})
            return True
        mode = (body.get("mode") or "fill_blank").strip()
        if mode in ("names_only", "polish_base"):
            handler._send_json(200, {"result": _import_any_dict(proj, sp, mode=mode), "project": proj.stats()})
            return True
        try:
            res = apply_dict_import(
                proj, sp, mode=mode,
                preview_token=(body.get("preview_token") or "").strip(),
                expected_file_fingerprint=(body.get("file_fingerprint") or "").strip(),
                expected_project_fingerprint=(body.get("project_fingerprint") or "").strip(),
                sync_names=bool(body.get("sync_names", True)),
                create_snapshot=bool(body.get("create_snapshot", True)),
                pack_only=body.get("pack_only") is True,
                reuse_mtool=body.get('reuse_mtool') is True,
            )
            handler._send_json(200, {"result": res, "project": proj.stats()})
        except StalePreviewError as e:
            handler._send_json(409, {
                "error": str(e), "stale": True,
                "change_reasons": e.change_reasons, "preview": e.preview,
            })
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if action == "import-dict-rollback":
        try:
            res = rollback_dict_import(
                proj,
                snapshot_id=(body.get("snapshot_id") or "").strip(),
                snapshot_path=(body.get("snapshot_path") or "").strip(),
                settings=load_settings_fn(),
                preserve_current_locks=bool(body.get("preserve_current_locks", True)),
            )
            handler._send_json(200, {"result": res, "project": proj.stats()})
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    return False
