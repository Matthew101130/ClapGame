"""服务端 Web 图形化控制台（纯标准库 HTTP 服务）。

在游戏服务端旁边启动一个只读为主的管理页面，默认地址 http://127.0.0.1:11452/：

- GET /                 服务端控制台页面
- GET /api/status       服务端状态快照（阶段、玩家、插件、当前游戏状态）
- GET /api/logs         服务端最近日志
- POST /api/shutdown    关闭游戏服务端（可选）

页面由服务端命令行入口自动启动；若端口被占用只会记录警告，不影响游戏端口。
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections import deque
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .server import OnlineGameServer

logger = logging.getLogger("clapgame.online.server_web")
STATIC_DIR = Path(__file__).resolve().parent / "static"
SERVER_PAGE_FILE = STATIC_DIR / "server_dashboard.html"


class _LogBufferHandler(logging.Handler):
    """把服务端日志收集到环形缓冲区，供 Web 控制台展示。"""

    def __init__(self, records: deque[str], lock: threading.Lock) -> None:
        super().__init__()
        self.records = records
        # 不能命名为 self.lock：那会覆盖 logging.Handler 自身的可重入锁，
        # 导致 Handler.handle 加锁后 emit 再次加锁而死锁。
        self._records_lock = lock
        self.setFormatter(
            logging.Formatter("%(asctime)s  %(levelname)-7s  %(message)s", "%H:%M:%S")
        )

    def emit(self, record: logging.LogRecord) -> None:
        try:
            text = self.format(record)
        except Exception:  # pragma: no cover - 防御性兜底
            return
        with self._records_lock:
            self.records.append(text)


class _ThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class _DashboardHandler(BaseHTTPRequestHandler):
    server_version = "ClapGameDashboard/1.0"

    @property
    def dashboard(self) -> "ServerDashboard":
        return self.server.dashboard  # type: ignore[attr-defined]

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return None

    def _send_json(self, status: HTTPStatus, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self) -> None:
        try:
            body = SERVER_PAGE_FILE.read_bytes()
        except OSError:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": "找不到服务端控制台页面 server_dashboard.html"},
            )
            return
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send_html()
        elif path == "/api/status":
            try:
                status = self.dashboard.status_snapshot()
            except Exception as exc:
                self._send_json(
                    HTTPStatus.SERVICE_UNAVAILABLE,
                    {"error": f"服务端状态不可用：{exc}", "closed": True},
                )
                return
            self._send_json(HTTPStatus.OK, status)
        elif path == "/api/logs":
            self._send_json(HTTPStatus.OK, {"logs": self.dashboard.get_logs()})
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"未知路径: {path}"})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/shutdown":
            self.dashboard.request_shutdown()
            self._send_json(
                HTTPStatus.OK,
                {"ok": True, "message": "已发送关闭指令，服务端正在关闭"},
            )
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"未知路径: {path}"})


class ServerDashboard:
    """游戏服务端的 Web 控制台。"""

    def __init__(
        self,
        game_server: OnlineGameServer,
        host: str = "127.0.0.1",
        port: int = 11452,
    ) -> None:
        self.game_server = game_server
        self.host = host
        self.port = port
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._log_handler: _LogBufferHandler | None = None
        self._log_records: deque[str] = deque(maxlen=400)
        self._log_lock = threading.Lock()

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------
    def start(self) -> None:
        """启动 Web 控制台（阻塞直到端口绑定完成；port=0 时自动分配）。"""

        server_logger = logging.getLogger("clapgame.online.server")
        previous_level = server_logger.level
        if server_logger.level == logging.NOTSET or server_logger.level > logging.INFO:
            server_logger.setLevel(logging.INFO)
        self._log_handler = _LogBufferHandler(self._log_records, self._log_lock)
        server_logger.addHandler(self._log_handler)
        try:
            self._httpd = _ThreadingHTTPServer(
                (self.host, self.port), _DashboardHandler
            )
            # 供 handler 通过 self.server.dashboard 访问。
            self._httpd.dashboard = self  # type: ignore[attr-defined]
            self.port = self._httpd.server_address[1]
            self._thread = threading.Thread(
                target=self._httpd.serve_forever,
                name="clapgame-online-dashboard",
                daemon=True,
            )
            self._thread.start()
        except Exception:
            server_logger.removeHandler(self._log_handler)
            self._log_handler = None
            server_logger.setLevel(previous_level)
            raise
        logger.info("服务端 Web 控制台已启动：http://%s:%d/", self.host, self.port)

    def stop(self) -> None:
        """关闭 Web 控制台，释放端口与日志处理器。"""

        if self._httpd is not None:
            try:
                self._httpd.shutdown()
            except Exception:
                pass
            try:
                self._httpd.server_close()
            except Exception:
                pass
            self._httpd = None
        if self._thread is not None:
            try:
                self._thread.join(timeout=1.0)
            except Exception:
                pass
            self._thread = None
        if self._log_handler is not None:
            logging.getLogger("clapgame.online.server").removeHandler(self._log_handler)
            self._log_handler = None
        logger.info("服务端 Web 控制台已停止")

    # ------------------------------------------------------------------
    # 数据接口
    # ------------------------------------------------------------------
    def status_snapshot(self) -> dict[str, Any]:
        """在游戏服务端的事件循环线程中安全读取状态快照。"""

        loop = self.game_server.loop
        if loop is None or loop.is_closed() or not loop.is_running():
            raise RuntimeError("游戏服务端事件循环不可用")
        future = asyncio.run_coroutine_threadsafe(
            self.game_server.snapshot(), loop
        )
        return future.result(timeout=2.0)

    def get_logs(self) -> list[str]:
        with self._log_lock:
            return list(self._log_records)

    def request_shutdown(self) -> None:
        """请求关闭游戏服务端（在线程安全的方式下调度到事件循环）。"""

        loop = self.game_server.loop
        if loop is None or loop.is_closed() or not loop.is_running():
            return
        asyncio.run_coroutine_threadsafe(
            self.game_server.shutdown("通过 Web 控制台关闭服务端"), loop
        )
