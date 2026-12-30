"""服务端配置存储与密钥脱敏模块（从 server/app.py 解耦）。"""
import os
import threading
import uuid
from contextlib import contextmanager

from core.common import DEFAULT_UPDATE_REPO, load_dotenv, load_json, save_json
from core.storage_paths import get_saves_dir, get_settings_path

SETTINGS_PATH = get_settings_path()
_SETTINGS_WRITE_LOCK = threading.RLock()


def mask_secret(val) -> str:
    s = str(val or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "****"
    return f"{s[:3]}****{s[-4:]}"


def is_masked(val) -> bool:
    return isinstance(val, str) and "****" in val


def public_settings(st: dict) -> dict:
    pub = dict(st)
    pub["default_save_backup_dir"] = os.path.abspath(get_saves_dir())
    pub["api_key"] = mask_secret(st.get("api_key", ""))
    pub["webdav_pass"] = mask_secret(st.get("webdav_pass", ""))
    pub['steamgriddb_api_key'] = '****' if st.get('steamgriddb_api_key') else ''
    profs = []
    for p in st.get("llm_profiles") or []:
        cp = dict(p)
        cp["api_key"] = mask_secret(p.get("api_key", ""))
        profs.append(cp)
    pub["llm_profiles"] = profs
    return pub


def resolve_secret(val, fallback):
    if val is None or is_masked(val):
        return fallback
    return val


def normalize_profile(p: dict) -> dict:
    return {
        "id": str(p.get("id") or uuid.uuid4().hex[:8]),
        "name": (p.get("name") or "默认接口").strip(),
        "protocol": (p.get("protocol") or "openai").strip().lower(),
        "api_base": (p.get("api_base") or "https://api.openai.com/v1").strip(),
        "api_key": (p.get("api_key") or "").strip(),
        "model": (p.get("model") or "gpt-4o-mini").strip(),
        "temperature": float(p.get("temperature") if p.get("temperature") is not None else 0.3),
        "batch_size": max(1, int(p.get("batch_size") or 30)),
        "workers": max(1, int(p.get("workers") or 4)),
        "timeout": max(10, int(p.get("timeout") or 90)),
        "custom_prompt": str(p.get("custom_prompt") or ""),
        "price_input_per_m": float(p["price_input_per_m"]) if p.get("price_input_per_m") not in (None, "") else None,
        "price_output_per_m": float(p["price_output_per_m"]) if p.get("price_output_per_m") not in (None, "") else None,
        "price_cached_per_m": float(p["price_cached_per_m"]) if p.get("price_cached_per_m") not in (None, "") else None,
    }


def load_settings(settings_path: str = None) -> dict:
    path = settings_path or SETTINGS_PATH
    load_dotenv()
    s = load_json(path, {})
    base_api = s.get("api_base") or os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    base_key = s.get("api_key") or os.getenv("OPENAI_API_KEY", "")
    base_model = s.get("model") or os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    raw_profiles = s.get("llm_profiles")
    if isinstance(raw_profiles, list) and raw_profiles:
        profiles = [normalize_profile(x) for x in raw_profiles if isinstance(x, dict)]
    else:
        profiles = [normalize_profile({
            "id": "default",
            "name": "默认大模型接口",
            "protocol": s.get("protocol", "openai"),
            "api_base": base_api,
            "api_key": base_key,
            "model": base_model,
            "temperature": s.get("temperature", 0.3),
            "batch_size": s.get("batch_size", 30),
            "workers": s.get("workers", 4),
            "timeout": s.get("timeout", 90),
            "custom_prompt": s.get("custom_prompt", ""),
        })]
    active_id = s.get("active_profile_id") or profiles[0]["id"]
    active = next((x for x in profiles if x["id"] == active_id), profiles[0])
    active_id = active["id"]
    return {
        "engine": s.get("engine", "llm"),
        "protocol": active["protocol"],
        "api_base": active["api_base"],
        "api_key": active["api_key"],
        "model": active["model"],
        "temperature": active["temperature"],
        "batch_size": active["batch_size"],
        "workers": active["workers"],
        "timeout": active["timeout"],
        "custom_prompt": active["custom_prompt"],
        "price_input_per_m": active.get("price_input_per_m"),
        "price_output_per_m": active.get("price_output_per_m"),
        "price_cached_per_m": active.get("price_cached_per_m"),
        "budget_limit_cny": max(0.0, float(s.get("budget_limit_cny") or 0.0)),
        "model_pricing": dict(s.get("model_pricing")) if isinstance(s.get("model_pricing"), dict) else {},
        "style_preset": str(s.get("style_preset") or "default"),
        "role_profile_ids": dict(s.get("role_profile_ids")) if isinstance(s.get("role_profile_ids"), dict) else {},
        "llm_profiles": profiles,
        "active_profile_id": active_id,
        "auto_font": bool(s.get("auto_font", True)),
        "auto_mount_on_launch": bool(s.get("auto_mount_on_launch", True)),
        "capture_missed": bool(s.get("capture_missed", True)),
        "font_family": s.get("font_family") or "Microsoft YaHei",
        "font_size": int(s.get("font_size") or 0),
        "last_project_id": s.get("last_project_id") or "",
        "save_backup_dir": s.get("save_backup_dir") or "",
        "auto_backup_on_launch": bool(s.get("auto_backup_on_launch", False)),
        "cloud_provider": s.get("cloud_provider") or "webdav",
        "webdav_url": s.get("webdav_url") or "",
        "webdav_user": s.get("webdav_user") or "",
        "webdav_pass": s.get("webdav_pass") or "",
        "steamgriddb_api_key": str(s.get('steamgriddb_api_key') or '').strip(),
        "webdav_dir": s.get("webdav_dir") or "NextTrans_Saves",
        "update_source": s.get("update_source") or "github",
        "update_repo": s.get("update_repo") or DEFAULT_UPDATE_REPO,
        "context_mode": s.get("context_mode") if s.get("context_mode") in ("window", "hybrid", "multi_turn") else "window",
        "fallback_profile_id": s.get("fallback_profile_id") or "",
        "minimize_to_tray": bool(s.get("minimize_to_tray", True)),
        "hotkey_ocr": str(s.get("hotkey_ocr") if s.get("hotkey_ocr") is not None else "Alt+Q"),
        "title_display_mode": (
            s.get("title_display_mode")
            if s.get("title_display_mode") in ("zh_primary", "zh_only", "orig_primary", "orig_only")
            else "zh_primary"
        ),
        "ui_language": (
            s.get("ui_language")
            if s.get("ui_language") in ("auto", "zh-CN", "en")
            else "auto"
        ),
        "auto_translate_titles": bool(s.get("auto_translate_titles", False)),
        "update_manifest_url": s.get("update_manifest_url") or "",
        "update_channel": s.get("update_channel") or "stable",
        "auto_check_update": bool(s.get("auto_check_update", True)),
        "update_proxy_prefix": s.get("update_proxy_prefix") or "",
    }


def save_settings(patch: dict, settings_path: str = None) -> dict:
    path = settings_path or SETTINGS_PATH
    with _SETTINGS_WRITE_LOCK:
        return _save_settings(patch, path)


@contextmanager
def guard_save_backup_dir(load_settings_fn):
    """Keep the configured backup directory stable during project deletion."""
    with _SETTINGS_WRITE_LOCK:
        yield load_settings_fn().get("save_backup_dir")


def forget_last_project(project_id, settings_path, *, check_path, write_json):
    with _SETTINGS_WRITE_LOCK:
        path = check_path(settings_path)
        settings = load_json(path, {})
        if isinstance(settings, dict) and os.path.normcase(str(settings.get("last_project_id") or "")) == os.path.normcase(project_id):
            del settings["last_project_id"]
            write_json(path, settings)


def _save_settings(patch, path):
    cur = load_settings(path)
    old_prof_keys = {p["id"]: p.get("api_key", "") for p in cur.get("llm_profiles") or []}
    keys = (
        "engine", "protocol", "api_base", "api_key", "model",
        "temperature", "batch_size", "workers", "timeout", "custom_prompt",
        "llm_profiles", "active_profile_id",
        "auto_font", "auto_mount_on_launch", "capture_missed",
        "font_family", "font_size", "last_project_id",
        "save_backup_dir", "auto_backup_on_launch",
        "context_mode", "fallback_profile_id", "minimize_to_tray", "hotkey_ocr",
        "title_display_mode", "ui_language", "auto_translate_titles",
        "cloud_provider", "webdav_url", "webdav_user", "webdav_pass", "webdav_dir",
        "steamgriddb_api_key",
        "update_source", "update_repo", "update_manifest_url",
        "update_channel", "auto_check_update", "update_proxy_prefix",
    )
    for k in keys:
        if k in patch and patch[k] is not None:
            if k in ("api_key", "webdav_pass", "steamgriddb_api_key") and is_masked(patch[k]):
                continue
            if k == 'steamgriddb_api_key':
                value = str(patch[k]).strip()
                if len(value) > 256 or any(ch.isspace() or not ch.isascii() or not ch.isprintable() for ch in value):
                    raise ValueError('SteamGridDB API Key 格式无效')
                cur[k] = value
                continue
            if k == "llm_profiles" and isinstance(patch[k], list):
                merged_profs = []
                for item in patch[k]:
                    if not isinstance(item, dict):
                        continue
                    np = normalize_profile(item)
                    if is_masked(np["api_key"]):
                        np["api_key"] = old_prof_keys.get(np["id"], "")
                    merged_profs.append(np)
                if merged_profs:
                    cur[k] = merged_profs
                continue
            cur[k] = patch[k]
    if "llm_profiles" not in patch and any(
        k in patch for k in ("protocol", "api_base", "api_key", "model", "temperature", "batch_size", "workers", "timeout", "custom_prompt")
    ):
        for p in cur["llm_profiles"]:
            if p["id"] == cur["active_profile_id"]:
                for k in ("protocol", "api_base", "api_key", "model", "temperature", "batch_size", "workers", "timeout", "custom_prompt"):
                    if k in patch and patch[k] is not None:
                        if k == "api_key" and is_masked(patch[k]):
                            continue
                        p[k] = patch[k]
                break
    save_json(path, cur)
    return load_settings(path)


def detect_local_llm_services(timeout: float = 1.0) -> list[dict]:
    """自动探测本机运行中的 Ollama / LM Studio / Sakura (llama.cpp) 本地推理服务。"""
    import json
    import urllib.request

    found = []
    # 1) Ollama (默认端口 11434)
    try:
        req = urllib.request.Request("http://127.0.0.1:11434/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            models = [m.get("name") for m in (data.get("models") or []) if isinstance(m, dict) and m.get("name")]
            found.append({
                "name": "本机 Ollama",
                "protocol": "ollama",
                "api_base": "http://127.0.0.1:11434",
                "models": models,
                "default_model": models[0] if models else "qwen2.5:7b",
            })
    except Exception:
        pass

    # 2) LM Studio / Sakura / llama.cpp OpenAI 兼容端口
    for label, base in (("本机 LM Studio", "http://127.0.0.1:1234/v1"), ("本机 Sakura / llama.cpp", "http://127.0.0.1:8080/v1")):
        try:
            req = urllib.request.Request(f"{base}/models", method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
                models = [m.get("id") for m in (data.get("data") or []) if isinstance(m, dict) and m.get("id")]
                found.append({
                    "name": label,
                    "protocol": "openai",
                    "api_base": base,
                    "models": models,
                    "default_model": models[0] if models else "sakura-14b-qwen2.5-v1.0",
                })
        except Exception:
            pass
    return found
