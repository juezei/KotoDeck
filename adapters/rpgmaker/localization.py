"""Read built-in translations and bundled MTool files without consulting the project cache."""
from pathlib import Path
import re

from core.common import load_json
from core.library.chinese_detector import _has_simplified_only_hanzi, _looks_like_chinese_text
from core.library.dict_preview import META_KEY_PREFIX, parse_dict_file
from .speakers import message_body

CHINESE = ('cn', 'zh_cn', 'zh-cn', 'zh_hans', 'zh-hans', 'chs', 'chineses', 'schinese', '简体中文',
           'zh', 'chinese', 'tw', 'tc', 'zh_tw', 'zh-tw', 'zh_hant', 'zh-hant', 'cht', 'chineset', 'tchinese', '繁體中文')
ORIGINAL = ('jp', 'ja', 'japanese', 'en', 'english')
_HAN = re.compile(r'[一-鿿]')
_OTHER = re.compile(r'[ぁ-ゖァ-ヺ가-힣А-Яа-я]')
_NEUTRAL_TERMS = frozenset({'lv', 'hp', 'mp', 'tp', 'exp', 'miss'})


def folders(root, prefix=''):
    available = {p.name.lower(): p for p in root.iterdir() if p.is_dir()}
    return {tag: available[prefix + tag] for tag in (*CHINESE, *ORIGINAL) if prefix + tag in available}


class LanguageData:
    def __init__(self, game_dir, ddir, failures):
        self.root = Path(game_dir).absolute()
        self.data = Path(ddir)
        self.failures = failures
        self.locales = folders(self.data)
        siblings = folders(self.data.parent, 'data_')
        self.parallel = next((siblings[tag] for tag in CHINESE if tag in siblings), None)
        if not self.parallel:
            self.parallel = next((directory for tag, directory in self.locales.items()
                                  if tag in CHINESE and any(directory.glob('*.json'))), None)

    def read(self, path):
        if not path or not path.is_file():
            return {}
        try:
            value = load_json(path)
            if isinstance(value, (dict, list)):
                return value
            raise ValueError('本地化数据根节点类型错误')
        except (OSError, ValueError, RecursionError) as exc:
            self.failures.append(dict(file=path.relative_to(self.root).as_posix(), reason=str(exc)))
            return {}

    def mtool(self):
        # Only use files inside this installation. Never follow paths from lastLoadedTrsFile.
        result = {}
        for root in dict.fromkeys((self.root, self.data.parent, self.data)):
            files = [root / 'ManualTransFile.json', root / 'MTool' / 'ManualTransFile.json']
            if root != self.data and ((root / 'MTool').is_dir() or (root / 'lastLoadedTrsFile').is_file()):
                files.extend(p for p in sorted(root.glob('*.json')) if p.name.lower() not in {
                    'manualtransfile.json', 'package.json', 'nexttrans_dict.json', 'cache.json', 'package-lock.json',
                    'config.json', 'settings.json', 'meta.json'})
            for path in files:
                if not path.is_file():
                    continue
                try:
                    content = parse_dict_file(str(path))['raw_dict']
                except (ValueError, OSError) as exc:
                    if path.name.lower() == 'manualtransfile.json':
                        self.failures.append(dict(file=path.relative_to(self.root).as_posix(), reason=str(exc)))
                    continue
                for key, value in content.items():
                    if (isinstance(value, str) and value != key and not key.startswith(META_KEY_PREFIX)
                            and chinese(message_body(value))):
                        result.setdefault(key, value)
        return result


def chinese(value):
    return bool(value and _HAN.search(value) and not _OTHER.search(value))


def clear_chinese(text):
    return (_has_simplified_only_hanzi(text) or _looks_like_chinese_text(text, 2)
            or bool(re.search(r'[你她们这嗎吧呢]|謝謝|歡迎|開啟|關閉|對話|繼續', text)))


def pair_standard(scenes, ui, targets, labels, directory, speakers):
    """Pair by original command positions. Never shift rows past a missing command or choice."""
    def pair(rows, translated):
        by_id = {row['id']: row['text'] for row in translated}
        for row in rows:
            if 'table_key' in row:
                continue
            if row['id'] in by_id:
                row['dst'] = by_id[row['id']]
                row['_parallel'] = True

    localized = {scene['scene_id']: scene for scene in targets}
    for scene in scenes:
        target = localized.pop(scene['scene_id'], {})
        if scene.pop('_shape') == target.get('_shape'):
            pair(scene['entries'], target['entries'])
    pair(ui, labels)

    # Some packages supply additional maps and database records only in the localized folder.
    def standalone(row):
        if chinese(_body(row)):
            row['dst'] = row['text']

    for target in localized.values():
        target.pop('_shape')
        target['file'] = f"{directory.name}/{target['file']}"
        for row in target['entries']:
            standalone(row)
            if row.get('speaker'):
                speakers.annotate(row, row['speaker'], False)
        scenes.append(target)
    known = {row['id'] for row in ui}
    for row in labels:
        if row['id'] not in known and not row.get('editor_only'):
            row['file'] = f"{directory.name}/{row['file']}"
            standalone(row)
            ui.append(row)


def _body(entry):
    return entry.get('dialogue_text', entry['text'])


def _chinese_dialogue(scenes):
    # Ignore editor labels, names, and language tables when inferring the inline dialogue language.
    han = foreign = confirmed = 0
    for scene in scenes:
        for row in scene['entries']:
            if row['type'] not in ('dialogue', 'narration') or row.get('table_key'):
                continue
            body = _body(row)
            if _OTHER.search(body):
                foreign += 1
            elif _HAN.search(body):
                han += 1
                if confirmed < 2 and clear_chinese(body):
                    confirmed += 1
    return confirmed >= 2 and han > 3 * foreign


def apply_translations(scenes, ui, data, locale, terms):
    manual = data.mtool()
    inline = _chinese_dialogue(scenes)
    zh_locale = str(locale).lower().startswith('zh')

    def fill(row):
        src = row['text']
        dst = row.get('dst') or ''
        parallel = row.pop('_parallel', False)
        if row.get('file') == 'System.json' and (not dst or dst == src):
            dst = terms.get(src) or terms.get(row['id']) or dst
        if dst == src and parallel and not clear_chinese(_body(row)):
            dst = ''
        if dst and not chinese(_body(row) if dst == src else message_body(dst)):
            dst = ''
        inline_source = row.pop('_inline', 'table_key' not in row)
        if not dst and not parallel and inline_source and not row.get('editor_only'):
            body = _body(row)
            kind = row['type']
            neutral_term = (zh_locale and row.get('file') == 'System.json' and (
                (kind in ('ui_basic', 'ui_params', 'ui_msg') and body.casefold() in _NEUTRAL_TERMS)
                or (kind == 'ui_currency' and body == 'G')
            ))
            if neutral_term or (chinese(body) and (zh_locale or inline or clear_chinese(body))):
                dst = src
        if dst:
            row.update(dst=dst, translation_source='builtin')
            return
        row['dst'] = ''
        if manual:
            translation = manual.get(src) or manual.get(row.get('raw_text'))
            if not translation and '\n' in src:
                lines = src.split('\n')
                if all(not part or part in manual for part in lines):
                    translation = '\n'.join(manual.get(part, '') for part in lines)
            if translation:
                row.update(dst=translation, translation_source='mtool')

    for scene in scenes:
        for row in scene['entries']:
            fill(row)
    for row in ui:
        fill(row)
