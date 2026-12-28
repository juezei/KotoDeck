"""公共工具：原子 JSON、.env 加载、占位符强校验、Google 翻译兜底。"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from core.translation.engine_tokens import KAG_RE, RENPY_RE, ORDERED_TOKEN_RES, validate_kag_scope

APP_VERSION = "0.20.23"
DEFAULT_UPDATE_REPO = "juezei/KotoDeck"
RESOURCE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ROOT_DIR = os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, "frozen", False) else RESOURCE_DIR
_ENV_PROJECTS_DIR = os.environ.get("KOTODECK_PROJECTS_DIR", "").strip()
PROJECTS_DIR = os.path.abspath(_ENV_PROJECTS_DIR) if _ENV_PROJECTS_DIR else os.path.join(ROOT_DIR, "projects")
TOKEN_RE = re.compile(r"\[\[|\{\{|\[[^\[\]]*\]|\{[^{}]*\}")
ENGINE_TOKEN_RES = {
    **ORDERED_TOKEN_RES,
    "renpy": RENPY_RE,
    "rpgmaker": re.compile(r"\\[A-Za-z]+\[[^\]]*\]|\\[.$|!><^\\{}]|%\d+|\[[^\[\]]*\]|\{[^{}]*\}"),
    "tyrano": re.compile(r"\[[^\[\]]+\]|&[A-Za-z_][\w.]*;?|\{[^{}]*\}"),
    "unity": re.compile(r"</?[A-Za-z][^>]*>|\{[^{}]*\}|%\d*\$?[sdif]|\[[^\[\]]*\]"),
}
CJK_RE = re.compile(r"[\u3400-\u9fff]")
KANA_RE = re.compile(r"[\u3040-\u30ff]")
HANGUL_RE = re.compile(r"[\uac00-\ud7af]")
LATIN_PHRASE_RE = re.compile(r"[A-Za-z]{2,}(?:[\s'-]+[A-Za-z]+){2,}")


def detect_source_lang(texts):
    """根据文本样本自动识别主要源语言：ja / ko / en（兼容短句，如 本当に？ / 정말?）。"""
    kana = hangul = latin = 0
    for t in texts or []:
        if not isinstance(t, str):
            continue
        kana += len(KANA_RE.findall(t))
        hangul += len(HANGUL_RE.findall(t))
        latin += len(re.findall(r"[A-Za-z]", t))
    if kana >= 1 and (kana >= latin or (kana >= 2 and kana * 3 >= latin)):
        return "ja"
    if hangul >= 1 and (hangul >= latin or (hangul >= 2 and hangul * 3 >= latin)):
        return "ko"
    return "en"


def get_token_regex(engine=None):
    if not engine:
        return TOKEN_RE
    return ENGINE_TOKEN_RES.get(str(engine).strip().lower(), TOKEN_RE)

def load_json(path, default=None):
    if default is not None and not os.path.exists(path):
        return default
    for attempt in range(5):
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                return json.load(f)
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.02 * (attempt + 1))


def save_json(path, data, indent=2):
    import threading
    import time
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=indent)
    for attempt in range(4):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 3:
                raise
            time.sleep(0.02 * (attempt + 1))


def load_dotenv(path=None):
    env_path = path or os.path.join(ROOT_DIR, ".env")
    if not os.path.exists(env_path):
        return
    with open(env_path, "r", encoding="utf-8-sig") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v


def iter_source_texts(contexts_data, ui_data):
    for scene in contexts_data.get("scenes", []):
        for e in scene.get("entries", []):
            yield e["text"], e
    for item in ui_data.get("items", []):
        yield item["text"], item


def unique_source_texts(contexts_data, ui_data):
    seen = {}
    for src, _ in iter_source_texts(contexts_data, ui_data):
        seen.setdefault(src, None)
    return list(seen)


def tokens(s, engine=None):
    rx = get_token_regex(engine)
    return _tokens(s, rx)


def _tokens(text, rx):
    found = rx.findall(text)
    return found if rx in ORDERED_TOKEN_RES.values() else sorted(found)


def validate(src, dst, engine=None, source_lang="auto"):
    """校验译文是否可安全用于游戏；通过返回 None，否则返回错误原因。"""
    if not isinstance(dst, str) or not dst.strip():
        return "译文为空"
    rx = get_token_regex(engine)
    st, dt = _tokens(src, rx), _tokens(dst, rx)
    if st != dt:
        if rx in ORDERED_TOKEN_RES.values():
            return "占位符/标签不一致：请原样保留全部控制符、参数及顺序"
        return f"占位符/标签不一致：原文 {st}，译文 {dt}"
    rest = rx.sub("", dst)
    if "[" in rest or "{" in rest:
        return "译文含未配对的 [ 或 {（请改用【】）"
    src_plain = rx.sub("", src).strip()
    if rx in ORDERED_TOKEN_RES.values():
        if "[" in src_plain or "{" in src_plain:
            return "原文控制符未闭合"
        if src_plain.count("]") != rest.count("]") or src_plain.count("}") != rest.count("}"):
            return "控制符结束括号不一致"
        if src_plain and not rest.strip():
            return "译文缺少正文"
        if rx is KAG_RE and st:
            error = validate_kag_scope(src, dst, st)
            if error:
                return error
    if not CJK_RE.search(dst) and LATIN_PHRASE_RE.search(src_plain):
        return "译文没有中文（疑似未翻译或模型拒答）"
    if (source_lang == "ja" or (source_lang == "auto" and KANA_RE.search(src_plain))) and len(src_plain) >= 6:
        if dst.strip() == src.strip():
            return "日文原文未翻译（译文与原文完全相同）"
    if (source_lang == "ko" or (source_lang == "auto" and HANGUL_RE.search(src_plain))) and len(src_plain) >= 4:
        if HANGUL_RE.search(rest) and dst.strip() == src.strip():
            return "韩文原文未翻译（译文与原文完全相同）"
    return None


def google_translate(src, target="zh-CN", timeout=15, engine=None, source_lang="auto"):
    """Google 翻译兜底：先保护占位符/标签再翻译，译完精确还原（内置瞬时网络/SSL 断连重试）。"""

    rx = get_token_regex(engine)
    saved = []

    def _mask(m):
        idx = len(saved)
        saved.append(m.group(0))
        return f" __RPT{idx}__ "

    masked = rx.sub(_mask, src)
    sl = (source_lang or "auto").strip().lower()
    if sl not in ("auto", "en", "ja", "ko"):
        sl = "auto"
    params = urllib.parse.urlencode({"client": "gtx", "sl": sl, "tl": target, "dt": "t", "q": masked})
    url = f"https://translate.googleapis.com/translate_a/single?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    data = None
    last_err = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as e:
            if 400 <= getattr(e, "code", 0) < 500 and e.code != 429:
                raise
            last_err = e
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as e:
            last_err = e
        if attempt < 2:
            time.sleep(0.35 * (attempt + 1))
    if data is None:
        raise last_err or RuntimeError("Google 翻译请求失败")
    translated = "".join(seg[0] for seg in (data[0] or []) if seg and seg[0])
    for idx, tok in enumerate(saved):
        translated = re.sub(rf"\s*__RPT{idx}__\s*", lambda _, t=tok: t, translated, count=1)
    return translated.strip() if src == src.strip() else translated
