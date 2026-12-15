"""向后兼容导出薄壳：实际实现已归类至 core.ocr.screen_ocr。"""
import sys as _sys
from core.ocr import screen_ocr as _impl

_sys.modules[__name__] = _impl
