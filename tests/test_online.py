"""多人在线原型的端到端测试（使用本机回环地址与临时端口）。"""

from __future__ import annotations

import asyncio
import json
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

from clapgame.core import plugins
from clapgame.online.client_web import ClientWebServer
from clapgame.online.protocol import DEFAULT_PORT, PORT, encode_message
from clapgame.online.server import OnlineGameServer
from clapgame.online.server_web import ServerDashboard


class RawClient:
    """测试用原始 JSON Lines 客户端。"""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader = reader
        self.writer = writer

    async def send(self, payload: dict) -> None:
        self.writer.write(encode_message(payload))
        await self.writer.drain()

    async def send_raw(self, text: str) -> None:
        self.writer.write(text.encode("utf-8"))
        await self.writer.drain()

    async def recv(self, timeout: float = 2.0) -> dict:
        raw = await asyncio.wait_for(self.reader.readline(), timeout=timeout)
        if not raw:
            raise AssertionError("连接已被服务端关闭")
        return json.loads(raw.decode("utf-8"))

    async def recv_until(self, predicate, timeout: float = 2.0) -> dict:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise AssertionError("等待期望消息超时")
            message = await self.recv(timeout=remaining)
            if predicate(message):
                return message

    async def expect_closed(self, timeout: float = 2.0) -> None:
        try:
            raw = await asyncio.wait_for(self.reader.readline(), timeout=timeout)
        except (ConnectionResetError, ConnectionError, OSError):
            return
        if raw:
            raise AssertionError(f"连接应已关闭，却收到：{raw!r}")

    async def close(self) -> None:
        self.writer.close()
        try:
            await self.writer.wait_closed()
        except Exception:
            pass


def http_json(
    method: str,
    url: str,
    payload: dict | None = None,
    timeout: float = 5.0,
) -> tuple[int, dict]:
    """同步 HTTP JSON 请求（在测试中通过 asyncio.to_thread 调用）。"""

    data = None
    headers: dict[str, str] = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))


def http_text(url: str, timeout: float = 5.0) -> tuple[int, str]:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.status, response.read().decode("utf-8")


