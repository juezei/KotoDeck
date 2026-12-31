"""Read-only physical-line view. Never feeds the paid translation queue."""
from collections import Counter
from pathlib import Path
import re

_PERFORMANCE = re.compile(r'^(?:bg|lsp|csp|ld|cl|wait|delay|play|wave|dwave|bgm|stop|print|texton|textoff|effect|br|click|movemousecursor)(?:\s|$)', re.I)


def preview(directory):
    path = Path(directory, '0.txt')
    if not path.is_file():
        raise ValueError('未发现可读的 0.txt，可导入 MTool 词典或使用局内 OCR')
    if path.stat().st_size > 16 << 20:
        raise ValueError('0.txt 超出 16 MiB 预览上限')
    rows, failures, commands = [], [], []
    actors = Counter()
    labels, comments = [], 0
    speaker = scene = ''
    speaker_label = None
    sections = []
    started = False
    number = 0
    with path.open('rb') as stream:
        for number, raw in enumerate(stream, 1):
            raw = raw.rstrip(b'\r\n')
            if number == 1:
                raw = raw.removeprefix(b'\xef\xbb\xbf')
            try:
                line = raw.decode('utf-8')
            except UnicodeError:
                try:
                    line = raw.decode('cp932')
                except UnicodeError:
                    failures.append(number)
                    # A CP932 decoding failure inside an ASCII-delimited comment
                    # cannot change the active speaker or end their page.
                    if raw.lstrip().startswith(b';'):
                        comments += 1
                        continue
                    speaker = ''
                    speaker_label = None
                    continue
            text = line.strip()
            if not text or text.startswith(';'):
                comments += int(bool(text))
                continue
            if text.startswith('*'):
                scene = text.split()[0]
                sections.append(dict(label=scene, line=number))
                started |= scene.lower() == '*start'
                speaker = ''
                speaker_label = None
                continue
            if not started:
                continue
            if not line.startswith(chr(96)):
                commands.append(number)
                if not _PERFORMANCE.match(text) or ':' in text:
                    speaker = ''
                    speaker_label = None
                continue
            value = line[1:]
            if value.startswith('[') and value.endswith(']'):
                speaker = value[1:-1].strip() if '][' not in value.replace(' ', '') else ''
                speaker_label = dict(line=number, speaker=speaker, first_text_line=None)
                labels.append(speaker_label)
                continue
            if re.search(r'(?:[$%]\d+|^[a-zA-Z]:[/\\])', value):
                commands.append(number)
                speaker = ''
                speaker_label = None
                continue
            boundary = {'\\': '分页', '@': '等待', '/': '续行'}.get(value[-1:], '')
            rows.append(dict(file='0.txt', line=number, end_line=number, label=scene, speaker=speaker,
                             role=speaker or '未署名', sequence=len(rows) + 1, text=value, boundary=boundary))
            if speaker:
                actors[speaker] += 1
                rows[-1]['speaker_label_line'] = speaker_label['line']
                if speaker_label['first_text_line'] is None:
                    speaker_label['first_text_line'] = number
            if boundary == '分页':
                speaker = ''
                speaker_label = None
            if len(rows) >= 50000:
                raise ValueError('超过 5 万行预览上限')
    segments = []
    for row in rows:
        prior = segments[-1] if segments else None
        if (prior and prior['end_line'] + 1 == row['line'] and prior['boundary'] == '续行'
                and prior['speaker'] == row['speaker']):
            prior.update(text=prior['text'][:-1] + row['text'], end_line=row['line'], boundary=row['boundary'])
        else:
            segments.append(dict(row))
    associated = sum(item['first_text_line'] is not None for item in labels)
    return dict(rows=rows, sections=sections, segments=segments, actors=actors, labels=len(labels),
                speaker_labels=labels, associated_labels=associated, unassociated_labels=len(labels) - associated,
                physical_lines=number, comments=comments, failed_lines=failures,
                command_lines=commands, unique=len({row['text'] for row in rows}),
                archives=[p.name for p in path.parent.iterdir() if p.suffix.lower() in ('.nsa', '.sar', '.dat')])
