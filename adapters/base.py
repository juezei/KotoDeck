"""引擎适配器抽象基类。每接入一个新引擎，只需继承并实现这 5 个方法。"""


class EngineAdapter:
    name = "base"
    display_name = "Base Engine"
    capabilities = {
        "runtime_translate": False,
        "live_override": False,
        "saves_backup": True,
        "standalone_patch": True,
        "font_config": False,
        "tl_export": False,
    }

    def get_capabilities(self) -> dict:
        return dict(self.capabilities)

    def detect(self, game_dir: str) -> bool:
        raise NotImplementedError
    def extract(self, proj, game_dir: str) -> dict:
        raise NotImplementedError

    def extract_with_progress(self, proj, game_dir: str, progress_cb, stop_event) -> dict:
        progress_cb({"message": "正在扫描游戏资源"})
        return {} if stop_event.is_set() else self.extract(proj, game_dir)

    def install_hook(self, proj, game_dir: str, capture_missed: bool = True) -> dict:
        raise NotImplementedError

    def uninstall_hook(self, proj, game_dir: str) -> dict:
        raise NotImplementedError

    def export_mtool(self, proj, out_path: str = None, template_path: str = None, include_empty: bool = False) -> dict:
        raise NotImplementedError