class OnlineServerTests(unittest.IsolatedAsyncioTestCase):
    async def _start_server(self, **kwargs) -> OnlineGameServer:
        kwargs.setdefault("hello_timeout", 1.0)
        kwargs.setdefault("idle_timeout", 5.0)
        server = OnlineGameServer(host="127.0.0.1", port=0, **kwargs)
        await server.start()
        self.addAsyncCleanup(server.shutdown)
        return server

    async def _connect(self, server: OnlineGameServer, name: str | None = None) -> RawClient:
        reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
        client = RawClient(reader, writer)
        self.addAsyncCleanup(client.close)
        await client.send({"type": "hello", "name": name or ""})
        return client

    async def _connect_and_ready_all(self, server: OnlineGameServer, count: int):
        clients = []
        for _ in range(count):
            client = await self._connect(server)
            welcome = await client.recv_until(lambda m: m.get("type") == "welcome")
            clients.append((client, welcome["player_id"]))
        for client, _ in clients:
            await client.send({"type": "ready"})
        for client, _ in clients:
            await client.recv_until(lambda m: m.get("type") == "game_start")
            await client.recv_until(lambda m: m.get("type") == "turn_start")
        return clients

    def test_default_port_constant_is_11451(self):
        self.assertEqual(DEFAULT_PORT, 11451)
        self.assertEqual(PORT, 11451)

    async def test_server_only_imports_selected_plugins(self):
        for selected in ([], ["example"]):
            with self.subTest(selected=selected), patch.object(
                plugins, "_load_folder_by_path", wraps=plugins._load_folder_by_path
            ) as load:
                server = await self._start_server(max_players=2, plugins=selected)
                await self._connect_and_ready_all(server, 2)
                loaded = {call.args[0].name for call in load.call_args_list}
                self.assertEqual(loaded, set(selected))
                self.assertEqual([p.name for p in server.game.plugins], selected)
                self.assertFalse(hasattr(server.game, "buff_manager"))
                self.assertFalse(server.flow.buff_selection_active())
                await server.shutdown()

    async def test_full_turn_flow_broadcasts_result_and_next_state(self):
        server = await self._start_server(max_players=2, starting_knives=1)
        client_a = await self._connect(server, "A")
        welcome_a = await client_a.recv_until(lambda m: m.get("type") == "welcome")
        self.assertEqual(welcome_a["player_id"], "A")
        self.assertEqual(welcome_a["max_players"], 2)

        client_b = await self._connect(server, "B")
        welcome_b = await client_b.recv_until(lambda m: m.get("type") == "welcome")
        self.assertEqual(welcome_b["player_id"], "B")

        joined_a = await client_a.recv_until(lambda m: m.get("type") == "player_joined")
        self.assertEqual(joined_a["player_id"], "B")
        plugins_a = await client_a.recv_until(lambda m: m.get("type") == "plugins")
        plugins_b = await client_b.recv_until(lambda m: m.get("type") == "plugins")
        self.assertEqual(plugins_a["plugins"], [])
        self.assertEqual(plugins_b["plugins"], [])
        lobby_a = await client_a.recv_until(lambda m: m.get("type") == "lobby_full")
        lobby_b = await client_b.recv_until(lambda m: m.get("type") == "lobby_full")
        self.assertEqual(lobby_a["phase"], "ready")
        self.assertEqual(lobby_a["players"], ["A", "B"])
        self.assertEqual(lobby_b["players"], ["A", "B"])

        # 只有 A 准备时保持等待，不开始游戏。
        await client_a.send({"type": "ready"})
        ready_msg_a = await client_a.recv_until(lambda m: m.get("type") == "player_ready")
        ready_msg_b = await client_b.recv_until(lambda m: m.get("type") == "player_ready")
        self.assertEqual(ready_msg_a["ready_players"], ["A"])
        self.assertEqual(ready_msg_a["waiting_players"], ["B"])
        self.assertEqual(ready_msg_b["ready_players"], ["A"])

        # B 也准备后，服务端宣布游戏开始：先是第 0 回合特殊时间状态。
        await client_b.send({"type": "ready"})
        start_a = await client_a.recv_until(lambda m: m.get("type") == "game_start")
        start_b = await client_b.recv_until(lambda m: m.get("type") == "game_start")
        self.assertEqual(start_a["state"]["turn"], 0)
        self.assertEqual(start_a["state"]["time_state"], "special")
        self.assertTrue(start_a["state"]["is_special_time_state"])
        self.assertEqual([p["id"] for p in start_a["state"]["players"]], ["A", "B"])
        self.assertEqual(len(start_a["state"]["skills"]), 20)
        self.assertEqual(start_b["state"]["alive_players"], ["A", "B"])

        # 随后进入第 1 回合（首个可出招回合）。
        turn_start_a = await client_a.recv_until(lambda m: m.get("type") == "turn_start")
        turn_start_b = await client_b.recv_until(lambda m: m.get("type") == "turn_start")
        self.assertEqual(turn_start_a["state"]["turn"], 1)
        self.assertEqual(turn_start_a["state"]["time_state"], "action")
        self.assertFalse(turn_start_a["state"]["is_special_time_state"])
        self.assertEqual(turn_start_b["turn"], 1)

        # 第 1 回合：A 杀 B，B 充电。最后一份出招到达后立即统一结算并广播。
        await client_a.send(
            {"type": "action", "skill_id": "杀", "targets": ["B"], "params": {"knives": 1}}
        )
        accepted_a = await client_a.recv_until(lambda m: m.get("type") == "action_accepted")
        # 客户端只看到自己的出招确认，看不到任何人的提交状态或进度列表。
        self.assertNotIn("submitted", accepted_a)
        self.assertNotIn("waiting", accepted_a)
        with self.assertRaises(asyncio.TimeoutError):
            await client_b.recv(timeout=0.1)

        await client_b.send({"type": "action", "skill_id": "充电"})
        result_a = await client_a.recv_until(lambda m: m.get("type") == "turn_result")
        result_b = await client_b.recv_until(lambda m: m.get("type") == "turn_result")
        self.assertEqual(result_a["turn"], 1)
        self.assertEqual(result_a["next_turn"], 2)
        self.assertEqual(result_a["result"]["actions"]["A"]["skill_id"], "kill")
        self.assertEqual(result_a["result"]["actions"]["B"]["skill_id"], "charge")
        self.assertEqual(result_a["result"]["actions"]["B"]["params"], {})
        self.assertNotIn("amount", result_a["result"]["actions"]["B"])
        self.assertEqual(result_a["result"]["final_damage"]["B"], 1)
        self.assertEqual(result_a["result"]["deaths"], ["B"])
        self.assertTrue(result_a["game_over"])
        self.assertEqual(result_a["winner"], "A")
        self.assertEqual(result_a["state"]["turn"], 2)
        self.assertEqual(result_a["state"]["alive_players"], ["A"])
        self.assertEqual(result_b["state"]["players"][1]["alive"], False)
        self.assertEqual(result_b["state"]["players"][0]["resources"]["knives"], 0)

        # 游戏结束只结束这一局：服务端不关闭，客户端不退出，回到准备阶段开启新一局。
        rematch_a = await client_a.recv_until(lambda m: m.get("type") == "rematch")
        rematch_b = await client_b.recv_until(lambda m: m.get("type") == "rematch")
        self.assertEqual(rematch_a["phase"], "ready")
        self.assertEqual(rematch_a["match_number"], 2)
        self.assertEqual(rematch_a["waiting_players"], ["A", "B"])
        self.assertEqual(rematch_a["state"]["turn"], 0)
        self.assertEqual(rematch_a["state"]["alive_players"], ["A", "B"])
        self.assertEqual(rematch_a["state"]["players"][1]["alive"], True)
        self.assertEqual(rematch_a["state"]["players"][0]["resources"]["knives"], 1)
        self.assertEqual(rematch_b["match_number"], 2)
        self.assertEqual(server.phase, server.PHASE_READY)
        self.assertFalse(server._shutting_down)

        # 同一批客户端无需重连，再次准备即可开始第 2 局。
        await client_a.send({"type": "ready"})
        await client_b.send({"type": "ready"})
        start2_a = await client_a.recv_until(lambda m: m.get("type") == "game_start")
        start2_b = await client_b.recv_until(lambda m: m.get("type") == "game_start")
        self.assertEqual(start2_a["state"]["turn"], 0)
        self.assertEqual(start2_a["state"]["time_state"], "special")
        self.assertEqual(start2_a["state"]["alive_players"], ["A", "B"])
        self.assertEqual(start2_b["state"]["turn"], 0)
        turn2_start_a = await client_a.recv_until(lambda m: m.get("type") == "turn_start")
        turn2_start_b = await client_b.recv_until(lambda m: m.get("type") == "turn_start")
        self.assertEqual(turn2_start_a["state"]["turn"], 1)
        self.assertEqual(turn2_start_b["state"]["turn"], 1)
        self.assertEqual(server.phase, server.PHASE_PLAYING)

    async def test_action_params_and_single_kill_segment_are_handled(self):
        server = await self._start_server(max_players=2, starting_knives=1)
        clients = await self._connect_and_ready_all(server, 2)
        client_a = clients[0][0]
        client_b = clients[1][0]
        server.flow.game.players["A"].add_resource("fish", 1)

        await client_a.send(
            {
                "type": "action",
                "skill_id": "杀",
                "targets": ["B"],
                "params": {"knives": 1, "fish": 1},
            }
        )
        accepted = await client_a.recv_until(
            lambda m: m.get("type") == "action_accepted"
        )
        self.assertNotIn("amount", accepted["action"])
        self.assertEqual(accepted["action"]["params"], {"knives": 1, "fish": 1})

        await client_b.send({"type": "action", "skill_id": "买刀"})
        result = await client_a.recv_until(lambda m: m.get("type") == "turn_result")
        # 刀 1 + 鱼 1 合并为 1 段 2 点，而不是两段各 1 点。
        self.assertEqual(result["result"]["final_segments"]["B"], [2])
        self.assertEqual(result["result"]["hp_loss"]["B"], 1)

    async def test_plugins_are_decided_by_server_and_sent_to_clients(self):
        server = await self._start_server(max_players=2, plugins=["example"])
        client_a = await self._connect(server, "A")
        await client_a.recv_until(lambda m: m.get("type") == "welcome")
        client_b = await self._connect(server, "B")
        await client_b.recv_until(lambda m: m.get("type") == "welcome")

        plugins_a = await client_a.recv_until(lambda m: m.get("type") == "plugins")
        plugins_b = await client_b.recv_until(lambda m: m.get("type") == "plugins")
        for message in (plugins_a, plugins_b):
            self.assertEqual(len(message["plugins"]), 1)
            info = message["plugins"][0]
            self.assertEqual(info["name"], "example")
            self.assertIn("示例插件", info["description"])
            skill_ids = {skill["skill_id"] for skill in info["skills"]}
            self.assertEqual(skill_ids, {"meditate", "fireball"})
            self.assertIn("example", message["message"])

        lobby = await client_a.recv_until(lambda m: m.get("type") == "lobby_full")
        self.assertEqual(lobby["plugins"][0]["name"], "example")

        await client_a.send({"type": "ready"})
        await client_b.send({"type": "ready"})
        start = await client_a.recv_until(lambda m: m.get("type") == "game_start")
        self.assertEqual(start["plugins"][0]["name"], "example")
        self.assertEqual(start["state"]["plugins"][0]["name"], "example")
        skill_ids = {skill["skill_id"] for skill in start["state"]["skills"]}
        self.assertIn("fireball", skill_ids)
        self.assertIn("meditate", skill_ids)
        fireball = next(
            skill for skill in start["state"]["skills"] if skill["skill_id"] == "fireball"
        )
        self.assertEqual(fireball["skill_type"], "伤害")
        self.assertTrue(fireball["supports_self_damage"])

    async def test_capacity_duplicate_and_invalid_messages_are_handled(self):
        server = await self._start_server(max_players=2)

        alice = await self._connect(server, "Alice")
        await alice.recv_until(lambda m: m.get("type") == "welcome")

        duplicate = await self._connect(server, "Alice")
        error = await duplicate.recv_until(lambda m: m.get("type") == "error")
        self.assertEqual(error["code"], "DUPLICATE_PLAYER")
        self.assertTrue(error["fatal"])
        await duplicate.expect_closed()

        bob = await self._connect(server, "Bob")
        await bob.recv_until(lambda m: m.get("type") == "welcome")
        await alice.recv_until(lambda m: m.get("type") == "plugins")
        await alice.recv_until(lambda m: m.get("type") == "lobby_full")
        await bob.recv_until(lambda m: m.get("type") == "plugins")
        await bob.recv_until(lambda m: m.get("type") == "lobby_full")

        # 人数已满：新连接立即收到明确错误并被关闭。
        extra = await self._connect(server, "Carol")
        error = await extra.recv_until(lambda m: m.get("type") == "error")
        self.assertEqual(error["code"], "ROOM_FULL")
        self.assertTrue(error["fatal"])
        await extra.expect_closed()

        # 非法 JSON / 未知消息：返回非致命错误，连接仍可继续使用。
        await alice.send_raw("{not json}\n")
        error = await alice.recv_until(lambda m: m.get("type") == "error")
        self.assertEqual(error["code"], "INVALID_JSON")
        self.assertFalse(error["fatal"])

        await alice.send({"type": "unknown_type"})
        error = await alice.recv_until(lambda m: m.get("type") == "error")
        self.assertEqual(error["code"], "UNKNOWN_MESSAGE")
        self.assertFalse(error["fatal"])

        await alice.send({"type": "ready"})
        ready_msg = await alice.recv_until(lambda m: m.get("type") == "player_ready")
        self.assertEqual(ready_msg["ready_players"], ["Alice"])

    async def test_hello_timeout_and_idle_timeout(self):
        server = await self._start_server(
            max_players=2, hello_timeout=0.25, idle_timeout=0.25
        )

        reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
        silent = RawClient(reader, writer)
        self.addAsyncCleanup(silent.close)
        error = await silent.recv_until(lambda m: m.get("type") == "error", timeout=2.0)
        self.assertEqual(error["code"], "HELLO_TIMEOUT")
        self.assertTrue(error["fatal"])
        await silent.expect_closed()

        idle = await self._connect(server, "IdlePlayer")
        await idle.recv_until(lambda m: m.get("type") == "welcome")
        error = await idle.recv_until(lambda m: m.get("type") == "error", timeout=2.0)
        self.assertEqual(error["code"], "IDLE_TIMEOUT")
        self.assertTrue(error["fatal"])
        await idle.expect_closed()

    async def test_invalid_action_and_duplicate_action_are_rejected(self):
        server = await self._start_server(max_players=2)
        clients = await self._connect_and_ready_all(server, 2)
        (client_a, _), (client_b, _) = clients

        await client_a.send({"type": "action", "skill_id": "防御", "amount": 1})
        error = await client_a.recv_until(lambda m: m.get("type") == "error")
        self.assertEqual(error["code"], "INVALID_ACTION")
        self.assertIn("params", error["message"])

        await client_a.send(
            {"type": "action", "skill_id": "杀", "targets": ["B"], "params": {"knives": 1}}
        )
        error = await client_a.recv_until(lambda m: m.get("type") == "error")
        self.assertEqual(error["code"], "INVALID_ACTION")
        self.assertFalse(error["fatal"])

        await client_a.send({"type": "action", "skill_id": "买刀"})
        await client_a.recv_until(lambda m: m.get("type") == "action_accepted")
        # 其他玩家不会收到 A 的提交进度。
        with self.assertRaises(asyncio.TimeoutError):
            await client_b.recv(timeout=0.1)

        await client_a.send({"type": "action", "skill_id": "充电"})
        error = await client_a.recv_until(lambda m: m.get("type") == "error")
        self.assertEqual(error["code"], "DUPLICATE_ACTION")

        await client_b.send({"type": "action", "skill_id": "买刀"})
        result = await client_a.recv_until(lambda m: m.get("type") == "turn_result")
        self.assertEqual(result["turn"], 1)
        self.assertFalse(result["game_over"])
        self.assertEqual(result["state"]["turn"], 2)

    async def test_disconnect_preserves_ready_players_and_allows_refill(self):
        server = await self._start_server(max_players=2)
        a = await self._connect(server, "A")
        b = await self._connect(server, "B")
        await a.recv_until(lambda m: m["type"] == "lobby_full")
        await a.send({"type": "ready"})
        await a.recv_until(lambda m: m["type"] == "player_ready")
        await b.close()
        left = await a.recv_until(lambda m: m["type"] == "player_left")
        self.assertEqual(left["message"], "B退出游戏")
        self.assertEqual(left["ready_players"], ["A"])
        self.assertEqual(left["state"]["alive_players"], ["A"])
        self.assertEqual(server.phase, server.PHASE_READY)
        c = await self._connect(server, "C")
        await c.recv_until(lambda m: m["type"] == "lobby_full")
        await c.send({"type": "ready"})
        start = await a.recv_until(lambda m: m["type"] == "turn_start")
        self.assertEqual(start["state"]["alive_players"], ["A", "C"])

    async def test_disconnect_skips_missing_action_and_removes_at_turn_boundary(self):
        server = await self._start_server(max_players=3, starting_knives=1)
        (a, _), (b, _), (c, _) = await self._connect_and_ready_all(server, 3)
        await a.send({"type": "action", "skill_id": "kill", "targets": ["C"], "params": {"knives": 1}})
        await a.recv_until(lambda m: m["type"] == "action_accepted")
        await c.close()
        left = await a.recv_until(lambda m: m["type"] == "player_left")
        self.assertEqual(left["message"], "C退出游戏")
        self.assertIn("C", server.game.players)
        await b.send({"type": "action", "skill_id": "buy_water"})
        turn = await a.recv_until(lambda m: m["type"] == "turn_result")
        self.assertEqual(turn["state"]["turn"], 2)
        self.assertEqual(list(server.game.players), ["A", "B"])
        self.assertEqual(turn["result"]["attacks"][0]["targets"], ["C"])
        self.assertEqual(turn["result"]["departed"][0]["hp"], 0)
        self.assertEqual(turn["result"]["hp_before_damage"]["C"], 1)
        self.assertNotIn("C", turn["result"]["actions"])
        await a.send({"type": "action", "skill_id": "buy_knife"})
        await a.recv_until(lambda m: m["type"] == "action_accepted")
        await a.close()
        await b.recv_until(lambda m: m["type"] == "player_left" and m["player_id"] == "A")
        await b.send({"type": "action", "skill_id": "defend"})
        result = await b.recv_until(lambda m: m["type"] == "turn_result" and m["turn"] == 2)
        self.assertEqual(result["result"]["actions"]["A"]["skill_id"], "buy_knife")
        self.assertEqual(result["winner"], "B")
        self.assertEqual(result["result"]["winner"], "B")
        rematch = await b.recv_until(lambda m: m["type"] == "rematch")
        self.assertEqual(rematch["waiting_players"], ["B"])

    async def test_last_waiting_player_leaves_in_ready_and_playing(self):
        server = await self._start_server(max_players=3)
        a = await self._connect(server, "A")
        b = await self._connect(server, "B")
        c = await self._connect(server, "C")
        await a.recv_until(lambda m: m["type"] == "lobby_full")
        for client in (a, b):
            await client.send({"type": "ready"})
        await a.recv_until(lambda m: m["type"] == "player_ready" and m["waiting_players"] == ["C"])
        await c.close()
        turn = await a.recv_until(lambda m: m["type"] == "turn_start")
        self.assertEqual(turn["state"]["alive_players"], ["A", "B"])
        await a.send({"type": "action", "skill_id": "buy_knife"})
        await a.recv_until(lambda m: m["type"] == "action_accepted")
        await b.close()
        result = await a.recv_until(lambda m: m["type"] == "turn_result")
        self.assertEqual(result["winner"], "A")
        self.assertEqual(result["state"]["alive_players"], ["A"])
        await a.recv_until(lambda m: m["type"] == "rematch")
        await a.send({"type": "ping"})
        await a.recv_until(lambda m: m["type"] == "pong")

    async def test_disconnect_in_lobby_notifies_others(self):
        server = await self._start_server(max_players=3)
        client_a = await self._connect(server, "A")
        client_b = await self._connect(server, "B")
        await client_a.recv_until(lambda m: m.get("type") == "welcome")
        await client_b.recv_until(lambda m: m.get("type") == "welcome")
        await client_a.recv_until(lambda m: m.get("type") == "player_joined")

        await client_b.close()
        left = await client_a.recv_until(lambda m: m.get("type") == "player_left")
        self.assertEqual(left["player_id"], "B")
        self.assertEqual(left["players"], ["A"])
        self.assertEqual(server.phase, server.PHASE_LOBBY)

    async def test_server_shutdown_notifies_clients(self):
        server = await self._start_server(max_players=2)
        client_a = await self._connect(server, "A")
        await client_a.recv_until(lambda m: m.get("type") == "welcome")
        await server.shutdown("测试关闭")
        message = await client_a.recv_until(lambda m: m.get("type") == "server_shutdown")
        self.assertEqual(message["message"], "测试关闭")
        await client_a.expect_closed()


