"""Compare staged text with the current installation and undo an approved replacement."""
import hashlib
import json
from pathlib import Path

from core.common import load_json, save_json, unique_source_texts
from .installations import _make_install_id
from .recovery import importing, digest


def _hash(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _paths(proj):
    return dict(contexts=proj.contexts_path, ui=proj.ui_path, audit=proj.audit_path,
                glossary=proj.glossary_path, runtime=proj.runtime_path)


def state(proj, meta):
    files = {key: digest(path) if Path(path).is_file() else None for key, path in _paths(proj).items()}
    return _hash([proj.id, meta.get('game_dir'), meta.get('engine'), meta.get('installation_revision', 0),
                  meta.get('text_extractions'), files])


def _summary(contexts, ui, cards):
    scenes = contexts.get('scenes', [])
    items = ui.get('items', [])
    positions = sum(len(row.get('entries', [])) + len(row.get('literal_choices', [])) for row in scenes)
    return dict(positions=positions + len(items), scenes=len(scenes), characters=len(cards),
                runtime=sum(row.get('type') == 'runtime' for row in items))


def compare(proj, meta, contexts, ui, cards, signature):
    previous = load_json(proj.contexts_path, {})
    old_ui = load_json(proj.ui_path, {})
    old_cards = load_json(proj.glossary_path, [])
    remaining = {card.get('card_id') for card in cards}
    removed = [card.get('name') for card in old_cards if card.get('card_id') and card['card_id'] not in remaining]
    lost = set(unique_source_texts(previous, old_ui)).difference(unique_source_texts(contexts, ui))
    # Compare actual fields, excluding random IDs assigned to newly discovered cards.
    cast = [{k: v for k, v in card.items() if k != 'card_id'} for card in cards]
    token = _hash([state(proj, meta), signature, contexts.get('scenes'), ui.get('items'), cast])
    return dict(before=_summary(previous, old_ui, old_cards), after=_summary(contexts, ui, cards),
                removed_names=removed[:10], removed_sources=len(lost), token=token)


def undo_file(proj):
    return Path(proj.dir, 'extraction_undo.json')


def save_previous(proj, meta, key):
    files = {name: load_json(path) if Path(path).exists() else None for name, path in _paths(proj).items()}
    data = dict(files=files, report=meta.get('text_extractions', {}).get(key),
                at=meta.get('last_extract_at', 0), reason=meta.get('last_extract_reason', ''))
    save_json(undo_file(proj), data, indent=None)
    return digest(undo_file(proj))


def undo_extraction(proj, token):
    from .extraction import transaction
    with importing(proj):
        meta = proj.meta
        proj._bind_extraction_files(meta)
        key = _make_install_id(meta.get('game_dir', ''))
        backup = undo_file(proj)
        undo = meta.get('extraction_undo') or {}
        if (not token or undo.get('token') != token or key != undo.get('installation')
                or undo.get('state') != state(proj, meta) or not backup.is_file()
                or digest(backup) != undo.get('digest')):
            raise ValueError('安装、人设、运行期记录或快照已变化，无法撤回本次提取')
        saved = load_json(backup)
        reports = dict(meta['text_extractions'])
        if saved['report'] is None:
            reports.pop(key, None)
        else:
            reports[key] = saved['report']
        paths = _paths(proj)
        with transaction(proj, [*paths.values(), proj.meta_path, str(backup)]):
            for name, path in paths.items():
                if saved['files'][name] is None:
                    Path(path).unlink(missing_ok=True)
                else:
                    save_json(path, saved['files'][name], indent=None)
            proj.save_meta(text_extractions=reports, extraction_undo=None, last_extract_at=saved['at'],
                           last_extract_reason=saved['reason'])
            backup.unlink()
