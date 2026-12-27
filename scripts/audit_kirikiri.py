"""D3 §7.1 KAG 只读抽验，所有材料仅保存在本机。

python scripts/audit_kirikiri.py sample GAME OUT --window opening:scenario/a.ks:1-90 \
    --window middle:scenario/b.ks:20-80 --window branch:scenario/c.ks:80-180
先只看 source.json，从原脚本逐行标注 review.json 的 targets（见 --help），
再对照 precision.json 给抽中的每个位置判定。保留 OUT 以便复验。
python scripts/audit_kirikiri.py score GAME OUT
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from adapters.kirikiri.decoding import decode_script
from adapters.kirikiri.extraction import collect_scenes, read_dictionaries
from adapters.kirikiri.resources import read_scripts

KINDS = ("dialogue", "narration", "choice", "ui")
VERDICTS = ("correct", "comment", "code", "target", "id", "asset", "other")
REGIONS = ("opening", "middle", "branch")
COVERAGE = ("dynamic", "image_text", "unreadable")


def digest(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


def source_windows(lines, windows):
    """从解码行直接切片，允许选中提取结果为空的区间、系统脚本和宏。"""
    result = {}
    for spec in windows:
        match = re.fullmatch(r"(\w+):(.+):(\d+)-(\d+)", spec)
        if not match:
            raise ValueError(f"窗口格式应为 区域:逻辑路径:起行-止行，收到 {spec}")
        region, path, first, last = match.groups()
        start, end = int(first), int(last)
        if region in result or not 1 <= start <= end <= len(lines.get(path, [])):
            raise ValueError(f"窗口重名、脚本不可读或行号越界：{spec}")
        for other in result.values():
            if path == other["file"] and start <= other["end"] and end >= other["start"]:
                raise ValueError(f"窗口重叠：{spec}")
        result[region] = {"file": path, "start": start, "end": end,
                          "lines": {str(i): lines[path][i - 1] for i in range(start, end + 1)}}
    return result


def snapshot(game, windows, seed, encoding):
    scripts, issues, resources = read_scripts(str(game))
    lines = {}
    for script in scripts:
        try:
            text, _ = decode_script(script["data"], encoding)
        except ValueError:
            continue  # collect_scenes 统一记录解码失败的来源与原因
        lines[script["path"]] = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    source = source_windows(lines, windows)
    hints = []
    scenes, details, _ = collect_scenes(scripts, issues, encoding, None, None, ui_items=hints)
    rows = []
    for scene in scenes:
        for entry in scene["entries"]:
            fields = {k: entry[k] for k in ("id", "line", "text", "type", "speaker", "branch") if k in entry}
            rows.append({**fields, "file": scene["file"], "source": scene["source"], "scene": scene["scene_id"]})
    story_unique = len({row["text"] for row in rows})
    rows.extend({**hint, "type": "ui"} for hint in hints)
    native = {row["text"] for row in rows}
    extra, _, keys = read_dictionaries(game, native, issues)
    summary = {
        "resources": resources, "issues": issues, "selected_scripts": len(scripts), "decoded": len(lines),
        "scripts": details, "scenes": len(scenes), "positions": len(rows), "unique": len(native),
        "story_positions": len(rows) - len(hints), "story_unique": story_unique,
        "button_hints": len(hints), "ui_unique": len({hint["text"] for hint in hints}),
        "duplicates": len(rows) - len(native), "types": Counter(r["type"] for r in rows),
        "dictionary_keys": keys, "dictionary_only": len(extra), "combined_unique": len(native) + len(extra),
        "source_sha256": digest(lines), "positions_sha256": digest(rows),
    }
    # 按位置稳定抽样，保留同句异处；采样过程与召回窗口、译文、去重键无关。
    sample = []
    for row in sorted(rows, key=lambda r: digest([seed, r["id"]]))[:100]:
        start = max(1, row["line"] - 2)
        raw = lines[row["file"]][start - 1:row["line"] + 2]
        sample.append({**row, "context_start": start, "context": raw})
    return {"summary": summary, "source": source, "precision": sample}, rows


def rates(pairs):
    def ratio(values):
        n = len(values)
        return {"hits": sum(values), "total": n, "rate": sum(values) / n if n else None}

    return {"overall": ratio([hit for _, hit in pairs]),
            **{kind: ratio([hit for k, hit in pairs if k == kind]) for kind in KINDS}}


def score(evidence, rows, review):
    reviewer = review["reviewer"]
    if reviewer not in ("AI", "human"):
        raise ValueError("请标明核验者 AI 或 human")
    coverage = review["coverage_notes"]
    if set(coverage) != set(COVERAGE) or any(not isinstance(coverage[k], str) or not coverage[k].strip()
                                             for k in COVERAGE):
        raise ValueError("请分别填写动态文本、图片文字、不可读项的覆盖说明")
    sample = evidence["precision"]
    verdicts = review["precision"]
    if set(verdicts) != {row["id"] for row in sample} or any(v not in VERDICTS for v in verdicts.values()):
        raise ValueError("精确率需逐项判定全部抽样位置")
    precision = [(row["type"], verdicts[row["id"]] == "correct") for row in sample]
    source = evidence["source"]
    targets = review["targets"]
    if not isinstance(targets, list):
        raise TypeError("请独立填写 targets；无目标时填 []")
    # 只在同一脚本的同一行内匹配。重复文本逐次消耗，漏掉前一段不牵连后续段。
    available = Counter((r["file"], r["line"], r["type"], r["text"]) for r in rows)
    seen = set()
    misses = []
    regions = {name: [] for name in source}
    for target in targets:
        name, line, part = target["region"], target["line"], target["part"]
        kind, text = target["type"], target["text"]
        if (name not in source or type(line) is not int or str(line) not in source[name]["lines"]
                or type(part) is not int or part < 1 or kind not in KINDS
                or not isinstance(text, str) or not text.strip()):
            raise ValueError(f"目标缺少有效原文、类型或位置：{target}")
        path = source[name]["file"]
        location = (path, line, part)
        if location in seen:
            raise ValueError(f"目标位置重复：{location}")
        seen.add(location)
        key = (path, line, kind, text)
        hit = available[key] > 0
        if hit:
            available[key] -= 1
        else:
            misses.append(target)
        regions[name].append((kind, hit))
    recall = [pair for pairs in regions.values() for pair in pairs]
    return {
        "reviewer": reviewer, "precision": rates(precision), "verdicts": Counter(verdicts.values()),
        "target_errors": sum(v == "target" for v in verdicts.values()),
        "recall": rates(recall), "regions": {k: rates(v) for k, v in regions.items()}, "misses": misses,
        "coverage_notes": coverage,
        "regions_without_targets": [name for name in REGIONS if not regions.get(name)],
        "recall_below_100": len(recall) < 100, "precision_below_100": len(precision) < 100,
        "summary": evidence["summary"],
    }


def write(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def sample(game, out, windows, seed, encoding):
    if out.resolve().is_relative_to(game.resolve()):
        raise ValueError("请在游戏目录外新建审计目录")
    evidence, _ = snapshot(game, windows, seed, encoding)
    out.mkdir(parents=True, exist_ok=False)
    for key, data in evidence.items():
        write(out / f"{key}.json", data)
    write(out / "manifest.json", {"windows": windows, "seed": seed, "encoding": encoding,
                                  "evidence_sha256": digest(evidence)})
    write(out / "review.json", {"reviewer": None, "targets": None, "coverage_notes": dict.fromkeys(COVERAGE),
                                "precision": {r["id"]: None for r in evidence["precision"]}})


def replay(game, out):
    manifest = read(out / "manifest.json")
    evidence, rows = snapshot(game, manifest["windows"], manifest["seed"], manifest["encoding"])
    if digest(evidence) != manifest["evidence_sha256"] or any(
        data != read(out / f"{key}.json") for key, data in evidence.items()
    ):
        raise ValueError("样本、提取结果或审计材料已变化，请在新目录重新抽样")
    return score(evidence, rows, read(out / "review.json"))


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='reviewer 填 AI 或 human。targets 示例 [{"region":"opening","line":5,"part":1,'
               '"type":"dialogue","text":"早安"}]。行号和同行序号从 1 开始。类型 ' + ", ".join(KINDS)
               + "。precision 填 " + ", ".join(VERDICTS)
               + "。coverage_notes 按动态生成、图片文字、不可读三项填写，未检查时明示。",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("sample")
    for command in (create, commands.add_parser("score")):
        command.add_argument("game", type=Path)
        command.add_argument("out", type=Path)
    create.add_argument("--window", action="append", default=[], help="区域:逻辑路径:起行-止行，可重复")
    create.add_argument("--seed", default="D3")
    create.add_argument("--encoding", default="auto")
    args = parser.parse_args()
    try:
        if not args.game.is_dir():
            raise ValueError("游戏目录不存在")
        if args.command == "sample":
            sample(args.game, args.out, args.window, args.seed, args.encoding)
        else:
            print(json.dumps(replay(args.game, args.out), ensure_ascii=False, indent=2))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
