"""游戏存档备份、跨版本迁移与云存档同步（本地备份库 + WebDAV，预留 S3/R2 抽象接口）。"""
import base64
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
import zipfile
import zlib

from core.common import PROJECTS_DIR, load_json, save_json

DEFAULT_VAULT_DIR = os.path.join(PROJECTS_DIR, "_saves_vault")
META_ENTRY = "nexttrans_save_meta.json"


def get_vault_dir(custom_dir=""):
    p = (custom_dir or "").strip() or DEFAULT_VAULT_DIR
    os.makedirs(p, exist_ok=True)
    return os.path.abspath(p)


def _dir_stats(path):
    if not path or not os.path.isdir(path):
        return 0, 0
    cnt, total = 0, 0
    for root, _, files in os.walk(path):
        for fn in files:
            fp = os.path.join(root, fn)
            try:
                total += os.path.getsize(fp)
                cnt += 1
            except OSError:
                pass
    return cnt, total


def _renpy_save_directory_name(game_dir):
    opt = os.path.join(game_dir, "game", "options.rpy")
    if os.path.isfile(opt):
        try:
            txt = open(opt, "r", encoding="utf-8", errors="ignore").read()
            m = re.search(r'config\.save_directory\s*=\s*["\']([^"\']+)["\']', txt)
            if m:
                return m.group(1).strip()
        except OSError:
            pass
    # 无明文 options.rpy 时，直接从编译后的 options.rpyc 字节码提取 <Name>-<timestamp>
    optc = os.path.join(game_dir, "game", "options.rpyc")
    if os.path.isfile(optc):
        try:
            raw = open(optc, "rb").read()
            chunks = [raw]
            for sig in (b"\x78\x9c", b"\x78\xda", b"\x78\x01"):
                idx = raw.find(sig)
                while idx != -1:
                    try:
                        chunks.append(zlib.decompress(raw[idx:]))
                    except Exception:
                        pass
                    idx = raw.find(sig, idx + 2)
            for blob in chunks:
                m = re.search(rb"([A-Za-z][A-Za-z0-9_ .-]{1,48}-\d{8,12})", blob)
                if m:
                    return m.group(1).decode("utf-8", "ignore").strip()
        except OSError:
            pass
    return ""

def _unity_app_info(game_dir):
    try:
        for fn in os.listdir(game_dir):
            if fn.endswith("_Data") and os.path.isdir(os.path.join(game_dir, fn)):
                info = os.path.join(game_dir, fn, "app.info")
                if os.path.isfile(info):
                    lines = [x.strip() for x in open(info, "r", encoding="utf-8", errors="ignore").read().splitlines() if x.strip()]
                    if len(lines) >= 2:
                        return lines[0], lines[1]
    except OSError:
        pass
    return "", ""


