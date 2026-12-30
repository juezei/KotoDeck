"""TyranoScript 引擎适配器回归测试（检测、.ks 提取、Node.js 插件运行、卸载还原、独立补丁）。"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import zipfile

import adapters
import core.common as common_mod
import core.packaging as pkg_mod
import core.project as project_mod
from adapters.tyrano.adapter import TyranoAdapter


class TestTyranoAdapter(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="nexttrans_tyrano_")
        self._orig = (common_mod.PROJECTS_DIR, project_mod.PROJECTS_DIR)
        common_mod.PROJECTS_DIR = self._tmp
        project_mod.PROJECTS_DIR = self._tmp

    def tearDown(self):
        common_mod.PROJECTS_DIR, project_mod.PROJECTS_DIR = self._orig
        shutil.rmtree(self._tmp, ignore_errors=True)

    def _make_sample_game(self):
        gdir = os.path.join(self._tmp, "tyrano_game")
        os.makedirs(os.path.join(gdir, "tyrano"), exist_ok=True)
        os.makedirs(os.path.join(gdir, "data", "scenario"), exist_ok=True)
        with open(os.path.join(gdir, "index.html"), "w", encoding="utf-8") as f:
            f.write("<html><head></head><body><div id='tyrano_base'></div></body></html>")
        ks = """
; comment line
[chara_new name="akane" jname="あかね"]
*scene1
#akane
おはよう、[emb exp="f.player"]！[p]
[glink text="学校へ行く" target="*school"]
[iscript]
var hidden = "do not extract";
[endscript]
*school
#
学校に着いた。[l][r]
"""
        with open(os.path.join(gdir, "data", "scenario", "first.ks"), "w", encoding="utf-8") as f:
            f.write(ks)
        return gdir

    def test_detect_extract_mount_node_and_unmount(self):
        gdir = self._make_sample_game()
        det = adapters.detect_adapter(gdir)
        self.assertIsNotNone(det)
        self.assertEqual(det.name, "tyrano")

        proj = project_mod.Project("tyrano_p")
        proj.save_meta(engine="tyrano", name="TyranoSample")
        ad = TyranoAdapter()
        res = ad.extract(proj, gdir)
        self.assertEqual(res["characters"], 1)
        self.assertEqual(res["scenes"], 2)

        dc = common_mod.load_json(proj.contexts_path)
        all_ents = [e for sc in dc["scenes"] for e in sc["entries"]]
        texts = [e["text"] for e in all_ents]
        self.assertIn('おはよう、[emb exp="f.player"]！', texts)
        self.assertIn("学校へ行く", texts)
        self.assertIn("学校に着いた。", texts)
        self.assertFalse(any("do not extract" in t for t in texts))

        # 写入译文 + 角色中文名，挂载并在 Node.js 中验证 Hook 生效
        gl = common_mod.load_json(proj.glossary_path)
        gl[0]["zh"] = "茜"
        common_mod.save_json(proj.glossary_path, gl)
        proj.update_cache({
            'おはよう、[emb exp="f.player"]！': '早上好，[emb exp="f.player"]！',
            "学校へ行く": "去学校",
            "学校に着いた。": "到达学校了。",
        }, source="llm")

        mres = ad.install_hook(proj, gdir)
        with open(os.path.join(gdir, "index.html"), "r", encoding="utf-8") as f:
            self.assertIn("nexttrans_loader.js", f.read())

        harness = f"""
const fs = require("fs");
global.XMLHttpRequest = function() {{
  this.open = function(m, u) {{ this._u = u; }};
  this.overrideMimeType = function() {{}};
  this.setRequestHeader = function() {{}};
  this.send = function() {{
    if (this._u === "./data/nexttrans_dict.json") {{
      this.status = 200;
      this.responseText = fs.readFileSync({json.dumps(mres["dict"])}, "utf8");
    }}
  }};
}};
const seen = {{}};
global.TYRANO = {{
  kag: {{
    ftag: {{
      master_tag: {{
        text: {{ start(pm) {{ seen.text = pm.val; }} }},
        glink: {{ start(pm) {{ seen.glink = pm.text; }} }},
        chara_ptext: {{ start(pm) {{ seen.chara = pm.name; }} }},
      }}
    }}
  }}
}};
require({json.dumps(mres["loader"])});
TYRANO.kag.ftag.master_tag.text.start({{ val: "学校に着いた。" }});
TYRANO.kag.ftag.master_tag.glink.start({{ text: "学校へ行く" }});
TYRANO.kag.ftag.master_tag.chara_ptext.start({{ name: "あかね" }});
console.log(JSON.stringify(seen));
"""
        proc = subprocess.run(["node", "-e", harness], capture_output=True, text=True, encoding="utf-8", check=True)
        seen = json.loads(proc.stdout.strip())
        self.assertEqual(seen, {"text": "到达学校了。", "glink": "去学校", "chara": "茜"})

        # 独立补丁导出测试
        pres = pkg_mod.export_standalone_patch(proj)
        with zipfile.ZipFile(pres["out"], "r") as zf:
            self.assertIn("tyrano/nexttrans_loader.js", zf.namelist())
            self.assertIn("data/nexttrans_dict.json", zf.namelist())
            loader = zf.read("tyrano/nexttrans_loader.js").decode("utf-8")
            self.assertIn('var LIVE_URL = "";', loader)
            self.assertIn('var INSTALLATION = "";', loader)
            self.assertIn('var RUNTIME_TOKEN = "";', loader)
            self.assertIn('var CAPTURE_MISSED = false;', loader)
            self.assertNotIn(proj.ensure_runtime_token(), loader)

        # 卸载零残留还原
        ad.uninstall_hook(proj, gdir)
        self.assertFalse(os.path.exists(mres["loader"]))
        with open(os.path.join(gdir, "index.html"), "r", encoding="utf-8") as f:
            self.assertNotIn("nexttrans_loader.js", f.read())


if __name__ == "__main__":
    unittest.main()
