"""ClapGame 多人在线服务端（JSON Lines over TCP，默认端口 11451）。

启动示例::

    python -m clapgame.online.server --players 2
    python -m clapgame.online.server --players 3 --knives 1 --electricity 1

服务端状态机：lobby（等待 N 人加入）→ ready（人数已满，等待所有玩家准备）
→ playing（收集所有存活玩家的出招并统一结算）→ finished（游戏结束）。
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import signal
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

from ..core.engine import GameEngine
from ..core.errors import ClapGameError
from ..core.plugins import load_plugin
from ..skills.basic import install_builtin_skills
from .protocol import (
    DEFAULT_HOST,
    MAX_MESSAGE_BYTES,
    MSG_ACTION,
    MSG_ACTION_ACCEPTED,
    MSG_BUFF_ANSWER,
    MSG_BUFF_CHOOSE,
    MSG_BUFF_QUESTION,
    MSG_BUFF_QUESTION_RESULT,
    MSG_BUFF_UPDATE,
    MSG_ERROR,
    MSG_GAME_ABORTED,
    MSG_GAME_START,
    MSG_HELLO,
    MSG_LOBBY_FULL,
    MSG_PING,
    MSG_PLAYER_JOINED,
    MSG_PLAYER_LEFT,
    MSG_PLAYER_READY,
    MSG_PLUGINS,
    MSG_PONG,
    MSG_READY,
    MSG_REMATCH,
    MSG_SERVER_SHUTDOWN,
    MSG_TURN_RESULT,
    MSG_TURN_START,
    MSG_WELCOME,
    PORT,
    ProtocolError,
    decode_line,
    encode_message,
)
from .game_flow import GameFlow, GameFlowError
from .serialize import parse_action_params, serialize_action

logger = logging.getLogger("clapgame.online.server")


@dataclass
class ClientConnection:
    """连接对象：玩家 ID、流与发送锁。"""

    player_id: str
    reader: asyncio.StreamReader
    writer: asyncio.StreamWriter
    peer: str = ""
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    closed: bool = False


class OnlineGameServer:
    """多人在线回合制游戏服务端。"""

    PHASE_LOBBY = "lobby"
    PHASE_READY = "ready"
    PHASE_PLAYING = "playing"
    PHASE_FINISHED = "finished"  # 兼容旧常量；新流程中一局结束直接回到 ready
    PHASE_CLOSED = "closed"

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = PORT,
        max_players: int = 2,
        *,
        starting_knives: int = 0,
        starting_electricity: int = 0,
        hello_timeout: float = 10.0,
        idle_timeout: float = 300.0,
        message_limit: int = MAX_MESSAGE_BYTES,
        plugins: Iterable[str] | None = None,
    ) -> None:
        if not isinstance(max_players, int) or isinstance(max_players, bool) or max_players < 2:
            raise ValueError("游戏人数 N 必须是大于等于 2 的整数")
        for label, value in (
            ("初始刀数", starting_knives),
            ("初始电数", starting_electricity),
        ):
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{label}必须是非负整数")
        if hello_timeout < 0 or idle_timeout < 0:
            raise ValueError("超时时间不能为负数")
        self.host = host
        self.port = port
        self.max_players = max_players
        self.starting_knives = starting_knives
        self.starting_electricity = starting_electricity
        self.hello_timeout = float(hello_timeout)
        self.idle_timeout = float(idle_timeout)
        self.message_limit = int(message_limit)
        # 所有游戏进程（阶段、准备、对局与下一局重置）由 GameFlow 负责，
        # 服务端只负责连接与消息传输。
        self.flow = GameFlow(
            max_players,
            starting_knives=starting_knives,
            starting_electricity=starting_electricity,
            plugins=plugins,
        )
        self.players: dict[str, ClientConnection] = {}

        self._tcp_server: asyncio.AbstractServer | None = None
        self._lock = asyncio.Lock()
        self._shutting_down = False
        self.loop: asyncio.AbstractEventLoop | None = None
        self._closed_event: asyncio.Event | None = None
        self._buff_question: dict[str, Any] | None = None
        self._buff_question_future: asyncio.Future | None = None
        self._resolving = False

    # 兼容旧的只读访问（状态由 GameFlow 控制）。
    @property
    def phase(self) -> str:
        return self.flow.phase

    @property
    def game(self) -> GameEngine | None:
        return self.flow.game

    @property
    def ready(self) -> set[str]:
        return self.flow.ready

    @property
    def plugin_info(self) -> list[dict[str, Any]]:
        return self.flow.plugin_info

    @property
    def plugin_specs(self) -> list[str]:
        return self.flow.plugin_specs

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------
    async def start(self) -> None:
        """开始监听端口（port=0 时由系统自动分配，便于测试或端口冲突时使用）。"""

        for spec in self.plugin_specs:
            try:
                load_plugin(spec)
            except Exception as exc:
                raise ValueError(f"服务端插件配置无效：{spec}（{exc}）") from exc
        self._shutting_down = False
        self.loop = asyncio.get_running_loop()
        self._closed_event = asyncio.Event()
        self.flow.buff_question_provider = self._ask_buff_question_sync
        self._tcp_server = await asyncio.start_server(
            self._handle_connection,
            self.host,
            self.port,
            limit=self.message_limit,
        )
        sockets = self._tcp_server.sockets or []
        if sockets:
            self.port = sockets[0].getsockname()[1]
        logger.info(
            "服务端已启动：监听 %s:%d，本局人数 N=%d，插件=%s（等待客户端连接）",
            self.host,
            self.port,
            self.max_players,
            self.plugin_specs or "无",
        )

    async def shutdown(self, message: str = "服务端正在关闭") -> None:
        """广播关闭通知、关闭所有连接并停止监听。"""

        async with self._lock:
            await self._shutdown_locked(message)

    async def _shutdown_locked(self, message: str) -> None:
        """在已持有 self._lock 的情况下关闭服务端。"""

        if self._shutting_down:
            return
        self._shutting_down = True
        logger.info("服务端准备关闭：%s", message)
        await self._broadcast(
            {"type": MSG_SERVER_SHUTDOWN, "message": message}
        )
        conns = list(self.players.values())
        self.players.clear()
        self.flow.close()
        for conn in conns:
            await self._close_connection(conn, wait=True)
        if self._tcp_server is not None:
            self._tcp_server.close()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._tcp_server.wait_closed(), timeout=2)
            self._tcp_server = None
        logger.info("服务端已关闭")
        if self._closed_event is not None:
            self._closed_event.set()

    async def wait_closed(self) -> None:
        """等待服务端关闭（用于命令行入口在 shutdown 后退出）。"""

        if self._closed_event is None:
            return
        await self._closed_event.wait()

    async def snapshot(self) -> dict[str, Any]:
        """返回服务端当前状态快照（供 Web 控制台展示）。"""

        game_state = (
            self.flow.state_with_plugins() if self.flow.game is not None else None
        )
        return {
            "phase": self.phase,
            "host": self.host,
            "port": self.port,
            "max_players": self.max_players,
            "player_count": len(self.players),
            "players": [
                {
                    "id": player_id,
                    "ready": player_id in self.flow.ready,
                    "peer": conn.peer,
                }
                for player_id, conn in self.players.items()
            ],
            "ready_players": self._ordered_ready(),
            "waiting_players": self._ordered_waiting(),
            "plugins": self.plugin_info,
            "plugin_specs": list(self.plugin_specs),
            "state": game_state,
            "match_number": self.flow.match_number,
            "shutting_down": self._shutting_down,
        }

    async def serve_forever(self) -> None:
        """运行直到 shutdown 被触发（测试或嵌入式使用）。"""

        if self._tcp_server is None:
            await self.start()
        if self._tcp_server is not None:
            await self._tcp_server.serve_forever()

    # ------------------------------------------------------------------
    # 连接处理
    # ------------------------------------------------------------------
    async def _handle_connection(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        peer = writer.get_extra_info("peername")
        peer_text = str(peer)
        logger.info("收到新连接：%s", peer_text)
        conn: ClientConnection | None = None
        try:
            if self._shutting_down:
                return
            # 准备阶段仍可补位，开局后关闭入场。
            early_rejection = self._check_join_allowed("")
            if early_rejection is not None:
                code, message = early_rejection
                await self._send_raw_writer(
                    writer,
                    {
                        "type": MSG_ERROR,
                        "code": code,
                        "message": message,
                        "fatal": True,
                    },
                )
                logger.warning("拒绝多余连接 %s：%s", peer_text, message)
                await self._close_writer(writer)
                return
            requested_name = await self._read_hello(reader, writer, peer_text)
            if requested_name is None:
                return

            async with self._lock:
                rejection = self._check_join_allowed(requested_name)
                if rejection is not None:
                    code, message = rejection
                    await self._send_raw_writer(
                        writer,
                        {
                            "type": MSG_ERROR,
                            "code": code,
                            "message": message,
                            "fatal": True,
                        },
                    )
                    logger.warning("拒绝连接 %s：%s", peer_text, message)
                    await self._close_writer(writer)
                    return

                if requested_name:
                    player_id = requested_name
                else:
                    player_id = self._next_auto_id()
                conn = ClientConnection(
                    player_id=player_id,
                    reader=reader,
                    writer=writer,
                    peer=peer_text,
                )
                self.players[player_id] = conn
                logger.info(
                    "玩家 %s 加入大厅（%d/%d）",
                    player_id,
                    len(self.players),
                    self.max_players,
                )

                await self._send_json(
                    conn,
                    {
                        "type": MSG_WELCOME,
                        "player_id": player_id,
                        "max_players": self.max_players,
                        "players": list(self.players),
                        "phase": self.phase,
                        "message": f"连接成功，你的玩家 ID 是 {player_id}",
                    },
                )
                await self._broadcast(
                    {
                        "type": MSG_PLAYER_JOINED,
                        "player_id": player_id,
                        "players": list(self.players),
                        "max_players": self.max_players,
                        "waiting_for": self.max_players - len(self.players),
                    },
                    exclude=conn,
                )

                if self.phase == self.PHASE_READY:
                    self.flow.fill_seat(player_id)
                    await self._broadcast_ready_locked()
                elif len(self.players) >= self.max_players:
                    await self._enter_ready_phase_locked()

            await self._read_loop(conn)
        except (ConnectionError, OSError):
            logger.info("连接 %s 已断开", peer_text)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - 防御性兜底
            logger.exception("处理连接 %s 时发生未预期错误：%s", peer_text, exc)
        finally:
            if conn is not None:
                await self._handle_disconnect(conn)
            else:
                await self._close_writer(writer)

    async def _read_hello(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        peer_text: str,
    ) -> str | None:
        """读取 hello 消息；非法消息会收到错误提示并允许重试，超时则断开。"""

        loop = asyncio.get_running_loop()
        deadline = (
            loop.time() + self.hello_timeout
            if self.hello_timeout is not None and self.hello_timeout > 0
            else None
        )
        while True:
            try:
                if deadline is None:
                    raw = await reader.readline()
                else:
                    remaining = deadline - loop.time()
                    if remaining <= 0:
                        raise asyncio.TimeoutError
                    raw = await asyncio.wait_for(reader.readline(), timeout=remaining)
            except asyncio.TimeoutError:
                await self._send_raw_writer(
                    writer,
                    {
                        "type": MSG_ERROR,
                        "code": "HELLO_TIMEOUT",
                        "message": f"连接后 {self.hello_timeout:.1f} 秒内未发送 hello 消息，服务端断开连接",
                        "fatal": True,
                    },
                )
                logger.warning(
                    "连接 %s 在 %.1f 秒内未发送 hello，已断开",
                    peer_text,
                    self.hello_timeout,
                )
                await self._close_writer(writer)
                return None
            except (ValueError, asyncio.LimitOverrunError):
                await self._send_raw_writer(
                    writer,
                    {
                        "type": MSG_ERROR,
                        "code": "MESSAGE_TOO_LARGE",
                        "message": "握手消息过长，服务端断开连接",
                        "fatal": True,
                    },
                )
                logger.warning("连接 %s 的握手消息过长", peer_text)
                await self._close_writer(writer)
                return None
            except (ConnectionError, OSError):
                logger.info("连接 %s 在握手前断开", peer_text)
                return None

            if not raw:
                logger.info("连接 %s 在发送 hello 前断开", peer_text)
                return None

            try:
                payload = decode_line(raw)
            except ProtocolError as exc:
                await self._send_raw_writer(
                    writer,
                    {
                        "type": MSG_ERROR,
                        "code": exc.code,
                        "message": exc.message,
                        "fatal": False,
                    },
                )
                logger.warning("连接 %s 发送非法消息：%s", peer_text, exc.message)
                continue

            if payload.get("type") != MSG_HELLO:
                await self._send_raw_writer(
                    writer,
                    {
                        "type": MSG_ERROR,
                        "code": "EXPECTED_HELLO",
                        "message": "连接后的第一条消息必须是 {\"type\":\"hello\",\"name\":...}",
                        "fatal": False,
                    },
                )
                continue

            name = payload.get("name", "")
            if name is None:
                name = ""
            if not isinstance(name, str):
                await self._send_raw_writer(
                    writer,
                    {
                        "type": MSG_ERROR,
                        "code": "INVALID_NAME",
                        "message": "hello.name 必须是字符串",
                        "fatal": False,
                    },
                )
                continue
            name = name.strip()
            if len(name) > 20 or any(ord(ch) < 32 for ch in name):
                await self._send_raw_writer(
                    writer,
                    {
                        "type": MSG_ERROR,
                        "code": "INVALID_NAME",
                        "message": "玩家名称长度不能超过 20，且不能包含控制字符",
                        "fatal": False,
                    },
                )
                continue
            return name

    def _check_join_allowed(self, requested_name: str) -> tuple[str, str] | None:
        """检查新玩家能否加入大厅；返回 (错误码, 说明) 或 None。"""

        if self._shutting_down:
            return "SERVER_SHUTDOWN", "服务端正在关闭，拒绝新连接"
        if self.phase == self.PHASE_CLOSED:
            return "ROOM_CLOSED", "服务端已关闭，不再接受新连接"
        if len(self.players) >= self.max_players:
            return "ROOM_FULL", f"房间已满（{self.max_players}/{self.max_players}），拒绝多余连接"
        if self.phase not in (self.PHASE_LOBBY, self.PHASE_READY):
            return "ROOM_FULL", "游戏进行中，请等待下一局准备时加入"
        if requested_name and requested_name in self.players:
            return (
                "DUPLICATE_PLAYER",
                f"玩家名称 {requested_name!r} 已在线，拒绝重复连接",
            )
        return None

    def _next_auto_id(self) -> str:
        index = 0
        while True:
            if index < 26:
                candidate = chr(ord("A") + index)
            else:
                candidate = f"P{index + 1}"
            if candidate not in self.players:
                return candidate
            index += 1

    async def _read_loop(self, conn: ClientConnection) -> None:
        """持续读取客户端消息，直到断开、超时或出错。"""

        while not conn.closed and not self._shutting_down:
            try:
                if self.idle_timeout and self.idle_timeout > 0:
                    raw = await asyncio.wait_for(
                        conn.reader.readline(), timeout=self.idle_timeout
                    )
                else:
                    raw = await conn.reader.readline()
            except asyncio.TimeoutError:
                await self._send_error(
                    conn,
                    "IDLE_TIMEOUT",
                    f"超过 {self.idle_timeout:.1f} 秒未发送任何消息，服务端断开连接",
                    fatal=True,
                )
                logger.warning(
                    "玩家 %s 超过 %.1f 秒未发送消息，断开连接",
                    conn.player_id,
                    self.idle_timeout,
                )
                return
            except (ValueError, asyncio.LimitOverrunError):
                await self._send_error(
                    conn,
                    "MESSAGE_TOO_LARGE",
                    "消息过长，连接已断开",
                    fatal=True,
                )
                logger.warning("玩家 %s 发送的消息过长，断开连接", conn.player_id)
                return
            except (ConnectionError, OSError):
                return

            if not raw:
                return

            try:
                payload = decode_line(raw)
            except ProtocolError as exc:
                await self._send_error(conn, exc.code, exc.message, fatal=False)
                logger.warning(
                    "玩家 %s 发送非法消息：%s", conn.player_id, exc.message
                )
                continue

            if payload.get("type") == MSG_BUFF_ANSWER:
                # 回合结算线程等待回答时服务端仍持有主锁，回答必须绕过主锁直接处理。
                await self._handle_buff_answer_nolock(conn, payload)
                continue
            if payload.get("type") in ("leave", "quit"):
                return

            async with self._lock:
                if self._shutting_down:
                    return
                if self.players.get(conn.player_id) is not conn:
                    return
                await self._handle_message_locked(conn, payload)

    # ------------------------------------------------------------------
    # 消息处理（调用方持有 self._lock）
    # ------------------------------------------------------------------
    async def _handle_message_locked(
        self, conn: ClientConnection, payload: dict[str, Any]
    ) -> None:
        message_type = payload.get("type")
        if message_type == MSG_READY:
            await self._handle_ready_locked(conn)
        elif message_type == MSG_ACTION:
            await self._handle_action_locked(conn, payload)
        elif message_type == MSG_BUFF_CHOOSE:
            await self._handle_buff_choose_locked(conn, payload)
        elif message_type == MSG_PING:
            await self._send_json(conn, {"type": MSG_PONG})
        else:
            await self._send_error(
                conn,
                "UNKNOWN_MESSAGE",
                f"未知消息类型：{message_type!r}",
                fatal=False,
            )
            logger.warning(
                "玩家 %s 发送未知消息类型：%r", conn.player_id, message_type
            )

    async def _handle_ready_locked(self, conn: ClientConnection) -> None:
        try:
            already = self.flow.mark_ready(conn.player_id)
        except GameFlowError as exc:
            await self._send_error(conn, exc.code, exc.message, fatal=False)
            return
        if already:
            await self._send_json(
                conn,
                {
                    "type": MSG_PLAYER_READY,
                    "player_id": conn.player_id,
                    "ready_players": self._ordered_ready(),
                    "waiting_players": self._ordered_waiting(),
                    "message": f"玩家 {conn.player_id} 已经准备过了",
                },
            )
            return

        logger.info(
            "第 %d 局：玩家 %s 已准备（%d/%d）",
            self.flow.match_number,
            conn.player_id,
            len(self.flow.ready),
            len(self.players),
        )
        await self._broadcast(
            {
                "type": MSG_PLAYER_READY,
                "player_id": conn.player_id,
                "ready_players": self._ordered_ready(),
                "waiting_players": self._ordered_waiting(),
                "message": f"玩家 {conn.player_id} 已准备",
            }
        )
        if self.flow.all_ready():
            await self._start_game_locked()

    def _ordered_ready(self) -> list[str]:
        return [pid for pid in self.players if pid in self.flow.ready]

    def _ordered_waiting(self) -> list[str]:
        return [pid for pid in self.players if pid not in self.flow.ready]

    async def _enter_ready_phase_locked(self) -> None:
        self.flow.prepare_match(list(self.players))
        logger.info(
            "人数已满（%d/%d），进入第 %d 局准备阶段；请所有玩家发送 ready（准备）",
            len(self.players),
            self.max_players,
            self.flow.match_number,
        )
        await self._broadcast_ready_locked()

    async def _broadcast_ready_locked(self) -> None:
        await self._broadcast_plugins_locked()
        await self._broadcast(
            {
                "type": MSG_LOBBY_FULL,
                "players": list(self.players),
                "max_players": self.max_players,
                "phase": self.phase,
                "match_number": self.flow.match_number,
                "plugins": self.plugin_info,
                "ready_players": self._ordered_ready(),
                "waiting_players": self._ordered_waiting(),
                "state": self.flow.state_with_plugins(),
                "message": "已进入准备阶段，请发送准备（ready）",
            }
        )

    async def _broadcast_plugins_locked(self) -> None:
        plugin_message = (
            "本局启用插件：" + "、".join(info["name"] for info in self.plugin_info)
            if self.plugin_info
            else "本局未启用插件"
        )
        # 插件由服务端决定：把插件信息推送给所有客户端。
        await self._broadcast(
            {
                "type": MSG_PLUGINS,
                "plugins": self.plugin_info,
                "message": plugin_message,
            }
        )

    async def _start_game_locked(self) -> None:
        try:
            initial_state = self.flow.start_game()
        except GameFlowError:
            return
        logger.info(
            "第 %d 局：所有玩家均已准备，游戏开始（第 0 回合特殊时间状态）",
            self.flow.match_number,
        )
        await self._broadcast(
            {
                "type": MSG_GAME_START,
                "turn": initial_state["turn"],
                "time_state": initial_state.get("time_state", "special"),
                "match_number": self.flow.match_number,
                "state": initial_state,
                "plugins": self.plugin_info,
                "message": "游戏开始：第 0 回合为特殊时间状态，出招将从第 1 回合开始",
            }
        )
        if self.flow.buff_selection_active():
            await self._broadcast(
                {
                    "type": MSG_BUFF_UPDATE,
                    "state": initial_state,
                    "selection_active": True,
                    "message": "请按随机顺序选择 buff",
                }
            )
            return
        # 第 0 回合特殊时间状态结束后，进入第 1 回合并通知所有客户端开始出招。
        action_state = self.flow.begin_first_turn()
        await self._broadcast(
            {
                "type": MSG_TURN_START,
                "turn": action_state["turn"],
                "match_number": self.flow.match_number,
                "state": action_state,
                "message": "第 1 回合开始，请所有存活玩家出招",
            }
        )

    async def _handle_buff_choose_locked(
        self, conn: ClientConnection, payload: dict[str, Any]
    ) -> None:
        if self._resolving:
            await self._send_error(
                conn, "INVALID_STATE", "回合正在结算中，不能选择 buff", fatal=False
            )
            return
        buff_id = payload.get("buff_id")
        if not isinstance(buff_id, str) or not buff_id:
            await self._send_error(
                conn, "INVALID_ACTION", "buff_choose 缺少非空字符串字段 buff_id", fatal=False
            )
            return
        try:
            state = self.flow.choose_buff(conn.player_id, buff_id)
        except GameFlowError as exc:
            await self._send_error(conn, exc.code, exc.message, fatal=False)
            return
        await self._broadcast_selection_locked(state, f"玩家 {conn.player_id} 选择了 buff")

    async def _broadcast_selection_locked(self, state: dict[str, Any], message: str) -> None:
        active = self.flow.buff_selection_active()
        await self._broadcast(
            {
                "type": MSG_BUFF_UPDATE,
                "state": state,
                "selection_active": active,
                "message": (
                    message
                    if active
                    else "所有玩家已完成 buff 选择"
                ),
            }
        )
        if not active:
            action_state = self.flow.begin_first_turn()
            await self._broadcast(
                {
                    "type": MSG_TURN_START,
                    "turn": action_state["turn"],
                    "match_number": self.flow.match_number,
                    "state": action_state,
                    "message": "第 1 回合开始，请所有存活玩家出招",
                }
            )

    def _ask_buff_question_sync(
        self, question: dict[str, Any], timeout: float
    ) -> dict[str, Any] | None:
        """供工作线程中的引擎调用：把提问调度回事件循环并等待玩家回答。"""

        loop = self.loop
        if loop is None or loop.is_closed():
            return None
        try:
            future = asyncio.run_coroutine_threadsafe(
                self._ask_buff_question(question, timeout), loop
            )
            return future.result(timeout=float(timeout) + 2.0)
        except Exception:
            return None

    async def _ask_buff_question(
        self, question: dict[str, Any], timeout: float
    ) -> dict[str, Any] | None:
        owner = self.players.get(question["player_id"])
        if owner is None or owner.closed:
            return {"use": False}
        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()
        payload = dict(question)
        payload["expires_at"] = time.time() + float(timeout)
        self._buff_question = payload
        self._buff_question_future = future
        await self._broadcast(
            {
                "type": MSG_BUFF_QUESTION,
                "question": payload,
                "timeout": float(timeout),
                "expires_at": payload["expires_at"],
            }
        )
        response: dict[str, Any] | None = None
        try:
            response = await asyncio.wait_for(future, timeout=float(timeout))
        except asyncio.TimeoutError:
            response = None
        finally:
            self._buff_question = None
            self._buff_question_future = None
        await self._broadcast(
            {
                "type": MSG_BUFF_QUESTION_RESULT,
                "question_id": question.get("id"),
                "player_id": question.get("player_id"),
                "use": bool(response and response.get("use")),
                "target": response.get("target") if response else None,
            }
        )
        return response

    async def _handle_buff_answer_nolock(
        self, conn: ClientConnection, payload: dict[str, Any]
    ) -> None:
        future = self._buff_question_future
        question = self._buff_question
        if future is None or question is None or future.done():
            await self._send_error(
                conn, "NO_BUFF_QUESTION", "当前没有待回答的 buff 提问", fatal=False
            )
            return
        if question.get("player_id") != conn.player_id:
            await self._send_error(
                conn, "INVALID_BUFF_ANSWER", "该 buff 提问不属于你", fatal=False
            )
            return
        question_id = payload.get("question_id")
        if question_id is not None and question_id != question.get("id"):
            await self._send_error(
                conn, "INVALID_BUFF_ANSWER", "buff 提问已过期", fatal=False
            )
            return
        use = payload.get("use", False)
        if not isinstance(use, bool):
            await self._send_error(
                conn, "INVALID_BUFF_ANSWER", "use 必须是布尔值", fatal=False
            )
            return
        target = payload.get("target")
        if use and question.get("requires_target"):
            allowed = {item.get("id") for item in question.get("targets", [])}
            if not isinstance(target, str) or target not in allowed:
                await self._send_error(
                    conn, "INVALID_BUFF_ANSWER", "请选择合法的目标玩家", fatal=False
                )
                return
        response: dict[str, Any] = {"use": use}
        if use and isinstance(target, str):
            response["target"] = target
        if not future.done():
            future.set_result(response)

    async def _handle_action_locked(
        self, conn: ClientConnection, payload: dict[str, Any]
    ) -> None:
        if self._resolving:
            await self._send_error(
                conn, "INVALID_STATE", "回合正在结算中，不能出招", fatal=False
            )
            return
        skill_id = payload.get("skill_id")
        if not isinstance(skill_id, str) or not skill_id:
            await self._send_error(
                conn, "INVALID_ACTION", "请选择技能", fatal=False
            )
            return

        targets = payload.get("targets", [])
        if targets is None:
            targets = []
        if isinstance(targets, str):
            targets = [targets]
        if not isinstance(targets, (list, tuple)) or not all(
            isinstance(target, str) for target in targets
        ):
            await self._send_error(
                conn, "INVALID_ACTION", "targets 必须是玩家 ID 字符串列表", fatal=False
            )
            return

        use_self_damage = payload.get("use_self_damage", False)
        self_damage = payload.get("self_damage")
        if not isinstance(use_self_damage, bool):
            await self._send_error(
                conn, "INVALID_ACTION", "use_self_damage 必须是布尔值", fatal=False
            )
            return
        if self_damage is not None and not isinstance(self_damage, bool):
            await self._send_error(
                conn, "INVALID_ACTION", "self_damage 必须是布尔值", fatal=False
            )
            return

        try:
            action = self.flow.submit_action(
                conn.player_id,
                skill_id,
                list(targets),
                params=parse_action_params(payload),
                use_self_damage=use_self_damage,
                self_damage=self_damage,
            )
        except GameFlowError as exc:
            await self._send_error(conn, exc.code, exc.message, fatal=False)
            logger.warning("玩家 %s 出招被拒绝：%s", conn.player_id, exc.message)
            return
        except ClapGameError as exc:
            await self._send_error(conn, "INVALID_ACTION", str(exc), fatal=False)
            logger.warning("玩家 %s 出招被拒绝：%s", conn.player_id, exc)
            return
        except (TypeError, ValueError) as exc:
            await self._send_error(conn, "INVALID_ACTION", f"出招参数错误：{exc}", fatal=False)
            logger.warning("玩家 %s 出招参数错误：%s", conn.player_id, exc)
            return

        game = self.flow.game
        assert game is not None
        alive_ids = game.alive_player_ids
        pending = game.pending_actions
        submitted_count = sum(1 for pid in alive_ids if pid in pending)
        action_dict = serialize_action(game, action)
        logger.info(
            "第 %d 局第 %d 回合：玩家 %s 提交技能 %s（服务端已收 %d/%d）",
            self.flow.match_number,
            game.turn,
            conn.player_id,
            action_dict["name"],
            submitted_count,
            len(alive_ids),
        )
        # 只向提交者确认自己的出招；不广播任何玩家的提交状态。
        await self._send_json(
            conn,
            {
                "type": MSG_ACTION_ACCEPTED,
                "turn": game.turn,
                "player_id": conn.player_id,
                "action": action_dict,
                "message": "出招已接受，等待所有玩家提交后统一结算",
            },
        )

        self._schedule_resolution_locked()

    def _schedule_resolution_locked(self) -> None:
        if not self._resolving and self.flow.is_turn_complete():
            # 结算可能阻塞等待回合外 buff 询问；放到独立任务中执行，
            # 让当前连接（以及其他连接）的读循环继续处理 buff_answer。
            self._resolving = True
            asyncio.create_task(self._resolve_turn_task())

    async def _resolve_turn_task(self) -> None:
        try:
            async with self._lock:
                await self._resolve_turn_locked()
        finally:
            self._resolving = False

    async def _resolve_turn_locked(self) -> None:
        if self.flow.game is None:
            return
        turn_number = self.flow.game.turn
        match_number = self.flow.match_number
        try:
            result = await asyncio.to_thread(self.flow.resolve_actions)
            # 回合外询问持锁期间也可能有人离开，在生成下一回合快照前处理。
            for conn in list(self.players.values()):
                if conn.closed:
                    await self._detach(conn)
            if not self.players:
                self._reset_lobby_locked()
                return
            outcome = self.flow.finish_turn(result)
        except Exception as exc:  # pragma: no cover - 防御性兜底
            logger.exception("第 %d 回合结算失败：%s", turn_number, exc)
            await self._abort_game_locked(
                "RESOLUTION_ERROR", f"第 {turn_number} 回合结算失败：{exc}"
            )
            return

        result = outcome.result
        logger.info(
            "第 %d 局第 %d 回合结算完成：最终伤害=%s，死亡=%s，胜者=%s",
            match_number,
            result.turn,
            dict(result.final_damage),
            list(result.deaths),
            outcome.winner,
        )
        await self._broadcast(
            {
                "type": MSG_TURN_RESULT,
                "turn": result.turn,
                "match_number": match_number,
                "next_turn": outcome.state_data["turn"],
                "result": outcome.result_data,
                "state": outcome.state_data,
                "game_over": outcome.game_over,
                "winner": outcome.winner,
                "message": (
                    f"游戏结束，胜者：{outcome.winner}"
                    if outcome.game_over and outcome.winner
                    else (
                        "游戏结束，无胜者"
                        if outcome.game_over
                        else f"第 {result.turn} 回合结算完成"
                    )
                ),
            }
        )
        if outcome.game_over:
            # 仅结束这一局：客户端不退出，全体回到准备阶段开启新一局。
            logger.info(
                "本局结束，已自动开启第 %d 局，等待所有玩家重新准备",
                self.flow.match_number,
            )
            await self._broadcast_rematch_locked(outcome.rematch_state)

    async def _broadcast_rematch_locked(self, state: dict[str, Any] | None) -> None:
        await self._broadcast({
            "type": MSG_REMATCH,
            "phase": self.flow.phase,
            "match_number": self.flow.match_number,
            "state": state,
            "plugins": self.plugin_info,
            "ready_players": self.flow.ordered_ready(),
            "waiting_players": self.flow.ordered_waiting(),
            "max_players": self.max_players,
            "message": "本局结束，请所有玩家重新准备，开启新一局游戏",
        })

    # ------------------------------------------------------------------
    # 断线与异常处理
    # ------------------------------------------------------------------
    async def _handle_disconnect(self, conn: ClientConnection) -> None:
        # 结算线程等待提问结果时持有主锁，先唤醒它，避免等到超时。
        conn.closed = True
        future = self._buff_question_future
        if (self._buff_question and self._buff_question["player_id"] == conn.player_id
                and future is not None and not future.done()):
            future.set_result({"use": False})
        await self._close_writer(conn.writer)
        # 等待技能回答时，引擎仍保留本回合所有席位。事件循环可立即更新在线名单。
        if self._buff_question is not None and self.players.get(conn.player_id) is conn:
            await self._detach(conn)
            return
        async with self._lock:
            if self._shutting_down or self.players.get(conn.player_id) is not conn:
                return
            selecting = self.flow.buff_selection_active()
            await self._detach(conn)
            if not self.players:
                self._reset_lobby_locked()
            elif self.phase == self.PHASE_READY and self.flow.all_ready():
                await self._start_game_locked()
            elif selecting:
                if len(self.players) < 2:
                    await self._broadcast_rematch_locked(self.flow.prepare_match(self.players))
                else:
                    await self._broadcast_selection_locked(self.flow.state_with_plugins(), "选角顺序已更新")
            elif self.phase == self.PHASE_PLAYING:
                self._schedule_resolution_locked()

    async def _detach(self, conn: ClientConnection) -> None:
        del self.players[conn.player_id]
        self.flow.player_left(conn.player_id)
        logger.info("%s退出游戏（%d/%d）", conn.player_id, len(self.players), self.max_players)
        message = {
            "type": MSG_PLAYER_LEFT,
            "player_id": conn.player_id,
            "players": list(self.players),
            "max_players": self.max_players,
            "waiting_for": self.max_players - len(self.players),
            "ready_players": self._ordered_ready(),
            "waiting_players": self._ordered_waiting(),
            "message": f"{conn.player_id}退出游戏",
        }
        if self.phase == self.PHASE_READY:
            message["state"] = self.flow.state_with_plugins()
        await self._broadcast(message)

    async def _abort_game_locked(self, code: str, message: str) -> None:
        """中止当前对局：通知剩余玩家、关闭其连接并重置回大厅。"""

        logger.warning("本局中止：%s", message)
        await self._broadcast(
            {
                "type": MSG_GAME_ABORTED,
                "code": code,
                "message": message,
                "phase": self.PHASE_LOBBY,
            }
        )
        conns = list(self.players.values())
        for conn in conns:
            conn.closed = True
        self.players.clear()
        self._reset_lobby_locked()
        for conn in conns:
            await self._close_connection(conn, wait=True)
        logger.info("已重置为大厅，等待 %d 名玩家重新连接", self.max_players)

    def _reset_lobby_locked(self) -> None:
        self.flow.reset_to_lobby()
        self.players.clear()

    # ------------------------------------------------------------------
    # 发送与关闭辅助
    # ------------------------------------------------------------------
    async def _send_json(
        self, conn: ClientConnection, payload: dict[str, Any]
    ) -> bool:
        if conn.closed:
            return False
        async with conn.send_lock:
            try:
                conn.writer.write(encode_message(payload))
                await conn.writer.drain()
                return True
            except (ConnectionError, OSError, RuntimeError):
                logger.warning("向玩家 %s 发送消息失败（连接可能已断开）", conn.player_id)
                return False

    async def _send_raw_writer(
        self, writer: asyncio.StreamWriter, payload: dict[str, Any]
    ) -> bool:
        try:
            writer.write(encode_message(payload))
            await writer.drain()
            return True
        except (ConnectionError, OSError, RuntimeError):
            return False

    async def _broadcast(
        self,
        payload: dict[str, Any],
        *,
        exclude: ClientConnection | None = None,
    ) -> None:
        data = encode_message(payload)
        for conn in list(self.players.values()):
            if exclude is not None and conn is exclude:
                continue
            if conn.closed:
                continue
            async with conn.send_lock:
                try:
                    conn.writer.write(data)
                    await conn.writer.drain()
                except (ConnectionError, OSError, RuntimeError):
                    logger.warning(
                        "向玩家 %s 广播消息失败（连接可能已断开）", conn.player_id
                    )

    async def _send_error(
        self,
        conn: ClientConnection,
        code: str,
        message: str,
        *,
        fatal: bool = False,
    ) -> None:
        await self._send_json(
            conn,
            {
                "type": MSG_ERROR,
                "code": code,
                "message": message,
                "fatal": fatal,
            },
        )

    async def _close_connection(
        self, conn: ClientConnection, *, wait: bool = False
    ) -> None:
        conn.closed = True
        await self._close_writer(conn.writer, wait=wait)

    @staticmethod
    async def _close_writer(writer: asyncio.StreamWriter, *, wait: bool = False) -> None:
        try:
            writer.close()
            if wait:
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(writer.wait_closed(), timeout=2)
        except Exception:
            pass


# ----------------------------------------------------------------------
# 命令行入口
# ----------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="ClapGame 多人在线服务端（默认监听端口 11451）"
    )
    parser.add_argument(
        "--players",
        type=int,
        required=True,
        help="本局游戏人数 N（至少 2）",
    )
    parser.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help=f"监听地址（默认 {DEFAULT_HOST}）",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=PORT,
        help=(
            f"监听端口（默认 {PORT}，由服务端指定；"
            "传 0 表示由系统自动选择空闲端口，启动日志会打印实际端口）"
        ),
    )
    parser.add_argument("--knives", type=int, default=0, help="所有玩家初始刀数（默认 0）")
    parser.add_argument(
        "--electricity", type=int, default=0, help="所有玩家初始电数（默认 0）"
    )
    parser.add_argument(
        "--hello-timeout",
        type=float,
        default=10.0,
        help="连接后发送 hello 的超时秒数（默认 10）",
    )
    parser.add_argument(
        "--idle-timeout",
        type=float,
        default=300.0,
        help="玩家无消息的空闲超时秒数（默认 300；0 表示禁用）",
    )
    parser.add_argument(
        "--plugin",
        "--plugins",
        action="append",
        default=[],
        dest="plugins",
        help=(
            "服务端启用的插件（内置插件名、插件文件夹路径或模块名），"
            "可重复指定或用逗号分隔，例如 --plugin example"
        ),
    )
    parser.add_argument(
        "--web-host",
        default="127.0.0.1",
        help="服务端 Web 控制台监听地址（默认 127.0.0.1）",
    )
    parser.add_argument(
        "--web-port",
        type=int,
        default=11452,
        help=(
            "服务端 Web 控制台端口（默认 11452；传 0 由系统自动选择；"
            "使用 --no-web 可关闭控制台）"
        ),
    )
    parser.add_argument(
        "--no-web",
        action="store_true",
        help="不启动服务端 Web 控制台",
    )
    return parser


async def _serve(args: argparse.Namespace) -> None:
    plugins: list[str] = []
    for raw in args.plugins:
        plugins.extend(part.strip() for part in str(raw).split(",") if part.strip())
    server = OnlineGameServer(
        host=args.host,
        port=args.port,
        max_players=args.players,
        starting_knives=args.knives,
        starting_electricity=args.electricity,
        hello_timeout=args.hello_timeout,
        idle_timeout=args.idle_timeout,
        plugins=plugins,
    )
    await server.start()
    dashboard = None
    if not args.no_web:
        from .server_web import ServerDashboard

        dashboard = ServerDashboard(server, host=args.web_host, port=args.web_port)
        try:
            dashboard.start()
        except OSError as exc:
            logger.warning("服务端 Web 控制台启动失败（端口可能被占用）：%s", exc)
            dashboard = None
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError, RuntimeError):
            loop.add_signal_handler(sig, stop_event.set)
    stop_task = asyncio.create_task(stop_event.wait())
    closed_task = asyncio.create_task(server.wait_closed())
    try:
        await asyncio.wait(
            {stop_task, closed_task}, return_when=asyncio.FIRST_COMPLETED
        )
    finally:
        for task in (stop_task, closed_task):
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        await asyncio.shield(server.shutdown())
        if dashboard is not None:
            dashboard.stop()


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.players < 2:
        parser.error("--players 必须大于等于 2")
    try:
        asyncio.run(_serve(args))
    except KeyboardInterrupt:
        print("\n服务端已停止。")
    except ValueError as exc:
        print(f"[错误] 服务端配置错误：{exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"[错误] 服务端启动失败（端口可能已被占用）：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
