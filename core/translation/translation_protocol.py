"""翻译协议层：提示词构建、JSON/XML 输出解析、风控拒答检测、角色/术语提示与失败根因分类。"""
import json
import re
import urllib.error

from core.llm import NonRetryableHTTP

LANG_LABELS = {"en": "英文", "ja": "日文", "ko": "韩文", "auto": "外文"}

SAKURA_SYSTEM_PROMPT = """你是一个轻小说/视觉小说翻译模型，可以流畅通顺地以日本轻小说的风格将日文翻译成简体中文，并联系上下文正确使用人称代词，不擅自添加原文中没有的代词。
严格要求：
1. 严格保留所有方括号变量、花括号标签与游戏控制符（如 [mc]、{i}、\\C[2]、\\N[1]、__DNT0__），不得改动或删除。
2. 遵循输入中给出的 characters 人设与 terms 术语表。
3. 若句子涉及密码（password/passcode/code/PIN）、输入口令、作弊码或解谜答案，必须保留原文字母/数字（或括号双注，如「阿梅利亚（Amelia）」），避免玩家输入失败。
4. 只输出 JSON 数组：[{"id": "1", "dst": "译文"}, ...]，不要输出任何解释。"""

SYSTEM_PROMPT = """你是专业的成人向视觉小说/游戏本地化译者，把英文文本翻译成自然、口语化、符合人物语气的简体中文。
输入 JSON 字段说明：
- characters：出场角色、固定中文名、语气风格与称谓，人名和称呼必须严格遵循；terms：固定术语译名。
- previous_lines / next_lines：前文与后文预览，仅供理解语境与衔接，不要翻译。
- lines：按剧情顺序排列的台词。带 "id" 的是需要你翻译的；带 "dst" 的已有译文仅作参考；带 "old_dst" 的是待修正/润色的旧译文。
- 若条目带 "last_error"，说明上次译文存在问题，请按提示修正。
严格要求：
1. 方括号变量与花括号标签必须逐字原样保留，数量一致，不得翻译或改动，例如 [mc]、{i}、{/i}、{size=+10}。
2. 译文中不得出现其他半角 [ ] { }；需要括号时用【】或（）。
3. 保留原文的换行；省略号用“……”，破折号用“——”。
4. 若句子涉及密码（password/passcode/code/PIN）、输入口令、作弊码或人名/单词解谜答案，必须保留英文原文或加括号双注（如「阿梅利亚（Amelia）」），避免玩家输入密码失败。
5. 只输出 JSON 数组，不要任何解释：[{"id": "1", "dst": "译文"}, ...]，每个需要翻译的 id 都必须出现。"""

XML_FALLBACK_INSTRUCTION = (
    "\n\n【输出格式兜底协议】上一次 JSON 解析失败。本次请严格改用 XML 标签逐条输出，"
    "每行一条：<t id=\"1\">译文内容</t>，不要输出任何 Markdown 代码块或多余说明。"
)

REFUSAL_RE = re.compile(
    r"(?i)(?:i\s+(?:cannot|can't|am unable to|apologize|won't)\s+(?:translate|assist|fulfill|provide|generate)"
    r"|as an ai|explicit content|sexually explicit|violates?\s+(?:my|our)\s+(?:policy|guidelines)"
    r"|抱歉[，,]?\s*我无法|我不能(?:翻译|提供|生成)|无法满足.*请求|违反.*(?:安全|政策|准则))"
)
XML_TAG_ITEM_RE = re.compile(r'<t\s+id\s*=\s*["\']?([^"\'>\s]+)["\']?\s*>([\s\S]*?)</t>', re.I)
JSON_OBJ_FALLBACK_RE = re.compile(r'\{\s*"id"\s*:\s*"([^"]+)"\s*,\s*"dst"\s*:\s*"((?:\\.|[^"\\])*)"\s*\}')


def is_refusal_text(text) -> bool:
    return isinstance(text, str) and bool(REFUSAL_RE.search(text))


def build_system_prompt(cfg, source_lang="en", *, has_locked_names: bool = False) -> str:
    preset = (cfg.get("prompt_preset") or "").strip().lower()
    model_low = (cfg.get("model") or "").strip().lower()
    if preset == "sakura" or "sakura" in model_low:
        base = SAKURA_SYSTEM_PROMPT
    else:
        lang_zh = LANG_LABELS.get((source_lang or "en").lower(), "外文")
        base = SYSTEM_PROMPT.replace("把英文文本翻译成", f"把{lang_zh}文本翻译成")
    if (cfg.get("output_format") or "").strip().lower() == "xml_tag":
        base = re.sub(
            r"4\. 只输出 JSON 数组.*$",
            '4. 只按以下标签格式逐条输出，不要任何解释：<t id="1">译文</t>（每个需要翻译的 id 都必须出现）。',
            base,
            flags=re.M,
        )
    from core.translation.quality_presets import get_style_preset_instruction
    style_inst = get_style_preset_instruction(cfg)
    if style_inst:
        base += f"\n\n{style_inst}"
    if has_locked_names:
        from core.translation.name_enforcement import NAME_LOCK_PROMPT_RULE
        base += NAME_LOCK_PROMPT_RULE
    extra = (cfg.get("custom_prompt") or "").strip()
    return f"{base}\n\n补充风格要求：\n{extra}" if extra else base