def detect_save_dirs(proj):
    """自动识别游戏存档目录候选列表，优先返回用户自定义目录。"""
    m = proj.meta
    gdir = m.get("game_dir", "")
    eng = m.get("engine", "unknown")
    custom = (m.get("save_dir") or "").strip()

    seen, cands = set(), []

    def add(path, label, source):
        if not path:
            return
        norm = os.path.abspath(path)
        key = norm.lower()
        if key in seen:
            return
        seen.add(key)
        exists = os.path.isdir(norm)
        cnt, sz = _dir_stats(norm) if exists else (0, 0)
        cands.append({
            "path": norm,
            "label": label,
            "source": source,
            "exists": exists,
            "file_count": cnt,
            "size": sz,
        })

    if custom:
        add(custom, "手动指定存档目录", "custom")

    if eng == "renpy" and gdir:
        sdir_name = _renpy_save_directory_name(gdir)
        appdata = os.getenv("APPDATA", "")
        if sdir_name and appdata:
            add(os.path.join(appdata, "RenPy", sdir_name), f"Ren'Py 主存档 [推荐] ({sdir_name})", "renpy_appdata")
        # 若未精确解析到，按剥离 -pc/版本号后的核心名匹配 %APPDATA%\RenPy\（优先排在 game/saves 之前）
        if not sdir_name and appdata:
            rp_root = os.path.join(appdata, "RenPy")
            raw_name = os.path.basename(gdir)
            cleaned = re.sub(r"(?i)(?:[-_.\s]*(?:pc|win|win64|mac|linux|standard|final|market|public|patreon|v?\d+(?:\.\d+)+))+$", "", raw_name)
            gbase = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", (cleaned or raw_name).lower())
            if os.path.isdir(rp_root) and len(gbase) >= 3:
                for fn in sorted(os.listdir(rp_root)):
                    full = os.path.join(rp_root, fn)
                    fcore = re.sub(r"-\d{6,}$", "", fn)
                    fbase = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", fcore.lower())
                    if os.path.isdir(full) and fbase and (gbase in fbase or fbase in gbase):
                        add(full, f"Ren'Py 主存档 [推荐] ({fn})", "renpy_appdata_guess")
        add(os.path.join(gdir, "game", "saves"), "游戏内本地镜像 (game/saves)", "renpy_local")
    elif eng == "rpgmaker" and gdir:
        if os.path.isdir(os.path.join(gdir, "www")):
            add(os.path.join(gdir, "www", "save"), "RPG Maker MV 存档 (www/save)", "rpgm_mv")
        add(os.path.join(gdir, "save"), "RPG Maker MZ 存档 (save)", "rpgm_mz")
        # 少数网页壳 / NW.js / Electron 打包的 MV/MZ 将存档写在 LocalAppData
        local_app = os.getenv("LOCALAPPDATA", "")
        if local_app:
            for pj in (os.path.join(gdir, "package.json"), os.path.join(gdir, "www", "package.json")):
                if os.path.isfile(pj):
                    try:
                        pkg = json.loads(open(pj, "r", encoding="utf-8-sig", errors="ignore").read())
                        pname = (pkg.get("name") or "").strip()
                        if pname:
                            udef = os.path.join(local_app, pname, "User Data", "Default")
                            for sub in ("Local Storage", "IndexedDB"):
                                sp = os.path.join(udef, sub)
                                if os.path.isdir(sp):
                                    add(sp, f"NW.js 浏览器存档 ({pname}/{sub})", "rpgm_nwjs")
                            if os.path.isdir(udef):
                                add(udef, f"NW.js 用户目录 ({pname})", "rpgm_nwjs_root")
                    except Exception:
                        pass
                    break
    elif eng == "unity" and gdir:
        comp, prod = _unity_app_info(gdir)
        home = os.path.expanduser("~")
        appdata = os.getenv("APPDATA", "")
        if comp and prod:
            add(os.path.join(home, "AppData", "LocalLow", comp, prod), f"Unity LocalLow 主存档 ({comp}/{prod})", "unity_locallow")
        if prod:
            mg = os.path.join(home, "Documents", "My Games", prod)
            if os.path.isdir(mg):
                add(mg, f"我的文档 My Games ({prod})", "unity_mygames")
            if appdata:
                for rp in (os.path.join(appdata, prod), os.path.join(appdata, comp, prod) if comp else ""):
                    if rp and os.path.isdir(rp):
                        add(rp, f"AppData Roaming ({prod})", "unity_roaming")
        for sub in ("Save", "Saves", "SaveData", "save", "UserData"):
            sp = os.path.join(gdir, sub)
            if os.path.isdir(sp):
                add(sp, f"游戏内存档 ({sub})", "unity_local")
        try:
            for fn in os.listdir(gdir):
                if fn.endswith("_Data") and os.path.isdir(os.path.join(gdir, fn)):
                    for sub in ("Save", "Saves", "SaveData"):
                        sp = os.path.join(gdir, fn, sub)
                        if os.path.isdir(sp):
                            add(sp, f"游戏内存档 ({fn}/{sub})", "unity_data_save")
        except OSError:
            pass
    # 选出最佳默认目录：优先自定义 > 存在且有文件的 > 第一个候选
    primary = ""
    if custom:
        primary = os.path.abspath(custom)
    else:
        for c in cands:
            if c["exists"] and c["file_count"] > 0:
                primary = c["path"]
                break
        if not primary and cands:
            primary = cands[0]["path"]
    return {"primary": primary, "candidates": cands}


