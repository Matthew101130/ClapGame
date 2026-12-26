"""纯标准库 HTTP 服务与简易前端：由一个人操控所有玩家。"""

from __future__ import annotations

import argparse
import json
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Mapping

from ..core.engine import GameEngine
from ..core.errors import ClapGameError
from ..core.models import SKILL_TYPE_DAMAGE, Action
from ..core.registry import Skill
from ..skills.basic import install_builtin_skills

STATIC_DIR = Path(__file__).resolve().parent / "static"
INDEX_FILE = STATIC_DIR / "index.html"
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


def _skill_to_dict(skill: Skill) -> dict[str, Any]:
    metadata = skill.metadata
    cost = metadata.cost
    rule = metadata.target_rule
    return {
        "skill_id": metadata.skill_id,
        "name": metadata.name,
        "description": metadata.description,
        "phase": metadata.phase.value,
        "damage_type": metadata.damage_type,
        "skill_type": metadata.skill_type,
        "supports_self_damage": metadata.skill_type == SKILL_TYPE_DAMAGE,
        "usable_when_dead": metadata.usable_when_dead,
        "cost": {
            "fixed": dict(cost.fixed),
            "amount_resource": cost.amount_resource,
            "amount_minimum": cost.amount_minimum,
            "param_costs": dict(cost.param_costs),
            "param_aliases": dict(cost.param_aliases),
        },
        "target_rule": {
            "min_targets": rule.min_targets,
            "max_targets": rule.max_targets,
            "allow_self": rule.allow_self,
            "allow_others": rule.allow_others,
            "default_all_others": rule.default_all_others,
        },
    }


def _action_to_dict(engine: GameEngine, action: Action) -> dict[str, Any]:
    try:
        name = engine.registry.resolve(action.skill_id).metadata.name
    except ClapGameError:
        name = action.skill_id
    return {
        "skill_id": action.skill_id,
        "name": name,
        "targets": list(action.targets),
        "amount": action.amount,
        "params": dict(action.params),
        "use_self_damage": action.use_self_damage,
        "self_damage": action.use_self_damage,
    }


def _revive_to_dict(revive: Any) -> dict[str, Any]:
    return {
        "player_id": revive.player_id,
        "reason": revive.reason,
        "skill_id": revive.skill_id,
        "hp_before": revive.hp_before,
        "hp_after": revive.hp_after,
        "revive_count_before": revive.revive_count_before,
        "revive_count_after": revive.revive_count_after,
    }


def _result_to_dict(engine: GameEngine, result: Any) -> dict[str, Any]:
    return {
        "turn": result.turn,
        "actions": {
            pid: _action_to_dict(engine, action)
            for pid, action in result.actions.items()
        },
        "packets": [
            {
                "source": packet.source,
                "target": packet.target,
                "segments": list(packet.segments),
                "amount": packet.amount,
                "skill_id": packet.skill_id,
                "damage_type": packet.damage_type,
                "origin": packet.origin,
                "reversible": packet.reversible,
            }
            for packet in result.packets
        ],
        "final_damage": dict(result.final_damage),
        "final_segments": {
            pid: list(segments)
            for pid, segments in getattr(result, "final_segments", {}).items()
        },
        "hp_loss": dict(result.hp_loss),
        "deaths": list(result.deaths),
        "winner": result.winner,
        "logs": list(result.logs),
        "revives": [
            _revive_to_dict(revive)
            for revive in getattr(result, "revives", ())
        ],
    }


class GameSession:
    """封装一局游戏，把引擎状态序列化为前端可用的 JSON。"""

    def __init__(
        self,
        player_count: int = 3,
        starting_knives: int = 0,
        starting_electricity: int = 0,
        use_example_plugin: bool = False,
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
        self.engine = engine

    def state(self) -> dict[str, Any]:
        engine = self.engine
        alive_ids = engine.alive_player_ids
        pending = engine.pending_actions
        players: list[dict[str, Any]] = []
        for player in engine.players.values():
            action = pending.get(player.player_id)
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
                    "pending": _action_to_dict(engine, action) if action else None,
                }
            )
        return {
            "turn": engine.turn,
            "players": players,
            "skills": [
                _skill_to_dict(skill) for skill in engine.registry.skills.values()
            ],
            "resource_names": dict(engine.resource_names),
            "can_resolve": not engine.game_over
            and bool(alive_ids)
            and all(pid in pending for pid in alive_ids),
            "winner": engine.winner,
            "game_over": engine.game_over,
            "history": [
                _result_to_dict(engine, result) for result in engine.history
            ],
        }

    def submit(
        self,
        player_id: Any,
        skill_id: Any,
        targets: Any = None,
        amount: Any = 0,
        use_self_damage: Any = False,
        self_damage: Any = None,
        params: Any = None,
    ) -> dict[str, Any]:
        if not isinstance(player_id, str):
            raise ValueError("player_id 必须是字符串")
        if not isinstance(skill_id, str):
            raise ValueError("skill_id 必须是字符串")
        if targets is None:
            targets = []
        if not isinstance(targets, (list, tuple)):
            raise ValueError("targets 必须是玩家 ID 列表")
        for target in targets:
            if not isinstance(target, str):
                raise ValueError("目标 ID 必须是字符串")
        if not isinstance(amount, int) or isinstance(amount, bool):
            raise ValueError("amount 必须是整数")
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
            amount=amount,
            params=params,
            use_self_damage=use_self_damage,
        )
        return self.state()

    def cancel(self, player_id: Any) -> dict[str, Any]:
        if not isinstance(player_id, str):
            raise ValueError("player_id 必须是字符串")
        self.engine.cancel_action(player_id)
        return self.state()

    def resolve(self) -> dict[str, Any]:
        self.engine.resolve_turn()
        return self.state()


class ClapGameRequestHandler(BaseHTTPRequestHandler):
    server: "ClapGameHTTPServer"

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._send_index()
        elif path == "/api/state":
            with self.server.lock:
                payload = self.server.session.state()
            self._send_json(HTTPStatus.OK, payload)
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"未知路径: {path}"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        try:
            payload = self._read_json()
            with self.server.lock:
                if path == "/api/new":
                    session = GameSession(
                        player_count=payload.get("player_count", 3),
                        starting_knives=payload.get("starting_knives", 0),
                        starting_electricity=payload.get(
                            "starting_electricity", 0
                        ),
                        use_example_plugin=self._flag(
                            payload, "use_example_plugin"
                        ),
                    )
                    self.server.session = session
                    data = session.state()
                elif path == "/api/submit":
                    data = self.server.session.submit(
                        payload.get("player_id"),
                        payload.get("skill_id"),
                        targets=payload.get("targets"),
                        amount=payload.get("amount", 0),
                        params=payload.get("params"),
                        use_self_damage=payload.get("use_self_damage", False),
                        self_damage=payload.get("self_damage"),
                    )
                elif path == "/api/cancel":
                    data = self.server.session.cancel(payload.get("player_id"))
                elif path == "/api/resolve":
                    data = self.server.session.resolve()
                else:
                    self._send_json(
                        HTTPStatus.NOT_FOUND, {"error": f"未知路径: {path}"}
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

    def _send_index(self) -> None:
        try:
            body = INDEX_FILE.read_bytes()
        except OSError:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": "找不到前端页面 index.html"},
            )
            return
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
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
        self.lock = threading.Lock()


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
