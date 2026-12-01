"""通用本地游戏适配器：适用于已有官中、国产游戏或任意未做脚本适配的单机 .exe（专注启动、游玩时长、存档与 OCR）。"""
from adapters.base import EngineAdapter


class GenericAdapter(EngineAdapter):
    name = "generic"
    display_name = "通用本地游戏"
    capabilities = {
        "runtime_translate": False,
        "live_override": False,
        "saves_backup": True,
        "standalone_patch": False,
        "font_config": False,
        "tl_export": False,
    }

    def detect(self, game_dir: str) -> bool:
        # 仅在用户显式导入 .exe / 未命中特定引擎兜底时选用，不在递归扫盘时误判普通文件夹
        return False

    def extract(self, proj, game_dir: str) -> dict:
        return {"skipped": True, "reason": "通用本地游戏无需文本提取，已启用启动/时长/存档管理"}

    def install_hook(self, proj, game_dir: str, capture_missed: bool = True, **kw) -> dict:
        return {"skipped": True, "reason": "通用本地游戏无需挂载翻译插件"}

    def uninstall_hook(self, proj, game_dir: str) -> dict:
        return {"removed": [], "skipped": True}

    def export_mtool(self, proj, out_path: str = None, template_path: str = None, include_empty: bool = False) -> dict:
        return {"skipped": True, "total": 0, "translated": 0, "missing": 0}
