"""TyranoScript 引擎适配器：自动识别、.ks 结构化提取、非侵入式 JS 挂载/卸载。"""
import os
import re
import shutil

from adapters.base import EngineAdapter, is_numeric_choice, is_resource_path
from core.library.character_cards import merge_cast
from core.cache_store import compute_context_hash
from core.common import load_json, save_json, unique_source_texts, validate
from core.library.asar_probe import (
    asar_is_tyrano,
    iter_asar_tyrano_ks,
    iter_nwjs_tyrano_ks,
    nwjs_exe_is_tyrano,
)
from core.library.installations import _make_install_id

LOADER_REL = os.path.join("tyrano", "nexttrans_loader.js")
DICT_REL = os.path.join("data", "nexttrans_dict.json")
SCRIPT_TAG = '<!-- NextTrans:BEGIN --><script src="./tyrano/nexttrans_loader.js"></script><!-- NextTrans:END -->'
RE_NT_BLOCK = re.compile(r"\s*<!-- NextTrans:BEGIN -->[\s\S]*?<!-- NextTrans:END -->\s*")
RE_NT_LEGACY_TAG = re.compile(r'\s*<script\s+src=["\']\./tyrano/nexttrans_loader\.js["\']\s*></script>\s*', re.I)

RE_LABEL = re.compile(r"^\*([A-Za-z0-9_\-]+)")
RE_ATTR = re.compile(r'([A-Za-z_]\w*)\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s\]]+))')
RE_TAG = re.compile(r"\[([^\[\]]+)\]")
RE_INLINE_CTRL = re.compile(r"\[(?:p|l|r|lr|cm|ct|er|resetfont|endlink|wait[^\]]*)\]", re.I)
RE_LEADING_TAG = re.compile(r'^(?:\[[A-Za-z_]\w*(?:\s+[^\[\]]*)?\]\s*)+')
RE_QUOTED_SPEECH = re.compile(r'^(?:\[([^\[\]]+)\]|([^「『\[\]]+?))\s*([「『].*)$')
RE_JAPANESE_NAME = re.compile(r'[ぁ-ゖァ-ヺ一-龯々ー・]{1,12}')
_PRESENTATION = re.compile(r'^(?:\[(?:playse|chara_mod|font(?:_\w+)?)(?:\s+[^\[\]]*)?\]\s*)+', re.I)
_NAME_MACRO = re.compile(r'\[macro\s+name="?([\wー・]+)"?\]\s*\[emb\s+exp="[\w.]+"\](?:くん|さん)?\s*\[endmacro\]', re.I)


def resolve_tyrano_root(game_dir):
    """兼容游戏根目录与 Electron 打包的 resources/app/ 目录。"""
    p = os.path.abspath(game_dir)
    for cand in (p, os.path.join(p, "resources", "app")):
        if os.path.isdir(os.path.join(cand, "tyrano")) and os.path.isdir(os.path.join(cand, "data", "scenario")):
            return cand
    return p


def _tags(line):
    if line.startswith('@'):
        yield 0, len(line), line[1:]
        return
    for match in RE_TAG.finditer(line):
        yield match.start(), match.end(), match[1]


def _parse_attrs(s):
    out = {}
    for m in RE_ATTR.finditer(s or ""):
        val = m.group(2) if m.group(2) is not None else (m.group(3) if m.group(3) is not None else m.group(4))
        out[m.group(1).lower()] = val or ""
    return out


def _plain_text(s):
    plain = RE_TAG.sub("", s).strip() if isinstance(s, str) else ''
    return '' if re.fullmatch(r"[\d\s\W_]+", plain) else plain


def _meaningful(s):
    plain = _plain_text(s)
    return bool(plain) and not is_resource_path(plain)


