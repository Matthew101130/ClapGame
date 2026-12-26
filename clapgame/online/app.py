"""ClapGame 统一桌面程序：同一个程序既可以作为服务端，也可以作为客户端。

使用方式::

    python -m clapgame.online.app                  # 打开角色选择窗口（服务端 / 客户端）
    python -m clapgame.online.app server --players 2 --knives 1 --plugin example
    python -m clapgame.online.app client --name Alice --server-port 11451
    python -m clapgame.online.app server --players 2 --headless   # 旧版控制台 + Web 控制台模式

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
        help="作为服务端启动（图形窗口；加 --headless 则使用旧版控制台服务端）",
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
    server.add_argument("--headless", action="store_true", help="不打开图形窗口，使用旧版控制台服务端（含 Web 控制台）")
    server.add_argument("--web-host", default="127.0.0.1", help="--headless 时 Web 控制台地址（默认 127.0.0.1）")
    server.add_argument("--web-port", type=int, default=11452, help="--headless 时 Web 控制台端口（默认 11452）")
    server.add_argument("--no-web", action="store_true", help="--headless 时不启动 Web 控制台")

    client = sub.add_parser("client", help="作为客户端启动（桌面 WebView 窗口）")
    client.add_argument("--web-host", default="127.0.0.1", help="本地客户端 Web 服务地址（默认 127.0.0.1）")
    client.add_argument(
        "--web-port",
        type=int,
        default=0,
        help="本地客户端 Web 服务端口（默认 0：自动选择空闲端口，便于多开）",
    )
    client.add_argument("--server-host", default="127.0.0.1", help="预填的游戏服务端地址（默认 127.0.0.1）")
    client.add_argument("--server-port", type=int, default=11451, help="预填的游戏服务端端口（默认 11451）")
    client.add_argument("--name", default="", help="预填的玩家名称（可选）")
    client.add_argument("--title", default="ClapGame 在线客户端", help="客户端窗口标题")
    client.add_argument("--width", type=int, default=1280, help="客户端窗口宽度（默认 1280）")
    client.add_argument("--height", type=int, default=860, help="客户端窗口高度（默认 860）")
    client.add_argument(
        "--engine",
        choices=("auto", "pywebview", "edge", "browser"),
        default="auto",
        help="WebView 内核：auto（默认）、pywebview、edge（Edge/Chrome 应用窗口）、browser",
    )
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

    bg = "#0b1718"
    panel = "#112829"
    line = "#2b4c4b"
    ink = "#e9f2ea"
    muted = "#93b3ab"
    amber = "#f2b84b"
    mint = "#6fd3b0"
    chosen: dict[str, str | None] = {"role": None}

    root.title("ClapGame")
    root.configure(bg=bg)
    configure_tk_high_dpi(root, 620, 430, 560, 400)

    tk.Label(
        root,
        text="ClapGame",
        bg=bg,
        fg=ink,
        font=("Microsoft YaHei UI", 30, "bold"),
    ).pack(pady=(34, 2))
    tk.Label(
        root,
        text="统一桌面程序 · 请选择本程序作为服务端还是客户端",
        bg=bg,
        fg=muted,
        font=("Microsoft YaHei UI", 11),
    ).pack(pady=(0, 20))

    cards = tk.Frame(root, bg=bg)
    cards.pack(fill="both", expand=True, padx=26, pady=(0, 16))

    def make_card(column: int, title: str, description: str, button_text: str, color: str, action) -> None:
        card = tk.Frame(cards, bg=panel, highlightbackground=line, highlightthickness=1)
        card.grid(row=0, column=column, sticky="nsew", padx=7)
        cards.grid_columnconfigure(column, weight=1, uniform="card")
        tk.Label(
            card,
            text=title,
            bg=panel,
            fg=ink,
            font=("Microsoft YaHei UI", 16, "bold"),
        ).pack(pady=(20, 6))
        tk.Label(
            card,
            text=description,
            bg=panel,
            fg=muted,
            font=("Microsoft YaHei UI", 10),
            justify="center",
            wraplength=235,
        ).pack(padx=14, pady=(0, 16))
        tk.Button(
            card,
            text=button_text,
            command=action,
            bg=color,
            fg="#0b201b",
            activebackground=color,
            activeforeground="#0b201b",
            relief="flat",
            padx=20,
            pady=8,
            font=("Microsoft YaHei UI", 11, "bold"),
            cursor="hand2",
        ).pack(pady=(0, 20))

    def choose_server() -> None:
        chosen["role"] = "server"
        root.destroy()

    def choose_client() -> None:
        chosen["role"] = "client"
        root.destroy()

    make_card(
        0,
        "服务端",
        "设置人数、端口、初始资源与插件；\n原有服务端日志输出在窗口的\n多行文本控件中。",
        "启动服务端",
        mint,
        choose_server,
    )
    make_card(
        1,
        "客户端",
        "打开 WebView 桌面客户端窗口，\n连接服务端进行多人回合制对战。\n可多开多个客户端。",
        "启动客户端",
        amber,
        choose_client,
    )
    tk.Label(
        root,
        text="也可以用命令行指定角色：ClapGame.exe server ... / ClapGame.exe client ...",
        bg=bg,
        fg=muted,
        font=("Microsoft YaHei UI", 9),
    ).pack(pady=(0, 14))

    root.protocol("WM_DELETE_WINDOW", root.destroy)
    root.mainloop()

    role = chosen["role"]
    if role == "server":
        from clapgame.online.server_gui import run_server_gui

        return run_server_gui({})
    if role == "client":
        from clapgame.online.client_desktop import main as client_desktop_main

        return client_desktop_main([])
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
                "title": "ClapGame 服务端",
            }
        )

    if args.command == "client":
        from clapgame.online.client_desktop import main as client_desktop_main

        forwarded = [
            "--web-host",
            args.web_host,
            "--web-port",
            str(args.web_port),
            "--server-host",
            args.server_host,
            "--server-port",
            str(args.server_port),
            "--name",
            args.name,
            "--title",
            args.title,
            "--width",
            str(args.width),
            "--height",
            str(args.height),
            "--engine",
            args.engine,
        ]
        return client_desktop_main(forwarded)

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
