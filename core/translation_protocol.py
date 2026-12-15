"""向后兼容导出薄壳：实际实现已归类至 core.translation.translation_protocol。"""
import sys as _sys
from core.translation import translation_protocol as _impl

_sys.modules[__name__] = _impl
