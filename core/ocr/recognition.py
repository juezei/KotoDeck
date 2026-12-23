"""Windows OCR and vision model recognition backends."""
import base64
import io
import json
import logging
import os
import re
import subprocess
import tempfile

from PIL import Image
from core.common import load_json
from core.llm import _http_json, get_llm_adapter
from core.ocr.native_bridge import native_ocr_bytes, native_ocr_files

_LOG = logging.getLogger("kotodeck.ocr.recognition")

WIN_OCR_PS = r"""
param([string]$InJson, [string]$OutJson, [string]$PreferredLang = 'auto')
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}

$engine = $null
$availTags = @()
$usedTag = ''
$prefList = switch ($PreferredLang.ToLowerInvariant()) {
    'ja' { @('ja-JP','en-US','en-GB','ko-KR') }
    'ko' { @('ko-KR','en-US','en-GB','ja-JP') }
    'zh' { @('zh-Hans-CN','zh-Hant-TW','en-US','en-GB') }
    default { @('en-US','en-GB','ja-JP','ko-KR') }
}
try {
    $langs = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages
    $availTags = @($langs | ForEach-Object { $_.LanguageTag })
    foreach ($pref in $prefList) {
        $hit = $langs | Where-Object { $_.LanguageTag -eq $pref } | Select-Object -First 1
        if ($hit) {
            $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($hit)
            if ($engine) { $usedTag = $hit.LanguageTag; break }
        }
    }
} catch {}
if (-not $engine) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    if ($engine -and $engine.RecognizerLanguage) { $usedTag = $engine.RecognizerLanguage.LanguageTag }
}

$paths = Get-Content -LiteralPath $InJson -Raw -Encoding UTF8 | ConvertFrom-Json
if ($paths -is [string]) { $paths = @($paths) }
$results = @()

foreach ($p in $paths) {
    $entry = [ordered]@{ path = $p; text = ''; lines = @(); lang = $usedTag; available_langs = $availTags }
    if (-not $engine) {
        $entry.error = 'NO_WIN_OCR_ENGINE'
        $results += $entry
        continue
    }
    try {
        $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($p)) ([Windows.Storage.StorageFile])
        $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        $entry.text = $res.Text
        $lines = @()
        foreach ($ln in $res.Lines) {
            $minX = 1e9; $minY = 1e9; $maxX = 0; $maxY = 0
            foreach ($w in $ln.Words) {
                $r = $w.BoundingRect
                if ($r.X -lt $minX) { $minX = $r.X }
                if ($r.Y -lt $minY) { $minY = $r.Y }
                if (($r.X + $r.Width) -gt $maxX) { $maxX = $r.X + $r.Width }
                if (($r.Y + $r.Height) -gt $maxY) { $maxY = $r.Y + $r.Height }
            }
            if ($maxX -gt $minX -and $maxY -gt $minY) {
                $lines += [ordered]@{
                    text = $ln.Text
                    box = @([int][Math]::Floor($minX), [int][Math]::Floor($minY), [int][Math]::Ceiling($maxX - $minX), [int][Math]::Ceiling($maxY - $minY))
                }
            }
        }
        $entry.lines = $lines
        $stream.Dispose()
    } catch {
        $entry.error = $_.Exception.Message
    }
    $results += $entry
}

$results | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $OutJson -Encoding UTF8
"""


def win_ocr_files(file_paths, preferred_lang="auto"):
    """使用 Windows 10/11 原生离线 OCR 批量识别图片文字与精确坐标框（优先走 Tauri Rust 进程内桥接）。"""
    if not file_paths:
        return {}
    pref = str(preferred_lang or "auto").strip().lower() or "auto"
    native_res = native_ocr_files(list(file_paths), preferred_lang=pref)
    if native_res is not None:
        for p, item in native_res.items():
            if item.get("error"):
                _LOG.warning("Windows native OCR item error (%s): %s", p, item["error"])
        return native_res
    out_map = {}
    with tempfile.TemporaryDirectory(prefix="nt_ocr_") as td:
        ps_path = os.path.join(td, "ocr.ps1")
        in_path = os.path.join(td, "in.json")
        out_path = os.path.join(td, "out.json")
        with open(ps_path, "w", encoding="utf-8-sig") as f:
            f.write(WIN_OCR_PS)
        with open(in_path, "w", encoding="utf-8") as f:
            json.dump([os.path.abspath(p) for p in file_paths], f, ensure_ascii=False)

        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            [
                "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-File", ps_path, "-InJson", in_path, "-OutJson", out_path, "-PreferredLang", pref,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(60, len(file_paths) * 2),
            creationflags=flags,
        )
        if os.path.exists(out_path):
            raw = load_json(out_path, [])
            if isinstance(raw, dict):
                raw = [raw]
            for it in raw:
                if isinstance(it, dict) and it.get("path"):
                    err_msg = str(it.get("error") or "").strip()
                    if err_msg == "NO_WIN_OCR_ENGINE":
                        err_msg = "系统未安装可用的 Windows OCR 语言包，请在 Windows 设置中安装语言包或改用大模型识图"
                    avail = it.get("available_langs")
                    if isinstance(avail, str):
                        avail = [avail] if avail else []
                    elif not isinstance(avail, list):
                        avail = []
                    if err_msg:
                        _LOG.warning("Windows OCR item error (%s): %s", it.get("path"), err_msg)
                    out_map[os.path.abspath(it["path"])] = {
                        "text": it.get("text") or "",
                        "lines": it.get("lines") or [],
                        "error": err_msg,
                        "lang": str(it.get("lang") or ""),
                        "available_langs": [str(x) for x in avail if x],
                    }
        else:
            err_msg = (proc.stderr or proc.stdout or "").strip() or (
                f"PowerShell 退出码 {proc.returncode}" if proc.returncode != 0 else "Windows OCR 未输出识别结果文件"
            )
            _LOG.warning("Windows OCR powershell failed (rc=%s): %s", proc.returncode, err_msg)
            for p in file_paths:
                out_map[os.path.abspath(p)] = {
                    "text": "", "lines": [], "error": err_msg, "lang": "", "available_langs": [],
                }
    return out_map


