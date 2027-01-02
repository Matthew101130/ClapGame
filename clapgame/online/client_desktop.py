"""ClapGame 在线客户端桌面 WebView 启动器。

启动本地客户端 Web 服务（ClientWebServer），然后把页面装进桌面 WebView 窗口：

1. 若安装了 pywebview（推荐在 clapgame 环境中 ``pip install pywebview``），
   优先使用 pywebview 创建原生 WebView 窗口（Windows 使用 Edge WebView2）；
2. 否则在 Windows 上回退到系统自带的 Microsoft Edge / Chrome 的 ``--app`` 应用窗口模式；
3. 如果两者都不可用，则回退到系统默认浏览器。

启动示例::

    python -m clapgame.online.client_desktop
    python -m clapgame.online.client_desktop --name Alice --server-port 11451
    python -m clapgame.online.client_desktop --engine edge

默认 Web 端口为 0（自动选择空闲端口），因此可同时启动多个桌面客户端窗口。
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import webbrowser
from contextlib import nullcontext
from urllib.parse import urlsplit
from pathlib import Path
from typing import Any

from .client_web import ClientWebServer
from .protocol import DEFAULT_HOST, DEFAULT_PORT

DEFAULT_TITLE = "ClapGame · 水墨牌桌"
DEFAULT_WIDTH = 1280
DEFAULT_HEIGHT = 860


# ----------------------------------------------------------------------
# 浏览器/WebView 发现
# ----------------------------------------------------------------------
def _candidate_browser_paths() -> list[Path]:
    system = platform.system()
    paths: list[Path] = []
    if system == "Windows":
        program_files = [
            os.environ.get("PROGRAMFILES"),
            os.environ.get("PROGRAMFILES(X86)"),
            os.environ.get("LOCALAPPDATA"),
        ]
        for base in program_files:
            if not base:
                continue
            root = Path(base)
            paths.extend(
                [
                    root / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                    root / "Google" / "Chrome" / "Application" / "chrome.exe",
                    root / "Chromium" / "Application" / "chrome.exe",
                ]
            )
    elif system == "Darwin":
        paths.extend(
            [
                Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
                Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
                Path("/Applications/Chromium.app/Contents/MacOS/Chromium"),
            ]
        )
    return paths


def find_chromium_browser() -> str | None:
    """查找可用的 Edge / Chrome / Chromium 可执行文件路径。"""

    for candidate in _candidate_browser_paths():
        if candidate.is_file():
            return str(candidate)
    for command in (
        "msedge",
        "microsoft-edge",
        "microsoft-edge-stable",
        "google-chrome",
        "google-chrome-stable",
        "chrome",
        "chromium",
        "chromium-browser",
    ):
        found = shutil.which(command)
        if found:
            return found
    return None


# ----------------------------------------------------------------------
# 三种打开方式
# ----------------------------------------------------------------------
def _open_with_pywebview(
    url: str, title: str, width: int, height: int
) -> None:
    import webview  # type: ignore[import-not-found]

    webview.create_window(
        title,
        url,
        width=width,
        height=height,
        min_size=(960, 640),
    )
    webview.start()


def _open_with_chromium_app(
    url: str, browser_path: str, width: int, height: int
) -> None:
    profile_dir = tempfile.mkdtemp(prefix="clapgame-webview-")
    args = [
        browser_path,
        f"--app={url}",
        f"--user-data-dir={profile_dir}",
        f"--window-size={width},{height}",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    print(f"[WebView] 使用 Edge/Chromium 应用窗口模式打开：{browser_path}")
    # 打包为 --windowed exe 时 sys.stdout/sys.stderr 为 None，直接 Popen 继承
    # 无效标准句柄可能抛 OSError（WinError 6）；显式重定向到 DEVNULL。
    process = subprocess.Popen(
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )
    try:
        started_at = time.time()
        return_code = process.wait()
        # 启动瞬间异常退出才视为失败；窗口正常关闭后的非零退出码不再回退。
        if return_code != 0 and time.time() - started_at < 5.0:
            raise RuntimeError(f"Edge/Chrome 进程退出码 {return_code}")
    except KeyboardInterrupt:
        try:
            process.terminate()
            process.wait(timeout=3)
        except Exception:
            try:
                process.kill()
            except Exception:
                pass
        raise
    finally:
        shutil.rmtree(profile_dir, ignore_errors=True)


def wait_for_webpage_idle(app: Any, idle_seconds: float = 4.0) -> None:
    """Edge/Chrome 的 --app 进程可能提前返回；等待本地页面停止轮询后再关闭服务。

    如果页面仍在轮询 /api/state，就保持本地 HTTP 服务存活；窗口关闭后页面不再
    请求，等待 idle_seconds 秒空闲后返回，从而安全地退出客户端进程。
    """

    while True:
        time.sleep(0.25)
        last = getattr(app, "last_request_time", None)
        if last is None:
            return
        if time.time() - last >= idle_seconds:
            return


def open_client_window(
    url: str,
    *,
    title: str = DEFAULT_TITLE,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    engine: str = "auto",
) -> str:
    """把客户端 URL 装进 WebView 窗口并阻塞到窗口关闭。

    返回实际使用的模式：``pywebview``、``edge-app`` 或 ``browser``。
    """

    # client_web --webview 传入代理根地址。仅在桌面打开时选择牌桌，
    # 不改变浏览器访问根地址时的页面，也不覆盖显式指定的子路径。
    parts = urlsplit(url)
    if parts.path in ("", "/"):
        url = parts._replace(path="/arena").geturl()
    errors: list[str] = []
    if engine in ("auto", "pywebview"):
        try:
            _open_with_pywebview(url, title, width, height)
            return "pywebview"
        except ImportError:
            message = "未安装 pywebview"
            if engine == "pywebview":
                raise RuntimeError(
                    "未安装 pywebview；可执行 pip install pywebview 后重试"
                ) from None
            errors.append(message)
        except Exception as exc:
            if engine == "pywebview":
                raise RuntimeError(f"pywebview 启动失败：{exc}") from exc
            errors.append(f"pywebview 启动失败：{exc}")

    if engine in ("auto", "edge"):
        browser_path = find_chromium_browser()
        if browser_path:
            try:
                _open_with_chromium_app(url, browser_path, width, height)
                return "edge-app"
            except Exception as exc:
                if engine == "edge":
                    raise RuntimeError(f"Edge/Chrome 应用窗口启动失败：{exc}") from exc
                errors.append(f"Edge/Chrome 启动失败：{exc}")
        else:
            message = "未找到 Edge / Chrome / Chromium"
            if engine == "edge":
                raise RuntimeError(message)
            errors.append(message)

    if engine in ("auto", "browser"):
        print("[WebView] 未找到可用的 WebView 内核，回退到系统默认浏览器。")
        opened = webbrowser.open(url)
        if not opened:
            raise RuntimeError("无法打开系统默认浏览器")
        print("[WebView] 已用默认浏览器打开客户端；关闭窗口后可在此按 Ctrl+C 退出。")
        try:
            while True:
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        return "browser"

    detail = "；".join(errors) if errors else "未知原因"
    raise RuntimeError(f"无法启动 WebView：{detail}")


# ----------------------------------------------------------------------
# 命令行入口
# ----------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="ClapGame 多人在线客户端（桌面 WebView 窗口版）"
    )
    add_client_arguments(parser)
    return parser


def add_client_arguments(parser: argparse.ArgumentParser) -> None:
    """供统一启动器和独立客户端共用。"""
    parser.add_argument("--practice", action="store_true", help="自动加入四人本地试玩局")
    parser.add_argument(
        "--web-host", default="127.0.0.1", help="本地客户端 Web 服务监听地址（默认 127.0.0.1）"
    )
    parser.add_argument(
        "--web-port",
        type=int,
        default=0,
        help="本地客户端 Web 服务端口（默认 0：自动选择空闲端口，便于多开）",
    )
    parser.add_argument(
        "--server-host", default=DEFAULT_HOST, help=f"预填的游戏服务端地址（默认 {DEFAULT_HOST}）"
    )
    parser.add_argument(
        "--server-port",
        type=int,
        default=DEFAULT_PORT,
        help=f"预填的游戏服务端端口（默认 {DEFAULT_PORT}）",
    )
    parser.add_argument("--name", default="", help="预填的玩家名称（可选，留空由服务端自动分配）")
    parser.add_argument("--title", default=DEFAULT_TITLE, help="WebView 窗口标题")
    parser.add_argument("--width", type=int, default=DEFAULT_WIDTH, help="窗口宽度（默认 1280）")
    parser.add_argument("--height", type=int, default=DEFAULT_HEIGHT, help="窗口高度（默认 860）")
    parser.add_argument(
        "--engine",
        choices=("auto", "pywebview", "edge", "browser"),
        default="auto",
        help="WebView 内核：auto（默认，优先 pywebview，其次 Edge/Chrome 应用窗口）、pywebview、edge、browser",
    )


def _report_error(message: str) -> None:
    """输出错误；打包为无控制台 exe 时额外弹出 Windows 消息框。"""

    try:
        print(message, file=sys.stderr)
    except Exception:
        pass
    if platform.system() == "Windows" and getattr(sys, "frozen", False):
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, message, "ClapGame 客户端", 0x10)
        except Exception:
            pass


def main(argv: list[str] | None = None) -> int:
    return run_client(build_parser().parse_args(argv))


def run_client(args: argparse.Namespace) -> int:
    from .dpi import enable_windows_dpi_awareness

    enable_windows_dpi_awareness()
    app = ClientWebServer(
        host=args.web_host,
        port=args.web_port,
        default_server_host=args.server_host,
        default_server_port=args.server_port,
        default_name=args.name,
    )
    try:
        app.start()
    except OSError as exc:
        _report_error(f"[错误] 无法启动本地客户端 Web 服务（端口可能被占用）：{exc}")
        return 1
    url = f"http://{args.web_host}:{app.port}/arena"
    try:
        context = nullcontext()
        if args.practice:
            from .arena import practice_table

            context = practice_table(app)
        with context:
            print(f"[WebView] 本地客户端页面：{url}")
            mode = open_client_window(
                url, title=args.title, width=args.width, height=args.height, engine=args.engine,
            )
            if mode == "edge-app":
                wait_for_webpage_idle(app)
    except KeyboardInterrupt:
        try:
            print("\n[WebView] 已关闭。")
        except Exception:
            pass
    except RuntimeError as exc:
        _report_error(f"[错误] {exc}")
        return 1
    except Exception as exc:  # pragma: no cover - 无控制台 exe 的兜底提示
        _report_error(f"[错误] 客户端启动失败：{exc}")
        return 1
    finally:
        app.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
