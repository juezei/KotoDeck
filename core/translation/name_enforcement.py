"""B0 译前锁名注入与译后人名一致性校验（防止静默改名、同形普通词误伤与强塞说话人名）。"""
import re

from core.common import get_token_regex

CJK_OR_KANA_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")

NAME_LOCK_PROMPT_RULE = (
    "\n\n【习惯译名强制约束】\n"
    "1. locked_names 中的人名、简称、昵称和敬称由玩家确认，具有最高优先级，必须严格使用指定中文译名，不得自行改写为更常见的汉字或音译。\n"
    "2. 全名、简称、昵称和敬称各自对应，切勿把昵称或敬称统一替换成全名。\n"
    "3. 仅在原文明确提及该人名或姓名栏本身时使用对应译名，绝对不要把说话人（speaker）的名字塞进原文未提名的对白中。\n"
    "4. 若某名字与普通词语同形，请结合语境判断，不要机械替换普通词语。"
)


def _compile_name_pattern(src: str):
    lit = re.escape(src)
    if CJK_OR_KANA_RE.search(src):
        return re.compile(lit)
    return re.compile(r"\b" + lit + r"\b", re.I)


def _strip_tokens(text: str, engine=None) -> str:
    return get_token_regex(engine).sub(" ", text or "")


def _is_masked_by_common_word(plain_src: str, span_start: int, span_end: int, avoid_words: list[str]) -> bool:
    """检查当前命中区间是否落入用户标记的同形普通词上下文中（如「太陽の光」「光る」）。"""
    for w in avoid_words or []:
        if not w:
            continue
        idx = plain_src.find(w)
        while idx != -1:
            if idx <= span_start and span_end <= idx + len(w):
                return True
            idx = plain_src.find(w, idx + 1)
    return False


def find_mentioned_locks(src: str, name_locks: list[dict], *, engine=None) -> list[dict]:
    """按最长匹配优先找出原文中明确提及的锁定人名（排除已被长称呼覆盖的子串与同形普通词）。"""
    active = [r for r in (name_locks or []) if r.get("locked", True) and r.get("src") and r.get("dst")]
    if not active or not isinstance(src, str) or not src.strip():
        return []

    plain = _strip_tokens(src, engine=engine)
    stripped = plain.strip()

    # 1. 独立姓名栏精确命中：直接返回对应锁名
    for lk in sorted(active, key=lambda x: -len(x["src"])):
        if stripped == lk["src"]:
            return [lk]

    # 2. 句中按长度降序扫描并记录已占用字符区间，避免「美咲さん」再重复匹配「美咲」
    occupied: list[tuple[int, int]] = []
    matched: list[dict] = []
    seen_src: set[str] = set()

    for lk in sorted(active, key=lambda x: -len(x["src"])):
        s_name = lk["src"]
        if s_name in seen_src:
            continue
        rx = _compile_name_pattern(s_name)
        avoid = lk.get("avoid_common_words") or []
        hit_any = False
        for m in rx.finditer(plain):
            a, b = m.span()
            if any(not (b <= oa or a >= ob) for oa, ob in occupied):
                continue
            if _is_masked_by_common_word(plain, a, b, avoid):
                continue
            occupied.append((a, b))
            hit_any = True
        if hit_any:
            seen_src.add(s_name)
            matched.append(lk)
    return matched


def build_locked_name_hints(entries: list[dict], name_locks: list[dict], *, engine=None) -> dict[str, str]:
    """为当前翻译批次生成精准的固定译名映射（涵盖说话人、文本提及人名、昵称与敬称）。"""
    active = [r for r in (name_locks or []) if r.get("locked", True) and r.get("src") and r.get("dst")]
    if not active:
        return {}
    by_src = {r["src"]: r for r in active}
    out: dict[str, str] = {}

    for e in entries or []:
        if not isinstance(e, dict):
            continue
        spk = (e.get("speaker") or "").strip()
        if spk and spk in by_src:
            out[spk] = by_src[spk]["dst"]
        txt = e.get("text") or e.get("src") or ""
        for lk in find_mentioned_locks(txt, active, engine=engine):
            out[lk["src"]] = lk["dst"]
    return out


def check_locked_names_in_line(
    src: str,
    dst: str,
    name_locks: list[dict],
    *,
    engine=None,
    speaker: str = "",
) -> list[dict]:
    """译后校验姓名栏与对白/旁白/选项中明确提及的锁定人名，冲突时返回结构化明细。"""
    if not isinstance(src, str) or not isinstance(dst, str):
        return []
    mentioned = find_mentioned_locks(src, name_locks, engine=engine)
    if not mentioned:
        return []

    conflicts = []
    for lk in mentioned:
        expected = lk["dst"]
        if expected in dst:
            continue
        # 若该条标记了 ambiguous_word 且未配置 avoid_common_words，仅在独立姓名栏严格强制
        if lk.get("ambiguous_word") and not lk.get("avoid_common_words") and src.strip() != lk["src"]:
            continue
        conflicts.append({
            "src": src,
            "src_name": lk["src"],
            "expected": expected,
            "actual": dst,
            "kind": lk.get("kind", "full_name"),
            "speaker": speaker or "",
            "reason": f"人名译名冲突：原文提及「{lk['src']}」，应译为已确认的「{expected}」，实际译文为「{dst}」",
        })
    return conflicts


def format_name_conflict_feedback(conflicts: list[dict]) -> str:
    """将人名冲突列表格式化为发给模型的定向重试纠错指令。"""
    if not conflicts:
        return ""
    parts = [
        f"原文「{c['src_name']}」必须译为玩家确认的「{c['expected']}」"
        for c in conflicts
    ]
    return "人名译名不符合已确认锁定：" + "；".join(parts) + "。请仅修正人名并自然重译本句，保留所有控制符。"