def win_ocr_bytes(img_bytes, preferred_lang="auto"):
    """对内存中的图片字节运行 Windows 原生离线 OCR（优先直走 Rust WinRT 内存流，零临时文件）。"""
    pref = str(preferred_lang or "auto").strip().lower() or "auto"
    im = Image.open(io.BytesIO(img_bytes)).convert("RGB")
    # 过小的图放大 2 倍提升 OCR 准确率，坐标后续再按比例还原
    scale = 2 if (im.width < 320 or im.height < 120) else 1
    if scale > 1:
        im = im.resize((im.width * scale, im.height * scale), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "PNG")
        payload_bytes = buf.getvalue()
    else:
        payload_bytes = img_bytes

    native_res = native_ocr_bytes(payload_bytes, preferred_lang=pref)
    if native_res is not None:
        if scale > 1:
            for ln in native_res.get("lines", []):
                b = ln.get("box")
                if isinstance(b, list) and len(b) == 4:
                    ln["box"] = [int(v / scale) for v in b]
        if native_res.get("error"):
            _LOG.warning("Windows native OCR bytes error: %s", native_res["error"])
        return native_res

    with tempfile.TemporaryDirectory(prefix="nt_ocr1_") as td:
        p = os.path.join(td, "img.png")
        im.save(p, "PNG")
        res = win_ocr_files([p], preferred_lang=pref).get(
            os.path.abspath(p), {"text": "", "lines": [], "error": "", "lang": "", "available_langs": []}
        )
        if scale > 1:
            for ln in res.get("lines", []):
                b = ln.get("box")
                if isinstance(b, list) and len(b) == 4:
                    ln["box"] = [int(v / scale) for v in b]
        return res


def vision_ocr_translate(img_bytes, cfg, glossary_hint="", *, timeout=None, retries=2):
    """调用多模态大模型（OpenAI / Claude / Gemini / Ollama）直接识图并翻译为自然中文。"""
    b64 = base64.b64encode(img_bytes).decode("ascii")
    prompt = (
        f"{glossary_hint}请识别这张游戏图片中的所有外文文字，并翻译为自然流畅的简体中文。\n"
        "请严格返回 JSON 对象：{\"ocr_text\":\"识别出的原文（多行用换行分隔）\",\"translated\":\"对应中文译文（多行用换行分隔）\"}，不要输出多余说明。"
    )
    proto = (cfg.get("protocol") or "openai").lower()
    ad = get_llm_adapter(cfg)
    headers = ad._headers()
    req_timeout = int(timeout) if timeout is not None else min(int(cfg.get("timeout") or 60), 90)
    req_retries = max(0, int(retries))

    if proto == "anthropic":
        body = {
            "model": ad.model,
            "max_tokens": 1024,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}},
                    {"type": "text", "text": prompt},
                ],
            }],
        }
        data = _http_json(f"{ad.api_base}/messages", method="POST", body=body, headers=headers, timeout=req_timeout, retries=req_retries)
        raw = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    elif proto == "gemini":
        url = f"{ad.api_base}/models/{ad.model}:generateContent?key={ad.api_key}"
        body = {
            "contents": [{
                "role": "user",
                "parts": [
                    {"inline_data": {"mime_type": "image/png", "data": b64}},
                    {"text": prompt},
                ],
            }],
            "generationConfig": {"temperature": 0.2},
        }
        data = _http_json(url, method="POST", body=body, headers=headers, timeout=req_timeout, retries=req_retries)
        raw = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
    else:
        body = {
            "model": ad.model,
            "temperature": 0.2,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                ],
            }],
        }
        data = _http_json(f"{ad.api_base}/chat/completions", method="POST", body=body, headers=headers, timeout=req_timeout, retries=req_retries)
        raw = data["choices"][0]["message"]["content"]

    m = re.search(r"\{[\s\S]*\}", raw or "")
    if m:
        try:
            obj = json.loads(m.group(0))
            return {"ocr_text": obj.get("ocr_text", ""), "translated": obj.get("translated", ""), "engine": "vision"}
        except Exception:
            pass
    return {"ocr_text": "", "translated": (raw or "").strip(), "engine": "vision"}
