"""C4 游戏健康检查安全修复动作与脱敏诊断报告导出。"""
from __future__ import annotations

import json
import os
from typing import Any
import zipfile

from adapters import get_adapter
from core.library.saves import create_backup
from core.runtime.diagnostics import export_sanitized_diagnostic_bundle, redact_sensitive_text


def repair_project_health(
    proj,
    action: str,
    *,
    settings: dict | None = None,
    save_settings_fn=None,
    vault_dir: str = "",
) -> dict[str, Any]:
    """执行单项健康检查的安全修复动作，返回执行结果与最新体检报告。"""
    from core.runtime.health_check import _find_exe_in_dir, _find_residue_files, run_project_health_check

    act = str(action or "").strip().lower()
    st = dict(settings or {})
    vdir = vault_dir or str(st.get("save_backup_dir") or "")
    gdir = str(proj.meta.get("game_dir") or "").strip()
    ad = get_adapter(proj.meta.get("engine", "renpy"))

    if act == "normalize_game_dir":
        from core.identity import compute_content_signature_from_dir, compute_hard_fingerprint
        from core.library.import_hygiene import find_best_game_exe
        from core.library.path_normalizer import normalize_game_root_dir

        if not gdir or not os.path.isdir(gdir):
            raise ValueError("当前游戏目录不存在，无法执行根目录归位")
        norm_root = normalize_game_root_dir(gdir, ad.name)
        if norm_root == os.path.abspath(gdir):
            raise ValueError("当前游戏目录已是规范根目录，无需归位")
        best_exe = find_best_game_exe(norm_root, ad.name) or _find_exe_in_dir(norm_root)
        insts = proj.get_installations()
        old_key = os.path.normcase(os.path.abspath(gdir))
        active_id = str(proj.meta.get("active_installation_id") or "")
        for it in insts:
            it_dir = str(it.get("game_dir") or "")
            if it.get("id") == active_id or (it_dir and os.path.normcase(os.path.abspath(it_dir)) == old_key):
                it["game_dir"] = norm_root
                if best_exe:
                    it["exe_path"] = best_exe
        upd: dict[str, Any] = {"game_dir": norm_root, "installations": insts}
        if best_exe:
            upd["exe_path"] = best_exe
        fp = compute_hard_fingerprint(norm_root, ad.name)
        if fp:
            upd["fingerprint"] = fp
        csig = compute_content_signature_from_dir(norm_root, ad.name)
        if csig:
            upd["content_sig"] = csig
        proj.save_meta(**upd)
        msg = f"已将游戏目录归位至根目录：{os.path.basename(norm_root)}"
    elif act == "redetect_exe":
        found = _find_exe_in_dir(gdir)
        if not found:
            raise ValueError("未在游戏目录中探测到有效的 .exe 主程序")
        proj.save_meta(exe_path=found)
        msg = f"已重新绑定主程序：{os.path.basename(found)}"
    elif act == "sync_versions":
        insts = proj.get_installations()
        valid = next((x for x in insts if os.path.isdir(str(x.get("game_dir") or ""))), None)
        if not valid:
            raise ValueError("所有已登记版本目录均不可用，请手动重绑游戏目录")
        proj.activate_installation(valid["id"])
        msg = f"已切换至有效版本：{valid.get('label') or valid['id']}"
    elif act == "remount":
        if ad.name == "generic":
            raise ValueError("通用模式无需挂载补丁")
        kw = {"capture_missed": bool(st.get("capture_missed", True))}
        if ad.name == "renpy":
            kw["auto_font"] = bool(st.get("auto_font", True))
        ad.install_hook(proj, gdir, **kw)
        msg = "已重新生成并挂载汉化补丁"
    elif act == "clean_residue":
        try:
            if ad.name != "generic" and gdir and os.path.isdir(gdir):
                ad.uninstall_hook(proj, gdir)
        except Exception:
            pass
        removed = []
        for rel in _find_residue_files(gdir):
            fp = os.path.join(gdir, rel)
            try:
                os.remove(fp)
                removed.append(rel)
            except OSError:
                pass
        proj.save_meta(hook_installed=False)
        msg = f"已清理 {len(removed)} 个残留文件并同步卸载状态"
    elif act == "enable_auto_font":
        st["auto_font"] = True
        if callable(save_settings_fn):
            save_settings_fn({"auto_font": True})
        msg = "已开启 Ren'Py 自动中文字体"
    elif act == "backup_now":
        bk = create_backup(proj, vdir, note="健康检查一键备份", auto=False)
        msg = f"已创建存档快照：{bk['id']}"
    else:
        raise ValueError(f"不支持自动执行的修复动作：{action}")

    health = run_project_health_check(proj, settings=st, vault_dir=vdir)
    return {"ok": True, "action": act, "message": msg, "health": health}


def export_project_diagnostic_report(
    proj,
    *,
    settings: dict | None = None,
    vault_dir: str = "",
    out_zip_path: str | None = None,
    projects_dir: str | None = None,
) -> dict[str, Any]:
    """导出脱敏诊断报告 ZIP，并附带当前游戏的脱敏健康检查报告（零密钥、零用户名路径、零游戏正文）。"""
    from core.runtime.health_check import run_project_health_check

    st = settings or {}
    vdir = vault_dir or str(st.get("save_backup_dir") or "")
    health = run_project_health_check(proj, settings=st, vault_dir=vdir)
    bundle = export_sanitized_diagnostic_bundle(
        out_zip_path=out_zip_path,
        projects_dir=projects_dir,
        vault_dir=vdir or None,
        settings_data=st,
    )
    sanitized_health = {
        "project_id": health["project_id"],
        "engine": health["engine"],
        "checked_at": health["checked_at"],
        "overall": health["overall"],
        "score": health["score"],
        "counts": health["counts"],
        "checks": [
            {
                "key": c["key"],
                "title": c["title"],
                "status": c["status"],
                "summary": redact_sensitive_text(c["summary"]),
                "detail": redact_sensitive_text(c["detail"]),
            }
            for c in health["checks"]
        ],
    }
    with zipfile.ZipFile(bundle["zip_path"], "a", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "project_health.json",
            json.dumps(sanitized_health, ensure_ascii=False, indent=2).encode("utf-8"),
        )
    bundle["zip_size"] = os.path.getsize(bundle["zip_path"])
    bundle["health_overall"] = health["overall"]
    return bundle
