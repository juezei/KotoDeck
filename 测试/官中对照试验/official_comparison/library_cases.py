"""Stable installation keys from the 2026-12-31 inventory. Never depend on CSV order."""
import csv
from pathlib import Path

from run_comparison import STUDY

# Keys are the unique project_folder suffixes in this particular local inventory.
# The source column controls grouping only. A reference subset never implies full-game recall.
GROUPS = {
    'renpy': {'8d7fef': 'mybully', 'd4e5a7': 'myplace', 'f13610': 'butterfly', '5961e4': 'agent17'},
    'rpg': {'8af415': 'shimmering', 'dd9ef6': '3dcube', '4cc5a6': 'presence',
            'fec443': 'pet', '0ece42': 'yari', '64c320': 'ghost', 'a99e30': 'forestia'},
    'tables': {'a6e830': 'fallen', '61b459': 'confessions', '0e206d': 'asagiri',
               '80e679': 'dusk', '00f42c': 'mad-island', '074c5b': 'dorm', '7c3e17': 'office'},
    'unity': {'4d92b7': 'ria', 'd9af2d': 'fox', '974276': 'rebirth', 'dca03f': 'happy',
              '2ae812': 'cp069'},
    'resources': {'c4bd7c': 'dice', '3168c7': 'lifeguard', '644cd0': 'hypno', '9b6ec6': 'love-life',
                  'de314b': 'soccer', 'cd0c6e': 'censor', '801633': 'onsen'},
    'nani': {'96c77a': 'taxi', 'c13cdc': 'used-tech', 'd929e0': 'bathhouse'},
    'xunity': {'220d61': 'ntraholic', '9f8b09': 'kamiiro'},
    'godot': {'30529e': '30days', '728452': 'gamblers', 'bca68d': 'alien',
              '88a35e': 'wuxia', '067b53': 'wakayama'},
    'human': {'b253a9': 'blacksouls', 'f79afc': 'blacksouls2', '592d3d': 'sister'},
    'localized': {'ba770c': 'amaenbo', '7324ee': 'amaenbo-winter'},
    'script': {'a187ae': 'scarlet-040', '0d5971': 'scarlet-042'},
    'mtool': {'62345c': 'smartphone', 'd99009': 'whim', '2f59fb': 'tutor',
              'c42a08': 'maid', '9d7c45': 'alumision', '8ae6b8': 'cultivator', '00e898': 'gyaru',
              '78b26c': 'secret', 'fbd9d5': 'hero', '358139': 'school', '043ef9': 'destroyer',
              'd4a3eb': 'home', 'a42252': 'company'},
    'ue': {'d57f80': 'director', '219958': 'idol'},
    'pending': {'5efb1a': 'zixuan', '155b1b': 'cleaner', '910e5a': 'cleaner-ex', '5677e8': 'sickly',
                '10ea83': 'dojo'},
}
NOTES = {
    'ue': 'UE5 的 Game.locres 与多语 DataTable',
    'script': '独立读取原文剧本和选项，缺完整中文对照词典',
    'resources': 'Unity 随包语言表和剧本资源',
    'renpy': '内置语言块及字符串，按当前剧本对照', 'rpg': '剧情事件、语言表与玩家界面字段',
    'tables': 'Unity StringTable 的全部中英键并集', 'unity': '随包多语资源表',
    'nani': 'Naninovel 同一剧本同一行号的中英语言文档', 'xunity': '作者随附中文 XUnity 词典',
    'godot': 'PCK 内本地化资源', 'human': '认可的第三方精翻', 'localized': '中文改版正文',
    'mtool': '同版剧本和数据库原文；另计 MTool 词典键', 'pending': '独立正文待核',
}
SCOPE = {
    'director': 'Game.locres 与 101 对英简中数据表',
    'idol': 'Game.locres 与 20 张剧本和界面多语表',
    'mybully': '剧情、短信、选项与字符串', 'butterfly': '繁中剧本与字符串',
    'shimmering': '英中语言表、事件与数据库', 'presence': 'JP/CN 表、事件与数据库',
    'yari': 'data 与 data_cn、插件语言表', '3dcube': '原生中文系统与数据库字段',
    'asagiri': 'StringTable 与结尾信件', 'dusk': 'StringTable 与剧情 TextAsset',
    'happy': '生效的 JSON 英中字段', 'cp069': 'GameTextTable 与 ScenarioTable',
    'dice': 'SceneTexts、TextList 和 UI 日简中表', 'censor': 'I2 语言表文字项',
    'lifeguard': 'Naninovel 日简中脚本与 UI', 'hypno': 'lines、story、ui 日简中 CSV',
    'soccer': '事件包内本地化表，含界面', 'love-life': 'Graph 英中节点与选项',
    'onsen': 'Utage 剧本簿日简中列', 'taxi': 'Naninovel 英中剧本与 I2 语言表',
    'used-tech': 'Naninovel 英中剧本与 I2 语言表', 'bathhouse': 'Naninovel 语言文档与游戏 UI',
    'alien': 'GDC 英简中词典', 'gamblers': '12 张多语 CSV 英中列',
    'wakayama': 'DialogueResource 日中剧情与选项', '30days': 'Dialogic 时间线中文正文',
    'wuxia': 'GDC 脚本中的中文常量', 'sister': '日中同名文本文件',
    'blacksouls': 'VX Ace 中文事件和数据库', 'blacksouls2': 'VX Ace 中文事件和数据库',
    'smartphone': '独立 MTool 词典对照原装 NW.js 封包',
    'whim': 'Ren’Py 原文和选项', 'tutor': 'Ren’Py 原文和选项',
    'home': 'KS 剧本正文与选项', 'company': 'KS 剧本正文与选项',
    'school': '已汉化的数据库和事件', 'maid': '已汉化的数据库和事件',
}
ORIGINALS = {
    'original_ren': {'af1b6b': 'scarlet-041', '35ed93': 'charlie', '535352': 'digital'},
    'original_unity': {'f77f88': 'untrust', '7cdc57': 'karlson'},
    'original_rpg': {'fd4491': 'nothing', '34ad39': 'witchhouse'},
    'original_novel': {'5a2846': 'remembrance', '754dc2': 'maysky'},
    'original_tyrano': {'e0df91': 'sky', '85a8d0': 'wordless'},
    'original_pong': {'793f5e': 'pong'},
    'pending': {'f0ad69': 'madfather'},
}
SCOPE.update({
    'scarlet-041': '0.4.1 英文剧本及选项', 'charlie': '原文剧本及选项',
    'digital': '原文脚本、信箱可见字段和界面常量',
    'untrust': 'Unity 场景界面文本', 'karlson': 'Unity 场景界面文本',
    'nothing': 'MZ 已启用插件的提示、属性词汇和标题', 'witchhouse': 'VX 地图、事件及数据库',
    'remembrance': '内嵌 XP3 的 KAG 剧本', 'maysky': '0.txt 原文及选项',
    'sky': 'KS 正文、选项、设置及界面表和按钮', 'wordless': '界面表、设置、按钮、JS 标签、音键及片尾',
    'pong': '场景文字标签及 GDC 胜负提示，排除动态比分',
    'madfather': 'Data.wolf 与 Data 目录',
})
BLOCKED = {
    'madfather': '现有冻结输入为 Data.wolf 与 Game.ini，未取得可核实的地图或数据库原文',
    'zixuan': 'ASAR 内为定制 payload，未取得独立语言表',
    'cleaner': 'UE PAK 索引受保护，缺可读译表', 'cleaner-ex': 'UE 正篇及 DLC 索引受保护，缺可读译表',
    'sickly': 'Hxv4 受保护 XP3，缺可读译表', 'dojo': '已定位 LocalizationDialogTable，tabledata 为非标准包',
}


