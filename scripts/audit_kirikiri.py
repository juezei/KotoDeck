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
WINDOW_REGIONS = (*REGIONS, "ui")  # 界面可单独复核，不计入必查的三个剧情区域。
COVERAGE = ("dynamic", "image_text", "unreadable")


def digest(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


def source_windows(lines, windows, failures=None, issues=()):
    """从解码行直接切片，允许选中提取结果为空的区间、系统脚本和宏。"""
    result = {}
    for spec in windows:
        match = re.fullmatch(r"(\w+):(.+):(\d+)-(\d+)", spec)
        if not match:
            raise ValueError(f"窗口格式应为 区域:逻辑路径:起行-止行，收到 {spec}")
        region, path, first, last = match.groups()
        if region not in WINDOW_REGIONS:
            raise ValueError(f"未知窗口区域 {region}，可选：{', '.join(WINDOW_REGIONS)}")
        if region in result:
            raise ValueError(f"窗口重名：{region}，每个区域只能指定一次")
        if path not in lines:
            if failures and path in failures:
                raise ValueError(f"窗口脚本不可读：{path}，{failures[path]}")
            if not lines and issues:
                raise ValueError(f"窗口脚本不可读：{path}；{issues[0]['file']} · {issues[0]['reason']}")
            raise ValueError(f"未找到可读的窗口脚本：{path}，请核对逻辑路径和大小写")
        try:
            start, end = int(first), int(last)
        except ValueError as exc:
            raise ValueError(f"窗口行号越界：{path}，有效范围为 1-{len(lines[path])}") from exc
        if not 1 <= start <= end <= len(lines[path]):
            raise ValueError(f"窗口行号越界：{spec}，有效范围为 1-{len(lines[path])}，起行不得大于止行")
        for other in result.values():
            if path == other["file"] and start <= other["end"] and end >= other["start"]:
                raise ValueError(f"窗口重叠：{spec}")
        result[region] = {"file": path, "start": start, "end": end,
                          "lines": {str(i): lines[path][i - 1] for i in range(start, end + 1)}}
    return result


def snapshot(game, windows, seed, encoding):
    scripts, issues, resources = read_scripts(str(game))
    lines = {}
    failures = {}
    for script in scripts:
        try:
            text, _ = decode_script(script["data"], encoding)
        except ValueError as exc:
            failures[script["path"]] = str(exc)
            continue  # collect_scenes 统一记录解码失败的来源与原因
        lines[script["path"]] = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    source = source_windows(lines, windows, failures, issues)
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


def precision_coverage(evidence):
    """在证据之外报告各类分母，保留固定种子的等概率抽样和旧审计包散列。"""
    sampled = Counter(row["type"] for row in evidence["precision"])
    result = {}
    for kind in KINDS:
        total = evidence["summary"]["types"].get(kind, 0)
        count = sampled[kind]
        if not total:
            note = "无可抽位置，无法评价该类型"
        elif not count:
            note = "未抽中，需单独复核"
        elif count == total:
            note = "已全量抽取"
        elif count < 100:
            note = "分类型样本量不足 100，精确率仅供参考"
        else:
            note = "抽样复核"
        result[kind] = {"sampled": count, "available": total, "note": note}
    return result


def score(evidence, rows, review):
    reviewer = review["reviewer"]
    if reviewer not in ("AI", "human"):
        raise ValueError("请标明核验者 AI 或 human")
    coverage = review["coverage_notes"]
    if not isinstance(coverage, dict) or set(coverage) != set(COVERAGE) or any(
        not isinstance(coverage[k], str) or not coverage[k].strip() for k in COVERAGE
    ):
        raise ValueError("请分别填写动态文本、图片文字、不可读项的覆盖说明")
    sample = evidence["precision"]
    if not sample:
        raise ValueError("精确率分母为 0，缺少可抽验位置，请用可读脚本重新抽样")
    verdicts = review["precision"]
    if (not isinstance(verdicts, dict) or set(verdicts) != {row["id"] for row in sample}
            or any(v not in VERDICTS for v in verdicts.values())):
        raise ValueError("精确率需逐项判定全部抽样位置")
    precision = [(row["type"], verdicts[row["id"]] == "correct") for row in sample]
    source = evidence["source"]
    targets = review["targets"]
    if not source:
        raise ValueError("召回率分母为 0，请用 --window 指定原文窗口，在新目录重新抽样")
    if not isinstance(targets, list):
        raise ValueError("review.json 的 targets 应为独立标注的目标数组")
    if not targets:
        raise ValueError("召回率分母为 0，请从 source.json 窗口独立标注至少一个目标到 targets")
    # 只在同一脚本的同一行内匹配。重复文本逐次消耗，漏掉前一段不牵连后续段。
    available = Counter((r["file"], r["line"], r["type"], r["text"]) for r in rows)
    seen = set()
    misses = []
    regions = {name: [] for name in source}
    for target in targets:
        if not isinstance(target, dict):
            raise ValueError("review.json 的 targets 每项应为 JSON 对象")
        try:
            name, line, part = target["region"], target["line"], target["part"]
            kind, text = target["type"], target["text"]
        except KeyError as exc:
            raise ValueError(f"review.json 的目标缺少字段 {exc.args[0]}") from exc
        if (not isinstance(name, str) or name not in source
                or type(line) is not int or str(line) not in source[name]["lines"]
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
        "precision_coverage": precision_coverage(evidence),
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


def read(path, required=()):
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path.name} 编码错误，请保存为 UTF-8") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path.name} JSON 格式错误（第 {exc.lineno} 行，第 {exc.colno} 列）") from exc
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"{path.name} JSON 数值或嵌套层数超限") from exc
    if required and not isinstance(data, dict):
        raise ValueError(f"{path.name} 应为 JSON 对象")
    for field in required:
        if field not in data:
            raise ValueError(f"{path.name} 缺少字段：{field}")
    return data


