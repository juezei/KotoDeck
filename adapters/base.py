"""引擎适配器抽象基类。每接入一个新引擎，只需继承并实现这 5 个方法。"""


class EngineAdapter:
    name = "base"
    display_name = "Base Engine"

    def detect(self, game_dir: str) -> bool:
        raise NotImplementedError

    def extract(self, proj, game_dir: str) -> dict:
        raise NotImplementedError

    def install_hook(self, proj, game_dir: str, capture_missed: bool = True) -> dict:
        raise NotImplementedError

    def uninstall_hook(self, proj, game_dir: str) -> dict:
        raise NotImplementedError

    def export_mtool(self, proj, out_path: str = None, template_path: str = None, include_empty: bool = False) -> dict:
        raise NotImplementedError