def create_backup(proj, vault_dir, save_dir="", note="", game_version="", auto=False):
    """将指定存档目录打包为 ZIP 快照存入本地备份库。"""
    vault = get_vault_dir(vault_dir)
    src = (save_dir or "").strip()
    if not src:
        det = detect_save_dirs(proj)
        src = det["primary"]
    if not src or not os.path.isdir(src):
        raise ValueError(f"存档目录不存在：{src or '未检测到存档目录，请先手动指定'}")

    cnt, raw_size = _dir_stats(src)
    if cnt == 0:
        raise ValueError(f"存档目录为空，暂无可备份文件：{src}")

    now = int(time.time())
    ts_str = time.strftime("%Y%m%d_%H%M%S", time.localtime(now))
    safe_slug = re.sub(r"[^A-Za-z0-9_\u4e00-\u9fff-]+", "_", proj.meta.get("name", proj.id)).strip("_")[:24] or "game"
    snap_id = f"{ts_str}_{safe_slug}_{uuid.uuid4().hex[:6]}"
    zip_name = f"{snap_id}.zip"
    zip_path = os.path.join(vault, zip_name)

    meta = {
        "id": snap_id,
        "filename": zip_name,
        "project_id": proj.id,
        "game_name": proj.meta.get("name", proj.id),
        "engine": proj.meta.get("engine", "unknown"),
        "game_version": (game_version or "").strip(),
        "note": (note or "").strip(),
        "source_dir": os.path.abspath(src),
        "created_at": now,
        "file_count": cnt,
        "raw_size": raw_size,
        "auto": bool(auto),
    }

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(META_ENTRY, json.dumps(meta, ensure_ascii=False, indent=2))
        for root, _, files in os.walk(src):
            for fn in files:
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, src).replace("\\", "/")
                zf.write(full, f"files/{rel}")

    meta["zip_size"] = os.path.getsize(zip_path)
    return meta


def _read_snap_meta(zip_path):
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            if META_ENTRY in zf.namelist():
                meta = json.loads(zf.read(META_ENTRY).decode("utf-8"))
                meta["filename"] = os.path.basename(zip_path)
                meta["zip_size"] = os.path.getsize(zip_path)
                return meta
    except Exception:
        pass
    return None


def list_backups(vault_dir, project_id=""):
    vault = get_vault_dir(vault_dir)
    items = []
    for fn in os.listdir(vault):
        if not fn.lower().endswith(".zip"):
            continue
        meta = _read_snap_meta(os.path.join(vault, fn))
        if not meta:
            continue
        if project_id and meta.get("project_id") != project_id:
            continue
        items.append(meta)
    items.sort(key=lambda x: int(x.get("created_at") or 0), reverse=True)
    return items


def _find_snap_zip(vault_dir, snap_id):
    vault = get_vault_dir(vault_dir)
    direct = os.path.join(vault, snap_id if snap_id.endswith(".zip") else f"{snap_id}.zip")
    if os.path.isfile(direct):
        return direct
    for fn in os.listdir(vault):
        if fn.lower().endswith(".zip"):
            fp = os.path.join(vault, fn)
            m = _read_snap_meta(fp)
            if m and m.get("id") == snap_id:
                return fp
    return ""


