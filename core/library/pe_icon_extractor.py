"""纯 Python Windows PE (.exe) 高清图标提取器（零外部命令依赖，毫秒级提取 PNG）。"""
import io
import os
import struct

_SKIP_EXE_PREFIXES = (
    "unins", "unitycrashhandler", "crashpad", "python", "pythonw",
    "zsync", "dxsetup", "vcredist", "ue4prereq", "notification_helper",
    "nwjc", "payload", "chromedriver", "kotodeck",
)
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def pick_best_game_exe(gdir: str, preferred_exe: str = "") -> str:
    if preferred_exe and os.path.isfile(preferred_exe):
        return preferred_exe
    if not gdir or not os.path.isdir(gdir):
        return ""
    cands: list[tuple[int, str]] = []
    try:
        for fn in os.listdir(gdir):
            if not fn.lower().endswith(".exe"):
                continue
            low = fn.lower()
            if any(low.startswith(p) for p in _SKIP_EXE_PREFIXES):
                continue
            fpath = os.path.join(gdir, fn)
            if os.path.isfile(fpath):
                cands.append((-os.path.getsize(fpath), fpath))
    except OSError:
        return ""
    if not cands:
        return ""
    cands.sort()
    return cands[0][1]


def _rva_to_offset(rva: int, sections: list[tuple[int, int, int, int]]) -> int | None:
    for va, vsize, raw_ptr, raw_size in sections:
        span = max(vsize, raw_size)
        if va <= rva < va + span:
            off = raw_ptr + (rva - va)
            return off if off >= 0 else None
    return None


def _walk_rsrc_leaves(data: bytes, rsrc_off: int, rsrc_rva: int, sections, dir_rel: int = 0, depth: int = 0, path=()):
    if depth > 4:
        return
    base = rsrc_off + dir_rel
    if base + 16 > len(data):
        return
    named_cnt, id_cnt = struct.unpack_from("<HH", data, base + 12)
    total = named_cnt + id_cnt
    if total > 512:
        return
    pos = base + 16
    for _ in range(total):
        if pos + 8 > len(data):
            break
        name_or_id, offset_to_data = struct.unpack_from("<II", data, pos)
        pos += 8
        entry_id = None if (name_or_id & 0x80000000) else (name_or_id & 0xFFFF)
        cur_path = (*path, entry_id)
        if offset_to_data & 0x80000000:
            yield from _walk_rsrc_leaves(
                data, rsrc_off, rsrc_rva, sections,
                offset_to_data & 0x7FFFFFFF, depth + 1, cur_path,
            )
        else:
            ent_off = rsrc_off + offset_to_data
            if ent_off + 16 <= len(data):
                data_rva, size = struct.unpack_from("<II", data, ent_off)
                file_off = _rva_to_offset(data_rva, sections)
                if file_off is not None and 0 < size <= 4 * 1024 * 1024 and file_off + size <= len(data):
                    yield cur_path, data[file_off:file_off + size]


def extract_exe_icon_png(gdir: str, exe_path: str = "") -> bytes | None:
    """从游戏主程序 .exe 的 PE 资源节提取最高分辨率图标并转为 PNG 字节。"""
    target = pick_best_game_exe(gdir, exe_path)
    if not target or not os.path.isfile(target):
        return None
    try:
        # 仅读取完整文件（若超过 256MB 的超大单文件打包 EXE 则放弃以免占内存）
        if os.path.getsize(target) > 256 * 1024 * 1024:
            return None
        with open(target, "rb") as f:
            data = f.read()
        if len(data) < 0x100 or data[:2] != b"MZ":
            return None
        pe_off = struct.unpack_from("<I", data, 0x3C)[0]
        if pe_off + 24 > len(data) or data[pe_off:pe_off + 4] != b"PE\x00\x00":
            return None
        num_sections, _, _, _, opt_size, _ = struct.unpack_from("<HIIIHH", data, pe_off + 6)
        opt_off = pe_off + 24
        if opt_off + opt_size > len(data) or opt_size < 96:
            return None
        magic = struct.unpack_from("<H", data, opt_off)[0]
        dd_off = opt_off + (112 if magic == 0x20B else 96)
        if dd_off + 24 > opt_off + opt_size:
            return None
        rsrc_rva, rsrc_size = struct.unpack_from("<II", data, dd_off + 16)
        if not rsrc_rva or not rsrc_size:
            return None

        sec_off = opt_off + opt_size
        sections = []
        for i in range(num_sections):
            so = sec_off + i * 40
            if so + 40 > len(data):
                break
            vsize, va, raw_size, raw_ptr = struct.unpack_from("<IIII", data, so + 8)
            sections.append((va, vsize, raw_ptr, raw_size))

        rsrc_file_off = _rva_to_offset(rsrc_rva, sections)
        if rsrc_file_off is None:
            return None

        rt_icons: dict[int, bytes] = {}
        group_blobs: list[bytes] = []
        for pth, blob in _walk_rsrc_leaves(data, rsrc_file_off, rsrc_rva, sections):
            if not pth:
                continue
            rtype = pth[0]
            if rtype == 3 and len(pth) >= 2 and pth[1] is not None:  # RT_ICON
                rt_icons[pth[1]] = blob
            elif rtype == 14:  # RT_GROUP_ICON
                group_blobs.append(blob)

        if not rt_icons:
            return None

        # 解析 GRPICONDIR 找到尺寸/色深最大的图标帧
        best_score = (-1, -1, -1)
        best_meta = (0, 0, 0, 32, b"")
        for gblob in group_blobs:
            if len(gblob) < 6:
                continue
            _, gtype, gcount = struct.unpack_from("<HHH", gblob, 0)
            if gtype != 1:
                continue
            for idx in range(min(gcount, 64)):
                eo = 6 + idx * 14
                if eo + 14 > len(gblob):
                    break
                w, h, color_cnt, _, planes, bpp, bytes_in_res, icon_id = struct.unpack_from(
                    "<BBBBHHIH", gblob, eo
                )
                raw_icon = rt_icons.get(icon_id)
                if not raw_icon:
                    continue
                real_w = 256 if w == 0 else w
                real_h = 256 if h == 0 else h
                score = (real_w * real_h, bpp, len(raw_icon))
                if score > best_score:
                    best_score = score
                    best_meta = (w, h, color_cnt, planes or 1, bpp or 32, raw_icon)

        if best_score[0] < 0:
            # 没有 group 信息时直接挑体积最大的 RT_ICON
            raw_icon = max(rt_icons.values(), key=len)
            best_meta = (0, 0, 0, 1, 32, raw_icon)

        w, h, color_cnt, planes, bpp, raw_icon = best_meta
        if raw_icon.startswith(PNG_MAGIC):
            return raw_icon

        # 封装为标准单帧 .ico 字节并用 Pillow 转换为标准 PNG
        ico_header = struct.pack("<HHH", 0, 1, 1)
        ico_entry = struct.pack(
            "<BBBBHHII", w, h, color_cnt, 0, planes, bpp, len(raw_icon), 22
        )
        ico_bytes = ico_header + ico_entry + raw_icon
        from PIL import Image
        with Image.open(io.BytesIO(ico_bytes)) as im:
            out = io.BytesIO()
            im.convert("RGBA").save(out, format="PNG")
            return out.getvalue()
    except Exception:
        return None