def parse_json_array(raw_text) -> dict:
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("模型空返（可能触发风控）")
    if is_refusal_text(text) and "<t " not in text and '"dst"' not in text:
        raise ValueError("模型触发风控拒答")
    # 1. 优先支持 <t id="N">译文</t> 高容错标签协议（完全免疫未转义引号与换行）
    xml_hits = XML_TAG_ITEM_RE.findall(text)
    if xml_hits:
        return {str(k).strip(): v.strip() for k, v in xml_hits}
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if m:
        text = m.group(1).strip()
    s, e = text.find("["), text.rfind("]")
    cand = text[s:e + 1] if (s != -1 and e > s) else text
    try:
        arr = json.loads(cand)
        return {str(x["id"]): x["dst"] for x in (arr if isinstance(arr, list) else [])
                if isinstance(x, dict) and "id" in x and isinstance(x.get("dst"), str)}
    except Exception:
        # 2. JSON 截断或引号损坏时的逐对象正则抢救
        rescued = {}
        for oid, raw_dst in JSON_OBJ_FALLBACK_RE.findall(text):
            try:
                rescued[str(oid)] = json.loads(f'"{raw_dst}"')
            except Exception:
                rescued[str(oid)] = raw_dst.replace('\\n', '\n').replace('\\"', '"')
        if rescued:
            return rescued
        raise


def classify_translation_failure(exc=None, raw_out="", got=None, has_refusal=False, has_token_err=False) -> str:
    """对批量翻译失败根因进行分类，指导差异化重试与策略切换。"""
    if isinstance(exc, NonRetryableHTTP):
        return "auth"
    if exc is not None:
        msg = str(exc).lower()
        if isinstance(exc, (ValueError, json.JSONDecodeError)) or "json" in msg:
            return "format_error"
        if "429" in msg or "rate limit" in msg or "too many requests" in msg:
            return "rate_limit"
        if isinstance(exc, (TimeoutError, urllib.error.URLError)) or "timeout" in msg or "timed out" in msg or "connection" in msg:
            return "timeout_net"
        return "request_error"
    if has_refusal:
        return "refusal"
    if raw_out and not got:
        return "format_error"
    if has_token_err:
        return "token_error"
    return "missing_id"


def _hint_pattern(text, flags=0):
    # Japanese particles and honorifics attach directly to the preceding name.
    literal = re.escape(text)
    if re.search(r"[ぁ-ヿ㐀-鿿]", text):
        return re.compile(literal, flags)
    return re.compile(r"\b" + literal + r"\b", flags)


class Hints:
    """角色人设卡与术语表匹配索引，用于按当前批次上下文精准注入提示词。"""

    def __init__(self, glossary, terms):
        self.chars = []
        for ch in glossary:
            name = ch.get("name", "")
            nre = _hint_pattern(name) if name else None
            vns = [v for v in [ch.get("var", "")] + ch.get("aliases", []) if v]
            vre = re.compile(r"\[(?:" + "|".join(map(re.escape, vns)) + r")[!\]]") if vns else None
            self.chars.append((ch, nre, set(vns), vre))
        self.terms = [(en, zh, _hint_pattern(en, re.I)) for en, zh in terms.items() if en]

    def build(self, entries):
        spks = {e.get("speaker") for e in entries}
        svs = {e.get("speaker_var") for e in entries}
        blob = "\n".join(e["text"] for e in entries)
        chars = []
        for ch, nre, vns, vre in self.chars:
            if ch.get("name") in spks or (vns & svs) or (nre and nre.search(blob)) or (vre and vre.search(blob)):
                desc = ch.get("name", "") + (f" → {ch['zh']}" if ch.get("zh") else "")
                ex = []
                if ch.get("tone"):
                    ex.append(f"语气:{ch['tone']}")
                if ch.get("pronoun"):
                    ex.append(f"自称:{ch['pronoun']}")
                if ch.get("catchphrase"):
                    ex.append(f"口癖:{ch['catchphrase']}")
                ex.extend(x for x in (ch.get("style"), ch.get("relations"), ch.get("note")) if x)
                if ex:
                    desc += "（" + "；".join(ex) + "）"
                chars.append(desc)
        return chars, {en: zh for en, zh, rx in self.terms if rx.search(blob)}
