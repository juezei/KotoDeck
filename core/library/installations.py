"""Local installations of one work, including active-version selection."""
import hashlib
import os
import time

from core.library.name_parser import parse_release_name


def _make_install_id(game_dir: str) -> str:
    norm = os.path.normcase(os.path.abspath(game_dir))
    return "inst_" + hashlib.sha1(norm.encode("utf-8")).hexdigest()[:8]


def compute_game_fingerprint(game_dir, engine_name):
    from core.identity import compute_hard_fingerprint
    return compute_hard_fingerprint(game_dir, engine_name)


class ProjectInstallations:
    def get_installations(self) -> list[dict]:
        """获取该作品下的所有本地版本安装记录（兼容未迁移的旧版 meta.json）。"""
        m = self.meta
        raw = m.get("installations")
        if isinstance(raw, list) and raw:
            return [dict(x) for x in raw if isinstance(x, dict) and x.get("game_dir")]
        gdir = (m.get("game_dir") or "").strip()
        if not gdir:
            return []
        from core.library.import_hygiene import resolve_meaningful_dir_name
        raw_base = resolve_meaningful_dir_name(gdir)
        parsed = parse_release_name(raw_base)
        return [
            {
                "id": _make_install_id(gdir),
                "game_dir": os.path.abspath(gdir),
                "exe_path": m.get("exe_path", ""),
                "engine": m.get("engine", "unknown"),
                "version": parsed.get("version") or "",
                "edition": parsed.get("edition") or "",
                "platform": parsed.get("platform") or "",
                "label": raw_base,
                "added_at": int(m.get("created_at") or m.get("updated_at") or 0),
            }
        ]

    def add_or_update_installation(
        self,
        game_dir: str,
        exe_path: str = "",
        engine: str = "",
        version: str = "",
        edition: str = "",
        platform: str = "",
        label: str = "",
        activate: bool = True,
    ) -> dict:
        """在同一作品下新增或更新一个本地版本安装目录（不覆盖旧版本记录）。"""
        from core.identity import compute_content_signature_from_dir
        from core.library.import_hygiene import find_best_game_exe, resolve_meaningful_dir_name

        norm_dir = os.path.abspath(game_dir)
        norm_key = os.path.normcase(norm_dir)
        raw_base = resolve_meaningful_dir_name(norm_dir)
        parsed = parse_release_name(raw_base)
        eng = engine or self.meta.get("engine", "unknown")
        abs_exe = os.path.abspath(exe_path) if exe_path else find_best_game_exe(norm_dir, eng)
        if version is not None and version != "":
            ver = version
        else:
            from core.library.version_detector import detect_binary_game_version
            bin_ver = detect_binary_game_version(norm_dir, eng, main_exe=abs_exe)
            parsed_ver = parsed.get("version") or ""
            if not parsed_ver:
                parent_base = os.path.basename(os.path.dirname(norm_dir))
                if parent_base:
                    parsed_ver = parse_release_name(parent_base).get("version") or ""
            ver = bin_ver if (bin_ver and (not parsed_ver or bin_ver.startswith(parsed_ver + "."))) else (parsed_ver or bin_ver)
        ed = edition if edition is not None and edition != "" else (parsed.get("edition") or "")
        plat = platform if platform is not None and platform != "" else (parsed.get("platform") or "")
        lbl = (label or raw_base).strip()
        now = int(time.time())

        insts = self.get_installations()
        target = None
        for item in insts:
            if os.path.normcase(os.path.abspath(item["game_dir"])) == norm_key:
                item["game_dir"] = norm_dir
                if abs_exe:
                    item["exe_path"] = abs_exe
                if eng:
                    item["engine"] = eng
                if ver:
                    item["version"] = ver
                if ed:
                    item["edition"] = ed
                if plat:
                    item["platform"] = plat
                if lbl:
                    item["label"] = lbl
                target = item
                break

        if target is None:
            target = {
                "id": _make_install_id(norm_dir),
                "game_dir": norm_dir,
                "exe_path": abs_exe,
                "engine": eng,
                "version": ver,
                "edition": ed,
                "platform": plat,
                "label": lbl,
                "added_at": now,
            }
            insts.append(target)

        m = self.meta
        aliases = list(m.get("aliases") or [])
        for cand in (raw_base, parsed.get("canonical_name") or ""):
            c = cand.strip()
            if c and c not in aliases and c not in (m.get("name"), m.get("title_zh"), m.get("original_title")):
                aliases.append(c)

        upd = {
            "installations": insts,
            "aliases": aliases,
        }
        if parsed.get("rj_code") and not m.get("rj_code"):
            upd["rj_code"] = parsed["rj_code"]

        should_activate = activate or len(insts) == 1
        if should_activate and len(insts) > 1:
            cur_id = m.get("active_installation_id") or ""
            cur_inst = next((x for x in insts if x.get("id") == cur_id), None)
            if cur_inst and cur_inst.get("id") != target["id"]:
                cur_ver = str(cur_inst.get("version") or "").strip()
                new_ver = str(target.get("version") or "").strip()
                if cur_ver and new_ver:
                    def _vkey(v: str):
                        import re as _re
                        parts = [int(x) for x in _re.findall(r"\d+", v)]
                        tail = _re.search(r"([a-z]+)$", v.lower())
                        return (parts, tail.group(1) if tail else "")
                    if _vkey(new_ver) < _vkey(cur_ver):
                        should_activate = False
                elif cur_ver and not new_ver:
                    should_activate = False

        if should_activate:
            fp = compute_game_fingerprint(norm_dir, eng) or m.get("fingerprint", "")
            csig = compute_content_signature_from_dir(norm_dir, eng)
            upd.update({
                "active_installation_id": target["id"],
                "game_dir": target["game_dir"],
                "exe_path": target.get("exe_path", ""),
                "engine": target.get("engine") or eng,
                "fingerprint": fp,
            })
            if csig:
                upd["content_sig"] = csig
        elif not m.get("active_installation_id") and insts:
            upd["active_installation_id"] = insts[0]["id"]

        self.save_meta(**upd)
        return target

    def activate_installation(self, install_id: str) -> dict:
        """切换当前作品激活的本地版本目录（同步顶层 game_dir/exe_path/engine）。"""
        insts = self.get_installations()
        target = next((x for x in insts if x.get("id") == install_id), None)
        if not target:
            raise ValueError(f"未找到指定版本安装记录：{install_id}")
        self.save_meta(
            installations=insts,
            active_installation_id=target["id"],
            game_dir=target["game_dir"],
            exe_path=target.get("exe_path", ""),
            engine=target.get("engine") or self.meta.get("engine", "unknown"),
        )
        return target

    def rename_installation(self, install_id: str, custom_label: str) -> dict:
        """为指定版本目录设置用户自定义备注名（如“正式版 / 步兵补丁版”）。"""
        insts = self.get_installations()
        target = next((x for x in insts if x.get("id") == install_id), None)
        if not target:
            raise ValueError(f"未找到指定版本安装记录：{install_id}")
        target["custom_label"] = str(custom_label or "").strip()[:60]
        self.save_meta(installations=insts)
        return target

    def remove_installation(self, install_id: str) -> dict:
        """移除指定版本安装记录（至少保留 1 个版本；若移除当前激活版本则自动切换至剩余首个）。"""
        insts = self.get_installations()
        if len(insts) <= 1:
            raise ValueError("至少需要保留一个本地版本记录（如需彻底移除请使用删除游戏）")
        remaining = [x for x in insts if x.get("id") != install_id]
        if len(remaining) == len(insts):
            raise ValueError(f"未找到指定版本安装记录：{install_id}")
        upd = {"installations": remaining}
        if self.meta.get("active_installation_id") == install_id or not any(
            x.get("id") == self.meta.get("active_installation_id") for x in remaining
        ):
            nxt = remaining[0]
            upd.update({
                "active_installation_id": nxt["id"],
                "game_dir": nxt["game_dir"],
                "exe_path": nxt.get("exe_path", ""),
                "engine": nxt.get("engine") or self.meta.get("engine", "unknown"),
            })
        self.save_meta(**upd)
        return {"removed": install_id, "remaining": len(remaining)}
