"""向后兼容导出薄壳：实际实现已归类至 core.runtime.desktop_native。"""
import sys as _sys
from core.runtime import desktop_native as _impl

_sys.modules[__name__] = _impl
