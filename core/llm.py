"""向后兼容导出薄壳：实际实现已归类至 core.translation.llm。"""
import sys as _sys
from core.translation import llm as _impl

_sys.modules[__name__] = _impl
