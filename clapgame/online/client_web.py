"""客户端 Web 图形化界面（浏览器 + 本地 Python 代理）。

浏览器不能直接建立游戏所需的原始 TCP 连接，因此本进程充当“图形化客户端”：
它通过 TCP + JSON Lines 连接游戏服务端，同时在本地启动一个 HTTP 服务供浏览器访问。
每个进程代表一名玩家（一个在线连接），需要多名玩家时启动多个进程并使用不同
的 ``--web-port``。

启动示例::

    python -m clapgame.online.client_web
    python -m clapgame.online.client_web --web-port 11454 --name Bob
    python -m clapgame.online.client_web --server-port 11451

默认浏览器访问地址：http://127.0.0.1:11453/
"""

from __future__ import annotations

import argparse
import copy
import json
import logging
import socket
import threading
import time
from collections import deque
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .protocol import DEFAULT_HOST, DEFAULT_PORT
from .serialize import parse_action_params

logger = logging.getLogger("clapgame.online.client_web")
STATIC_DIR = Path(__file__).resolve().parent / "static"
CLIENT_PAGE_FILE = STATIC_DIR / "client_web.html"
ARENA_FILES = {
    "/arena": ("index.html", "text/html"),
    "/arena/": ("index.html", "text/html"),
    "/arena/arena.css": ("arena.css", "text/css"),
    "/arena/arena.js": ("arena.js", "text/javascript"),
    "/arena/ink.js": ("ink.js", "text/javascript"),
}
DEFAULT_WEB_PORT = 11453
ROUND_RESULT_DISPLAY_SECONDS = 60.0


