"""纯后端独立启动入口（供 Tauri 2 开发联调及 Sidecar 打包使用）。"""
import argparse
import os
import sys

# --windowed / Sidecar 无控制台模式下避免 stdout/stderr 为 None
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="KotoDeck Local API Server")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    parser.add_argument("--port", type=int, default=8765, help="监听端口（默认 8765）")
    parser.add_argument(
        "--data-dir",
        default="",
        help="隔离数据根目录（设置后覆盖 PROJECTS_DIR，用于多 Agent/并行测试隔离）",
    )
    args = parser.parse_args()

    if args.data_dir and args.data_dir.strip():
        os.environ["KOTODECK_PROJECTS_DIR"] = os.path.abspath(args.data_dir.strip())

    from server.app import run_server

    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
        except Exception:
            pass
    if hasattr(sys.stderr, "reconfigure"):
        try:
            sys.stderr.reconfigure(encoding="utf-8", line_buffering=True)
        except Exception:
            pass

    run_server(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
