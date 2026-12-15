"""向后兼容导出薄壳：实际实现已归类至 core.runtime.process_manager。"""
import sys as _sys
from core.runtime import process_manager as _impl

_sys.modules[__name__] = _impl
