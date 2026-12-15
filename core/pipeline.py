"""向后兼容导出薄壳：实际实现已归类至 core.translation.pipeline。"""
import sys as _sys
from core.translation import pipeline as _impl

_sys.modules[__name__] = _impl
