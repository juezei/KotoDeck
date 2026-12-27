"""KAG 文本流的严格解码。保留原换行，去掉文件头 BOM。"""
import codecs
import re

_BOMS = {
    codecs.BOM_UTF8: "utf-8",
    codecs.BOM_UTF16_LE: "utf-16-le",
    codecs.BOM_UTF16_BE: "utf-16-be",
}
_CONTROLS = re.compile(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f\ufffd\ufffe\uffff]")
_KAG = re.compile(r"(?:^|[\r\n])[ \t]*[;*@]\S|\[\w+[^\]\r\n]*\]")
_BOUNDARY = re.compile(r"\[(?:l|p|r|cm|er|ct|s|link|endlink|iscript|endscript)\s*\]", re.IGNORECASE)


class _EmptyScript(ValueError):
    """严格解码成功，但脚本只有空白。"""


def _decode(data: bytes, encoding: str) -> str:
    try:
        text = data.decode(encoding)
    except UnicodeDecodeError as exc:
        raise ValueError(f"脚本无法按 {encoding} 严格解码（字节位置 {exc.start}）") from exc
    if not text.strip():
        raise _EmptyScript("脚本内容为空")
    # CP932 将部分非法单字节映射到私用区，不能将这些字节当作正常文本。
    if _CONTROLS.search(text) or (encoding == "cp932" and re.search(r"[\uf8f0-\uf8f3]", text)):
        raise ValueError(f"按 {encoding} 解码后含异常字符，可能是二进制脚本或编码不符")
    return text


def decode_script(data: bytes, encoding: str = "auto") -> tuple[str, str]:
    """返回正文、实际编码。候选产生不同正文时由用户指定编码。"""
    encoding = encoding.strip().lower().replace("_", "-")
    if encoding not in ("auto", "cp932", *_BOMS.values()):
        raise ValueError(f"不支持的脚本编码：{encoding}")
    if not data:
        raise ValueError("脚本内容为空")
    if data.startswith(b"\xfe\xfe"):
        raise ValueError("暂不支持吉里吉里变换或压缩文本流")
    for bom, detected in _BOMS.items():
        if data.startswith(bom):
            if encoding not in ("auto", detected):
                raise ValueError(f"指定编码 {encoding} 与脚本 BOM（{detected}）不符")
            return _decode(data[len(bom):], detected), detected
    if encoding != "auto":
        return _decode(data, encoding), encoding

    # 无 BOM 的 UTF-16 需有 ASCII 语法标记佐证，避免任意偶数长度数据误判。
    wide = b"\0" in data
    candidates = ("utf-16-le", "utf-16-be") if wide else ("utf-8", "cp932")
    matches = []
    for candidate in candidates:
        try:
            text = _decode(data, candidate)
        except _EmptyScript:
            raise
        except ValueError:
            continue
        if not wide or _KAG.search(text):
            matches.append((text, candidate))
    if not matches:
        raise ValueError("无法识别脚本编码，可能是二进制数据或脚本损坏")
    if len(matches) > 1 and matches[0][0] != matches[1][0]:
        # CP932 可能把紧接正文的 '[' 吞进双字节字符，导致控制标签残缺。
        counts = [sum(1 for _ in _BOUNDARY.finditer(body)) for body, _ in matches]
        if counts[0] != counts[1]:
            return matches[counts.index(max(counts))]
        raise ValueError(f"脚本编码有歧义，请手动选择 {candidates[0]} 或 {candidates[1]}")
    return matches[0]
