"""ClapGame 统一桌面程序：水墨牌桌、联机服务端和本地试玩。

使用方式::

    python -m clapgame.online.app                  # 打开角色选择窗口（服务端 / 客户端）
    python -m clapgame.online.app server --players 2 --knives 1 --plugin example
    python -m clapgame.online.app client --name Alice --server-port 11451
    python -m clapgame.online.app server --players 2 --headless   # 命令行 + Web 控制台模式

服务端模式打开图形窗口，原有服务端日志输出在窗口下方的多行文本控件中；
客户端模式打开桌面 WebView 客户端窗口。打包后的单个 ``ClapGame.exe``
无参数启动时显示角色选择窗口，命令行参数与上面的模块方式一致。
"""

from __future__ import annotations

import argparse
import sys
from typing import Any

if __package__ in (None, "") and not getattr(sys, "frozen", False):
    # 直接运行 clapgame/online/app.py 时，把项目根目录加入模块搜索路径。
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def _normalize_argv(argv: list[str]) -> list[str]:
    """兼容 ``--mode server|client`` 写法，转换为子命令形式。"""

    if not argv:
        return argv
    if len(argv) >= 2 and argv[0] == "--mode" and argv[1] in ("server", "client"):
        return [argv[1], *argv[2:]]
    if argv[0].startswith("--mode="):
        mode = argv[0].split("=", 1)[1]
        if mode in ("server", "client"):
            return [mode, *argv[1:]]
    return argv


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="ClapGame 统一桌面程序：可作为服务端（日志显示在窗口的多行文本控件中）或客户端（WebView）"
    )
    sub = parser.add_subparsers(dest="command")

    server = sub.add_parser(
        "server",
        help="作为服务端启动（图形窗口；加 --headless 则使用命令行服务端）",
    )
    server.add_argument("--players", type=int, default=2, help="本局游戏人数 N（至少 2，默认 2）")
    server.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    server.add_argument(
        "--port",
        type=int,
        default=11451,
        help="游戏端口（默认 11451；0 表示由系统自动选择）",
    )
    server.add_argument("--knives", type=int, default=0, help="初始刀数（默认 0）")
    server.add_argument("--electricity", type=int, default=0, help="初始电数（默认 0）")
    server.add_argument(
        "--plugin",
        "--plugins",
        action="append",
        default=[],
        dest="plugins",
        help="服务端插件（可重复或用逗号分隔，例如 --plugin example）",
    )
    server.add_argument("--hello-timeout", type=float, default=10.0, help="握手超时秒数（默认 10）")
    server.add_argument("--idle-timeout", type=float, default=300.0, help="空闲超时秒数（默认 300）")
    server.add_argument("--headless", action="store_true", help="不打开图形窗口，使用命令行服务端（含 Web 控制台）")
    server.add_argument("--web-host", default="127.0.0.1", help="--headless 时 Web 控制台地址（默认 127.0.0.1）")
    server.add_argument("--web-port", type=int, default=11452, help="--headless 时 Web 控制台端口（默认 11452）")
    server.add_argument("--no-web", action="store_true", help="--headless 时不启动 Web 控制台")

    from clapgame.online.client_desktop import add_client_arguments

    client = sub.add_parser("client", help="打开水墨牌桌客户端")
    add_client_arguments(client)
    return parser


def _parse_plugins(values: Any) -> list[str]:
    plugins: list[str] = []
    for raw in values or []:
        plugins.extend(part.strip() for part in str(raw).split(",") if part.strip())
    return plugins


def _run_chooser() -> int:
    """无参数启动时的角色选择窗口。"""

    from clapgame.online.dpi import configure_tk_high_dpi, enable_windows_dpi_awareness

    enable_windows_dpi_awareness()
    try:
        import tkinter as tk
    except ImportError as exc:  # pragma: no cover
        print(f"[错误] 当前 Python 环境缺少 tkinter，无法显示图形界面：{exc}")
        return 1
    try:
        root = tk.Tk()
    except Exception as exc:  # pragma: no cover - 无显示环境
        print(f"[错误] 无法创建图形界面：{exc}")
        return 1

    from clapgame.online.desktop_theme import draw_launcher

    root.title("ClapGame · 水墨牌桌")
    configure_tk_high_dpi(root, 960, 560, 720, 460)
    chosen = []

    def choose(*command: str) -> None:
        chosen.extend(command)
        root.destroy()

    draw_launcher(root, choose)
    root.mainloop()
    if chosen:
        return main(chosen)
    return 0


def main(argv: list[str] | None = None) -> int:
    from clapgame.online.dpi import enable_windows_dpi_awareness

    enable_windows_dpi_awareness()
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    argv = _normalize_argv(raw_argv)
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command is None:
        return _run_chooser()

    if args.command == "server":
        plugins = _parse_plugins(args.plugins)
        if args.headless:
            from clapgame.online.server import main as server_main

            forwarded = [
                "--players",
                str(args.players),
                "--host",
                args.host,
                "--port",
                str(args.port),
                "--knives",
                str(args.knives),
                "--electricity",
                str(args.electricity),
                "--hello-timeout",
                str(args.hello_timeout),
                "--idle-timeout",
                str(args.idle_timeout),
                "--web-host",
                args.web_host,
                "--web-port",
                str(args.web_port),
            ]
            for plugin in plugins:
                forwarded.extend(["--plugin", plugin])
            if args.no_web:
                forwarded.append("--no-web")
            return server_main(forwarded)

        from clapgame.online.server_gui import run_server_gui

        return run_server_gui(
            {
                "players": args.players,
                "host": args.host,
                "port": args.port,
                "knives": args.knives,
                "electricity": args.electricity,
                "plugins": plugins,
                "hello_timeout": args.hello_timeout,
                "idle_timeout": args.idle_timeout,
                "title": "ClapGame · 服务端",
            }
        )

    if args.command == "client":
        from clapgame.online.client_desktop import run_client

        return run_client(args)

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
