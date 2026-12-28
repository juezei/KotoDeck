"""Bounded reads of literal installation metadata. No script execution."""
import ast
import json
import re
from pathlib import Path

SYSTEM_LIMIT = 4 * 1024 * 1024
CONFIG = re.compile(r"^\s*(?:define\s+)?config\.(?:name|window_title)\s*=\s*(.*?)\s*$")


def _system(path, size):
    if size > SYSTEM_LIMIT:
        return {'reason': f'System.json 超过 {SYSTEM_LIMIT} 字节'}
    try:
        with path.open('rb') as stream:
            raw = stream.read(SYSTEM_LIMIT + 1)
        if len(raw) <= SYSTEM_LIMIT:
            data = json.loads(raw.decode('utf-8-sig'))
            if isinstance(data, dict):
                return {'system': data, 'title': data.get('gameTitle') or '', 'file': 'System.json'}
    except (ValueError, OSError, RecursionError) as exc:
        return {'reason': f'System.json 读取失败 ({type(exc).__name__})'}
    return {'reason': 'System.json 无效'}


def _read(path):
    try:
        with path.open('rb') as stream:
            data = stream.read(256 * 1024)
    except OSError:
        return ''
    for enc in ('utf-8-sig', 'cp932', 'gbk'):
        try:
            return data.decode(enc)
        except UnicodeError:
            continue
    return data.decode('utf-8', 'replace')


def _literal(expr):
    try:
        node = ast.parse(expr, mode='eval').body
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == '_'
                and len(node.args) == 1 and not node.keywords):
            node = node.args[0]
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value.strip()
    except (ValueError, SyntaxError, RecursionError):
        pass
    return ''


def _localized(lines, title):
    old = ''
    for line in lines:
        text = line.strip()
        if not text or text.startswith('#'):
            continue
        config = CONFIG.match(line)
        if config and (value := _literal(config[1])):
            return value
        if old and old == title and text.startswith('new '):
            return _literal(text[4:])
        old = _literal(text[4:]) if text.startswith('old ') else ''
    return ''


def _renpy(root):
    from .renpy.rpyc_reader import read_rpa_member
    folder = root / 'game' if (root / 'game').is_dir() else root
    if (folder / 'game/options.rpy').exists() and not (folder / 'options.rpy').exists():
        folder /= 'game'
    archives = sorted(folder.glob('*.rpa'))[:12]

    def options(rel):
        text = _read(folder / rel)
        if text:
            return text.splitlines()
        for archive in archives:
            data = read_rpa_member(archive, rel, limit=256 * 1024)
            if data:
                return data.decode('utf-8-sig', 'replace').splitlines()
        return []

    lines = options('options.rpy')
    title = next((_literal(m[1]) for line in lines if (m := CONFIG.match(line))), '')
    for language in ('schinese', 'chinese', 'tchinese', 'zh_cn', 'zh_tw'):
        rel = f'tl/{language}/options.rpy'
        if localized := _localized(options(rel), title):
            return dict(title=title, localized=localized, file=rel)
    return dict(title=title, file='options.rpy')


def installation_titles(directory, engine):
    root = Path(directory)
    if engine.startswith('rpgmaker') or not engine:
        for base in ('www', '', 'resources/app/src', 'resources/app/www', 'game/www', 'game'):
            path = root / base / 'data/System.json'
            if path.is_file():
                st = path.stat()
                return _system(path, st.st_size)
        ini = _read(root / 'Game.ini')
        game = re.search(r'(?ims)^\s*\[Game\]\s*(.*?)(?=^\[|\Z)', ini)
        if game and (m := re.search(r'(?im)^Title\s*=\s*(.+)', game[1])):
            title = re.split(r'(?i)\s+(?:ver\.?\s*\d|\(F\d+:)', m[1])[0]
            return dict(title=title.strip(), file='Game.ini')
    if engine == 'renpy' or not engine:
        info = _renpy(root)
        if engine or info['title']:
            return info
    if engine == 'tyrano' or not engine:
        from .tyrano.adapter import resolve_tyrano_root
        from core.library.asar_probe import read_asar_tyrano_config
        base = resolve_tyrano_root(directory)
        text = _read(Path(base, 'data/system/Config.tjs')) or read_asar_tyrano_config(directory)
        if m := re.search(r'(?m)^\s*;System\.title\s*=\s*(.+?)\s*$', text or ''):
            return dict(title=m[1], file='Config.tjs', resource_root=base)
    if engine == 'nscripter' or not engine:
        text = _read(root / '0.txt')
        if m := re.search(r'(?im)^\s*caption\s+"([^"\r\n]+)"', text):
            return dict(title=m[1], file='0.txt')
    return {}
