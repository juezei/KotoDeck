"""项目 HTTP 回归共用的临时项目和回环服务器。"""
import http.server
import json
import os
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from unittest import mock

import core.common as common_mod
import core.library.project as project_mod
import server.app as app_mod


class ProjectRouteFixture:
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.projects_dir = os.path.join(self.tmp.name, "projects")
        os.makedirs(self.projects_dir, exist_ok=True)
        self.p1 = mock.patch.object(common_mod, "PROJECTS_DIR", self.projects_dir)
        self.p2 = mock.patch.object(project_mod, "PROJECTS_DIR", self.projects_dir)
        self.p1.start()
        self.p2.start()

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), app_mod.Handler)
        self.port = self.srv.server_address[1]
        self.th = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.th.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.p2.stop()
        self.p1.stop()
        self.tmp.cleanup()

    def _request(self, method: str, path: str, payload: dict | None = None, *, auth: bool = True):
        url = f"http://127.0.0.1:{self.port}{path}"
        headers = {}
        if auth:
            headers["X-NT-Token"] = app_mod.API_TOKEN
        data = None
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