def inventory(path: Path = STUDY / '00-官中游戏盘点-2026-12-31.csv', *, originals=False) -> dict:
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return from_rows(list(csv.DictReader(stream)), originals=originals)


def from_rows(rows, *, originals=False):
    by_suffix = {}
    for row in rows:
        suffix = row['project_folder'].rsplit('_', 1)[-1]
        if suffix in by_suffix:
            raise ValueError(f'盘点安装编号重复 {suffix}')
        by_suffix[suffix] = row
    cases = {}
    groups = ORIGINALS if originals else GROUPS
    for reader, keys in groups.items():
        for suffix, key in keys.items():
            if suffix not in by_suffix:
                raise ValueError(f'盘点缺少 {key} ({suffix})')
            row = by_suffix[suffix]
            source = {'human': 'human_translation', 'mtool': 'mtool', 'localized': 'localized',
                      'script': 'script'}.get(reader, 'official')
            if originals:
                source = 'original'
            cases[key] = dict(id=key, reader=reader, engine=row['engine'], title=row['name'],
                              game_dir=row['game_dir'], source=source, mode='original',
                              edition=row['project_folder'], scope='reference_subset',
                              scope_note=SCOPE[key] if originals else NOTES[reader],
                              provenance=f'2026-12-31 / {suffix}', watch=['**/*'])
    expected = 13 if originals else 67
    if len(cases) != expected:
        raise ValueError(f'清单须有 {expected} 个独立安装标识')
    return cases
