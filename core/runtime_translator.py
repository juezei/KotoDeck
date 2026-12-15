"""向后兼容导出薄壳：实际实现已归类至 core.runtime.runtime_translator。"""
import sys as _sys
from core.runtime import runtime_translator as _impl

_sys.modules[__name__] = _impl
