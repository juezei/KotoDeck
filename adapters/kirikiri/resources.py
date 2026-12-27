"""吉里吉里离线脚本视图。逻辑路径相对于 data/ 或 XP3 根目录。"""

from __future__ import annotations

import re
import stat
from pathlib import Path

from . import xp3

_PATCH = re.compile(r"patch([0-9]*)\.xp3", re.IGNORECASE)


def _children(directory: Path, issues: list[dict]) -> list[Path]:
    try:
        items = sorted(directory.iterdir(), key=lambda p: (p.name.casefold(), p.name))
    except OSError:
        issues.append({"file": directory.name, "reason": "无法枚举资源目录"})
        return []
    result = []
    for item in items:
        try:
            metadata = item.lstat()
        except OSError:
            issues.append({"file": item.name, "reason": "无法读取资源属性"})
            continue
        if (
            getattr(metadata, "st_file_attributes", 0)
            & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            continue
        if stat.S_ISREG(metadata.st_mode) or stat.S_ISDIR(metadata.st_mode):
            result.append(item)
    return result


def _archives(
    files: list[Path], issues: list[dict]
) -> tuple[list[Path], list[Path], list[Path]]:
    """按标准 KAG 注册顺序逆序选取补丁，缺号后的包只统计索引。"""
    patches = {}
    others = []
    inactive = []
    for path in files:
        match = _PATCH.fullmatch(path.name)
        if not match:
            others.append(path)
            continue
        digits = match[1]
        number = int(digits or "1")
        invalid = digits and (number < 2 or digits.startswith("0"))
        if invalid or number in patches:
            inactive.append(path)
            issues.append(
                {"file": path.name, "reason": "补丁编号非标准或重复，仅统计索引"}
            )
        else:
            patches[number] = path
    chain = []
    for number in sorted(patches):
        path = patches[number]
        if number == len(chain) + 1:
            chain.append(path)
        else:
            inactive.append(path)
            issues.append({"file": path.name, "reason": "补丁序列缺号，仅统计索引"})
    others.sort(key=lambda p: p.name.casefold() != "data.xp3")
    return chain[::-1], others, inactive


class _Resources:
    def __init__(self):
        self.budget = xp3.Budget()
        self.scripts: dict[str, dict] = {}
        self.owners: dict[str, str] = {}
        self.issues: list[dict] = []
        self.stats = {
            "entries": 0,
            "xp3_files": [],
            "embedded_xp3_exes": [],
            "tjs": 0,
            "scn": 0,
        }

    def _select(self, source: str, path: str) -> bool:
        key = path.casefold()
        if key.endswith((".tjs", ".scn")):
            self.stats[key[-3:]] += 1
        if not key.endswith(".ks"):
            return False
        # 先锁定来源再读内容，受保护或损坏的补丁不能静默回退到旧脚本。
        if key not in self.owners:
            self.owners[key] = source
            return True
        owner = self.owners[key]
        if owner == source:
            self.scripts.pop(key, None)
            reason = "同一来源内逻辑路径重复，已跳过冲突脚本"
        else:
            reason = f"逻辑路径重复，按离线覆盖顺序优先 {owner}，已跳过本项"
        self.issues.append({"file": f"{source}/{path}", "reason": reason})
        return False

    def _store(self, source: str, path: str, data: bytes) -> None:
        if data.startswith(b"\xfe\xfe"):
            raise xp3.FormatError("引擎变换或压缩文本流暂不支持，可使用局内 OCR")
        self.scripts[path.casefold()] = {"path": path, "source": source, "data": data}

    def archive(self, path: Path, *, active: bool = True) -> None:
        source = path.name
        try:
            with path.open("rb") as stream:
                base = 0
                if path.suffix.lower() == ".exe":
                    base = xp3.embedded_offset(stream)
                    if base is None:
                        return
                    self.stats["embedded_xp3_exes"].append(source)
                archive = xp3.Archive(stream, base, self.budget)
                entries = archive.entries()
                self.stats["entries"] += len(entries)
                if not active:
                    return
                for number, entry in enumerate(entries, 1):
                    location = f"{source}#File{number}"
                    try:
                        name, parts = xp3.file_info(entry)
                        location = f"{source}/{name}"
                        if self._select(source, name):
                            self._store(source, name, archive.read_script(parts))
                    except xp3.FormatError as exc:
                        self.issues.append({"file": location, "reason": str(exc)})
                    except OSError:
                        self.issues.append(
                            {"file": location, "reason": "无法读取脚本分段"}
                        )
        except xp3.FormatError as exc:
            self.issues.append({"file": source, "reason": str(exc)})
        except OSError:
            self.issues.append({"file": source, "reason": "无法读取归档文件"})

    def loose(self, root: Path, directory: Path | None = None) -> None:
        pending = [directory or root]
        while pending:
            for path in _children(pending.pop(), self.issues):
                if path.is_dir():
                    pending.append(path)
                    continue
                name = path.relative_to(root).as_posix()
                if not self._select(root.name, name):
                    continue
                location = f"{root.name}/{name}"
                try:
                    size = path.stat().st_size
                    self.budget.charge_script(size, size)
                    with path.open("rb") as stream:
                        data = stream.read(size + 1)
                    if len(data) != size:
                        raise xp3.FormatError("读取期间散件长度变化")
                    self._store(root.name, name, data)
                except xp3.FormatError as exc:
                    self.issues.append({"file": location, "reason": str(exc)})
                except OSError:
                    self.issues.append({"file": location, "reason": "无法读取脚本散件"})


def read_scripts(game_dir: str) -> tuple[list[dict], list[dict], dict]:
    """按连续补丁、data 散件、data.xp3、其他外置包、内嵌包的顺序选源。"""
    view = _Resources()
    children = _children(Path(game_dir), view.issues)
    files = [p for p in children if p.is_file()]
    external = [p for p in files if p.suffix.lower() == ".xp3"]
    view.stats["xp3_files"] = [p.name for p in external]
    patches, others, inactive = _archives(external, view.issues)
    for path in patches:
        view.archive(path)
    for path in children:
        if path.suffix.lower() == ".xp3" and path.is_dir():
            view.issues.append({"file": path.name, "reason": "XP3 路径是目录，已跳过，请检查归档文件"})
        if path.name.lower() == "data" and path.is_dir():
            view.loose(path)
        if path.name.lower() == "scenario" and path.is_dir() and any(p.name.lower() == "startup.tjs" for p in files):
            view.loose(path.parent, path)
    for path in others:
        view.archive(path)
    for path in files:
        if path.suffix.lower() == ".exe":
            view.archive(path)
    for path in inactive:
        view.archive(path, active=False)
    scripts = [view.scripts[key] for key in sorted(view.scripts)]
    return scripts, view.issues, view.stats
