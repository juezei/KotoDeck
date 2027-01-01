"""入库回归共用的临时目录、刮削状态与图像样本。"""
import io
from pathlib import Path
import tempfile
import urllib.parse

from PIL import Image, ImageDraw

from core.library import metadata_scraper as scraper_mod
from core.library.http_client import source_circuit


class ImportPipelineFixture:
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self._orig_dlsite_until = scraper_mod._DLSITE_GEO_BLOCKED_UNTIL
        scraper_mod._DLSITE_GEO_BLOCKED_UNTIL = 0.0
        source_circuit.reset()

    def tearDown(self):
        scraper_mod._DLSITE_GEO_BLOCKED_UNTIL = self._orig_dlsite_until
        source_circuit.reset()
        self._tmp.cleanup()


def source_url(host: str, path: str, query: str = "") -> str:
    return urllib.parse.urlunsplit(("https", host, path, query, ""))


def make_rich_png(size: tuple[int, int]) -> bytes:
    """生成带多色渐变/图形的 PNG，确保通过 inspect_cover_quality 的纯色检测。"""
    img = Image.new("RGB", size, (30, 50, 90))
    draw = ImageDraw.Draw(img)
    w, h = size
    for i in range(0, w, max(1, w // 12)):
        draw.rectangle([i, 0, i + w // 12, h], fill=((i * 19) % 240, (i * 37 + 60) % 240, (i * 53 + 90) % 240))
    draw.ellipse([w // 4, h // 4, 3 * w // 4, 3 * h // 4], fill=(240, 200, 80))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
