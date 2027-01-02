"""纯标准库 HTTP 服务与简易前端：由一个人操控所有玩家。"""

from __future__ import annotations

import argparse
import json
import threading
import time
from contextlib import contextmanager
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterator, Mapping
from uuid import uuid4

from ..core.engine import GameEngine
from ..core.errors import ClapGameError
from ..online.serialize import (
    parse_action_params,
    serialize_action,
    serialize_result,
    serialize_skill,
)
from ..skills.basic import install_builtin_skills

STATIC_DIR = Path(__file__).resolve().parent / "static"
INDEX_FILE = STATIC_DIR / "index.html"
SHARED_STATIC = Path(__file__).resolve().parents[1] / "online" / "static"
MAX_PLAYERS = 20
MAX_STARTING_RESOURCE = 99


def _player_ids(count: int) -> list[str]:
    ids: list[str] = []
    for index in range(count):
        if index < 26:
            ids.append(chr(ord("A") + index))
        else:
            ids.append(f"P{index + 1}")
    return ids


class SessionChanged(Exception):
    """请求所属的对局已被替换。"""


class GameSession:
    """封装一局游戏，把引擎状态序列化为前端可用的 JSON。"""

    def __init__(
        self,
        player_count: int = 3,
        starting_knives: int = 0,
        starting_electricity: int = 0,
        use_example_plugin: bool = False,
        use_buffs_plugin: bool = False,
    ) -> None:
        if (
            not isinstance(player_count, int)
            or isinstance(player_count, bool)
            or not (1 <= player_count <= MAX_PLAYERS)
        ):
            raise ValueError(f"玩家数量必须是 1 到 {MAX_PLAYERS} 之间的整数")
        for label, value in (
            ("初始刀数", starting_knives),
            ("初始电数", starting_electricity),
        ):
            if (
                not isinstance(value, int)
                or isinstance(value, bool)
                or not (0 <= value <= MAX_STARTING_RESOURCE)
            ):
                raise ValueError(
                    f"{label}必须是 0 到 {MAX_STARTING_RESOURCE} 之间的整数"
                )

        engine = GameEngine()
        for player_id in _player_ids(player_count):
            engine.add_player(
                player_id,
                resources={
                    "knives": starting_knives,
                    "electricity": starting_electricity,
                },
            )
        install_builtin_skills(engine)
        if use_example_plugin:
            engine.register_plugin("example")
        if use_buffs_plugin:
            engine.register_plugin("buffs")
        self.session_id = uuid4().hex
        self.condition = threading.Condition()
        self._closed = False
        self._revision = 0
        self._pending_question: dict[str, Any] | None = None
        self._question_deadline: float | None = None
        self._question_response: dict[str, Any] | None = None
        if getattr(engine, "buff_manager", None) is not None:
            engine.buff_manager.question_provider = self._provide_question
            engine.buff_manager.start_selection(list(engine.players))
        self.engine = engine
        self._resolving = False

    def close(self) -> None:
        with self.condition:
            self._closed = True
            self.condition.notify_all()

    def _provide_question(
        self, question: dict[str, Any], timeout: float
    ) -> dict[str, Any] | None:
        with self.condition:
            self._pending_question = dict(question)
            self._question_response = None
            self._question_deadline = time.time() + float(timeout)
            self._revision += 1
            # 等待时释放对局锁，允许查询、回答和换局。换局后终止旧结算。
            self.condition.wait_for(
                lambda: self._closed or self._pending_question is None, timeout
            )
            response = self._question_response
            self._pending_question = None
            self._question_deadline = None
            self._question_response = None
            if self._closed:
                raise SessionChanged
        return response

    def _buff_view(self) -> dict[str, Any] | None:
        manager = getattr(self.engine, "buff_manager", None)
        if manager is None:
            return None
        view = manager.view()
        view["player_buffs"] = {
            pid: manager.player_view(pid) for pid in self.engine.players
        }
        with self.condition:
            question = self._pending_question
            deadline = self._question_deadline
        if question is not None:
            question = dict(question)
            question["remaining"] = (
                max(0.0, deadline - time.time()) if deadline else 0.0
            )
            view["question"] = question
        else:
            view["question"] = None
        return view

    def choose_buff(self, player_id: Any, buff_id: Any) -> dict[str, Any]:
        manager = getattr(self.engine, "buff_manager", None)
        if manager is None:
            raise ValueError("本局未启用 buff 插件")
        if self._resolving:
            raise ValueError("回合正在结算中，不能选择 buff")
        if not isinstance(player_id, str) or not isinstance(buff_id, str):
            raise ValueError("player_id 与 buff_id 必须是字符串")
        manager.choose(player_id, buff_id)
        return self._updated_state()

    def _buff_selection_active(self) -> bool:
        manager = getattr(self.engine, "buff_manager", None)
        return bool(manager is not None and manager.selection_active)

    def answer_buff(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        manager = getattr(self.engine, "buff_manager", None)
        if manager is None:
            raise ValueError("本局未启用 buff 插件")
        use = payload.get("use", False)
        if not isinstance(use, bool):
            raise ValueError("use 必须是布尔值")
        question_id = payload.get("question_id")
        target = payload.get("target")
        with self.condition:
            question = self._pending_question
            if question is None:
                raise ValueError("当前没有待回答的 buff 提问")
            if question_id is not None and question_id != question.get("id"):
                raise ValueError("buff 提问已过期")
            if use:
                if question.get("requires_target"):
                    allowed = {
                        item.get("id") for item in question.get("targets", [])
                    }
                    if not isinstance(target, str) or target not in allowed:
                        raise ValueError("请选择合法的目标玩家")
                response: dict[str, Any] = {"use": True}
                if target is not None:
                    response["target"] = target
            else:
                response = {"use": False}
            self._question_response = response
            self._pending_question = None
            self._question_deadline = None
            self.condition.notify_all()
            return self._updated_state()

    def _updated_state(self) -> dict[str, Any]:
        self._revision += 1
        return self.state()

    def state(self) -> dict[str, Any]:
        engine = self.engine
        alive_ids = engine.alive_player_ids
        pending = engine.pending_actions
        players: list[dict[str, Any]] = []
        for player in engine.players.values():
            action = pending.get(player.player_id)
            buff_manager = getattr(engine, "buff_manager", None)
            players.append(
                {
                    "id": player.player_id,
                    "alive": player.alive,
                    "hp": player.hp,
                    "max_hp": player.max_hp,
                    "revive_count": player.revive_count,
                    "resources": dict(player.resources),
                    "resource_items": [
                        {"name": name, "amount": amount}
                        for name, amount in engine.resource_summary(
                            player.player_id
                        )
                    ],
                    "pending": serialize_action(engine, action) if action else None,
                    "buff": (
                        buff_manager.player_view(player.player_id)
                        if buff_manager is not None
                        else None
                    ),
                }
            )
        state = {
            "session_id": self.session_id,
            "revision": self._revision,
            "resolving": self._resolving,
            "turn": engine.turn,
            "players": players,
            "skills": [
                serialize_skill(skill) for skill in engine.registry.skills.values()
            ],
            "resource_names": dict(engine.resource_names),
            "can_resolve": not engine.game_over
            and bool(alive_ids)
            and all(pid in pending for pid in alive_ids),
            "winner": engine.winner,
            "game_over": engine.game_over,
            "history": [
                serialize_result(engine, result) for result in engine.history
            ],
            "buff": self._buff_view(),
        }
        buff_view = state["buff"]
        if self._resolving or (buff_view and buff_view.get("active")):
            state["can_resolve"] = False
        return state

    def submit(
        self,
        player_id: Any,
        skill_id: Any,
        targets: Any = None,
        params: Any = None,
        use_self_damage: Any = False,
        self_damage: Any = None,
    ) -> dict[str, Any]:
        if self._resolving:
            raise ValueError("回合正在结算中，不能出招")
        if self._buff_selection_active():
            raise ValueError("请先按顺序完成 buff 选择，再开始出牌")
        if not isinstance(player_id, str):
            raise ValueError("player_id 必须是字符串")
        if not isinstance(skill_id, str):
            raise ValueError("请选择技能")
        if targets is None:
            targets = []
        if not isinstance(targets, (list, tuple)):
            raise ValueError("targets 必须是玩家 ID 列表")
        for target in targets:
            if not isinstance(target, str):
                raise ValueError("目标 ID 必须是字符串")
        if params is None:
            params = {}
        if not isinstance(params, Mapping):
            raise ValueError("params 必须是 JSON 对象")
        if not all(isinstance(key, str) for key in params):
            raise ValueError("params 的键必须是字符串")
        if self_damage is not None:
            if not isinstance(self_damage, bool):
                raise ValueError("self_damage 必须是布尔值")
            if use_self_damage is not False and use_self_damage != self_damage:
                raise ValueError("use_self_damage 与 self_damage 的取值不一致")
            use_self_damage = self_damage
        if not isinstance(use_self_damage, bool):
            raise ValueError("use_self_damage 必须是布尔值")
        self.engine.submit(
            player_id,
            skill_id,
            targets=list(targets),
            params=params,
            use_self_damage=use_self_damage,
        )
        return self._updated_state()

    def cancel(self, player_id: Any) -> dict[str, Any]:
        if self._resolving:
            raise ValueError("回合正在结算中，不能撤回出招")
        if not isinstance(player_id, str):
            raise ValueError("player_id 必须是字符串")
        self.engine.cancel_action(player_id)
        return self._updated_state()

    def resolve(self) -> dict[str, Any]:
        if self._resolving:
            raise ValueError("回合正在结算中")
        if self._buff_selection_active():
            raise ValueError("请先按顺序完成 buff 选择，再开始结算")
        self._resolving = True
        try:
            self.engine.resolve_turn()
        finally:
            self._resolving = False
        return self._updated_state()


class ClapGameRequestHandler(BaseHTTPRequestHandler):
    server: "ClapGameHTTPServer"

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._send_static(INDEX_FILE, "text/html")
        elif path in ("/choice_filters.js", "/game_ui.js", "/game_ui.css"):
            self._send_static(SHARED_STATIC / path[1:], "text/css" if path.endswith(".css") else "text/javascript")
        elif path == "/api/state":
            with self.server.current_session() as session:
                payload = session.state()
            self._send_json(HTTPStatus.OK, payload)
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"未知路径: {path}"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        try:
            payload = self._read_json()
            with self.server.current_session() as session:
                if payload.get("session_id", session.session_id) != session.session_id:
                    raise SessionChanged
                if path == "/api/new":
                    new_session = GameSession(
                        player_count=payload.get("player_count", 3),
                        starting_knives=payload.get("starting_knives", 0),
                        starting_electricity=payload.get(
                            "starting_electricity", 0
                        ),
                        use_example_plugin=self._flag(
                            payload, "use_example_plugin"
                        ),
                        use_buffs_plugin=self._flag(
                            payload, "use_buffs_plugin"
                        ),
                    )
                    data = new_session.state()
                    session.close()
                    self.server.session = new_session
                elif path == "/api/resolve":
                    data = session.resolve()
                elif path == "/api/submit":
                    data = session.submit(
                        payload.get("player_id"),
                        payload.get("skill_id"),
                        targets=payload.get("targets"),
                        params=parse_action_params(payload),
                        use_self_damage=payload.get("use_self_damage", False),
                        self_damage=payload.get("self_damage"),
                    )
                elif path == "/api/cancel":
                    data = session.cancel(payload.get("player_id"))
                elif path == "/api/buff_choose":
                    data = session.choose_buff(
                        payload.get("player_id"), payload.get("buff_id")
                    )
                elif path == "/api/buff_answer":
                    data = session.answer_buff(payload)
                else:
                    self._send_json(
                        HTTPStatus.NOT_FOUND, {"error": f"未知路径: {path}"}
                    )
                    return
        except SessionChanged:
            with self.server.current_session() as session:
                current = session.state()
            self._send_json(
                HTTPStatus.CONFLICT,
                {"error": "对局已切换，请在当前对局重新操作。", "state": current},
            )
            return
        except (ClapGameError, ValueError, TypeError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        except Exception as exc:  # pragma: no cover - 防御性兜底
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": f"服务器内部错误: {exc}"},
            )
            return
        self._send_json(HTTPStatus.OK, data)

    @staticmethod
    def _flag(payload: Mapping[str, Any], key: str) -> bool:
        value = payload.get(key, False)
        if not isinstance(value, bool):
            raise ValueError(f"{key} 必须是布尔值")
        return value

    def _read_json(self) -> dict[str, Any]:
        length_header = self.headers.get("Content-Length")
        if not length_header:
            return {}
        try:
            length = int(length_header)
        except ValueError as exc:
            raise ValueError("Content-Length 无效") from exc
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        if not raw:
            return {}
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("请求体不是合法的 JSON") from exc
        if not isinstance(payload, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return payload

    def _send_static(self, path: Path, content_type: str) -> None:
        try:
            body = path.read_bytes()
        except OSError:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": f"找不到前端文件 {path.name}"},
            )
            return
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: HTTPStatus, payload: Mapping[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        return None


class ClapGameHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        session: GameSession,
    ) -> None:
        super().__init__(server_address, ClapGameRequestHandler)
        self.session = session

    @contextmanager
    def current_session(self) -> Iterator[GameSession]:
        """锁定当前对局。等待锁期间若已换局，改用新对局的锁。"""
        while True:
            session = self.session
            with session.condition:
                if session is self.session:
                    yield session
                    return


def create_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    *,
    player_count: int = 3,
    starting_knives: int = 0,
    starting_electricity: int = 0,
) -> ClapGameHTTPServer:
    """创建服务器；port=0 时由系统分配空闲端口（测试用）。"""

    session = GameSession(
        player_count=player_count,
        starting_knives=starting_knives,
        starting_electricity=starting_electricity,
    )
    return ClapGameHTTPServer((host, port), session)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="ClapGame 简易前端服务器（单人操控所有玩家）"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--players", type=int, default=3)
    parser.add_argument("--knives", type=int, default=0)
    parser.add_argument("--electricity", type=int, default=0)
    args = parser.parse_args(argv)
    server = create_server(
        args.host,
        args.port,
        player_count=args.players,
        starting_knives=args.knives,
        starting_electricity=args.electricity,
    )
    host, port = server.server_address[:2]
    print(f"ClapGame 前端已启动：http://{host}:{port}/")
    print("按 Ctrl+C 结束服务。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止。")
    finally:
        server.server_close()