def restore_backup(vault_dir, snap_id, target_proj, target_dir="", safety_backup=True):
    """恢复快照到目标游戏存档目录（支持跨版本迁移），默认先对目标现有存档做安全备份。"""
    zp = _find_snap_zip(vault_dir, snap_id)
    if not zp:
        raise ValueError(f"未找到存档快照：{snap_id}")

    dst = (target_dir or "").strip()
    if not dst:
        det = detect_save_dirs(target_proj)
        dst = det["primary"]
    if not dst:
        raise ValueError("未找到目标游戏存档目录，请先手动指定")

    os.makedirs(dst, exist_ok=True)
    safety_snap = None
    if safety_backup:
        cnt, _ = _dir_stats(dst)
        if cnt > 0:
            safety_snap = create_backup(
                target_proj, vault_dir, save_dir=dst,
                note="恢复前自动安全备份", auto=True,
            )

    dst_real = os.path.realpath(dst)
    restored = 0
    with zipfile.ZipFile(zp, "r") as zf:
        for info in zf.infolist():
            if not info.filename.startswith("files/") or info.is_dir():
                continue
            rel = info.filename[len("files/"):].replace("\\", "/")
            parts = [p for p in rel.split("/") if p]
            if not parts or rel.startswith("/") or any(p in (".", "..") or ":" in p for p in parts):
                continue
            out_path = os.path.join(dst_real, *parts)
            out_real = os.path.realpath(out_path)
            try:
                if os.path.commonpath([dst_real, out_real]) != dst_real:
                    continue
            except ValueError:
                continue
            os.makedirs(os.path.dirname(out_real), exist_ok=True)
            with zf.open(info, "r") as src_f, open(out_real, "wb") as dst_f:
                dst_f.write(src_f.read())
            restored += 1
    return {
        "restored_files": restored,
        "target_dir": os.path.abspath(dst),
        "safety_backup": safety_snap["id"] if safety_snap else "",
    }


def delete_backup(vault_dir, snap_id):
    zp = _find_snap_zip(vault_dir, snap_id)
    if not zp:
        raise ValueError(f"未找到存档快照：{snap_id}")
    os.remove(zp)
    return {"deleted": snap_id}


# ==================== 云存储抽象层 & WebDAV 实现 ====================

class CloudStorageBackend:
    """云存档后端抽象基类（当前实现 WebDAV，后续可扩展 S3 / Cloudflare R2）。"""
    def test(self): raise NotImplementedError
    def list_files(self): raise NotImplementedError
    def upload(self, local_path, remote_name): raise NotImplementedError
    def download(self, remote_name, local_path): raise NotImplementedError
    def delete(self, remote_name): raise NotImplementedError


