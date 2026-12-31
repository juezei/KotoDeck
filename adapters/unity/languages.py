"""Unity locale names and source/translation selection shared by assets and dictionaries."""
import re

from core.common import CJK_RE, KANA_RE, HANGUL_RE, validate
from core.library.text_evidence import classify_text


_NAMES = {
    'hans': ('zhcn', 'zhs', 'zhhans', 'zhhanscn', 'cn', 'chs', 'sc', 'schinese', 'simplifiedchinese',
             'chinesesimplified', '简体中文', '簡體中文', '简体', '簡體', '简中', '簡中', '中国語簡体字'),
    'zh': ('zh', 'chinese', '中文', '中国語'),
    'hant': ('zhtw', 'zht', 'zhhk', 'zhhant', 'zhhanttw', 'tw', 'cht', 'tc', 'tchinese', 'traditionalchinese',
             'chinesetraditional', '繁體中文', '繁体中文', '繁體', '繁体', '繁中', '中国語繁体字'),
    'en': ('en', 'eng', 'enus', 'engb', 'english', '英语', '英文', '英語'),
    'ja': ('ja', 'jp', 'jpn', 'jajp', 'japanese', '日语', '日文', '日本語'),
    'ko': ('ko', 'kr', 'kor', 'kokr', 'korean', '한국어', '韩文', '韓国語'),
    'original': ('original', 'source', 'src', 'sourcetext', '原文'),
    'fr': ('fr', 'french'), 'de': ('de', 'german'), 'ru': ('ru', 'russian'), 'es': ('es', 'spanish'),
}
_ALIASES = {alias: lang for lang, aliases in _NAMES.items() for alias in aliases}
CHINESE = ('hans', 'zh', 'hant')
SOURCES = ('original', 'en', 'ja', 'ko', 'fr', 'de', 'ru', 'es')
SURROGATE = re.compile(r'[\ud800-\udfff]')


def locale(name):
    if not isinstance(name, str):
        return None
    key = re.sub(r'[\s_.()\[\]-]+', '', name.casefold())
    if key in _ALIASES:
        return _ALIASES[key]
    if key.startswith(('src', 'dst')):
        return _ALIASES.get(key[3:])
    # Unity uses both "Chinese (Simplified) (zh-Hans)" and "English(en)".
    match = re.search(r'[\[(]([^()\[\]]+)[\])]\s*$', name)
    if match:
        return _ALIASES.get(re.sub(r'[-_ ]', '', match[1].lower()))
    return None


def split_locale(name):
    """Keep the collection name, stripping only a complete locale suffix."""
    for sep in re.finditer(r'[_ .-]', name):
        token = name[sep.end():]
        lang = locale(token)
        if lang and ('(' not in token or locale(token.partition('(')[0])):
            return name[:sep.start()], lang
    return name, None


def bundle_locale(stem):
    stem = re.sub(r'_assets_all(?:_[a-f\d]+)?$', '', stem, flags=re.I)
    return split_locale(stem)


def valid_text(value):
    return isinstance(value, str) and value.strip() and not SURROGATE.search(value) and '\0' not in value


def chinese_pair(src, dst, *, identity=False):
    if not valid_text(dst) or not CJK_RE.search(dst) or '\ufffd' in dst:
        return ''
    if (not identity and src.strip() == dst.strip()) or KANA_RE.search(dst) or HANGUL_RE.search(dst):
        return ''
    return '' if validate(src, dst, engine='unity') else dst


def localized_row(values, *, key='', speaker=None, **position):
    """One position per source, including gaps. A Chinese-only table can stand alone."""
    languages = [lang for lang in SOURCES if lang in values]
    if not languages:
        languages = CHINESE
    src = next((values[lang] for lang in languages if valid_text(values.get(lang))), None)
    if not src:
        return None
    dst = ''
    for lang in CHINESE:
        dst = chinese_pair(src, values.get(lang), identity=True)
        if dst:
            break
    row = dict(text=src, dst=dst, **position, **classify_text(src, key=key, speaker=speaker))
    if dst:
        row['translation_source'] = 'builtin'
    return row