class OnlineWebGuiTests(unittest.IsolatedAsyncioTestCase):
    async def _start_server(self, **kwargs) -> OnlineGameServer:
        kwargs.setdefault("hello_timeout", 1.0)
        kwargs.setdefault("idle_timeout", 5.0)
        server = OnlineGameServer(host="127.0.0.1", port=0, **kwargs)
        await server.start()
        self.addAsyncCleanup(server.shutdown)
        return server

    async def _wait_state(self, app: ClientWebServer, predicate, timeout: float = 3.0) -> dict:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        url = f"http://127.0.0.1:{app.port}/api/state"
        last: dict | None = None
        while loop.time() < deadline:
            status, data = await asyncio.to_thread(http_json, "GET", url)
            self.assertEqual(status, 200)
            last = data
            if predicate(data):
                return data
            await asyncio.sleep(0.05)
        raise AssertionError(f"等待客户端 Web 状态超时，最后状态：{last!r}")

    async def test_server_dashboard_exposes_status_logs_and_shutdown(self):
        server = await self._start_server(max_players=2, plugins=["example"])
        dashboard = ServerDashboard(server, host="127.0.0.1", port=0)
        dashboard.start()
        self.addCleanup(dashboard.stop)
        base = f"http://127.0.0.1:{dashboard.port}"

        status, body = await asyncio.to_thread(http_text, base + "/")
        self.assertEqual(status, 200)
        self.assertIn("在线服务端控制台", body)
        self.assertIn("关闭服务端", body)

        status, data = await asyncio.to_thread(http_json, "GET", base + "/api/status")
        self.assertEqual(status, 200)
        self.assertEqual(data["phase"], "lobby")
        self.assertEqual(data["max_players"], 2)
        self.assertEqual(data["port"], server.port)
        self.assertEqual(data["plugin_specs"], ["example"])

        reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
        client = RawClient(reader, writer)
        self.addAsyncCleanup(client.close)
        await client.send({"type": "hello", "name": "Alice"})
        await client.recv_until(lambda m: m.get("type") == "welcome")

        status, data = await asyncio.to_thread(http_json, "GET", base + "/api/status")
        self.assertEqual(status, 200)
        self.assertEqual(data["player_count"], 1)
        self.assertEqual(data["players"][0]["id"], "Alice")

        status, logs_data = await asyncio.to_thread(http_json, "GET", base + "/api/logs")
        self.assertEqual(status, 200)
        self.assertTrue(any("Alice" in line for line in logs_data["logs"]))

        status, closed = await asyncio.to_thread(http_json, "POST", base + "/api/shutdown", {})
        self.assertEqual(status, 200)
        self.assertTrue(closed["ok"])
        await asyncio.wait_for(server.wait_closed(), timeout=2.0)
        self.assertEqual(server.phase, server.PHASE_CLOSED)

    async def test_client_web_gui_full_flow_and_result_screen(self):
        server = await self._start_server(max_players=2, starting_knives=1)
        app_a = ClientWebServer(host="127.0.0.1", port=0)
        app_a.start()
        # 断开客户端时服务端事件循环仍需处理 TCP 关闭。
        self.addAsyncCleanup(asyncio.to_thread, app_a.stop)
        app_b = ClientWebServer(host="127.0.0.1", port=0)
        app_b.start()
        self.addAsyncCleanup(asyncio.to_thread, app_b.stop)
        base_a = f"http://127.0.0.1:{app_a.port}"
        base_b = f"http://127.0.0.1:{app_b.port}"

        status, page = await asyncio.to_thread(http_text, base_a + "/")
        self.assertEqual(status, 200)
        self.assertIn("在线对战", page)
        self.assertIn("使用自伤", page)
        # 新增界面元素：生命值面板、可展开资源板块、总结果页与继续按钮、死亡提示。
        for text in ("你的生命", "所有玩家生命值", "点击展开全部资源", "result-screen", "继续", "你已死亡",
                     "player-detail", "player-detail-close", "renderPlayerDetail", "data-player-id"):
            self.assertIn(text, page)
        # 出招控件右侧的“详情”按钮与右滑出招详情抽屉。
        for text in ("skill-detail-toggle", "skill-detail-drawer", "出招详情",
                     "skill-detail-inner", "setSkillDetailOpen", "skill-detail-label", ">详情<"):
            self.assertIn(text, page)

        status, defaults = await asyncio.to_thread(http_json, "GET", base_a + "/api/defaults")
        self.assertEqual(status, 200)
        self.assertEqual(defaults["port"], 11451)

        status, state = await asyncio.to_thread(
            http_json,
            "POST",
            base_a + "/api/connect",
            {"host": "127.0.0.1", "port": server.port, "name": "Alice"},
        )
        self.assertEqual(status, 200)
        self.assertTrue(state["connected"])
        self.assertEqual(state["player_id"], "Alice")

        status, state = await asyncio.to_thread(
            http_json,
            "POST",
            base_b + "/api/connect",
            {"host": "127.0.0.1", "port": server.port, "name": "Bob"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(state["player_id"], "Bob")

        state_a = await self._wait_state(app_a, lambda d: d["phase"] == "ready")
        state_b = await self._wait_state(app_b, lambda d: d["phase"] == "ready")
        self.assertEqual(state_a["max_players"], 2)
        self.assertNotIn("submitted", state_a)
        self.assertNotIn("waiting", state_a)
        self.assertNotIn("submitted", state_b)
        self.assertNotIn("waiting", state_b)

        status, state = await asyncio.to_thread(http_json, "POST", base_a + "/api/ready", {})
        self.assertEqual(status, 200)
        self.assertTrue(state["ready_sent"])
        status, state = await asyncio.to_thread(http_json, "POST", base_b + "/api/ready", {})
        self.assertEqual(status, 200)

        await self._wait_state(app_a, lambda d: d["phase"] == "playing")
        await self._wait_state(app_b, lambda d: d["phase"] == "playing")

        status, state_a = await asyncio.to_thread(
            http_json,
            "POST",
            base_a + "/api/action",
            {"skill_id": "杀", "targets": ["Bob"], "params": {"knives": 1}},
        )
        self.assertEqual(status, 200)
        self.assertTrue(state_a["action_submitted"])
        self.assertNotIn("submitted", state_a)
        self.assertNotIn("waiting", state_a)

        # B 的界面上看不到 A 是否已提交出招。
        status, state_b = await asyncio.to_thread(http_json, "GET", base_b + "/api/state")
        self.assertEqual(status, 200)
        self.assertFalse(state_b["action_submitted"])
        self.assertNotIn("submitted", state_b)
        self.assertNotIn("waiting", state_b)

        status, state_b = await asyncio.to_thread(
            http_json,
            "POST",
            base_b + "/api/action",
            {"skill_id": "充电"},
        )
        self.assertEqual(status, 200)

        # 本局结束后客户端不退出：先展示“本回合结算结果”界面（可继续，60 秒后自动继续），
        # 胜利/总结果界面在此之后才显示。
        ready_a = await self._wait_state(
            app_a,
            lambda d: d["phase"] == "ready" and d["show_round_result_screen"],
        )
        ready_b = await self._wait_state(
            app_b,
            lambda d: d["phase"] == "ready" and d["show_round_result_screen"],
        )
        self.assertEqual(ready_a["last_result"]["winner"], "Alice")
        self.assertEqual(ready_b["last_result"]["winner"], "Alice")
        self.assertTrue(ready_a["last_result"]["game_over"])
        self.assertFalse(ready_a["ready_sent"])
        self.assertFalse(ready_a["server_closed"])
        self.assertEqual(ready_a["state"]["turn"], 0)
        self.assertEqual(ready_a["state"]["alive_players"], ["Alice", "Bob"])
        self.assertEqual(server.phase, server.PHASE_READY)
        self.assertFalse(server._shutting_down)

        # 每回合结算结果界面：round_result + 60 秒倒计时；总结果界面在其后。
        self.assertTrue(ready_a["show_round_result_screen"])
        self.assertEqual(ready_a["round_result"]["turn"], 1)
        self.assertEqual(ready_a["round_result"]["winner"], "Alice")
        self.assertEqual(ready_a["round_result"]["before_players"][1]["hp"], 1)
        self.assertEqual(ready_a["round_result"]["state"]["players"][1]["hp"], 0)
        self.assertEqual(ready_a["round_result"]["result"]["attack_hits"][0]["target"], "Bob")
        self.assertGreater(ready_a["round_result_remaining"], 0)
        self.assertLessEqual(ready_a["round_result_remaining"], 60)
        self.assertTrue(ready_a["show_result_screen"])
        self.assertIsNotNone(ready_a["last_match"])
        self.assertEqual(ready_a["last_match"]["winner"], "Alice")
        self.assertEqual(len(ready_a["last_match"]["rounds"]), 1)
        self.assertEqual(ready_a["last_match"]["final_state"]["alive_players"], ["Alice"])

        # 未确认本回合结算结果前，不能直接进入总结果继续。
        status, blocked = await asyncio.to_thread(
            http_json, "POST", base_a + "/api/continue", {}
        )
        self.assertEqual(status, 400)
        self.assertIn("error", blocked)

        # 点击“继续”关闭本回合结算结果界面，之后才显示总结果界面。
        status, after_round_a = await asyncio.to_thread(
            http_json, "POST", base_a + "/api/round_continue", {}
        )
        self.assertEqual(status, 200)
        self.assertFalse(after_round_a["show_round_result_screen"])
        self.assertTrue(after_round_a["show_result_screen"])
        status, _ = await asyncio.to_thread(
            http_json, "POST", base_b + "/api/round_continue", {}
        )
        self.assertEqual(status, 200)

        # 再点击总结果界面的“继续”才回到准备界面。
        status, after_continue = await asyncio.to_thread(
            http_json, "POST", base_a + "/api/continue", {}
        )
        self.assertEqual(status, 200)
        self.assertFalse(after_continue["show_result_screen"])
        self.assertEqual(after_continue["phase"], "ready")
        status, _ = await asyncio.to_thread(http_json, "POST", base_b + "/api/continue", {})
        self.assertEqual(status, 200)

        # 同一批 Web 客户端再次准备即可开始下一局，服务端保持运行。
        status, _ = await asyncio.to_thread(http_json, "POST", base_a + "/api/ready", {})
        self.assertEqual(status, 200)
        status, _ = await asyncio.to_thread(http_json, "POST", base_b + "/api/ready", {})
        self.assertEqual(status, 200)
        await self._wait_state(app_a, lambda d: d["phase"] == "playing")
        await self._wait_state(app_b, lambda d: d["phase"] == "playing")
        self.assertEqual(server.phase, server.PHASE_PLAYING)

    async def test_client_web_reports_connection_error(self):
        import socket as socket_module

        probe = socket_module.socket()
        probe.bind(("127.0.0.1", 0))
        unused = probe.getsockname()[1]
        probe.close()

        app = ClientWebServer(host="127.0.0.1", port=0)
        app.start()
        self.addCleanup(app.stop)
        status, data = await asyncio.to_thread(
            http_json,
            "POST",
            f"http://127.0.0.1:{app.port}/api/connect",
            {"host": "127.0.0.1", "port": unused, "name": "A"},
        )
        self.assertEqual(status, 400)
        self.assertIn("error", data)
        status, state = await asyncio.to_thread(
            http_json, "GET", f"http://127.0.0.1:{app.port}/api/state"
        )
        self.assertEqual(status, 200)
        self.assertFalse(state["connected"])
        self.assertIn("连接", state["error"])


if __name__ == "__main__":
    unittest.main()