class WebDAVBackend(CloudStorageBackend):
    def __init__(self, url, username, password, remote_dir="NextTrans_Saves", timeout=25):
        if not url:
            raise ValueError("请先填写 WebDAV 服务器地址")
        self.base_url = url.rstrip("/") + "/"
        self.remote_dir = (remote_dir or "NextTrans_Saves").strip("/")
        self.timeout = timeout
        token = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
        self.auth_header = f"Basic {token}"

    def _url(self, *parts):
        segs = [urllib.parse.quote(p.strip("/"), safe="/") for p in parts if p and p.strip("/")]
        return self.base_url + "/".join(segs)

    def _req(self, method, url, data=None, headers=None):
        hdrs = {"Authorization": self.auth_header, "User-Agent": "NextTrans/0.5"}
        if headers:
            hdrs.update(headers)
        r = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(r, timeout=self.timeout) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", errors="ignore")[:200]
            except Exception:
                pass
            raise RuntimeError(f"WebDAV {method} 失败 ({e.code}): {body or e.reason}") from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"WebDAV 网络连接失败: {e.reason}") from e

    def ensure_dir(self, subpath=""):
        # 逐级尝试 MKCOL，已存在(405/301/409)忽略
        full = "/".join(p.strip("/") for p in (self.remote_dir, subpath) if p and p.strip("/"))
        cur = ""
        for seg in full.split("/"):
            if not seg:
                continue
            cur = f"{cur}/{seg}" if cur else seg
            try:
                self._req("MKCOL", self._url(cur) + "/")
            except RuntimeError as e:
                if "(405)" in str(e) or "(301)" in str(e) or "(409)" in str(e):
                    continue
                raise

    def test(self):
        t0 = time.time()
        self.ensure_dir()
        entries = self.list_entries()
        return {"ok": True, "ms": int((time.time() - t0) * 1000), "remote_count": len(entries)}

    def list_entries(self, subpath=""):
        url = self._url(self.remote_dir, subpath) + "/"
        try:
            _, body = self._req("PROPFIND", url, headers={"Depth": "1"})
        except RuntimeError as e:
            if "(404)" in str(e):
                return []
            raise
        out = []
        root = ET.fromstring(body)
        req_path = urllib.parse.unquote(urllib.parse.urlparse(url).path).rstrip("/")
        for resp in root.findall(".//{DAV:}response"):
            href_el = resp.find("{DAV:}href")
            if href_el is None or not href_el.text:
                continue
            raw_href = urllib.parse.unquote(href_el.text)
            href_path = urllib.parse.urlparse(raw_href).path.rstrip("/")
            if href_path == req_path:
                continue
            name = href_path.split("/")[-1]
            if not name:
                continue
            is_dir = raw_href.endswith("/") or (resp.find(".//{DAV:}collection") is not None)
            size_el = resp.find(".//{DAV:}getcontentlength")
            size = int(size_el.text) if (size_el is not None and size_el.text and size_el.text.isdigit()) else 0
            out.append({"name": name, "filename": name, "is_dir": is_dir, "size": size})
        out.sort(key=lambda x: x["name"], reverse=True)
        return out

    def list_files(self, subpath="", ext=".zip"):
        entries = self.list_entries(subpath)
        return [e for e in entries if not e["is_dir"] and (not ext or e["name"].lower().endswith(ext))]

    def upload(self, local_path, remote_name, subpath=""):
        data = open(local_path, "rb").read()
        self.upload_bytes(data, remote_name, subpath=subpath)

    def upload_bytes(self, data, remote_name, subpath="", content_type="application/zip"):
        if subpath:
            self.ensure_dir(subpath)
        self._req("PUT", self._url(self.remote_dir, subpath, remote_name), data=data,
                  headers={"Content-Type": content_type})

    def download(self, remote_name, local_path, subpath=""):
        data = self.download_bytes(remote_name, subpath=subpath)
        with open(local_path, "wb") as f:
            f.write(data)

    def download_bytes(self, remote_name, subpath=""):
        _, data = self._req("GET", self._url(self.remote_dir, subpath, remote_name))
        return data

    def delete(self, remote_name, subpath=""):
        self._req("DELETE", self._url(self.remote_dir, subpath, remote_name))


def _safe_game_folder(project_id, game_name=""):
    raw = (project_id or game_name or "default_game").strip()
    s = re.sub(r'[\\/:*?"<>|]+', "_", raw).strip(" ._")
    return s[:64] or "default_game"


def _game_folder_for_zip(zip_path):
    meta = _read_snap_meta(zip_path)
    if meta and meta.get("project_id"):
        return _safe_game_folder(meta["project_id"], meta.get("game_name", ""))
    return "default_game"


def make_cloud_backend(settings):
    provider = (settings.get("cloud_provider") or "webdav").lower()
    if provider == "webdav":
        return WebDAVBackend(
            url=settings.get("webdav_url", ""),
            username=settings.get("webdav_user", ""),
            password=settings.get("webdav_pass", ""),
            remote_dir=settings.get("webdav_dir", "NextTrans"),
        )
    raise ValueError(f"暂不支持的云存储类型：{provider}")


