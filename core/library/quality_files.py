"""项目摘要、校对和队列共用的只读容错入口。损坏的报告由生成方重新生成。"""
import os

from core.common import load_json


def read_quality_map(path, warnings=None):
    try:
        data = load_json(path, {})
    except (ValueError, RecursionError):
        data = None
    if isinstance(data, dict):
        return data
    if warnings is not None:
        warnings.append(f"{os.path.basename(path)} 格式异常，已跳过该文件。")
    return {}


def read_qa_report(path, warnings=None):
    report = read_quality_map(path, warnings)
    if not report:
        return {}
    issues = report.get("issues", [])
    valid = []
    if isinstance(issues, list):
        valid = [issue for issue in issues if isinstance(issue, dict)
                 and isinstance(issue.get("src"), str) and issue["src"]]
    if warnings is not None and (not isinstance(issues, list) or len(valid) != len(issues)):
        warnings.append("qa_report.json 含无效的质检记录，已跳过异常项。")
    report["issues"] = valid
    return report
