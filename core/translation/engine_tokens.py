"""KAG 与 Wolf 的完整控制符和结构约束。正则无捕获组，供 findall/sub 共用。"""
import re

# KAG 属性允许引号内的方括号、反引号转义及跨行表达式。[[ 是字面量左括号。
_KAG_ATTR = (
    r'''(?:[^\[\]"'\x60\\]++|[\x60\\][\s\S]|\[[\w.]+\]'''
    r'|"(?:[^"\x60\\]++|[\x60\\][\s\S])*+"'
    r"|'(?:[^'\x60\\]++|[\x60\\][\s\S])*+')"
)
KAG_RE = re.compile(
    rf"(?m)^[\ufeff \t]*@[^\r\n]+|\[\[|\[{_KAG_ATTR}++\]|\{{\{{|\{{[^{{}}]*\}}"
)

# 数据库的行号、字段等可以再引用变量，例如 \cdb[0,\cself[1],2]。
# 限制嵌套深度，超限/截断保留未匹配的左括号，交由校验拒绝。
_WOLF_ARG = r"\[[^\[\]]*+\]"
for _ in range(8):
    _WOLF_ARG = rf"\[(?:[^\[\]]++|{_WOLF_ARG})*+\]"
WOLF_RE = re.compile(
    rf"\\[a-zA-Z_][a-zA-Z_0-9]*+{_WOLF_ARG}"
    r"|\\[Ee]|\\[a-zA-Z]+|\\[@.$|!><^\\{}+\-~#%&*]|%\d+|\[\[|\[[^\[\]]*\]|\{\{|\{[^{}]*\}"
)
RENPY_RE = re.compile(r"\[\[|\{\{|\[[^\[\]]*\]|\{[^{}]*\}|%%|%(?:\([\w.]+\))?[-+#0]*\d*(?:\.\d+)?[diouxXeEfFgGcrsa]")
ORDERED_TOKEN_RES = {"kirikiri": KAG_RE, "wolf": WOLF_RE}

_KAG_OPEN = {
    "link": "endlink", "if": "endif", "ignore": "endignore", "macro": "endmacro",
    "iscript": "endscript", "nowait": "endnowait", "indent": "endindent",
}
_KAG_CLOSE = set(_KAG_OPEN.values())
_KAG_NAME = re.compile(r"[\[@]\s*([^\]\s]+)")


def _kag_structure_error(commands):
    stack = []
    for command in commands:
        match = _KAG_NAME.match(command.lstrip("\ufeff \t"))
        if not match:
            continue
        tag = match[1].lower()
        if tag in _KAG_OPEN:
            stack.append(_KAG_OPEN[tag])
        elif tag in _KAG_CLOSE:
            if tag == "endif" and stack and stack[-1] == "after_else":
                stack.pop()
            elif not stack or stack.pop() != tag:
                return "KAG 标签配对或嵌套错误"
        elif tag in ("else", "elsif", "elseif"):
            if not stack or stack[-1] != "endif":
                return "KAG 条件分支作用域错误"
            if tag == "else":
                stack[-1] = "after_else"
    if stack:
        return "KAG 标签未闭合"
    return None


def validate_kag_scope(src, dst, commands):
    error = _kag_structure_error(commands)
    if error:
        return error
    # 仅比较各指令间是否有正文，让译文自由变长，同时阻止把选项移到链接外或跨分支。
    for before, after in zip(KAG_RE.split(src), KAG_RE.split(dst)):
        if bool(before.strip()) != bool(after.strip()):
            return "KAG 标签作用域内的正文位置不一致"
    return None