def sync_cloud(vault_dir, settings, direction="both", project_id=""):
    """同步本地存档库与云端（按 <游戏目录>/saves/<快照>.zip 分类存放，兼容旧版根目录快照）。"""
    vault = get_vault_dir(vault_dir)
    backend = make_cloud_backend(settings)
    backend.ensure_dir()

    local_map = {}  # filename -> game_folder
    for fn in os.listdir(vault):
        if not fn.lower().endswith(".zip"):
            continue
        fp = os.path.join(vault, fn)
        gdir = _game_folder_for_zip(fp)
        if project_id and gdir != _safe_game_folder(project_id):
            continue
        local_map[fn] = gdir

    # 扫描云端：<remote_dir>/<game>/saves/*.zip 以及兼容旧版 <remote_dir>/*.zip
    remote_map = {}  # filename -> subpath
    top_entries = backend.list_entries()
    target_folder = _safe_game_folder(project_id) if project_id else ""
    for ent in top_entries:
        if ent["is_dir"]:
            gdir = ent["name"]
            if target_folder and gdir != target_folder:
                continue
            sub = f"{gdir}/saves"
            for f in backend.list_files(sub):
                remote_map[f["filename"]] = sub
        elif not target_folder and ent["name"].lower().endswith(".zip"):
            remote_map.setdefault(ent["name"], "")

    uploaded, downloaded = [], []
    if direction in ("both", "upload"):
        for fn in sorted(set(local_map.keys()) - set(remote_map.keys())):
            sub = f"{local_map[fn]}/saves"
            backend.upload(os.path.join(vault, fn), fn, subpath=sub)
            uploaded.append(f"{sub}/{fn}")
    if direction in ("both", "download"):
        for fn in sorted(set(remote_map.keys()) - set(local_map.keys())):
            sub = remote_map[fn]
            backend.download(fn, os.path.join(vault, fn), subpath=sub)
            downloaded.append(fn)

    return {
        "uploaded": uploaded,
        "downloaded": downloaded,
        "local_total": len(set(local_map.keys()) | set(downloaded)),
        "remote_total": len(set(remote_map.keys()) | set(uploaded)),
    }


TRANSLATION_BUNDLE_NAME = "translation_bundle.zip"


