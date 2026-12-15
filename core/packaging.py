"""向后兼容导出薄壳：实际实现已归类至 core.library.packaging。"""
import sys as _sys
from core.library import packaging as _impl

_sys.modules[__name__] = _impl
