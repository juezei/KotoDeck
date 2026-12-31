"""Identity evidence used when joining installation or project records."""
import re
from collections import defaultdict

from .chinese_detector import normalize_local_chinese_title
from .name_parser import parse_release_name
from .store_provenance import STORE_FIELDS, release_conflict


def observed_ids(meta, *, include_installation_hints=True):
    """Include inactive installations and retain old or user-confirmed values."""
    ids = defaultdict(set)

    def add(site, value):
        if value and (value := str(value).strip().upper()):
            ids[site].add(value)

    for field in ('external_ids', 'confirmed_store_ids'):
        values = meta.get(field)
        for site, value in (values.items() if isinstance(values, dict) else ()):
            add(site, value)
    for site, field in STORE_FIELDS.items():
        add(site, meta.get(field))
    if include_installation_hints:
        for record in (meta, *(meta.get('installations') or [])):
            if isinstance(record, dict):
                for hint in record.get('id_evidence') or []:
                    if isinstance(hint, dict) and hint.get('site'):
                        add(hint['site'], hint.get('value'))
    return dict(ids)


def conflicting_ids(*records):
    ids = defaultdict(set)
    for record in records:
        for site, values in observed_ids(record).items():
            ids[site].update(values)
    reasons = [f"{site} 编号冲突（{' / '.join(sorted(values))}）" for site, values in sorted(ids.items())
               if len(values) > 1]
    if len({record.get('release_id') for record in records if record.get('release_id')}) > 1:
        reasons.append('已选发行记录不同')
    agreed = {site: next(iter(values)) for site, values in ids.items() if len(values) == 1}
    for record in records:
        if reason := release_conflict(record, agreed):
            reasons.append(reason)
    return '；'.join(dict.fromkeys(reasons))


_CARD_COUNT = re.compile(r'\s*[（(]renpy\s*·\s*\d+\s*版[）)]\s*$', re.I)


def documented_title_key(title):
    """Historical Scarlet Law spellings from the repository's ADR and import reports.

    This is a review hint only. A localized title cannot establish installation ownership.
    """
    name = _CARD_COUNT.sub('', str(title or ''))
    canonical = parse_release_name(normalize_local_chinese_title(name))['normalized_key']
    return 'scarletlaw' if canonical in {'scarletlaw', '猩红法则'} else ''
