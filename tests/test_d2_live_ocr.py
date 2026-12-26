"""D2 局内 OCR 增强验收测试：区域记忆、连续识别、稳定帧去重、缓存、失焦暂停、历史搜索与校对回写。"""
import base64
import http.client
from http.server import ThreadingHTTPServer
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

import core.library.project as project_mod
from core.ocr.live_ocr import (
    correct_ocr_entry,
    delete_ocr_region,
    list_ocr_regions,
    reset_session_state,
    run_live_ocr_tick,
    save_ocr_region,
    search_ocr_history,
    set_active_ocr_region,
)
from core.ocr.screen_ocr import is_project_window_focused
from server import app as server_app


def _make_frame(pattern: int) -> bytes:
    """生成具有显著不同 dHash 指纹的测试 PNG 帧。"""
    im = Image.new("RGB", (64, 32), (20, 20, 20))
    draw = ImageDraw.Draw(im)
    if pattern == 1:
        draw.rectangle([4, 4, 24, 28], fill=(240, 240, 240))
    elif pattern == 2:
        draw.rectangle([34, 4, 60, 28], fill=(240, 240, 240))
    elif pattern == 3:
        draw.polygon([(32, 2), (60, 30), (4, 30)], fill=(250, 250, 250))
    else:
        draw.ellipse([10, 4, 54, 28], fill=(230, 230, 230))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