def _attribute_speech(scenes, chars, saved, name_macros):
    by_name = {}
    for var, card in chars.items():
        name = card['name']
        by_name[name] = None if name in by_name else var
    for var, card in chars.items():
        card['speaker_id'] = 'name:' + card['name'] if by_name[card['name']] else 'var:' + var
    active = set()
    for scene in scenes:
        for entry in scene['entries']:
            if entry['type'] not in ('dialogue', 'narration'):
                continue
            previous = entry['speaker']
            speaker = entry['speaker_var']
            line = entry['text']
            # A leading macro emits its own text before the runtime text command.
            # Inside the line the same macro is a placeholder and must stay intact.
            prefix = RE_TAG.match(line)
            if prefix and prefix[1] in name_macros and _meaningful(line[prefix.end():]):
                entry.setdefault('raw_text', line)
                line = entry['text'] = line[prefix.end():].strip()
                if line.startswith(('「', '『', '（')) and RE_JAPANESE_NAME.fullmatch(prefix[1]):
                    speaker = prefix[1]
                    entry.update(speaker_raw=speaker, dialogue_text=line)
            match = RE_QUOTED_SPEECH.match(line) or RE_QUOTED_SPEECH.match(RE_LEADING_TAG.sub('', line))
            if match:
                name = (match[1] or match[2]).strip()
                # 仅凭同名署名无法选定角色，保留显式 #变量。
                inferred = RE_JAPANESE_NAME.fullmatch(name) and match[3].rstrip().endswith(('」', '』'))
                target = name if name in chars else by_name.get(name, name if inferred else None)
                if target:
                    speaker = target
                    entry.update(speaker_raw=name, dialogue_text=match[3])
            if not speaker:
                continue
            card = chars.setdefault(speaker, {'var': speaker, 'name': speaker, 'speaker_id': 'name:' + speaker, 'aliases': [],
                                               'defined_at': entry['id']})
            if previous != card['name']:
                entry['context_speaker'] = previous or '旁白'
            entry.update(type='dialogue', speaker=card['name'], speaker_var=speaker, speaker_id=card['speaker_id'])
            active.add(speaker)

    return merge_cast(chars.values(), saved, active=active)


RE_LANGS_ENTRY = re.compile(r'["\']([A-Za-z0-9_.\-]+)["\']\s*:\s*(["\'])((?:\\.|(?!\2).)+)\2')


def _extract_tyrano_langs_js(root: str, ui_items: list) -> int:
    """提取 tyrano/lang.js 或 tyrano/langs.js 中的系统界面文本。"""
    added = 0
    for fn in ("lang.js", "langs.js"):
        p = os.path.join(root, "tyrano", fn)
        if not os.path.isfile(p):
            continue
        try:
            with open(p, "r", encoding="utf-8-sig", errors="replace") as f:
                raw = f.read()
        except OSError:
            continue
        original, resources = [], set()
        for idx, m in enumerate(RE_LANGS_ENTRY.finditer(raw), 1):
            key, val = m.group(1), m.group(3).replace('\\"', '"').replace("\\'", "'").replace("\\n", "\n")
            plain = _plain_text(val)
            if not plain:
                continue
            if is_resource_path(plain):
                resources.add(len(original))
            original.append(dict(id=f'tyrano/{fn}:{key}:{idx}', file=f'tyrano/{fn}',
                                 type='tyrano_lang', text=val, dst=''))
        # The previous workbench grouped all language entries into 100-row pages per file.
        # Keep only the hash of the old neighbourhood so filenames never reach translation jobs.
        visible = 0
        for index, item in enumerate(original):
            if index in resources:
                continue
            if visible != index or index + 1 in resources:
                start = index // 100 * 100
                item['position_ordinal'] = index + 1
                item['legacy_context_hash'] = compute_context_hash(
                    item['text'], speaker='界面', scene_id=f'UI:tyrano/{fn}::{start}', engine='tyrano',
                    prev_src=original[index - 1]['text'] if index > start else '',
                    next_src=original[index + 1]['text'] if index + 1 < min(start + 100, len(original)) else '',
                )
            ui_items.append(item)
            visible += 1
        added += visible
    return added