def sample_summary(evidence):
    summary = evidence["summary"]
    issues = summary["issues"]
    counts = f"positions={summary['positions']} decoded={summary['decoded']} issues={len(issues)}"
    if issues:
        counts += f"；首项提示：{issues[0]['file']} · {issues[0]['reason']}"
    if not summary["decoded"] or not summary["positions"]:
        raise ValueError(f"未找到可抽验的 KAG 文本，请检查游戏目录和编码。{counts}")
    coverage = "；".join(
        f"{kind} {item['sampled']}/{item['available']}（{item['note']}）"
        for kind, item in precision_coverage(evidence).items()
    )
    if not evidence["source"]:
        counts += "；未指定原文窗口，仅供抽查。计分需用 --window 重新抽样"
    return f"{counts}\n精确率抽样位置数/可抽位置数：{coverage}"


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
    # 空样本也保留完整的诊断材料，命令以失败状态退出。
    return sample_summary(evidence)


def replay(game, out):
    manifest = read(out / "manifest.json", ("windows", "seed", "encoding", "evidence_sha256"))
    if (not isinstance(manifest["windows"], list) or not all(isinstance(w, str) for w in manifest["windows"])
            or not isinstance(manifest["encoding"], str)):
        raise ValueError("manifest.json 中的 windows 应为字符串数组，encoding 应为字符串")
    evidence, rows = snapshot(game, manifest["windows"], manifest["seed"], manifest["encoding"])
    if digest(evidence) != manifest["evidence_sha256"] or any(
        data != read(out / f"{key}.json") for key, data in evidence.items()
    ):
        raise ValueError("样本、提取结果或审计材料已变化，请在新目录重新抽样")
    review = read(out / "review.json", ("reviewer", "coverage_notes", "precision", "targets"))
    return score(evidence, rows, review)


class AuditParser(argparse.ArgumentParser):
    def error(self, message):
        if message.startswith("unrecognized arguments:"):
            detail = f"未知参数：{message.partition(':')[2].strip()}"
        elif message.startswith("argument command:"):
            detail = f"未知子命令 {sys.argv[1]}，请选择 sample 或 score"
        elif message.startswith("argument --"):
            detail = f"请检查参数 {message.split(':')[0].split()[-1]} 的值"
        else:
            detail = "请提供子命令 sample 或 score、游戏目录和审计目录"
        self.exit(2, f"参数错误：{detail}。可用 --help 查看用法。\n")


def file_error(exc):
    if isinstance(exc, FileExistsError):
        detail = "审计输出路径已存在，请指定新目录"
    elif isinstance(exc, FileNotFoundError):
        detail = "找不到审计文件或目录"
    elif isinstance(exc, (NotADirectoryError, IsADirectoryError)):
        detail = "请检查文件和目录类型"
    elif isinstance(exc, PermissionError):
        detail = "请检查审计路径的读写权限"
    else:
        detail = "无法读写审计材料"
    return f"{detail}：{exc.filename or '请检查路径'}"


def main():
    parser = AuditParser(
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
    create.add_argument("--window", action="append", default=[],
                        help="区域:逻辑路径:起行-止行，每个区域限一次：" + ", ".join(WINDOW_REGIONS))
    create.add_argument("--seed", default="D3")
    create.add_argument("--encoding", default="auto")
    args = parser.parse_args()
    try:
        if not args.game.exists():
            raise ValueError(f"游戏目录不存在：{args.game}")
        if not args.game.is_dir():
            raise ValueError(f"游戏路径不是目录：{args.game}")
        if args.command == "sample":
            print(sample(args.game, args.out, args.window, args.seed, args.encoding))
        else:
            if not args.out.is_dir():
                problem = "不是目录" if args.out.exists() else "不存在"
                raise ValueError(f"审计路径{problem}：{args.out}")
            report = replay(args.game, args.out)
            if report["precision_below_100"] or report["recall_below_100"]:
                print("提示：精确率抽样或召回标注不足 100 个位置，请结合分母解读。", file=sys.stderr)
            print(json.dumps(report, ensure_ascii=False, indent=2))
    except OSError as exc:
        parser.exit(2, f"审计失败：{file_error(exc)}\n")
    except ValueError as exc:
        parser.exit(2, f"审计失败：{exc}\n")


if __name__ == "__main__":
    main()