class WebGameBridge:
    """浏览器界面与游戏服务端之间的同步 TCP 客户端桥接器。"""

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        name: str | None = None,
        connect_timeout: float = 5.0,
    ) -> None:
        self.host = host
        self.port = port
        self.name = name or ""
        self.connect_timeout = connect_timeout

        self.sock: socket.socket | None = None
        self._reader_file: Any = None
        self._writer_file: Any = None
        self._write_lock = threading.Lock()
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._first_event = threading.Event()
        self._reader_thread: threading.Thread | None = None

        self.connected = False
        self.server_closed = False
        self.player_id: str | None = None
        self.max_players: int | None = None
        self.players: list[str] = []
        self.phase = "idle"
        self.ready_sent = False
        self.ready_players: list[str] = []
        self.waiting_players: list[str] = []
        self.plugins: list[dict[str, Any]] = []
        self.state: dict[str, Any] | None = None
        self.last_result: dict[str, Any] | None = None
        self.match_history: list[dict[str, Any]] = []
        self.last_match: dict[str, Any] | None = None
        self.result_acknowledged = True
        self.round_result: dict[str, Any] | None = None
        self.round_result_acknowledged = True
        self.round_result_deadline: float | None = None
        self.match_number: int | None = None
        self.action_submitted = False
        self.action_confirmed = False
        self.error: str | None = None
        self.error_code: str | None = None
        self.error_fatal = False
        self.events: deque[dict[str, str]] = deque(maxlen=200)
        self._fatal_error: str | None = None
        self._welcome_received = False
        self.buff_question: dict[str, Any] | None = None

    # ------------------------------------------------------------------
    # 连接管理
    # ------------------------------------------------------------------
    def connect(self) -> None:
        """建立 TCP 连接并发送 hello；等待 welcome 或致命错误。"""

        self._stop.clear()
        self._first_event.clear()
        self._fatal_error = None
        self._welcome_received = False
        try:
            self.sock = socket.create_connection(
                (self.host, self.port), timeout=self.connect_timeout
            )
            self.sock.settimeout(None)
            self._reader_file = self.sock.makefile("r", encoding="utf-8", newline="\n")
            self._writer_file = self.sock.makefile("w", encoding="utf-8", newline="\n")
            with self._lock:
                self.connected = True
                self.phase = "lobby"
                self._add_event_locked(f"正在连接 {self.host}:{self.port}……")
            self._send({"type": "hello", "name": self.name})
            self._reader_thread = threading.Thread(
                target=self._reader_loop, name="clapgame-online-web-bridge", daemon=True
            )
            self._reader_thread.start()
        except OSError:
            self._close_socket()
            raise

        if not self._first_event.wait(timeout=3.5):
            self._close_socket()
            with self._lock:
                self.connected = False
                self.phase = "idle"
            raise TimeoutError("等待服务端 welcome 超时")
        if self._fatal_error:
            message = self._fatal_error
            self._close_socket()
            with self._lock:
                self.connected = False
                self.phase = "idle"
            raise ConnectionError(message)
        if not self._welcome_received:
            self._close_socket()
            with self._lock:
                self.connected = False
                self.phase = "idle"
            raise ConnectionError("服务端关闭了连接")

    def disconnect(self) -> None:
        """主动断开与服务端的连接。"""

        self._stop.set()
        with self._lock:
            was_connected = self.connected
            self.connected = False
            self.action_submitted = False
            self.action_confirmed = False
            if self.phase not in ("finished", "closed", "idle"):
                self.phase = "closed"
            if was_connected:
                self._add_event_locked("已断开与服务端的连接")
        # 先关闭 socket 唤醒阻塞中的读线程，再由读线程结束/主线程收尾关闭文件。
        self._shutdown_socket()
        thread = self._reader_thread
        if (
            thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(timeout=1.0)
        self._close_files()
        self._reader_thread = None

    def _shutdown_socket(self) -> None:
        sock = self.sock
        self.sock = None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass

    def _close_files(self) -> None:
        for file_obj in (self._reader_file, self._writer_file):
            try:
                if file_obj is not None:
                    file_obj.close()
            except Exception:
                pass
        self._reader_file = None
        self._writer_file = None

    def _close_socket(self) -> None:
        self._shutdown_socket()
        self._close_files()

    def _send(self, payload: dict[str, Any]) -> None:
        if self._writer_file is None:
            raise ConnectionError("尚未连接服务端")
        data = json.dumps(payload, ensure_ascii=False) + "\n"
        with self._write_lock:
            self._writer_file.write(data)
            self._writer_file.flush()

    def _add_event_locked(self, text: str, kind: str = "info") -> None:
        self.events.append(
            {"time": time.strftime("%H:%M:%S"), "text": text, "kind": kind}
        )

    # ------------------------------------------------------------------
    # 后台接收消息
    # ------------------------------------------------------------------
    def _reader_loop(self) -> None:
        try:
            reader_file = self._reader_file
            if reader_file is None:
                return
            for line in reader_file:
                if self._stop.is_set():
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    with self._lock:
                        self._add_event_locked("收到无法解析的服务端消息", "warn")
                    continue
                if not isinstance(message, dict):
                    continue
                self._handle_message(message)
                if self._stop.is_set():
                    break
        except (OSError, ValueError):
            pass
        finally:
            if not self._stop.is_set():
                with self._lock:
                    self.connected = False
                    self.server_closed = True
                    if self.phase not in ("finished", "closed"):
                        self.phase = "closed"
                    self.action_submitted = False
                    self.action_confirmed = False
                    if not self._welcome_received and not self._fatal_error:
                        self._fatal_error = "服务端关闭了连接"
                    if self.phase == "closed" and not self.error:
                        self.error = "服务端已关闭连接"
                        self.error_code = "CONNECTION_CLOSED"
                        self.error_fatal = True
                    self._add_event_locked("服务端已关闭连接", "warn")
                self._first_event.set()
                self._shutdown_socket()
                self._close_files()

    def _handle_message(self, message: dict[str, Any]) -> None:
        message_type = message.get("type")
        with self._lock:
            if message_type == "welcome":
                self.player_id = message.get("player_id")
                self.max_players = message.get("max_players")
                self.players = list(message.get("players", []))
                self.phase = "lobby"
                self.connected = True
                self._welcome_received = True
                self._add_event_locked(
                    f"连接成功，你的玩家 ID：{self.player_id}"
                    f"（{len(self.players)}/{self.max_players}）",
                    "good",
                )
                self._first_event.set()
            elif message_type == "player_joined":
                self.players = list(message.get("players", []))
                self.max_players = message.get("max_players", self.max_players)
                self._add_event_locked(
                    f"玩家 {message.get('player_id')} 加入大厅"
                    f"（{len(self.players)}/{self.max_players}）",
                    "info",
                )
            elif message_type == "player_left":
                self.players = list(message.get("players", []))
                self.ready_players = list(message.get("ready_players", []))
                self.waiting_players = list(message.get("waiting_players", []))
                if "state" in message:
                    self.state = message["state"]
                self._add_event_locked(f"{message['player_id']}退出游戏", "player_left")
                self.events[-1]["id"] = str(time.monotonic_ns())
            elif message_type == "plugins":
                self.plugins = list(message.get("plugins", []))
                if self.plugins:
                    names = "、".join(
                        str(item.get("name")) for item in self.plugins
                    )
                    self._add_event_locked(f"本局插件（服务端下发）：{names}", "info")
                else:
                    self._add_event_locked("本局未启用插件", "info")
            elif message_type == "lobby_full":
                self.players = list(message.get("players", []))
                self.max_players = message.get("max_players", self.max_players)
                if message.get("match_number"):
                    self.match_number = message.get("match_number")
                if message.get("plugins") is not None:
                    self.plugins = list(message.get("plugins", []))
                self.phase = "ready"
                self.ready_players = list(message.get("ready_players", []))
                self.waiting_players = list(message.get("waiting_players", []))
                self.ready_sent = self.player_id in self.ready_players
                self.state = message.get("state", self.state)
                self._add_event_locked("进入准备阶段", "good")
            elif message_type == "player_ready":
                self.ready_players = list(message.get("ready_players", []))
                self.waiting_players = list(message.get("waiting_players", []))
                if self.player_id in self.ready_players:
                    self.ready_sent = True
                if message.get("player_id") == self.player_id:
                    self._add_event_locked("你已准备", "good")
                else:
                    self._add_event_locked(
                        f"玩家 {message.get('player_id')} 已准备", "info"
                    )
            elif message_type == "game_start":
                self.state = message.get("state")
                self.buff_question = None
                if isinstance(self.state, dict) and self.state.get("plugins"):
                    self.plugins = list(self.state["plugins"])
                if message.get("match_number"):
                    self.match_number = message.get("match_number")
                state_turn = self.state.get("turn") if isinstance(self.state, dict) else None
                # 第 0 回合是特殊时间状态，不出招；收到 turn_start 后才进入第 1 回合。
                self.phase = "time_zero" if state_turn == 0 else "playing"
                self.ready_sent = True
                self.action_submitted = False
                self.action_confirmed = False
                self.last_result = None
                self.match_history = []
                self.last_match = None
                self.result_acknowledged = True
                self.round_result = None
                self.round_result_acknowledged = True
                self.round_result_deadline = None
                self.error = None
                self.error_code = None
                self._add_event_locked(
                    "所有玩家已准备，游戏开始（第 0 回合 · 特殊时间状态）", "good"
                )
            elif message_type == "turn_start":
                self.state = message.get("state")
                if isinstance(self.state, dict) and self.state.get("plugins"):
                    self.plugins = list(self.state["plugins"])
                if message.get("match_number"):
                    self.match_number = message.get("match_number")
                self.phase = "playing"
                self.action_submitted = False
                self.action_confirmed = False
                self.error = None
                self.error_code = None
                self._add_event_locked(
                    f"第 {message.get('turn', '?')} 回合开始，请出招", "good"
                )
            elif message_type == "action_accepted":
                self.action_submitted = True
                self.action_confirmed = True
                action = message.get("action") or {}
                self._add_event_locked(
                    f"出招已接受：{action.get('name') or '未知技能'}",
                    "good",
                )
            elif message_type == "buff_update":
                self.state = message.get("state")
                if isinstance(self.state, dict) and self.state.get("plugins"):
                    self.plugins = list(self.state["plugins"])
                if message.get("selection_active"):
                    self.phase = "time_zero"
                self._add_event_locked(
                    str(message.get("message") or "buff 选择已更新"), "info"
                )
            elif message_type == "buff_question":
                question = dict(message.get("question") or {})
                question["expires_at"] = message.get("expires_at") or (
                    time.time() + float(message.get("timeout", 15.0))
                )
                self.buff_question = question
            elif message_type == "buff_question_result":
                self.buff_question = None
                self._add_event_locked(
                    "buff 询问已结束："
                    + ("已发动" if message.get("use") else "已放弃/超时"),
                    "info",
                )
            elif message_type == "turn_progress":
                # 不向界面暴露任何玩家的提交状态；仅兼容旧服务端消息。
                pass
            elif message_type == "turn_result":
                previous_players = (self.state or {}).get("players", [])
                self.state = message.get("state")
                self.buff_question = None
                self.last_result = {
                    "turn": message.get("turn"),
                    "result": message.get("result") or {},
                    "winner": message.get("winner"),
                    "game_over": bool(message.get("game_over")),
                    "message": message.get("message", ""),
                }
                # 每回合结算后先展示“本回合结算结果”界面：可点击继续，或 60 秒后自动继续。
                self.round_result = {
                    "before_players": previous_players,
                    "turn": message.get("turn"),
                    "match_number": message.get("match_number", self.match_number),
                    "result": copy.deepcopy(message.get("result") or {}),
                    "winner": message.get("winner"),
                    "game_over": bool(message.get("game_over")),
                    "message": message.get("message", ""),
                    "state": copy.deepcopy(self.state),
                }
                self.round_result_acknowledged = False
                self.round_result_deadline = time.time() + ROUND_RESULT_DISPLAY_SECONDS
                self.action_submitted = False
                self.action_confirmed = False
                self.error = None
                self.error_code = None
                self.error_fatal = False
                game_over = bool(message.get("game_over"))
                self.phase = "finished" if game_over else "playing"
                result = self.last_result["result"]
                deaths = result.get("deaths") or []
                text = f"第 {self.last_result['turn']} 回合结算完成"
                if deaths:
                    text += f"，死亡：{', '.join(deaths)}"
                if game_over:
                    winner = message.get("winner")
                    text += f"；游戏结束，胜者：{winner}" if winner else "；游戏结束，无胜者"
                self._add_event_locked(text, "warn" if deaths else "good")
                self.match_history.append(
                    {
                        "turn": message.get("turn"),
                        "result": copy.deepcopy(message.get("result") or {}),
                        "winner": message.get("winner"),
                        "game_over": game_over,
                    }
                )
                if game_over:
                    self.last_match = {
                        "match_number": message.get("match_number", self.match_number),
                        "winner": message.get("winner"),
                        "rounds": copy.deepcopy(self.match_history),
                        "final_state": copy.deepcopy(self.state),
                    }
                    self.result_acknowledged = False
            elif message_type == "rematch":
                self.state = message.get("state")
                self.buff_question = None
                if isinstance(self.state, dict) and self.state.get("plugins"):
                    self.plugins = list(self.state["plugins"])
                if message.get("plugins") is not None:
                    self.plugins = list(message.get("plugins", []))
                if message.get("match_number"):
                    self.match_number = message.get("match_number")
                if message.get("max_players"):
                    self.max_players = message.get("max_players")
                self.phase = "ready"
                self.ready_sent = False
                self.ready_players = list(message.get("ready_players", []))
                self.waiting_players = list(message.get("waiting_players", []))
                self.players = self.ready_players + self.waiting_players
                self.action_submitted = False
                self.action_confirmed = False
                self.error = None
                self.error_code = None
                self.error_fatal = False
                self._add_event_locked(
                    f"本局结束，进入第 {message.get('match_number', '?')} 局准备阶段，请重新准备",
                    "good",
                )
            elif message_type == "game_aborted":
                self.phase = "closed"
                self.error = str(message.get("message") or "游戏中止")
                self.error_code = str(message.get("code") or "GAME_ABORTED")
                self.error_fatal = True
                self.action_submitted = False
                self.action_confirmed = False
                self._add_event_locked(self.error, "error")
            elif message_type == "server_shutdown":
                self.server_closed = True
                text = str(message.get("message") or "服务端已关闭")
                if self.phase != "finished":
                    self.phase = "closed"
                    self.error = text
                    self.error_code = "SERVER_SHUTDOWN"
                    self.error_fatal = True
                self.action_submitted = False
                self.action_confirmed = False
                self._add_event_locked(f"服务端：{text}", "warn")
            elif message_type == "error":
                code = str(message.get("code") or "ERROR")
                text = str(message.get("message") or "未知错误")
                fatal = bool(message.get("fatal"))
                self.error = text
                self.error_code = code
                self.error_fatal = fatal
                if self.action_submitted and not self.action_confirmed and not fatal:
                    self.action_submitted = False
                    self.action_confirmed = False
                self._add_event_locked(f"{code}：{text}", "error")
                if fatal:
                    self.phase = "closed"
                    self.connected = False
                    self.server_closed = True
                    if not self._welcome_received:
                        self._fatal_error = text
                    self._first_event.set()
            elif message_type == "pong":
                pass
            else:
                self._add_event_locked(
                    f"收到未知消息类型：{message_type!r}", "warn"
                )

    # ------------------------------------------------------------------
    # 玩家操作
    # ------------------------------------------------------------------
    def send_ready(self) -> None:
        with self._lock:
            if not self.connected:
                raise ConnectionError("尚未连接服务端")
            if self.phase not in ("lobby", "ready"):
                raise ValueError("当前阶段不能发送准备")
            if self.round_result is not None and not self.round_result_acknowledged:
                raise ValueError("请先查看本回合结算结果并点击“继续”")
            if self.last_match is not None and not self.result_acknowledged:
                raise ValueError("请先查看本局总结果并点击“继续”")
            if self.ready_sent:
                return
            self.error = None
            self.error_code = None
            self._add_event_locked("发送准备", "info")
        try:
            self._send({"type": "ready"})
        except (OSError, ConnectionError) as exc:
            with self._lock:
                self._add_event_locked(f"发送准备失败：{exc}", "error")
            raise ConnectionError(str(exc)) from exc
        with self._lock:
            self.ready_sent = True

    def send_action(self, payload: dict[str, Any]) -> None:
        skill_id = payload.get("skill_id")
        if not isinstance(skill_id, str) or not skill_id:
            raise ValueError("请选择技能")
        targets = payload.get("targets", [])
        if targets is None:
            targets = []
        if not isinstance(targets, (list, tuple)) or not all(
            isinstance(target, str) for target in targets
        ):
            raise ValueError("targets 必须是玩家 ID 字符串列表")
        params = parse_action_params(payload)
        use_self_damage = payload.get("use_self_damage", False)
        if not isinstance(use_self_damage, bool):
            raise ValueError("use_self_damage 必须是布尔值")

        with self._lock:
            if not self.connected:
                raise ConnectionError("尚未连接服务端")
            if self.phase != "playing" or not self.state:
                raise ValueError("当前不在出招阶段")
            if self.round_result is not None and not self.round_result_acknowledged:
                raise ValueError("请先查看本回合结算结果并点击“继续”")
            if self.player_id not in self.state.get("alive_players", []):
                skill = next(
                    (
                        item
                        for item in self.state.get("skills", [])
                        if item.get("skill_id") == skill_id
                    ),
                    None,
                )
                if not skill or not skill.get("usable_when_dead"):
                    raise ValueError("你已经死亡，不能出招")
            if self.action_submitted:
                raise ValueError("本回合已经提交出招，请等待结算")
            self.error = None
            self.error_code = None
            self.action_submitted = True
            self.action_confirmed = False
        message = {
            "type": "action",
            "skill_id": skill_id,
            "targets": list(targets),
            "params": params,
            "use_self_damage": use_self_damage,
        }
        try:
            self._send(message)
        except (OSError, ConnectionError) as exc:
            with self._lock:
                self.action_submitted = False
                self.action_confirmed = False
                self._add_event_locked(f"发送出招失败：{exc}", "error")
            raise ConnectionError(str(exc)) from exc

    # ------------------------------------------------------------------
    # 状态快照
    # ------------------------------------------------------------------
    def send_buff_choose(self, buff_id: Any) -> None:
        if not isinstance(buff_id, str) or not buff_id:
            raise ValueError("buff_id 必须是非空字符串")
        with self._lock:
            if not self.connected:
                raise ConnectionError("尚未连接服务端")
            state = self.state or {}
            buff = state.get("buff") or {}
            if not buff.get("active"):
                raise ValueError("当前不在 buff 选择阶段")
            if buff.get("current_player") != self.player_id:
                raise ValueError("尚未轮到你选择 buff")
        self._send({"type": "buff_choose", "buff_id": buff_id})

    def send_buff_answer(self, payload: dict[str, Any]) -> None:
        with self._lock:
            if not self.connected:
                raise ConnectionError("尚未连接服务端")
            question = self.buff_question
            if not question:
                raise ValueError("当前没有待回答的 buff 询问")
            if question.get("player_id") != self.player_id:
                raise ValueError("该 buff 询问不属于你")
            question_id = payload.get("question_id") or question.get("id")
            use = payload.get("use", False)
            if not isinstance(use, bool):
                raise ValueError("use 必须是布尔值")
            message: dict[str, Any] = {
                "type": "buff_answer",
                "question_id": question_id,
                "use": use,
            }
            target = payload.get("target")
            if target is not None:
                message["target"] = target
        self._send(message)

    # ------------------------------------------------------------------
    # 状态快照
    # ------------------------------------------------------------------
    def continue_round_result(self) -> None:
        """关闭“本回合结算结果”界面，进入下一界面（下一回合 / 死亡提示 / 总结果）。"""

        with self._lock:
            if self.round_result is None:
                return
            self.round_result_acknowledged = True
            self.round_result_deadline = None
            self._add_event_locked("继续：关闭本回合结算结果界面", "info")

    def continue_after_result(self) -> None:
        """关闭总结果页面，进入下一局准备界面。"""

        with self._lock:
            if self.round_result is not None and not self.round_result_acknowledged:
                raise ValueError("请先查看本回合结算结果并点击“继续”")
            if self.last_match is None:
                return
            self.result_acknowledged = True
            self._add_event_locked("继续：进入下一局准备界面", "info")

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            show_round = bool(
                self.round_result is not None and not self.round_result_acknowledged
            )
            remaining = 0.0
            if show_round and self.round_result_deadline is not None:
                remaining = max(0.0, self.round_result_deadline - time.time())
            buff_question = copy.deepcopy(self.buff_question)
            if buff_question is not None:
                expires_at = buff_question.get("expires_at")
                buff_question["remaining"] = (
                    max(0.0, float(expires_at) - time.time())
                    if isinstance(expires_at, (int, float))
                    else 0.0
                )
            return {
                "connected": self.connected,
                "server_closed": self.server_closed,
                "player_id": self.player_id,
                "max_players": self.max_players,
                "players": list(self.players),
                "phase": self.phase,
                "match_number": self.match_number,
                "ready_sent": self.ready_sent,
                "ready_players": list(self.ready_players),
                "waiting_players": list(self.waiting_players),
                "plugins": copy.deepcopy(self.plugins),
                "state": copy.deepcopy(self.state),
                "buff_question": buff_question,
                "last_result": copy.deepcopy(self.last_result),
                "last_match": copy.deepcopy(self.last_match),
                "round_result": copy.deepcopy(self.round_result),
                "show_round_result_screen": show_round,
                "round_result_remaining": round(remaining, 2),
                "round_result_acknowledged": self.round_result_acknowledged,
                "show_result_screen": bool(
                    self.last_match is not None and not self.result_acknowledged
                ),
                "result_acknowledged": self.result_acknowledged,
                "action_submitted": self.action_submitted,
                "action_confirmed": self.action_confirmed,
                "error": self.error,
                "error_code": self.error_code,
                "error_fatal": self.error_fatal,
                "events": list(self.events),
                "server": {
                    "host": self.host,
                    "port": self.port,
                    "name": self.name,
                },
            }


class _ClientHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class _ClientWebHandler(BaseHTTPRequestHandler):
    server_version = "ClapGameWebClient/1.0"

    @property
    def app(self) -> "ClientWebServer":
        return self.server.app  # type: ignore[attr-defined]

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

    def _send_static(self, path: Path, content_type: str) -> None:
        try:
            body = path.read_bytes()
        except OSError:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": f"找不到客户端文件 {path.name}"},
            )
            return
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        if not raw:
            return {}
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return payload

    def do_GET(self) -> None:
        self.app.touch()
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send_static(CLIENT_PAGE_FILE, "text/html")
        elif path in ARENA_FILES:
            filename, mime = ARENA_FILES[path]
            self._send_static(STATIC_DIR / "arena" / filename, mime)
        elif path in ("/choice_filters.js", "/game_ui.js", "/game_ui.css"):
            self._send_static(STATIC_DIR / path[1:], "text/css" if path.endswith(".css") else "text/javascript")
        elif path == "/api/state":
            self._send_json(HTTPStatus.OK, self.app.snapshot())
        elif path == "/api/defaults":
            self._send_json(HTTPStatus.OK, self.app.defaults())
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"未知路径: {path}"})

    def do_POST(self) -> None:
        self.app.touch()
        path = urlparse(self.path).path
        try:
            payload = self._read_json()
            if path == "/api/connect":
                data = self.app.connect(payload)
            elif path == "/api/ready":
                data = self.app.ready()
            elif path == "/api/action":
                data = self.app.action(payload)
            elif path == "/api/buff_choose":
                data = self.app.buff_choose(payload)
            elif path == "/api/buff_answer":
                data = self.app.buff_answer(payload)
            elif path == "/api/disconnect":
                data = self.app.disconnect()
            elif path == "/api/continue":
                data = self.app.continue_after_result()
            elif path in ("/api/round_continue", "/api/round-continue"):
                data = self.app.continue_round_result()
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"未知路径: {path}"})
                return
        except (ValueError, ConnectionError, OSError, TimeoutError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        except json.JSONDecodeError as exc:
            self._send_json(
                HTTPStatus.BAD_REQUEST, {"error": f"请求体不是合法 JSON：{exc.msg}"}
            )
            return
        except Exception as exc:  # pragma: no cover - 防御性兜底
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": f"客户端 Web 服务内部错误：{exc}"},
            )
            return
        self._send_json(HTTPStatus.OK, data)