class TyranoAdapter(EngineAdapter):
    name = "tyrano"
    display_name = "TyranoScript"
    capabilities = {
        "runtime_translate": True,
        "live_override": False,
        "saves_backup": True,
        "standalone_patch": True,
        "font_config": True,
        "tl_export": False,
    }

    def detect(self, game_dir: str) -> bool:
        root = resolve_tyrano_root(game_dir)
        if (
            os.path.isdir(os.path.join(root, "tyrano"))
            and os.path.isdir(os.path.join(root, "data", "scenario"))
            and os.path.isfile(os.path.join(root, "index.html"))
        ):
            return True
        return asar_is_tyrano(game_dir) or nwjs_exe_is_tyrano(game_dir)

    def _parse_ks_lines(self, lines: list[str], rel: str, old_g: dict, chars: dict, scenes: list):
        cur_label = "start"
        label_explicit = False
        speaker = None
        in_script = False
        ents, literals = [], []
        choice_group = None
        in_link = False

        def declare(var, name, line):
            # 旧调用可传入已有字段。正常提取只收集剧本实际声明，最后一次性合并旧卡。
            chars[var] = {**old_g.get(var, {}), 'var': var, 'name': name, 'aliases': [],
                          'defined_at': f'{rel}:{line}'}

        def add_choice(line, text):
            nonlocal choice_group
            if choice_group is None:
                choice_group = line
            if is_numeric_choice(text):
                literals.append(dict(id=f'{rel}:{line}#literal{len(literals)}', text=text, position=line,
                                     node=choice_group, before=len(ents)))
            elif _meaningful(text):
                ents.append(dict(id=f'{rel}:{line}#glink{len(ents)}', line=line, type='choice',
                                 choice_group=choice_group, speaker_var=None, speaker=None, text=text, dst=''))

        def add_text(line, fragment, offset):
            nonlocal choice_group
            text = RE_INLINE_CTRL.sub('', fragment).strip()
            if not text:
                return
            if in_link:
                add_choice(line, text)
                return
            choice_group = None
            raw_text = text
            text = _PRESENTATION.sub('', text)
            if _meaningful(text) and not (text.startswith('[') and text.endswith(']')):
                suffix = f'#{offset}' if offset else ''
                ents.append(dict(id=f'{rel}:{line}{suffix}', line=line, type='dialogue' if speaker else 'narration',
                                 speaker_var=speaker, speaker=chars[speaker]['name'] if speaker in chars else speaker,
                                 text=text, dst=''))
                if raw_text != text:
                    ents[-1]['raw_text'] = raw_text

        def flush_scene():
            nonlocal ents, literals, choice_group, in_link
            choice_group = None
            in_link = False
            if ents or literals:
                scenes.append({
                    "scene_id": f"{rel}::{cur_label}",
                    "file": rel,
                    "label": cur_label,
                    "label_explicit": label_explicit,
                    "count": len(ents),
                    "entries": ents,
                    "literal_choices": literals,
                })
                ents, literals = [], []

        for ln, raw in enumerate(lines, 1):
            st = raw.strip()
            if not st or st.startswith(";"):
                continue
            low = st.lower()
            if low.startswith("[iscript") or low.startswith("@iscript"):
                choice_group = None
                in_link = False
                in_script = True
                continue
            if low.startswith("[endscript") or low.startswith("@endscript"):
                in_script = False
                continue
            if in_script:
                continue

            ml = RE_LABEL.match(st)
            if ml:
                flush_scene()
                cur_label = ml.group(1)
                label_explicit = True
                speaker = None
                continue

            if st.startswith("#"):
                choice_group = None
                spk_name = st[1:].strip()
                speaker = spk_name or None
                if spk_name and spk_name not in chars:
                    declare(spk_name, spk_name, ln)
                continue

            command = st.startswith("@")
            start = 0
            for begin, end, body in _tags(st):
                parts = body.split(None, 1)
                if not parts:
                    continue
                name = parts[0].lower()
                if name in ('glink', 'button', 'ptext', 'link', 'endlink'):
                    add_text(ln, st[start:begin], start)
                    if name == 'ptext':
                        label = _parse_attrs(body).get('text', '')
                        if _meaningful(label) and not label.startswith(('&', '%')):
                            ents.append(dict(id=f'{rel}:{ln}#ptext{begin}', line=ln, type='ui', kind='ui',
                                             speaker_var=None, speaker=None, text=label, dst=''))
                    elif name in ('glink', 'button'):
                        attrs = _parse_attrs(parts[1] if len(parts) > 1 else '')
                        add_choice(ln, attrs.get('text', ''))
                    else:
                        in_link = name == 'link'
                    start = end
                elif name == 'chara_new':
                    attrs = _parse_attrs(parts[1] if len(parts) > 1 else '')
                    if not attrs.get('name'):
                        continue
                    declare(attrs['name'], attrs.get('jname') or attrs['name'], ln)
                elif command or name in ('s', 'cm', 'ct', 'if', 'elsif', 'else', 'endif', 'jump'):
                    choice_group = None
                    in_link = False
            if not command:
                add_text(ln, st[start:], start)
        flush_scene()

    def _extract(self, proj, game_dir, progress_cb, stop_event):
        root = resolve_tyrano_root(game_dir)
        scen_dir = os.path.join(root, "data", "scenario")
        saved = load_json(proj.glossary_path, [])
        chars = {}
        scenes, ui_items = [], []
        failures = []
        ks_files = 0
        iscript_blocks = image_commands = 0
        source_kind = "loose"
        name_macros = set()

        def _count_iscript(lines_seq):
            nonlocal iscript_blocks, image_commands
            name_macros.update(_NAME_MACRO.findall('\n'.join(lines_seq)))
            for raw in lines_seq:
                low = raw.strip().lower()
                image_commands += len(re.findall(r'(?:\[|^@)(?:bg|image|chara_show|ptext)\b', low))
                if low.startswith("[iscript") or low.startswith("@iscript"):
                    iscript_blocks += 1

        if os.path.isdir(scen_dir):
            for r, dirs, files in os.walk(scen_dir):
                dirs.sort()
                for fn in sorted(files):
                    if not fn.lower().endswith(".ks"):
                        continue
                    ks_files += 1
                    fp = os.path.join(r, fn)
                    rel = os.path.relpath(fp, scen_dir).replace("\\", "/")
                    try:
                        with open(fp, "r", encoding="utf-8-sig") as f:
                            lines = f.readlines()
                    except (OSError, UnicodeDecodeError) as exc:
                        failures.append(dict(file=rel, stage='read', reason=str(exc)))
                        continue
                    _count_iscript(lines)
                    self._parse_ks_lines(lines, rel, {}, chars, scenes)
        elif asar_is_tyrano(game_dir):
            source_kind = "asar"
            for rel, content in iter_asar_tyrano_ks(game_dir):
                ks_files += 1
                lines = content.splitlines()
                _count_iscript(lines)
                self._parse_ks_lines(lines, rel, {}, chars, scenes)
        elif nwjs_exe_is_tyrano(game_dir):
            source_kind = "nwjs"
            for rel, content in iter_nwjs_tyrano_ks(game_dir):
                ks_files += 1
                lines = content.splitlines()
                _count_iscript(lines)
                self._parse_ks_lines(lines, rel, {}, chars, scenes)

        lang_items_count = _extract_tyrano_langs_js(root, ui_items)
        glossary = _attribute_speech(scenes, chars, saved, name_macros)
        save_json(proj.glossary_path, glossary)
        save_json(proj.contexts_path, {"engine": "TyranoScript", "total_scenes": len(scenes), "stats": {"scenes": len(scenes), "ui_text": len(ui_items), "lang_items": lang_items_count, "ks_files": ks_files}, "scenes": scenes})
        save_json(proj.ui_path, {"count": len(ui_items), "items": ui_items})
        save_json(proj.audit_path, {"missed_count": None, "samples": [], "failed_files": failures, "ks_files": ks_files, "iscript_blocks": iscript_blocks, "image_commands": image_commands, "source_kind": source_kind})
        ret = {
            "failed_count": len(failures),
            "characters": len(glossary),
            "scenes": len(scenes),
            "ui_items": len(ui_items),
            "lang_items": lang_items_count,
            "ks_files": ks_files,
        }
        if not scenes and not ui_items:
            if ks_files == 0:
                ret["reason"] = (
                    "未在 data/scenario/ 中找到可读的 .ks 剧本文件（可能使用了加密封包、自定义路径或非标准 Tyrano 封装），"
                    "建议检查目录结构或直接使用局内截屏/连续 OCR"
                )
            elif iscript_blocks > 0:
                ret["reason"] = (
                    f"已扫描 {ks_files} 个 .ks 剧本文件，但正文未发现明文对白（仅含演出指令与 {iscript_blocks} 处 [iscript] 脚本块；"
                    "可能为无对白默剧、图片文字演出或自定义 JS 文本），无需翻译或可按需使用局内 OCR"
                )
            else:
                ret["reason"] = (
                    f"已扫描 {ks_files} 个 .ks 剧本文件，但内容均为画面/演出标签而无明文台词（如无对白默剧或纯图片文字演出），"
                    "无需文本提取或可按需使用局内 OCR"
                )
        return ret

    def install_hook(self, proj, game_dir: str, capture_missed: bool = True) -> dict:
        root = resolve_tyrano_root(game_dir)
        idx_path = os.path.join(root, "index.html")
        if not os.path.isfile(idx_path):
            if asar_is_tyrano(game_dir):
                raise ValueError(
                    "该 TyranoScript 游戏封装为 Electron app.asar，为保护游戏原文件不直接改写封包；"
                    "可导出 MTool 词典或使用局内连续 OCR"
                )
            if nwjs_exe_is_tyrano(game_dir):
                raise ValueError(
                    "该 TyranoBuilder 游戏封装为 NW.js 单文件 exe，为保护游戏原文件不直接改写可执行文件；"
                    "可导出 MTool 词典、使用局内连续 OCR，或使用解包后的散文件目录挂载"
                )
            raise ValueError("未在游戏目录找到 TyranoScript 的 index.html 入口文件，无法挂载补丁")
        cache = proj.load_cache(exclude_sources=("ocr",))
        merged = {s: d for s, d in cache.items() if not validate(s, d, engine="tyrano")}
        for ch in load_json(proj.glossary_path, []):
            nm, zh = (ch.get("name") or "").strip(), (ch.get("zh") or "").strip()
            if nm and zh and nm not in merged:
                merged[nm] = zh

        dict_path = os.path.join(root, DICT_REL)
        save_json(dict_path, merged, indent=2)

        tpl = os.path.join(os.path.dirname(os.path.abspath(__file__)), "loader_template.js")
        live_url = os.environ.get("NEXTTRANS_SERVER_URL", "http://127.0.0.1:8765")
        with open(tpl, "r", encoding="utf-8") as f:
            code = (
                f.read()
                .replace("__LIVE_URL__", live_url)
                .replace("__PROJECT_ID__", proj.id)
                .replace("__INSTALLATION__", _make_install_id(game_dir))
                .replace("__RUNTIME_TOKEN__", proj.ensure_runtime_token())
                .replace("__CAPTURE_MISSED__", "true" if capture_missed else "false")
            )
        loader_path = os.path.join(root, LOADER_REL)
        os.makedirs(os.path.dirname(loader_path), exist_ok=True)
        with open(loader_path, "w", encoding="utf-8") as f:
            f.write(code)

        bak_path = idx_path + ".ntbak"
        if os.path.isfile(idx_path):
            if not os.path.exists(bak_path):
                shutil.copy2(idx_path, bak_path)
            with open(idx_path, "r", encoding="utf-8", errors="surrogateescape", newline="") as f:
                html = f.read()
            if "nexttrans_loader.js" not in html:
                m_body = re.search(r"</body>", html, re.I)
                m_head = re.search(r"</head>", html, re.I)
                if m_body:
                    html = html[: m_body.start()] + f"  {SCRIPT_TAG}\n" + html[m_body.start() :]
                elif m_head:
                    html = html[: m_head.start()] + f"  {SCRIPT_TAG}\n" + html[m_head.start() :]
                else:
                    html += f"\n{SCRIPT_TAG}\n"
                with open(idx_path, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
                    f.write(html)

        proj.save_meta(hook_installed=True)
        return {"loader": loader_path, "dict": dict_path, "entries": len(merged)}

    def uninstall_hook(self, proj, game_dir: str) -> dict:
        root = resolve_tyrano_root(game_dir)
        removed = []
        for rel in (LOADER_REL, DICT_REL):
            p = os.path.join(root, rel)
            if os.path.exists(p):
                os.remove(p)
                removed.append(rel)
        idx_path = os.path.join(root, "index.html")
        bak_path = idx_path + ".ntbak"
        if os.path.isfile(idx_path):
            with open(idx_path, "r", encoding="utf-8", errors="surrogateescape", newline="") as f:
                html = f.read()
            # Remove precisely the inserted whitespace before trying legacy markers.
            new_html = html.replace(f"  {SCRIPT_TAG}\n", "").replace(f"\n{SCRIPT_TAG}\n", "")
            new_html = RE_NT_BLOCK.sub("\n", new_html)
            new_html = RE_NT_LEGACY_TAG.sub("\n", new_html)
            if new_html != html:
                with open(idx_path, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
                    f.write(new_html)
                removed.append("removed NextTrans tag from index.html")
        if os.path.exists(bak_path):
            os.remove(bak_path)
        proj.save_meta(hook_installed=False)
        return {"removed": removed}

    def export_mtool(self, proj, out_path: str = None, template_path: str = None, include_empty: bool = False) -> dict:
        out_path = out_path or proj.mtool_path
        dc, ui = load_json(proj.contexts_path, {"scenes": []}), load_json(proj.ui_path, {"items": []})
        cache = proj.load_cache()
        mtool, translated, missing = {}, 0, 0
        for src in unique_source_texts(dc, ui):
            dst = cache.get(src)
            if dst is None or validate(src, dst, engine="tyrano"):
                missing += 1
                if include_empty:
                    mtool[src] = src
            else:
                mtool[src] = dst
                translated += 1
        if mtool:
            save_json(out_path, mtool, indent=4)
        return {"out": out_path, "total": len(mtool), "translated": translated, "missing": missing}
