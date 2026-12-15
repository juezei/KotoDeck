"""向后兼容导出薄壳：实际实现已归类至 core.translation.term_extractor。"""
import sys as _sys
from core.translation import term_extractor as _impl

_sys.modules[__name__] = _impl
