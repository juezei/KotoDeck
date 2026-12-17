"""B3 翻译风格预设与多模型角色分工解析。"""
from __future__ import annotations

STYLE_PRESETS: dict[str, dict[str, str]] = {
    "default": {
        "id": "default",
        "name": "标准自然口语",
        "description": "自然流畅、符合角色语气的通用视觉小说/游戏本地化风格",
        "instruction": "",
    },
    "galgame_daily": {
        "id": "galgame_daily",
        "name": "日常恋爱 / Galgame",
        "description": "口语轻快细腻，保留角色口癖、语气助词与亲疏称谓层次",
        "instruction": (
            "风格预设【日常恋爱 / Galgame】：\n"
            "- 对白自然轻快、贴近日常中文口语，避免书面语和翻译腔；\n"
            "- 准确还原角色口癖、句尾语气词与彼此称谓的亲疏变化；\n"
            "- 心理描写细腻连贯，保留原文的停顿节奏。"
        ),
    },
    "light_novel": {
        "id": "light_novel",
        "name": "日系轻小说",
        "description": "轻小说叙事节奏，流畅通顺，不擅自添加原文没有的人称代词",
        "instruction": (
            "风格预设【日系轻小说】：\n"
            "- 保持轻小说特有的轻盈节奏与吐槽感，旁白与内心独白衔接自然；\n"
            "- 联系上下文正确使用人称代词，不擅自添加原文中没有的代词；\n"
            "- 保留日系敬称与校园/生活语境的自然译法。"
        ),
    },
    "fantasy_rpg": {
        "id": "fantasy_rpg",
        "name": "奇幻 RPG / 史诗",
        "description": "世界观庄重凝练，技能、道具与界面短语简洁有力",
        "instruction": (
            "风格预设【奇幻 RPG / 史诗】：\n"
            "- 旁白与史诗剧情采用凝练、有沉浸感的中文表达；\n"
            "- 技能名、装备名、魔法与界面提示力求简短精准、风格统一；\n"
            "- 严格遵守专有名词与阵营称谓的术语表。"
        ),
    },
    "literal_faithful": {
        "id": "literal_faithful",
        "name": "忠实直译 / 考据",
        "description": "最大程度贴合原句信息与结构，减少意译发挥，便于核对原文",
        "instruction": (
            "风格预设【忠实直译 / 考据】：\n"
            "- 忠实还原原句全部语义、修饰关系与信息点，不擅自删减或脑补发挥；\n"
            "- 在保证中文通顺的前提下尽量贴近原句结构与语气强度。"
        ),
    },
    "adult_explicit": {
        "id": "adult_explicit",
        "name": "成人向直白自然",
        "description": "情感与亲密描写直接自然，避免生硬回避或学术化译词",
        "instruction": (
            "风格预设【成人向直白自然】：\n"
            "- 亲密与情感场景译文直接、自然、贴合人物性格，不刻意含糊或使用生硬医学腔；\n"
            "- 喘息、拟声词与情绪起伏保持中文自然表达。"
        ),
    },
}

VALID_MODEL_ROLES = ("translate", "ui", "summary", "proofread")


def list_style_presets() -> list[dict[str, str]]:
    return [
        {"id": v["id"], "name": v["name"], "description": v["description"]}
        for v in STYLE_PRESETS.values()
    ]


def resolve_style_preset(preset_id: str | None) -> dict[str, str]:
    key = str(preset_id or "default").strip().lower()
    return STYLE_PRESETS.get(key) or STYLE_PRESETS["default"]


def get_style_preset_instruction(cfg: dict | None) -> str:
    if not isinstance(cfg, dict):
        return ""
    key = str(cfg.get("style_preset") or "").strip().lower()
    if not key or key == "default":
        return ""
    return resolve_style_preset(key).get("instruction", "")


def resolve_role_cfg(base_cfg: dict, settings: dict | None, role: str) -> dict:
    """多模型分工解析：按角色（translate/ui/summary/proofread）匹配独立模型配置，未配置时回退主配置。"""
    role_key = str(role or "translate").strip().lower()
    merged = dict(base_cfg or {})

    # 1. 显式传入的 role_cfgs[role] 优先级最高
    explicit_roles = merged.get("role_cfgs")
    if isinstance(explicit_roles, dict) and isinstance(explicit_roles.get(role_key), dict):
        role_override = {k: v for k, v in explicit_roles[role_key].items() if v is not None and v != ""}
        out = {**merged, **role_override}
        out.pop("role_cfgs", None)
        out["model_role"] = role_key
        return out

    # 2. 按 role_profile_ids[role] 在 settings.llm_profiles 中查找
    st = settings or {}
    role_pids = {}
    if isinstance(st.get("role_profile_ids"), dict):
        role_pids.update(st["role_profile_ids"])
    if isinstance(merged.get("role_profile_ids"), dict):
        role_pids.update(merged["role_profile_ids"])

    pid = str(role_pids.get(role_key) or "").strip()
    if pid:
        profiles = st.get("llm_profiles") or []
        prof = next((x for x in profiles if isinstance(x, dict) and x.get("id") == pid), None)
        if prof:
            out = {**merged}
            for k in (
                "protocol", "api_base", "api_key", "model", "temperature",
                "batch_size", "workers", "timeout", "custom_prompt",
                "price_input_per_m", "price_output_per_m", "price_cached_per_m",
            ):
                if prof.get(k) not in (None, ""):
                    out[k] = prof[k]
            out["model_role"] = role_key
            out["role_profile_id"] = pid
            return out

    merged["model_role"] = role_key
    return merged
