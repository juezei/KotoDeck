"""A3 多套译文包管理验收测试：元数据记录、无残留切换、保留用户个人修改与 HTTP 路由。"""
import hashlib
import http.client
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import zlib

from adapters import get_adapter
import core.library.project as project_mod
from core.library.packaging import export_ntpack
from core.library.translation_packs import (
    activate_translation_pack,
    deactivate_translation_pack,
    delete_translation_pack,
    list_translation_packs,
    register_pack_from_file,
    save_current_as_pack,
    update_translation_pack,
)
from core.runtime.mount_sync import install_hook_with_digest
from server import app as server_app


class A3TranslationPacksTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.tmp = Path(self.root)
        self.enterContext(patch.object(project_mod, "PROJECTS_DIR", str(self.tmp / "projects")))
        self.proj = project_mod.Project("a3_game")
        self.proj.save_meta(name="PackDemo", engine="renpy", source_lang="ja")

    def test_switch_packs_leaves_zero_residue_and_preserves_manual_and_ocr(self):
        """核心验收：切换包 A -> 包 B 不残留包 A 独有译文，同时完整保留用户个人修改与 OCR 词条。"""
        # 用户个人修改（全局锁定 + 上下文人工锁定）与 OCR 词条
        self.proj.update_cache({"共通の台詞": "我的个人精校版"}, source="manual", status="locked")
        self.proj.update_cache({"個人だけの句": "个人新增锁定句"}, source="manual", status="locked")
        self.proj.update_cache({"看板の文字": "OCR招牌译文"}, source="ocr", status="auto")
        self.proj.update_context_cache(
            [{"src": "共通の台詞", "dst": "场景1专属人工译文", "scene_id": "s1", "speaker": "美咲"}],
            source="manual", status="locked",
        )

        # 包 A（MTool JSON）与 包 B（MTool JSON）
        pack_a_file = self.tmp / "pack_a.json"
        pack_a_bytes = json.dumps({
            "MTool_Meta_DO_NOT_REMOVE": "v1",
            "共通の台詞": "包A共通译文",
            "包Aだけの台詞": "包A独有译文",
            "共有の台詞": "包A版本译文",
        }, ensure_ascii=False).encode("utf-8-sig")
        pack_a_file.write_bytes(pack_a_bytes)

        pack_b_file = self.tmp / "pack_b.json"
        pack_b_bytes = json.dumps({
            "共通の台詞": "包B共通译文",
            "包Bだけの台詞": "包B独有译文",
            "共有の台詞": "包B版本译文",
        }, ensure_ascii=False).encode("utf-8")
        pack_b_file.write_bytes(pack_b_bytes)

        reg_a = register_pack_from_file(
            self.proj, str(pack_a_file),
            name="汉化组A精修", author="汉化组A", source="社区精修", target_version="v1.0", activate=True,
        )
        reg_b = register_pack_from_file(
            self.proj, str(pack_b_file),
            name="汉化组B润色", author="汉化组B", source="贴吧分享", target_version="v1.2", activate=False,
        )

        # 校验元信息：作者、来源、适配版本、文件摘要与启用状态
        self.assertEqual(reg_a["pack"]["file_digest"], hashlib.sha256(pack_a_bytes).hexdigest())
        self.assertEqual(reg_b["pack"]["file_digest"], hashlib.sha256(pack_b_bytes).hexdigest())
        self.assertEqual(reg_a["pack"]["author"], "汉化组A")
        self.assertEqual(reg_b["pack"]["target_version"], "v1.2")
        self.assertTrue(reg_a["pack"]["active"])
        self.assertFalse(reg_b["pack"]["active"])

        # 包 A 生效：包 A 独有译文存在，但个人修改未被覆盖
        self.assertEqual(self.proj.get_cached("包Aだけの台詞"), "包A独有译文")
        self.assertEqual(self.proj.get_cached("共有の台詞"), "包A版本译文")
        self.assertEqual(self.proj.get_cached("共通の台詞"), "我的个人精校版")
        self.assertEqual(self.proj.get_cached("個人だけの句"), "个人新增锁定句")
        self.assertEqual(self.proj.get_cached("看板の文字"), "OCR招牌译文")

        # 切换到包 B：包 A 独有译文彻底清除，包 B 译文生效，个人修改与上下文人工覆盖完好保留
        sw_b = activate_translation_pack(self.proj, reg_b["pack"]["id"])
        self.assertTrue(sw_b["ok"])
        self.assertEqual(sw_b["previous_pack_id"], reg_a["pack"]["id"])
        self.assertIsNone(self.proj.get_cached("包Aだけの台詞"))
        self.assertEqual(self.proj.get_cached("包Bだけの台詞"), "包B独有译文")
        self.assertEqual(self.proj.get_cached("共有の台詞"), "包B版本译文")
        self.assertEqual(self.proj.get_cached("共通の台詞"), "我的个人精校版")
        self.assertEqual(self.proj.get_cached("個人だけの句"), "个人新增锁定句")
        self.assertEqual(self.proj.get_cached("看板の文字"), "OCR招牌译文")
        hit_ctx = self.proj.resolve_cached("共通の台詞", scene_id="s1", speaker="美咲")
        self.assertEqual(hit_ctx["dst"], "场景1专属人工译文")
        self.assertEqual(hit_ctx["tier"], "context_locked")
        self.assertEqual(self.proj.stats()["active_pack_id"], reg_b["pack"]["id"])
        self.assertEqual(self.proj.stats()["active_pack_name"], "汉化组B润色")

        # 再切回包 A：包 B 独有译文彻底清除，个人修改依然保留
        activate_translation_pack(self.proj, reg_a["pack"]["id"])
        self.assertIsNone(self.proj.get_cached("包Bだけの台詞"))
        self.assertEqual(self.proj.get_cached("包Aだけの台詞"), "包A独有译文")
        self.assertEqual(self.proj.get_cached("共通の台詞"), "我的个人精校版")

        # 停用当前包：清除包译文，保留个人修改与 OCR
        deact = deactivate_translation_pack(self.proj)
        self.assertTrue(deact["ok"])
        self.assertIsNone(self.proj.get_cached("包Aだけの台詞"))
        self.assertEqual(self.proj.get_cached("共通の台詞"), "我的个人精校版")
        self.assertEqual(self.proj.get_cached("看板の文字"), "OCR招牌译文")
        self.assertEqual(self.proj.stats()["active_pack_id"], "")

    def test_ntpack_and_workspace_snapshot_update_and_delete(self):
        """支持 .ntpack 登记、保存当前工作区为包、编辑元信息与删除已启用包。"""
        self.proj.update_cache({"台詞1": "自翻译文1"}, source="llm", status="auto")
        self.proj.update_cache({"固定句": "手工固定"}, source="manual", status="locked")
        nt_path = export_ntpack(self.proj, out_path=str(self.tmp / "v1.ntpack"), pack_label="社区包V1")["out"]

        ws = save_current_as_pack(self.proj, name="我的自翻", author="我", target_version="v1.0", activate=True)
        nt = register_pack_from_file(self.proj, nt_path, author="社区", target_version="v1.1", activate=False)
        self.assertEqual(nt["pack"]["kind"], "ntpack")
        self.assertEqual(ws["pack"]["kind"], "workspace_snapshot")

        updated = update_translation_pack(self.proj, ws["pack"]["id"], name="我的自翻精修", note="第1版")
        self.assertEqual(updated["name"], "我的自翻精修")
        self.assertEqual(self.proj.stats()["active_pack_name"], "我的自翻精修")

        # 删除当前启用包：清除包译文但保留手工固定项
        deleted = delete_translation_pack(self.proj, ws["pack"]["id"])
        self.assertTrue(deleted["was_active"])
        self.assertIsNone(self.proj.get_cached("台詞1"))
        self.assertEqual(self.proj.get_cached("固定句"), "手工固定")
        self.assertEqual(len(list_translation_packs(self.proj)["packs"]), 1)

    def test_http_endpoints_for_translation_packs(self):
        """验证 HTTP 路由端到端：packs / packs-add / packs-activate / packs-update / packs-deactivate / packs-delete。"""
        p_file = self.tmp / "http_pack.json"
        p_file.write_text(json.dumps({"おはよう": "早安"}, ensure_ascii=False), encoding="utf-8")

        srv = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))

        def req(method, path, body=None):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            headers = {"X-NT-Token": server_app.API_TOKEN, "Content-Type": "application/json"}
            conn.request(method, path, json.dumps(body) if body is not None else None, headers)
            resp = conn.getresponse()
            data = json.loads(resp.read().decode("utf-8"))
            conn.close()
            return resp.status, data

        pid = self.proj.id
        st, added = req("POST", f"/api/projects/{pid}/packs-add", {
            "mode": "file", "path": str(p_file), "name": "精修包1", "author": "测试组",
            "source": "论坛", "target_version": "v1.0", "activate": False,
        })
        self.assertEqual(st, 200)
        pack_id = added["result"]["pack"]["id"]

        st, lst = req("GET", f"/api/projects/{pid}/packs")
        self.assertEqual(st, 200)
        self.assertEqual(len(lst["packs"]), 1)
        self.assertFalse(lst["packs"][0]["active"])

        st, act = req("POST", f"/api/projects/{pid}/packs-activate", {"pack_id": pack_id})
        self.assertEqual(st, 200)
        self.assertEqual(act["project"]["active_pack_id"], pack_id)
        self.assertEqual(self.proj.get_cached("おはよう"), "早安")

        st, upd = req("POST", f"/api/projects/{pid}/packs-update", {"pack_id": pack_id, "author": "新作者"})
        self.assertEqual(st, 200)
        self.assertEqual(upd["pack"]["author"], "新作者")

        st, deact = req("POST", f"/api/projects/{pid}/packs-deactivate", {})
        self.assertEqual(st, 200)
        self.assertEqual(deact["project"]["active_pack_id"], "")

        st, dl = req("POST", f"/api/projects/{pid}/packs-delete", {"pack_id": pack_id})
        self.assertEqual(st, 200)
        self.assertTrue(dl["result"]["ok"])

    def test_mounted_pack_switch_and_deactivate_syncs_across_engines(self):
        """P0：已挂载游戏切包/停用/删包时，四大挂载引擎自动刷新或卸载目录词典且保持幂等。"""
        pa = self.tmp / "sync_pack_a.json"
        pb = self.tmp / "sync_pack_b.json"
        pa.write_text(json.dumps({"Hello": "你好A", "OnlyA": "仅A"}, ensure_ascii=False), encoding="utf-8")
        pb.write_text(json.dumps({"Hello": "你好B", "OnlyB": "仅B"}, ensure_ascii=False), encoding="utf-8")

        # 1) Ren'Py：切包刷新 nexttrans_dict.zlib；留手工项停用重刷；无手工项停用自动卸载
        rp_dir = self.tmp / "SyncRenPy"
        (rp_dir / "game").mkdir(parents=True)
        (rp_dir / "game" / "script.rpy").write_text('label start:\n    "Hello"\n', encoding="utf-8")
        p_rp = project_mod.open_or_create_project(str(rp_dir), "renpy")
        ra = register_pack_from_file(p_rp, str(pa), name="包A", activate=True)
        rb = register_pack_from_file(p_rp, str(pb), name="包B", activate=False)
        install_hook_with_digest(get_adapter("renpy"), p_rp, str(rp_dir))
        dict_zlib = rp_dir / "game" / "nexttrans_dict.zlib"
        self.assertEqual(json.loads(zlib.decompress(dict_zlib.read_bytes()).decode("utf-8"))["Hello"], "你好A")

        sw = activate_translation_pack(p_rp, rb["pack"]["id"])
        self.assertEqual(sw["mount_sync"]["action"], "remounted")
        d_after = json.loads(zlib.decompress(dict_zlib.read_bytes()).decode("utf-8"))
        self.assertEqual(d_after.get("Hello"), "你好B")
        self.assertEqual(d_after.get("OnlyB"), "仅B")
        self.assertNotIn("OnlyA", d_after)

        # 有手工锁定项时停用包：保持挂载但仅剩手工项
        p_rp.update_cache({"ManualOnly": "手工锁定"}, source="manual", status="locked")
        de1 = deactivate_translation_pack(p_rp)
        self.assertEqual(de1["mount_sync"]["action"], "remounted")
        self.assertTrue(p_rp.meta["hook_installed"])
        d_manual = json.loads(zlib.decompress(dict_zlib.read_bytes()).decode("utf-8"))
        self.assertEqual(d_manual.get("ManualOnly"), "手工锁定")
        self.assertNotIn("OnlyB", d_manual)

        # 无手工项时停用包：自动卸载补丁零残留
        p_rp2 = project_mod.open_or_create_project(str(rp_dir), "renpy")
        p_rp2.cache_store.restore_translation_entries([])
        r_clean = register_pack_from_file(p_rp2, str(pa), name="净包A", activate=True)
        install_hook_with_digest(get_adapter("renpy"), p_rp2, str(rp_dir))
        de2 = deactivate_translation_pack(p_rp2)
        self.assertEqual(de2["mount_sync"]["action"], "unmounted")
        self.assertFalse(p_rp2.meta["hook_installed"])
        self.assertFalse(dict_zlib.exists())
        self.assertFalse((rp_dir / "game" / "00_nexttrans_loader.rpy").exists())
        self.assertTrue(r_clean["pack"]["id"])

        # 2) RPG Maker MZ：切包刷新 data/nexttrans_dict.json 且 plugins.js 不重复注册；删激活包自动卸载
        rm_dir = self.tmp / "SyncRMZ"
        (rm_dir / "data").mkdir(parents=True)
        (rm_dir / "js" / "plugins").mkdir(parents=True)
        (rm_dir / "data" / "System.json").write_text('{"gameTitle":"Demo"}', encoding="utf-8")
        orig_plugins = 'var $plugins = [\n{"name":"Core","status":true,"description":"","parameters":{}}\n];\n'
        (rm_dir / "js" / "plugins.js").write_text(orig_plugins, encoding="utf-8")
        p_rm = project_mod.open_or_create_project(str(rm_dir), "rpgmaker")
        register_pack_from_file(p_rm, str(pa), name="RM包A", activate=True)
        rm_b = register_pack_from_file(p_rm, str(pb), name="RM包B", activate=False)
        install_hook_with_digest(get_adapter("rpgmaker"), p_rm, str(rm_dir))
        sw_rm = activate_translation_pack(p_rm, rm_b["pack"]["id"])
        self.assertEqual(sw_rm["mount_sync"]["action"], "remounted")
        rm_dict = json.loads((rm_dir / "data" / "nexttrans_dict.json").read_text(encoding="utf-8"))
        self.assertEqual(rm_dict.get("Hello"), "你好B")
        self.assertNotIn("OnlyA", rm_dict)
        self.assertEqual((rm_dir / "js" / "plugins.js").read_text(encoding="utf-8").count("NextTransLoader"), 1)
        dl_rm = delete_translation_pack(p_rm, rm_b["pack"]["id"])
        self.assertEqual(dl_rm["mount_sync"]["action"], "unmounted")
        self.assertFalse(p_rm.meta["hook_installed"])
        self.assertFalse((rm_dir / "data" / "nexttrans_dict.json").exists())

        # 3) TyranoScript：切包刷新 data/nexttrans_dict.json 且 index.html 不重复插入 script 标签
        ty_dir = self.tmp / "SyncTyrano"
        ty_dir.mkdir(parents=True)
        (ty_dir / "index.html").write_text("<html><body><div>Hi</div></body></html>", encoding="utf-8")
        p_ty = project_mod.open_or_create_project(str(ty_dir), "tyrano")
        register_pack_from_file(p_ty, str(pa), name="Ty包A", activate=True)
        ty_b = register_pack_from_file(p_ty, str(pb), name="Ty包B", activate=False)
        install_hook_with_digest(get_adapter("tyrano"), p_ty, str(ty_dir))
        sw_ty = activate_translation_pack(p_ty, ty_b["pack"]["id"])
        self.assertEqual(sw_ty["mount_sync"]["action"], "remounted")
        ty_dict = json.loads((ty_dir / "data" / "nexttrans_dict.json").read_text(encoding="utf-8"))
        self.assertEqual(ty_dict.get("Hello"), "你好B")
        self.assertNotIn("OnlyA", ty_dict)
        self.assertEqual((ty_dir / "index.html").read_text(encoding="utf-8").count("nexttrans_loader.js"), 1)

        # 4) Unity (BepInEx/XUnity)：切包刷新 NextTrans.txt 且保留原始 .ntbak
        un_dir = self.tmp / "SyncUnity"
        (un_dir / "BepInEx" / "config").mkdir(parents=True)
        ini_p = un_dir / "BepInEx" / "config" / "AutoTranslatorConfig.ini"
        ini_p.write_text("[Service]\nEndpoint=GoogleTranslate\n", encoding="utf-8")
        p_un = project_mod.open_or_create_project(str(un_dir), "unity")
        register_pack_from_file(p_un, str(pa), name="Un包A", activate=True)
        un_b = register_pack_from_file(p_un, str(pb), name="Un包B", activate=False)
        install_hook_with_digest(get_adapter("unity"), p_un, str(un_dir))
        sw_un = activate_translation_pack(p_un, un_b["pack"]["id"])
        self.assertEqual(sw_un["mount_sync"]["action"], "remounted")
        nt_txt = (un_dir / "BepInEx" / "Translation" / "zh-CN" / "Text" / "NextTrans.txt").read_text(encoding="utf-8")
        self.assertIn("Hello=你好B", nt_txt)
        self.assertNotIn("OnlyA=仅A", nt_txt)
        self.assertTrue((un_dir / "BepInEx" / "config" / "AutoTranslatorConfig.ini.ntbak").is_file())

        # 5) 通用模式等不支持挂载的引擎安静跳过
        gen_dir = self.tmp / "SyncGeneric"
        gen_dir.mkdir(parents=True)
        p_gen = project_mod.open_or_create_project(str(gen_dir), "generic")
        p_gen.save_meta(hook_installed=True)
        gen_a = register_pack_from_file(p_gen, str(pa), name="GenA", activate=True)
        self.assertEqual(gen_a["activated"]["mount_sync"]["action"], "skipped")
        self.assertTrue(ra["pack"]["id"])
