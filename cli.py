"""NextTrans 统一命令行入口。

示例：
  python cli.py serve                                   # 启动本地 Web UI（http://127.0.0.1:8765）
  python cli.py extract "D:\\path\\to\\game"            # 识别引擎并提取原文
  python cli.py translate "D:\\path\\to\\game"          # 读取 .env 增量翻译
  python cli.py mount "D:\\path\\to\\game"              # 挂载非侵入式翻译器
  python cli.py unmount "D:\\path\\to\\game"            # 一键卸载还原
  python cli.py export-mtool "D:\\path\\to\\game"       # 导出 MTool JSON
  python cli.py qa "D:\\path\\to\\game"                 # 译后质检
"""
import argparse
import json
import os

from adapters import detect_adapter
from core.common import load_dotenv
from core.library.export_counts import export_mtool
from core.profiler import build_profiles
from core.project import open_or_create_project
from core.qa import run_qa
from core.translator import translate_project
from server.app import run_server


def _open(game_dir):
    ad = detect_adapter(game_dir)
    if not ad:
        raise SystemExit(f"未能识别游戏引擎：{game_dir}")
    return ad, open_or_create_project(game_dir, ad.name)


def main():
    load_dotenv()
    ap = argparse.ArgumentParser(description="NextTrans — 双轨游戏翻译工具（Phase 1 MVP）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_srv = sub.add_parser("serve", help="启动本地 Web UI 与 HTTP API 服务")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8765)

    for name, hlp in (("detect", "识别游戏引擎"), ("extract", "结构化提取游戏文本"),
                      ("mount", "一键挂载非侵入式翻译器"), ("unmount", "一键卸载还原"),
                      ("qa", "译后自动质检")):
        p = sub.add_parser(name, help=hlp)
        p.add_argument("game_dir")

    p_tr = sub.add_parser("translate", help="上下文增量翻译缺失原文")
    p_tr.add_argument("game_dir")
    p_tr.add_argument("--api-base", default=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"))
    p_tr.add_argument("--api-key", default=os.getenv("OPENAI_API_KEY", ""))
    p_tr.add_argument("--model", default=os.getenv("OPENAI_MODEL", "gpt-4o-mini"))
    p_tr.add_argument("--batch-size", type=int, default=30)
    p_tr.add_argument("--workers", type=int, default=4)
    p_tr.add_argument("--retranslate", default="")
    p_tr.add_argument("--category", default="")

    p_pf = sub.add_parser("profiles", help="自动抽样生成角色人设与称谓卡")
    p_pf.add_argument("game_dir")
    p_pf.add_argument("--api-base", default=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"))
    p_pf.add_argument("--api-key", default=os.getenv("OPENAI_API_KEY", ""))
    p_pf.add_argument("--model", default=os.getenv("OPENAI_MODEL", "gpt-4o-mini"))

    p_mt = sub.add_parser("export-mtool", help="导出 MTool 标准挂载 JSON")
    p_mt.add_argument("game_dir")
    p_mt.add_argument("--template", default=None, help="MTool ManualTransFile.json（用于对齐占位符碎片键）")
    p_mt.add_argument("-o", "--out", default=None)

    args = ap.parse_args()
    if args.cmd == "serve":
        return run_server(args.host, args.port)

    ad, proj = _open(args.game_dir)
    if args.cmd == "detect":
        print(json.dumps({"engine": ad.name, "display": ad.display_name, "project": proj.stats()}, ensure_ascii=False, indent=2))
    elif args.cmd == "extract":
        print(json.dumps(ad.extract(proj, args.game_dir), ensure_ascii=False, indent=2))
    elif args.cmd == "mount":
        print(json.dumps(ad.install_hook(proj, args.game_dir), ensure_ascii=False, indent=2))
    elif args.cmd == "unmount":
        print(json.dumps(ad.uninstall_hook(proj, args.game_dir), ensure_ascii=False, indent=2))
    elif args.cmd == "qa":
        rep = run_qa(proj)
        print(json.dumps({"total_checked": rep["total_checked"], "counts": rep["counts"]}, ensure_ascii=False, indent=2))
    elif args.cmd == "export-mtool":
        result = export_mtool(ad, proj, out_path=args.out, template_path=args.template)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.cmd == "profiles":
        res = build_profiles(proj, {"api_base": args.api_base, "api_key": args.api_key, "model": args.model})
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.cmd == "translate":
        if not args.api_key:
            raise SystemExit("请通过 --api-key 或 .env 提供 OPENAI_API_KEY")
        cfg = {"api_base": args.api_base, "api_key": args.api_key, "model": args.model,
               "batch_size": args.batch_size, "workers": args.workers,
               "retranslate": args.retranslate, "category": args.category}
        res = translate_project(proj, cfg, progress_cb=lambda ev: print(ev))
        print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
