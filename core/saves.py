"""向后兼容导出薄壳：实际实现已归类至 core.library.saves。"""
import sys as _sys
from core.library import saves as _impl

_sys.modules[__name__] = _impl