class D2LiveOcrTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.tmp = Path(self.root)
        self.enterContext(patch.object(project_mod, "PROJECTS_DIR", str(self.tmp / "projects")))
        self.proj = project_mod.Project("d2_ocr_game")
        self.proj.save_meta(name="OcrVN", engine="generic", exe_path=r"D:\Games\OcrVN\OcrVN.exe")
        reset_session_state(self.proj.id)

    def test_region_memory_crud_per_game(self):
        """按游戏记忆、切换与删除多个 OCR 识别区域。"""
        r1 = save_ocr_region(self.proj, name="对话框", box={"x1": 100, "y1": 500, "x2": 1100, "y2": 700})
        r2 = save_ocr_region(self.proj, name="选项栏", box=[200, 150, 900, 450], activate=False)
        lst = list_ocr_regions(self.proj)
        self.assertEqual(len(lst["regions"]), 2)
        self.assertEqual(lst["active_region_id"], r1["region"]["id"])

        set_active_ocr_region(self.proj, r2["region"]["id"])
        self.assertEqual(list_ocr_regions(self.proj)["active_region_id"], r2["region"]["id"])

        delete_ocr_region(self.proj, r2["region"]["id"])
        lst2 = list_ocr_regions(self.proj)
        self.assertEqual(len(lst2["regions"]), 1)
        self.assertEqual(lst2["active_region_id"], r1["region"]["id"])

    def test_stable_frame_dedup_cache_hit_unfocused_pause_history_and_correction(self):
        """验证失焦暂停、打字机不稳定帧过滤、稳定帧去重、缓存零模型命中、历史搜索与局内校对回写。"""
        reg = save_ocr_region(self.proj, name="主对话框", box={"x1": 10, "y1": 10, "x2": 300, "y2": 100})["region"]
        frame_a = _make_frame(1)
        frame_b = _make_frame(2)
        frame_c = _make_frame(3)

        ocr_calls = 0
        tr_calls = 0

        def fake_ocr(raw: bytes):
            nonlocal ocr_calls
            ocr_calls += 1
            if raw == frame_b:
                return {"ocr_text": "おはよう、今日もいい天気だね。", "engine": "winocr"}
            return {"ocr_text": "選択肢：屋上へ行く", "engine": "winocr"}

        def fake_tr(src: str, _cfg: dict):
            nonlocal tr_calls
            tr_calls += 1
            return "早安，今天天气真不错。" if "おはよう" in src else "选项：去天台"

        # 1. 失焦暂停：窗口未聚焦直接返回 paused_unfocused，不抓屏不识别不翻译
        res_unfocused = run_live_ocr_tick(
            self.proj, {}, region_id=reg["id"], require_focus=True,
            focus_fn=lambda _p: False, capture_fn=lambda _b: frame_a,
            ocr_fn=fake_ocr, translate_fn=fake_tr,
        )
        self.assertEqual(res_unfocused["status"], "paused_unfocused")
        self.assertEqual(ocr_calls, 0)
        self.assertEqual(tr_calls, 0)

        # 2. 聚焦检测逻辑（PID / exe_name 匹配）
        self.assertTrue(is_project_window_focused(self.proj, running_map={self.proj.id: {"pid": 777}}, fg_info={"pid": 777, "exe_name": ""}))
        self.assertTrue(is_project_window_focused(self.proj, running_map={}, fg_info={"pid": 999, "exe_name": "ocrvn.exe"}))
        self.assertFalse(is_project_window_focused(self.proj, running_map={}, fg_info={"pid": 999, "exe_name": "notepad.exe"}))

        # 3. 稳定帧去重：第 1 帧 frame_a -> stabilizing；切换为 frame_b 第 1 帧 -> stabilizing（模拟打字机变化）
        r1 = run_live_ocr_tick(
            self.proj, {}, region_id=reg["id"], img_bytes=frame_a,
            stable_frames=2, ocr_fn=fake_ocr, translate_fn=fake_tr,
        )
        self.assertEqual(r1["status"], "stabilizing")
        r2 = run_live_ocr_tick(
            self.proj, {}, region_id=reg["id"], img_bytes=frame_b,
            stable_frames=2, ocr_fn=fake_ocr, translate_fn=fake_tr,
        )
        self.assertEqual(r2["status"], "stabilizing")
        self.assertEqual(ocr_calls, 0)

        # frame_b 连续第 2 帧稳定 -> 触发 OCR 与翻译，并写入缓存与历史
        r3 = run_live_ocr_tick(
            self.proj, {}, region_id=reg["id"], img_bytes=frame_b,
            stable_frames=2, ocr_fn=fake_ocr, translate_fn=fake_tr,
        )
        self.assertEqual(r3["status"], "translated")
        self.assertFalse(r3["cache_hit"])
        self.assertEqual(r3["dst"], "早安，今天天气真不错。")
        self.assertEqual(ocr_calls, 1)
        self.assertEqual(tr_calls, 1)

        # 画面静止保持 frame_b -> 直接去重 unchanged，不重复 OCR/翻译
        r4 = run_live_ocr_tick(
            self.proj, {}, region_id=reg["id"], img_bytes=frame_b,
            stable_frames=2, ocr_fn=fake_ocr, translate_fn=fake_tr,
        )
        self.assertEqual(r4["status"], "unchanged")
        self.assertEqual(ocr_calls, 1)
        self.assertEqual(tr_calls, 1)

        # 4. 局内校对回写 -> 锁定写入 cache.db 并同步更新历史
        corr = correct_ocr_entry(self.proj, "おはよう、今日もいい天気だね。", "早上好呀，今天天气真好！", region_id=reg["id"])
        self.assertTrue(corr["locked"])
        self.assertEqual(self.proj.get_cached("おはよう、今日もいい天気だね。"), "早上好呀，今天天气真好！")
        self.assertIn("おはよう、今日もいい天気だね。", self.proj.get_locked_keys())

        # 切到 frame_c 再切回 frame_b -> 再次识别到旧句时直接命中人工校对缓存，tr_calls 不增加
        run_live_ocr_tick(self.proj, {}, region_id=reg["id"], img_bytes=frame_c, stable_frames=1, ocr_fn=fake_ocr, translate_fn=fake_tr)
        tr_before_cache = tr_calls
        r_cached = run_live_ocr_tick(
            self.proj, {}, region_id=reg["id"], img_bytes=frame_b,
            stable_frames=1, ocr_fn=fake_ocr, translate_fn=fake_tr,
        )
        self.assertEqual(r_cached["status"], "translated")
        self.assertTrue(r_cached["cache_hit"])
        self.assertEqual(r_cached["dst"], "早上好呀，今天天气真好！")
        self.assertEqual(tr_calls, tr_before_cache)

        # 5. 历史搜索（按中文译文与日文原文均可检索）
        h_zh = search_ocr_history(self.proj, query="天气真好")
        self.assertEqual(h_zh["total"], 1)
        self.assertTrue(h_zh["items"][0]["corrected"])
        h_ja = search_ocr_history(self.proj, query="屋上")
        self.assertEqual(h_ja["total"], 1)

    def test_live_ocr_cache_priority_and_source_labels_use_butterfly_real_locked_entry(self):
        """报告 #99 的 Butterfly 真机锁定词条仍优先命中并标识来源。"""
        reg = save_ocr_region(self.proj, name="对话框", box={"x1": 150, "y1": 200, "x2": 650, "y2": 470})["region"]
        self.proj.update_cache({"Skip": "跳过-人工锁定99"}, source="manual", status="locked")
        translated = []
        result = run_live_ocr_tick(
            self.proj, {}, region_id=reg["id"], img_bytes=_make_frame(1), stable_frames=1,
            ocr_fn=lambda _img: {"ocr_text": "Skip"},
            translate_fn=lambda src, _cfg: translated.append(src) or "错误覆盖",
        )
        self.assertEqual(result["dst"], "跳过-人工锁定99")
        self.assertEqual(result["source"], "manual")
        self.assertEqual(result["cache_source"], "manual")
        self.assertTrue(result["cache_hit"])
        self.assertEqual(translated, [])
        history = search_ocr_history(self.proj)["items"][0]
        self.assertEqual(history["source"], "manual")
        self.assertTrue(history["corrected"])

    def test_live_ocr_cache_source_distinguishes_project_and_ocr_entries(self):
        reg = save_ocr_region(self.proj, name="对话框", box={"x1": 150, "y1": 200, "x2": 650, "y2": 470})["region"]
        cases = (("project-line", "项目词库译文", "imported", "project"), ("ocr-line", "OCR 缓存译文", "ocr", "ocr"))
        for index, (src, dst, source, expected_tier) in enumerate(cases, start=1):
            self.proj.update_cache({src: dst}, source=source, status="auto")
            result = run_live_ocr_tick(
                self.proj, {}, region_id=reg["id"], img_bytes=_make_frame(index), stable_frames=1,
                ocr_fn=lambda _img, line=src: {"ocr_text": line},
                translate_fn=lambda *_args: self.fail("缓存命中不应发起翻译"),
            )
            self.assertEqual(result["dst"], dst)
            self.assertEqual(result["cache_source"], expected_tier)

    def test_same_project_restart_discards_tick_returning_after_reset(self):
        """同项目 restart 清理后，已在途 OCR 不得重建旧结果或历史。"""
        reg = save_ocr_region(self.proj, name="对话框", box={"x1": 150, "y1": 200, "x2": 650, "y2": 470})["region"]
        entered = threading.Event()
        release = threading.Event()

        def delayed_ocr(_img):
            entered.set()
            self.assertTrue(release.wait(timeout=5))
            return {"ocr_text": "在途旧台词"}

        result = []
        worker = threading.Thread(target=lambda: result.append(run_live_ocr_tick(
            self.proj, {}, region_id=reg["id"], img_bytes=_make_frame(1), stable_frames=1,
            ocr_fn=delayed_ocr, translate_fn=lambda *_args: "旧译文",
        )))
        worker.start()
        self.assertTrue(entered.wait(timeout=5))
        reset_session_state(self.proj.id)
        release.set()
        worker.join(timeout=5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result[0]["status"], "stale")
        self.assertEqual(search_ocr_history(self.proj)["total"], 0)
        self.assertIsNone(self.proj.get_cached("在途旧台词"))

    def test_same_project_restart_guards_translation_cache_write(self):
        """重启与运行期翻译并发时，旧 OCR 翻译不可写入项目缓存。"""
        reg = save_ocr_region(
            self.proj, name="对话框", box={"x1": 150, "y1": 200, "x2": 650, "y2": 470},
        )["region"]
        entered = threading.Event()
        release = threading.Event()

        def delayed_translate(proj, texts, _cfg, *, source, _cache_write_guard):
            self.assertEqual(source, "ocr")
            entered.set()
            self.assertTrue(release.wait(timeout=5))
            with _cache_write_guard() as may_write:
                if may_write:
                    proj.update_cache({texts[0]: "旧译文"}, source="ocr", status="auto")
            return {"translations": {texts[0]: "旧译文"}}

        result = []
        with patch("core.ocr.live_ocr.translate_runtime_texts", side_effect=delayed_translate):
            worker = threading.Thread(target=lambda: result.append(run_live_ocr_tick(
                self.proj, {}, region_id=reg["id"], img_bytes=_make_frame(1), stable_frames=1,
                ocr_fn=lambda _img: {"ocr_text": "在途翻译台词"},
            )))
            worker.start()
            self.assertTrue(entered.wait(timeout=5))
            reset_session_state(self.proj.id)
            release.set()
            worker.join(timeout=5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result[0]["status"], "stale")
        self.assertIsNone(self.proj.get_cached("在途翻译台词"))
        self.assertEqual(search_ocr_history(self.proj)["total"], 0)

    def test_http_live_ocr_endpoints(self):
        """验证 HTTP 路由：ocr-regions / ocr-tick / ocr-history / ocr-correct。"""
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
        st, rsave = req("POST", f"/api/projects/{pid}/ocr-regions", {
            "action": "save", "name": "对话框", "box": {"x1": 0, "y1": 0, "x2": 200, "y2": 80},
        })
        self.assertEqual(st, 200)
        rid = rsave["region"]["id"]

        st, rget = req("GET", f"/api/projects/{pid}/ocr-regions")
        self.assertEqual(st, 200)
        self.assertEqual(rget["active_region_id"], rid)

        self.proj.update_cache({"テスト台詞": "测试缓存台词"}, source="ocr", status="auto")
        b64_img = base64.b64encode(_make_frame(1)).decode("ascii")
        with patch("core.ocr.live_ocr.win_ocr_bytes", return_value={"lines": [{"text": "テスト台詞"}]}):
            st, tick = req("POST", f"/api/projects/{pid}/ocr-tick", {
                "region_id": rid, "image_b64": b64_img, "stable_frames": 1, "require_focus": False,
            })
        self.assertEqual(st, 200)
        self.assertEqual(tick["status"], "translated")
        self.assertTrue(tick["cache_hit"])
        self.assertEqual(tick["dst"], "测试缓存台词")

        st, corr = req("POST", f"/api/projects/{pid}/ocr-correct", {
            "src": "テスト台詞", "dst": "局内精校台词", "region_id": rid,
        })
        self.assertEqual(st, 200)
        self.assertTrue(corr["locked"])

        st, hist = req("GET", f"/api/projects/{pid}/ocr-history?q=%E7%B2%BE%E6%A0%A1")
        self.assertEqual(st, 200)
        self.assertEqual(hist["total"], 1)
        self.assertEqual(hist["items"][0]["dst"], "局内精校台词")

    def test_screen_ocr_returns_src_and_warning_on_empty_or_failed_translate(self):
        """回归问题 52：单次截屏 OCR lines 同时含 src/text，翻译失败与未识出文字均透出明确中文 warning。"""
        from core.ocr.screen_ocr import ocr_and_translate_image

        raw_img = _make_frame(1)
        with patch("core.ocr.screen_ocr.win_ocr_bytes", return_value={
            "text": "おはよう", "lines": [{"text": "おはよう", "box": [0, 0, 40, 20]}], "error": "",
        }), patch("core.ocr.screen_ocr.translate_runtime_texts", return_value={
            "translations": {"おはよう": "早上好"}, "newly_translated": 1,
        }), patch("core.ocr.screen_ocr.render_translated_image", return_value=raw_img):
            res = ocr_and_translate_image(raw_img, {"engine": "llm", "api_key": "k"}, proj=self.proj)
        self.assertEqual(res["lines"][0]["src"], "おはよう")
        self.assertEqual(res["lines"][0]["text"], "おはよう")
        self.assertEqual(res["lines"][0]["dst"], "早上好")
        self.assertNotIn("warning", res)

        # 翻译全部失败时仍保留识别原文，并返回明确中文 warning 而非静默留白
        with patch("core.ocr.screen_ocr.win_ocr_bytes", return_value={
            "text": "こんばんは", "lines": [{"text": "こんばんは", "box": [0, 0, 40, 20]}], "error": "",
        }), patch("core.ocr.screen_ocr.translate_runtime_texts", return_value={
            "translations": {}, "newly_translated": 0, "error": "上游接口超时",
        }):
            res_fail = ocr_and_translate_image(raw_img, {"engine": "llm", "api_key": "k"}, proj=self.proj)
        self.assertEqual(res_fail["lines"][0]["src"], "こんばんは")
        self.assertEqual(res_fail["lines"][0]["dst"], "")
        self.assertIn("上游接口超时", res_fail["warning"])

        # WinOCR 异常且无文字时透出中文识别失败原因
        with patch("core.ocr.screen_ocr.win_ocr_bytes", return_value={
            "text": "", "lines": [], "error": "未安装日语语言包",
        }):
            res_empty = ocr_and_translate_image(raw_img, {"engine": "google"}, proj=None)
        self.assertEqual(res_empty["lines"], [])
        self.assertIn("未安装日语语言包", res_empty["warning"])

        # 通用模式（proj=None）配置 LLM 时按 call_llm(cfg, messages) 正确顺序调用大模型
        called = {}

        def _fake_call_llm(cfg_arg, msgs_arg):
            called["cfg"] = cfg_arg
            called["msgs"] = msgs_arg
            return json.dumps([{"id": "0", "dst": "晚上好"}], ensure_ascii=False)

        with patch("core.ocr.screen_ocr.win_ocr_bytes", return_value={
            "text": "こんばんは", "lines": [{"text": "こんばんは", "box": [0, 0, 40, 20]}], "error": "",
        }), patch("core.llm.call_llm", side_effect=_fake_call_llm), patch(
            "core.ocr.screen_ocr.render_translated_image", return_value=raw_img
        ):
            res_generic = ocr_and_translate_image(
                raw_img,
                {"engine": "llm", "protocol": "openai", "api_key": "sk-test", "model": "gpt-4o-mini"},
                proj=None,
            )
        self.assertIsInstance(called["cfg"], dict)
        self.assertIsInstance(called["msgs"], list)
        self.assertEqual(res_generic["lines"][0]["dst"], "晚上好")
        self.assertNotIn("warning", res_generic)

    def test_screen_ocr_separates_reasons_and_writes_kotodeck_log(self):
        """回归问题 52：分开报没识别到/没 Key/翻译失败/框选过小，并真实写入 logs/kotodeck.log。"""
        import logging
        from logging.handlers import RotatingFileHandler
        from core.ocr.screen_ocr import ocr_and_translate_image
        from core.runtime.diagnostics import configure_rotating_logging

        log_path = Path(configure_rotating_logging(str(self.tmp / "projects")))

        def _cleanup_log_handlers():
            lg = logging.getLogger("kotodeck")
            for h in list(lg.handlers):
                if isinstance(h, RotatingFileHandler):
                    lg.removeHandler(h)
                    try:
                        h.close()
                    except Exception:
                        pass

        self.addCleanup(_cleanup_log_handlers)
        raw_img = _make_frame(1)

        # 1. 没识别到（且系统仅含英文 OCR 包、未配大模型 Key）
        with patch("core.ocr.screen_ocr.win_ocr_bytes", return_value={
            "text": "", "lines": [], "error": "", "lang": "en-US", "available_langs": ["en-US", "zh-Hans-CN"],
        }):
            r_empty = ocr_and_translate_image(raw_img, {"engine": "llm", "api_key": ""}, proj=None)
        self.assertEqual(r_empty["reason_code"], "ocr_empty")
        self.assertIn("日语语言包", r_empty["warning"])

        # 2. 识别到原文但没配置 API Key（且关闭 Google 回退）
        with patch("core.ocr.screen_ocr.win_ocr_bytes", return_value={
            "text": "Hello", "lines": [{"text": "Hello", "box": [0, 0, 40, 20]}], "error": "", "lang": "en-US",
        }):
            r_nokey = ocr_and_translate_image(
                raw_img, {"engine": "llm", "api_key": "", "google_fallback": False}, proj=self.proj,
            )
        self.assertEqual(r_nokey["reason_code"], "no_api_key")
        self.assertIn("API Key", r_nokey["warning"])

        # 3. Vision 模式未配置 API Key 直接明确报错
        r_vkey = ocr_and_translate_image(raw_img, {"engine": "llm", "api_key": ""}, proj=None, engine="vision")
        self.assertFalse(r_vkey["ok"])
        self.assertEqual(r_vkey["reason_code"], "no_api_key")
        self.assertIn("API Key", r_vkey["error"])

        # 4. 连续 OCR 没配 Key 不再静默伪装成译文
        reset_session_state(self.proj.id)
        reg = save_ocr_region(self.proj, name="对话框", box={"x1": 0, "y1": 0, "x2": 100, "y2": 50})["region"]
        with patch("core.ocr.live_ocr.win_ocr_bytes", return_value={
            "text": "Good evening", "lines": [{"text": "Good evening"}], "error": "",
        }):
            r_live = run_live_ocr_tick(
                self.proj, {"engine": "llm", "api_key": "", "google_fallback": False},
                region_id=reg["id"], img_bytes=raw_img, stable_frames=1, require_focus=False,
            )
        self.assertEqual(r_live["reason_code"], "no_api_key")
        self.assertEqual(r_live["dst"], "")
        self.assertIn("API Key", r_live["warning"])

        # 5. HTTP /api/ocr/screen 区分框选过小与抓屏失败，且对无效 project_id 不新建空目录
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))

        def post_screen(body):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            headers = {"X-NT-Token": server_app.API_TOKEN, "Content-Type": "application/json"}
            conn.request("POST", "/api/ocr/screen", json.dumps(body), headers)
            resp = conn.getresponse()
            data = json.loads(resp.read().decode("utf-8"))
            conn.close()
            return resp.status, data

        with patch("server.routes_ocr.capture_screen_region_detailed", return_value={
            "status": "too_small", "image_bytes": None, "box": None, "reason": "框选区域过小，请按住左键拖出矩形",
        }):
            st, d_small = post_screen({"project_id": "missing_ghost_id"})
        self.assertEqual(st, 200)
        self.assertTrue(d_small["cancelled"])
        self.assertEqual(d_small["reason_code"], "box_too_small")
        self.assertIn("框选区域过小", d_small["warning"])
        self.assertFalse((self.tmp / "projects" / "missing_ghost_id").exists())

        with patch("server.routes_ocr.capture_screen_region_detailed", return_value={
            "status": "error", "image_bytes": None, "box": None, "reason": "无法截取当前屏幕",
        }):
            st, d_err = post_screen({})
        self.assertEqual(st, 200)
        self.assertFalse(d_err["ok"])
        self.assertEqual(d_err["reason_code"], "capture_failed")
        self.assertIn("无法截取当前屏幕", d_err["error"])

        # 6. 校验 logs/kotodeck.log 已落盘且非空（不再是 0 字节）
        for h in logging.getLogger("kotodeck").handlers:
            h.flush()
        self.assertTrue(log_path.is_file())
        log_text = log_path.read_text(encoding="utf-8")
        self.assertGreater(len(log_text), 0)
        self.assertIn("screen OCR", log_text)


