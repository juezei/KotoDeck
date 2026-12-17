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