def _pack_translation_bundle(proj):
    """将单个游戏的翻译资产（缓存/角色表/术语表/元数据子集）打包为内存 ZIP。"""
    import io
    cache = proj.load_cache()
    glossary = load_json(proj.glossary_path, [])
    terms = load_json(proj.terms_path, {})
    meta_sync = {
        k: proj.meta.get(k)
        for k in ("name", "engine", "tags", "notes", "fingerprint", "custom_prompt")
        if proj.meta.get(k) not in (None, "", [])
    }
    manifest = {
        "project_id": proj.id,
        "game_name": proj.meta.get("name", proj.id),
        "engine": proj.meta.get("engine", "unknown"),
        "updated_at": int(time.time()),
        "cache_count": len(cache),
        "glossary_count": len(glossary) if isinstance(glossary, list) else 0,
        "terms_count": len(terms) if isinstance(terms, dict) else 0,
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("bundle_manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        zf.writestr("translation_cache.json", json.dumps(cache, ensure_ascii=False, indent=2))
        zf.writestr("glossary.json", json.dumps(glossary, ensure_ascii=False, indent=2))
        zf.writestr("terms.json", json.dumps(terms, ensure_ascii=False, indent=2))
        zf.writestr("meta_sync.json", json.dumps(meta_sync, ensure_ascii=False, indent=2))
    return buf.getvalue(), manifest


def _apply_translation_bundle(proj, raw_bytes, prefer="merge"):
    """将云端翻译包合并到本地项目（prefer='merge' 本地非空优先，'remote' 云端覆盖）。"""
    import io
    stats = {"cache_added": 0, "cache_updated": 0, "glossary_added": 0, "terms_added": 0}
    with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
        names = set(zf.namelist())
        if "translation_cache.json" in names:
            remote_cache = json.loads(zf.read("translation_cache.json").decode("utf-8"))
            if isinstance(remote_cache, dict):
                local_cache = proj.load_cache()
                changed = False
                for k, v in remote_cache.items():
                    if not isinstance(v, str) or not v.strip():
                        continue
                    if k not in local_cache or not (local_cache.get(k) or "").strip():
                        local_cache[k] = v
                        stats["cache_added"] += 1
                        changed = True
                    elif prefer == "remote" and local_cache[k] != v:
                        local_cache[k] = v
                        stats["cache_updated"] += 1
                        changed = True
                if changed:
                    proj.save_cache(local_cache)

        if "glossary.json" in names:
            rg = json.loads(zf.read("glossary.json").decode("utf-8"))
            if isinstance(rg, list):
                lg = load_json(proj.glossary_path, [])
                by_key = {(c.get("var") or c.get("name")): c for c in lg if isinstance(c, dict)}
                changed = False
                for c in rg:
                    if not isinstance(c, dict):
                        continue
                    key = c.get("var") or c.get("name")
                    if not key:
                        continue
                    if key not in by_key:
                        lg.append(c)
                        by_key[key] = c
                        stats["glossary_added"] += 1
                        changed = True
                    else:
                        cur = by_key[key]
                        for fld in ("zh", "style", "relations", "note"):
                            if c.get(fld) and (prefer == "remote" or not cur.get(fld)):
                                cur[fld] = c[fld]
                                changed = True
                if changed:
                    save_json(proj.glossary_path, lg)

        if "terms.json" in names:
            rt = json.loads(zf.read("terms.json").decode("utf-8"))
            if isinstance(rt, dict):
                lt = load_json(proj.terms_path, {})
                changed = False
                for k, v in rt.items():
                    if v and (k not in lt or prefer == "remote"):
                        if k not in lt:
                            stats["terms_added"] += 1
                        lt[k] = v
                        changed = True
                if changed:
                    save_json(proj.terms_path, lt)

        if "meta_sync.json" in names:
            rm = json.loads(zf.read("meta_sync.json").decode("utf-8"))
            if isinstance(rm, dict):
                upd = {}
                if rm.get("notes") and not proj.meta.get("notes"):
                    upd["notes"] = rm["notes"]
                if rm.get("tags") and not proj.meta.get("tags"):
                    upd["tags"] = rm["tags"]
                if rm.get("custom_prompt") and not proj.meta.get("custom_prompt"):
                    upd["custom_prompt"] = rm["custom_prompt"]
                if upd:
                    proj.save_meta(**upd)
    return stats


def sync_project_translation(proj, settings, direction="both"):
    """同步单个游戏的翻译资产到 WebDAV：<remote_dir>/<game_folder>/translation/translation_bundle.zip。"""
    backend = make_cloud_backend(settings)
    gfolder = _safe_game_folder(proj.id, proj.meta.get("name", ""))
    sub = f"{gfolder}/translation"
    backend.ensure_dir(sub)

    remote_files = {x["filename"] for x in backend.list_files(sub)}
    has_remote = TRANSLATION_BUNDLE_NAME in remote_files
    merged_stats = None
    uploaded = False
    downloaded = False

    if direction in ("both", "download"):
        if has_remote:
            raw = backend.download_bytes(TRANSLATION_BUNDLE_NAME, subpath=sub)
            merged_stats = _apply_translation_bundle(proj, raw, prefer="remote" if direction == "download" else "merge")
            downloaded = True
        elif direction == "download":
            raise ValueError(f"云端目录 {sub}/ 下暂无可下载的翻译备份")

    manifest = None
    if direction in ("both", "upload"):
        raw, manifest = _pack_translation_bundle(proj)
        backend.upload_bytes(raw, TRANSLATION_BUNDLE_NAME, subpath=sub)
        uploaded = True

    return {
        "ok": True,
        "remote_path": f"{backend.remote_dir}/{sub}/{TRANSLATION_BUNDLE_NAME}",
        "direction": direction,
        "uploaded": uploaded,
        "downloaded": downloaded,
        "merged": merged_stats,
        "manifest": manifest,
    }
