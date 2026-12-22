"""大模型配置与全局设置路由模块（从 server/app.py 解耦）。"""
from core.llm import (
    PROVIDER_PRESETS,
    list_models as llm_list_models,
    test_connection as llm_test_connection,
)
from server.settings_store import (
    detect_local_llm_services,
    is_masked as _is_masked,
    mask_secret as _mask_secret,
    normalize_profile as _normalize_profile,
    public_settings as _public_settings,
    resolve_secret as _resolve_secret,
)


def handle_llm_get(handler, path, qs, *, load_settings_fn) -> bool:
    if path == "/api/settings":
        handler._send_json(200, {"settings": _public_settings(load_settings_fn())})
        return True
    if path == "/api/llm/detect-local":
        handler._send_json(200, {"services": detect_local_llm_services()})
        return True
    if path == "/api/llm/presets":
        handler._send_json(200, {"presets": PROVIDER_PRESETS})
        return True
    return False


def handle_llm_post(handler, path, body, *, load_settings_fn, save_settings_fn) -> bool:
    if path == "/api/settings":
        handler._send_json(200, {"settings": _public_settings(save_settings_fn(body))})
        return True

    if path == "/api/test-llm":
        st = load_settings_fn()
        cfg = {
            "protocol": body.get("protocol") or st.get("protocol", "openai"),
            "api_base": body.get("api_base") or st["api_base"],
            "api_key": _resolve_secret(body.get("api_key"), st["api_key"]) if "api_key" in body else st["api_key"],
            "model": body.get("model") or st["model"],
            "timeout": int(body.get("timeout") or st.get("timeout") or 60),
        }
        handler._send_json(200, llm_test_connection(cfg))
        return True

    if path == "/api/llm/models":
        st = load_settings_fn()
        cfg = {
            "protocol": body.get("protocol") or st.get("protocol", "openai"),
            "api_base": body.get("api_base") or st["api_base"],
            "api_key": _resolve_secret(body.get("api_key"), st["api_key"]) if "api_key" in body else st["api_key"],
        }
        handler._send_json(200, {"models": llm_list_models(cfg)})
        return True

    if path == "/api/llm/profiles":
        st = load_settings_fn()
        profs = list(st["llm_profiles"])
        act = body.get("action") or "save"
        if act == "activate":
            pid = str(body.get("id") or "")
            if not any(x["id"] == pid for x in profs):
                handler._send_json(400, {"error": "方案不存在"})
                return True
            handler._send_json(200, {"settings": _public_settings(save_settings_fn({"active_profile_id": pid}))})
            return True
        if act == "delete":
            pid = str(body.get("id") or "")
            if len(profs) <= 1:
                handler._send_json(400, {"error": "至少保留一个大模型配置方案"})
                return True
            profs = [x for x in profs if x["id"] != pid]
            new_act = (
                st["active_profile_id"]
                if any(x["id"] == st["active_profile_id"] for x in profs)
                else profs[0]["id"]
            )
            handler._send_json(
                200,
                {"settings": _public_settings(save_settings_fn({"llm_profiles": profs, "active_profile_id": new_act}))},
            )
            return True

        prof = _normalize_profile(body.get("profile") or {})
        idx = next((i for i, x in enumerate(profs) if x["id"] == prof["id"]), -1)
        if idx >= 0:
            if _is_masked(prof["api_key"]):
                prof["api_key"] = profs[idx].get("api_key", "")
            profs[idx] = prof
        else:
            if _is_masked(prof["api_key"]):
                prof["api_key"] = ""
            profs.append(prof)
        patch = {"llm_profiles": profs}
        if body.get("activate"):
            patch["active_profile_id"] = prof["id"]
        saved = save_settings_fn(patch)
        pub_prof = dict(prof, api_key=_mask_secret(prof["api_key"]))
        handler._send_json(200, {"profile": pub_prof, "settings": _public_settings(saved)})
        return True

    return False