class ClientWebServer:
    """客户端 Web 界面服务：浏览器页面 + 本地 TCP 代理。"""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = DEFAULT_WEB_PORT,
        *,
        default_server_host: str = DEFAULT_HOST,
        default_server_port: int = DEFAULT_PORT,
        default_name: str = "",
    ) -> None:
        self.host = host
        self.port = port
        self.default_server_host = default_server_host
        self.default_server_port = default_server_port
        self.default_name = default_name
        self.bridge: WebGameBridge | None = None
        self._last_error: str | None = None
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.last_request_time = time.time()
        self.request_count = 0

    def touch(self) -> None:
        """记录最近一次页面请求时间（用于 Edge 应用窗口关闭后的空闲退出）。"""

        self.last_request_time = time.time()
        self.request_count += 1

    def start(self) -> None:
        self._httpd = _ClientHTTPServer((self.host, self.port), _ClientWebHandler)
        self._httpd.app = self  # type: ignore[attr-defined]
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            name="clapgame-online-client-web",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        if self.bridge is not None:
            self.bridge.disconnect()
            self.bridge = None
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

    def defaults(self) -> dict[str, Any]:
        return {
            "host": self.default_server_host,
            "port": self.default_server_port,
            "name": self.default_name,
        }

    def _idle_snapshot(self) -> dict[str, Any]:
        return {
            "connected": False,
            "server_closed": False,
            "player_id": None,
            "max_players": None,
            "players": [],
            "phase": "idle",
            "match_number": None,
            "ready_sent": False,
            "ready_players": [],
            "waiting_players": [],
            "plugins": [],
            "state": None,
            "buff_question": None,
            "last_result": None,
            "last_match": None,
            "round_result": None,
            "show_round_result_screen": False,
            "round_result_remaining": 0.0,
            "round_result_acknowledged": True,
            "show_result_screen": False,
            "result_acknowledged": True,
            "action_submitted": False,
            "action_confirmed": False,
            "error": self._last_error,
            "error_code": None,
            "error_fatal": False,
            "events": [],
            "server": {
                "host": self.default_server_host,
                "port": self.default_server_port,
                "name": self.default_name,
            },
        }

    def snapshot(self) -> dict[str, Any]:
        if self.bridge is None:
            return self._idle_snapshot()
        return self.bridge.snapshot()

    def connect(self, payload: dict[str, Any]) -> dict[str, Any]:
        host = payload.get("host") or self.default_server_host
        if not isinstance(host, str) or not host.strip():
            raise ValueError("服务端地址不能为空")
        port = payload.get("port", self.default_server_port)
        if not isinstance(port, int) or isinstance(port, bool) or not (1 <= port <= 65535):
            raise ValueError("服务端端口必须是 1 到 65535 之间的整数")
        name = payload.get("name", "")
        if name is None:
            name = ""
        if not isinstance(name, str):
            raise ValueError("玩家名称必须是字符串")
        name = name.strip()
        if len(name) > 20 or any(ord(ch) < 32 for ch in name):
            raise ValueError("玩家名称长度不能超过 20，且不能包含控制字符")

        if self.bridge is not None:
            self.bridge.disconnect()
            self.bridge = None
        bridge = WebGameBridge(host.strip(), port, name or None)
        try:
            bridge.connect()
        except Exception as exc:
            message = f"连接 {host}:{port} 失败：{exc}"
            self._last_error = message
            try:
                bridge.disconnect()
            except Exception:
                pass
            raise ConnectionError(message) from exc
        self.bridge = bridge
        self._last_error = None
        return bridge.snapshot()

    def ready(self) -> dict[str, Any]:
        if self.bridge is None:
            raise ConnectionError("尚未连接服务端")
        try:
            self.bridge.send_ready()
        except (ValueError, ConnectionError) as exc:
            self._last_error = str(exc)
            raise
        return self.bridge.snapshot()

    def action(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.bridge is None:
            raise ConnectionError("尚未连接服务端")
        try:
            self.bridge.send_action(payload)
        except (ValueError, ConnectionError) as exc:
            self._last_error = str(exc)
            raise
        return self.bridge.snapshot()

    def buff_choose(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.bridge is None:
            raise ConnectionError("尚未连接服务端")
        try:
            self.bridge.send_buff_choose(payload.get("buff_id"))
        except (ValueError, ConnectionError) as exc:
            self._last_error = str(exc)
            raise
        return self.bridge.snapshot()

    def buff_answer(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.bridge is None:
            raise ConnectionError("尚未连接服务端")
        try:
            self.bridge.send_buff_answer(payload)
        except (ValueError, ConnectionError) as exc:
            self._last_error = str(exc)
            raise
        return self.bridge.snapshot()

    def disconnect(self) -> dict[str, Any]:
        if self.bridge is not None:
            self.bridge.disconnect()
            self.bridge = None
        return self._idle_snapshot()

    def continue_after_result(self) -> dict[str, Any]:
        if self.bridge is None:
            raise ConnectionError("尚未连接服务端")
        self.bridge.continue_after_result()
        return self.bridge.snapshot()

    def continue_round_result(self) -> dict[str, Any]:
        if self.bridge is None:
            raise ConnectionError("尚未连接服务端")
        self.bridge.continue_round_result()
        return self.bridge.snapshot()


# ----------------------------------------------------------------------
# 命令行入口
# ----------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="ClapGame 多人在线客户端 Web 图形界面（默认 http://127.0.0.1:11453/）"
    )
    parser.add_argument(
        "--web-host",
        default="127.0.0.1",
        help="本地 Web 界面监听地址（默认 127.0.0.1）",
    )
    parser.add_argument(
        "--web-port",
        type=int,
        default=DEFAULT_WEB_PORT,
        help=f"本地 Web 界面端口（默认 {DEFAULT_WEB_PORT}；多开客户端时请为每个进程指定不同端口）",
    )
    parser.add_argument(
        "--server-host",
        default=DEFAULT_HOST,
        help=f"页面中预填的游戏服务端地址（默认 {DEFAULT_HOST}）",
    )
    parser.add_argument(
        "--server-port",
        type=int,
        default=DEFAULT_PORT,
        help=f"页面中预填的游戏服务端端口（默认 {DEFAULT_PORT}）",
    )
    parser.add_argument(
        "--name",
        default="",
        help="页面中预填的玩家名称（可选，留空由服务端自动分配）",
    )
    parser.add_argument(
        "--webview",
        action="store_true",
        help="在桌面 WebView 窗口中打开页面（等价于 python -m clapgame.online.client_desktop）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    from .dpi import enable_windows_dpi_awareness

    enable_windows_dpi_awareness()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    parser = build_parser()
    args = parser.parse_args(argv)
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
        print(f"[错误] 无法启动客户端 Web 界面（端口可能被占用）：{exc}")
        return 1
    url = f"http://{args.web_host}:{app.port}/"
    print(f"客户端 Web 界面已启动：{url}")
    if args.webview:
        try:
            from .client_desktop import open_client_window, wait_for_webpage_idle

            mode = open_client_window(url)
            if mode == "edge-app":
                wait_for_webpage_idle(app)
            print(f"[WebView] 窗口已关闭（模式：{mode}）。")
        except KeyboardInterrupt:
            print("\n[WebView] 已关闭。")
        except RuntimeError as exc:
            print(f"[错误] {exc}")
            return 1
        finally:
            app.stop()
        return 0
    print("按 Ctrl+C 结束进程。多开客户端时请使用不同的 --web-port。")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n客户端 Web 界面已停止。")
    finally:
        app.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
