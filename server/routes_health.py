"""C4 游戏健康检查、修复入口与脱敏诊断报告导出路由模块。"""
from core.project import Project
from core.runtime.health_check import (
    export_project_diagnostic_report,
    repair_project_health,
    run_project_health_check,
)


def handle_project_health_get(handler, proj: Project, sub: str, _qs: str, *, load_settings_fn) -> bool:
    if sub == "health":
        st = load_settings_fn()
        report = run_project_health_check(proj, settings=st)
        handler._send_json(200, {"health": report})
        return True
    return False


def handle_project_health_post(
    handler,
    proj: Project,
    action: str,
    body: dict,
    *,
    load_settings_fn,
    save_settings_fn,
) -> bool:
    if action == "health-repair":
        act = str(body.get("action") or "").strip()
        if not act:
            handler._send_json(400, {"error": "缺少修复动作 action"})
            return True
        st = load_settings_fn()
        try:
            res = repair_project_health(
                proj,
                act,
                settings=st,
                save_settings_fn=save_settings_fn,
            )
            handler._send_json(200, {"result": res, "health": res["health"], "project": proj.stats()})
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if action == "health-export":
        st = load_settings_fn()
        out_path = str(body.get("out_path") or "").strip() or None
        res = export_project_diagnostic_report(proj, settings=st, out_zip_path=out_path)
        handler._send_json(200, {"result": res})
        return True

    return False
