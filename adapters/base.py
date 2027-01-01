"""引擎适配器抽象基类。每接入一个新引擎，只需继承并实现这 5 个方法。"""
import re

from core.common import load_json, save_json, unique_source_texts, validate

_RESOURCE_PATH = re.compile(
    r'(?:https?://\S+|(?:[^\s/\\<>"|]*[/\\][^\r\n<>"|]+|[^\s/\\<>"|]+)\.'
    r'(?:png|jpe?g|webp|gif|bmp|svg|ico|avif|ogg|mp3|wav|m4a|opus|webm|mp4|ogv|ttf|otf|woff2?|ks|rpyc?|js|css|json)'
    r'(?:[?#]\S*)?)', re.I,
)


_NUMERIC_CHOICE = re.compile(r'[+\-−＋－]?\d+(?:[.．]\d+)?(?:\\?[%％])?')


def is_numeric_choice(text: str) -> bool:
    return bool(_NUMERIC_CHOICE.fullmatch(text.strip()))


def is_resource_path(text: str) -> bool:
    """Filter complete asset references, preserving prose mentioning a filename."""
    return bool(_RESOURCE_PATH.fullmatch(text.strip()))


CHINESE_LANGUAGE_KEYS = frozenset({
    "chinese", "schinese", "tchinese", "zh", "chs", "cht", "cn",
    "zh-cn", "zh_cn", "zh-tw", "zh_tw", "zh-hans", "zh-hant", "zh_hans", "zh_hant",
    "simplified_chinese", "traditional_chinese",
})


def export_snapshot_mtool(proj, out_path: str | None, include_empty: bool) -> dict:
    """Export MTool entries from the project's dialogue and UI snapshots."""
    contexts = load_json(proj.contexts_path, {"scenes": []})
    ui = load_json(proj.ui_path, {"items": []})
    sources = unique_source_texts(contexts, ui)
    if not sources:
        return {"skipped": True, "total": 0, "translated": 0, "missing": 0}

    out_path = out_path or proj.mtool_path
    cache = proj.load_cache()
    mtool, translated, missing = {}, 0, 0
    for src in sources:
        dst = cache.get(src)
        if dst is None or validate(src, dst):
            missing += 1
            if include_empty:
                mtool[src] = src
        else:
            mtool[src] = dst
            translated += 1
    if mtool:
        save_json(out_path, mtool, indent=4)
    return {"out": out_path, "total": len(mtool), "translated": translated, "missing": missing}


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

    def get_capabilities(self, game_dir: str = "") -> dict:
        """传入安装目录时，适配器可按本地运行时收窄引擎能力。"""
        return dict(self.capabilities)

    def remove_incompatible_loader(self, game_dir: str) -> None:
        """返回 mount_block_reason 的适配器需在启动前清理历史挂载。"""
        raise NotImplementedError

    def detect(self, game_dir: str) -> bool:
        raise NotImplementedError

    def localization_preview(self, game_dir: str, *, offset=0, limit=50) -> dict:
        return {"rows": [], "has_more": False, "reason": "此引擎暂无可安全配对的内置译文预览"}

    def extract(self, proj, game_dir: str) -> dict:
        return self.extract_with_progress(proj, game_dir, lambda _: None, None)

    def _extract(self, proj, game_dir, progress_cb, stop_event):
        raise NotImplementedError

    def extract_with_progress(self, proj, game_dir: str, progress_cb, stop_event, *, review=None) -> dict:
        progress_cb({"message": "正在扫描游戏资源"})
        from core.library.extraction import extract_snapshot
        if stop_event and stop_event.is_set():
            return {}
        return extract_snapshot(self, proj, game_dir, progress_cb, stop_event, review=review)

    def install_hook(self, proj, game_dir: str, capture_missed: bool = True) -> dict:
        raise NotImplementedError

    def uninstall_hook(self, proj, game_dir: str) -> dict:
        raise NotImplementedError

    def export_mtool(self, proj, out_path: str = None, template_path: str = None, include_empty: bool = False) -> dict:
        raise NotImplementedError
