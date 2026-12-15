"""向后兼容导出薄壳：实际实现已归类至 core.translation.rules。"""
import sys as _sys
from core.translation import rules as _impl

_sys.modules[__name__] = _impl
