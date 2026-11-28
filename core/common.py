"""公共工具：原子 JSON、.env 加载、占位符强校验、Google 翻译兜底。"""
import json
import os
import re
import urllib.parse
import urllib.request

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECTS_DIR = os.path.join(ROOT_DIR, "projects")

TOKEN_RE = re.compile(r"\[\[|\{\{|\[[^\[\]]*\]|\{[^{}]*\}")
CJK_RE = re.compile(r"[\u3400-\u9fff]")
LATIN_PHRASE_RE = re.compile(r"[A-Za-z]{2,}(?:[\s'-]+[A-Za-z]+){2,}")


def load_json(path, default=None):
    if default is not None and not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def save_json(path, data, indent=2):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=indent)
    os.replace(tmp, path)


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


def tokens(s):
    return sorted(TOKEN_RE.findall(s))


def validate(src, dst):
    """校验译文是否可安全用于游戏；通过返回 None，否则返回错误原因。"""
    if not isinstance(dst, str) or not dst.strip():
        return "译文为空"
    st, dt = tokens(src), tokens(dst)
    if st != dt:
        return f"占位符/标签不一致：原文 {st}，译文 {dt}"
    rest = TOKEN_RE.sub("", dst)
    if "[" in rest or "{" in rest:
        return "译文含未配对的 [ 或 {（请改用【】）"
    if not CJK_RE.search(dst) and LATIN_PHRASE_RE.search(TOKEN_RE.sub("", src)):
        return "译文没有中文（疑似未翻译或模型拒答）"
    return None


def google_translate(src, target="zh-CN", timeout=15):
    """Google 翻译兜底：先保护占位符/标签再翻译，译完精确还原。"""
    saved = []

    def _mask(m):
        idx = len(saved)
        saved.append(m.group(0))
        return f" __RPT{idx}__ "

    masked = TOKEN_RE.sub(_mask, src)
    params = urllib.parse.urlencode({"client": "gtx", "sl": "en", "tl": target, "dt": "t", "q": masked})
    url = f"https://translate.googleapis.com/translate_a/single?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    translated = "".join(seg[0] for seg in (data[0] or []) if seg and seg[0])
    for idx, tok in enumerate(saved):
        translated = re.sub(rf"\s*__RPT{idx}__\s*", lambda _, t=tok: t, translated, count=1)
    return translated.strip() if src == src.strip() else translated
