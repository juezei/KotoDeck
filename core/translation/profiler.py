"""自动抽样角色台词生成语气与称谓卡，写入项目 glossary.json。"""
import json
import re

from core.common import load_json, save_json
from core.library.character_cards import manual_fields
from core.library.project_lifecycle import ProjectConflict
from core.translator import call_llm

PROFILE_PROMPT = """你是视觉小说本地化策划。根据角色的设定备注和抽样英文台词，总结该角色的中文翻译指导。
只输出合法 JSON 对象，不要任何解释：
{"zh": "固定中文译名（若已有给定中文名则原样保留）", "style": "15-35字说明说话语气与性格", "relations": "15-40字说明对主角及他人的称呼方式与人称"}"""


def sample_lines(contexts_data, var_names, max_n=25):
    pool = [e["text"] for sc in contexts_data.get("scenes", []) for e in sc.get("entries", [])
            if e.get("speaker_var") in var_names and len(e.get("text", "")) >= 8]
    if len(pool) <= max_n:
        return pool
    step = len(pool) / max_n
    return [pool[int(i * step)] for i in range(max_n)]


def build_profiles(proj, cfg, force=False, limit=0, samples=25, progress_cb=None):
    glossary = load_json(proj.glossary_path, [])
    contexts_data = load_json(proj.contexts_path, {"scenes": []})
    updated = 0
    for ch in glossary:
        if limit and updated >= limit:
            break
        if not ch.get('var') or (not force and ch.get('style') and ch.get('relations')):
            continue
        protected = manual_fields(ch)
        auto = ch.get('auto_fields') or {}
        targets = [key for key in ('zh', 'style', 'relations') if key not in protected
                   and (not ch.get(key) or (force and key != 'zh' and key in auto))]
        if not targets:
            continue
        lines = sample_lines(contexts_data, {ch['var'], *(ch.get('aliases') or [])}, max_n=samples)
        if len(lines) < 3:
            continue
        payload = {"name": ch.get("name", ""), "existing_zh": ch.get("zh", ""), "note": ch.get("note", ""), "sample_lines": lines}
        msgs = [{"role": "system", "content": PROFILE_PROMPT}, {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]
        from core.translation.prompt_registry import tracked_call
        raw = tracked_call(proj, cfg, msgs, call_llm, "profiles", cfg.get("source_lang") or "auto").strip()
        m = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw)
        if m:
            raw = m.group(1).strip()
        s, e = raw.find("{"), raw.rfind("}")
        res = json.loads(raw[s:e + 1] if s != -1 and e > s else raw)
        changes = {k: res[k].strip() for k in targets if isinstance(res.get(k), str) and res[k].strip()}
        if not changes:
            continue
        with proj.write_scope():
            if load_json(proj.glossary_path, []) != glossary:
                raise ProjectConflict('生成人设期间卡片已修改，请重新核对', 'glossary_changed')
            ch.update(changes)
            ch.setdefault('auto_fields', {}).update(changes)
            save_json(proj.glossary_path, glossary)
        updated += 1
        if progress_cb:
            progress_cb({"updated": updated, "character": ch.get("name")})
    return {"updated": updated, "total": len(glossary)}
