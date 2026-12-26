"""简易前端会话与 HTTP 接口测试。"""

from __future__ import annotations

import json
import threading
import unittest
from urllib import error, request

from clapgame import InvalidActionError
from clapgame.web.server import GameSession, create_server


class GameSessionTests(unittest.TestCase):
    def test_player_count_and_starting_resources(self):
        session = GameSession(
            player_count=2,
            starting_knives=2,
            starting_electricity=1,
        )
        state = session.state()

        self.assertEqual([player["id"] for player in state["players"]], ["A", "B"])
        self.assertEqual(
            state["players"][0]["resources"],
            {"knives": 2, "electricity": 1},
        )
        self.assertEqual(state["turn"], 0)
        self.assertFalse(state["can_resolve"])
        self.assertEqual(len(state["skills"]), 14)
        skill_ids = {skill["skill_id"] for skill in state["skills"]}
        for skill_id in (
            "discharge",
            "worship",
            "wormhole",
            "black_hole",
            "quasar",
        ):
            self.assertIn(skill_id, skill_ids)
        self.assertNotIn("suicide", skill_ids)
        skills = {skill["skill_id"]: skill for skill in state["skills"]}
        self.assertEqual(skills["buy_knife"]["skill_type"], "购买基础资源")
        self.assertEqual(skills["charge"]["skill_type"], "购买基础资源")
        self.assertEqual(skills["kill"]["skill_type"], "伤害")
        self.assertTrue(skills["kill"]["supports_self_damage"])
        self.assertFalse(skills["buy_knife"]["supports_self_damage"])
        self.assertNotEqual(skills["worship"]["skill_type"], "购买基础资源")
        self.assertEqual(
            state["players"][0]["resource_items"],
            [{"name": "刀", "amount": 2}, {"name": "电", "amount": 1}],
        )

    def test_resource_items_hide_zero_resources(self):
        session = GameSession(player_count=2)
        state = session.state()

        self.assertEqual(state["players"][0]["resource_items"], [])

    def test_submit_cancel_and_resolve(self):
        session = GameSession(player_count=2, starting_knives=1)

        state = session.submit("A", "杀", targets=["B"], amount=1)
        self.assertIsNotNone(state["players"][0]["pending"])
        self.assertFalse(state["can_resolve"])

        state = session.cancel("A")
        self.assertIsNone(state["players"][0]["pending"])

        session.submit("A", "杀", targets=["B"], amount=1)
        state = session.submit("B", "买刀")
        self.assertTrue(state["can_resolve"])

        state = session.resolve()
        self.assertEqual(state["turn"], 2)
        self.assertFalse(state["players"][1]["alive"])
        self.assertEqual(state["history"][0]["final_damage"]["B"], 1)
        self.assertEqual(state["history"][0]["final_segments"]["B"], [1])
        self.assertEqual(state["history"][0]["hp_loss"], {"B": 1})

    def test_winner_and_game_over_in_state(self):
        session = GameSession(player_count=2, starting_knives=1)

        session.submit("A", "杀", targets=["B"], amount=1)
        session.submit("B", "买刀")
        state = session.resolve()

        self.assertEqual(state["winner"], "A")
        self.assertTrue(state["game_over"])
        self.assertFalse(state["can_resolve"])
        self.assertEqual(state["history"][0]["winner"], "A")

    def test_submit_with_use_self_damage(self):
        session = GameSession(player_count=2, starting_knives=1)

        state = session.submit(
            "A", "杀", targets=["B"], amount=1, use_self_damage=True
        )
        pending = state["players"][0]["pending"]
        self.assertTrue(pending["use_self_damage"])
        self.assertTrue(pending["self_damage"])

        session.submit("B", "买刀")
        state = session.resolve()
        self.assertFalse(state["players"][0]["alive"])
        self.assertTrue(state["players"][1]["alive"])
        self.assertEqual(state["winner"], "B")
        history = state["history"][0]
        self.assertTrue(history["actions"]["A"]["use_self_damage"])
        self.assertEqual(history["packets"][0]["damage_type"], "self")

    def test_submit_accepts_params_and_exposes_param_costs(self):
        session = GameSession(player_count=3, starting_knives=2)
        skills = {skill["skill_id"]: skill for skill in session.state()["skills"]}
        self.assertEqual(skills["kill"]["cost"]["param_costs"]["fish"], "fish")
        self.assertTrue(skills["eat_fish"]["usable_when_dead"])
        self.assertFalse(skills["kill"]["usable_when_dead"])

        session.engine.players["A"].add_resource("fish", 1)
        state = session.submit(
            "A",
            "杀",
            targets=["B"],
            params={"fish": 1},
        )
        self.assertEqual(state["players"][0]["pending"]["params"], {"fish": 1})

    def test_dead_player_can_submit_eat_fish(self):
        session = GameSession(player_count=3, starting_knives=2)

        session.submit("B", "杀", targets=["A"], amount=1)
        session.submit("A", "买刀")
        session.submit("C", "买刀")
        state = session.resolve()
        self.assertFalse(state["players"][0]["alive"])

        session.engine.players["A"].add_resource("roast_fish", 1)
        state = session.submit("A", "吃鱼")
        self.assertIsNotNone(state["players"][0]["pending"])
        self.assertEqual(state["players"][0]["pending"]["skill_id"], "eat_fish")

        session.submit("B", "买刀")
        session.submit("C", "买刀")
        state = session.resolve()
        self.assertTrue(state["players"][0]["alive"])
        self.assertEqual(state["players"][0]["hp"], 1)
        self.assertEqual(
            state["history"][-1]["revives"][0]["reason"],
            "skill",
        )

    def test_non_damage_skill_rejects_use_self_damage(self):
        session = GameSession(player_count=2, starting_knives=1)

        with self.assertRaises(InvalidActionError):
            session.submit("A", "买刀", use_self_damage=True)

    def test_example_plugin_skills_are_exposed(self):
        session = GameSession(player_count=2, use_example_plugin=True)
        skill_ids = {skill["skill_id"] for skill in session.state()["skills"]}

        self.assertIn("meditate", skill_ids)
        self.assertIn("fireball", skill_ids)

    def test_invalid_player_count_is_rejected(self):
        with self.assertRaises(ValueError):
            GameSession(player_count=0)
        with self.assertRaises(ValueError):
            GameSession(player_count=21)

    def test_invalid_resources_are_rejected(self):
        with self.assertRaises(ValueError):
            GameSession(starting_knives=-1)
        with self.assertRaises(ValueError):
            GameSession(starting_electricity=100)


class WebServerTests(unittest.TestCase):
    def setUp(self):
        self.server = create_server(port=0, player_count=2)
        self.thread = threading.Thread(
            target=self.server.serve_forever,
            daemon=True,
        )
        self.thread.start()
        host, port = self.server.server_address[:2]
        self.base_url = f"http://{host}:{port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def _request(self, path: str, payload: dict | None = None):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = request.Request(
            self.base_url + path,
            data=data,
            headers=headers,
        )
        with request.urlopen(req) as response:
            return response.status, response.read().decode("utf-8")

    def test_index_and_full_api_flow(self):
        status, body = self._request("/")
        self.assertEqual(status, 200)
        self.assertIn("ClapGame 简易前端", body)
        self.assertIn("查看资源", body)
        self.assertIn("resource-menu", body)
        self.assertIn("使用自伤", body)
        self.assertIn("技能类型", body)

        status, body = self._request("/api/state")
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertEqual([player["id"] for player in state["players"]], ["A", "B"])
        self.assertEqual(state["players"][0]["resource_items"], [])

        status, body = self._request(
            "/api/new",
            {
                "player_count": 2,
                "starting_knives": 1,
                "starting_electricity": 0,
                "use_example_plugin": False,
            },
        )
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertEqual(state["players"][0]["resources"]["knives"], 1)

        status, body = self._request(
            "/api/submit",
            {"player_id": "A", "skill_id": "杀", "targets": ["B"], "amount": 1},
        )
        self.assertEqual(status, 200)
        self.assertIsNotNone(json.loads(body)["players"][0]["pending"])

        status, body = self._request("/api/cancel", {"player_id": "A"})
        self.assertEqual(status, 200)
        self.assertIsNone(json.loads(body)["players"][0]["pending"])

        self._request(
            "/api/submit",
            {"player_id": "A", "skill_id": "杀", "targets": ["B"], "amount": 1},
        )
        status, body = self._request(
            "/api/submit",
            {"player_id": "B", "skill_id": "买刀"},
        )
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["can_resolve"])

        status, body = self._request("/api/resolve", {})
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertEqual(state["turn"], 2)
        self.assertFalse(state["players"][1]["alive"])
        self.assertEqual(state["winner"], "A")
        self.assertTrue(state["game_over"])
        self.assertFalse(state["can_resolve"])

    def test_api_errors_return_400(self):
        with self.assertRaises(error.HTTPError) as caught:
            self._request(
                "/api/submit",
                {"player_id": "A", "skill_id": "杀", "targets": ["B"], "amount": 1},
            )
        self.assertEqual(caught.exception.code, 400)
        payload = json.loads(caught.exception.read().decode("utf-8"))
        self.assertIn("error", payload)

        with self.assertRaises(error.HTTPError) as caught:
            self._request(
                "/api/new",
                {"player_count": 0},
            )
        self.assertEqual(caught.exception.code, 400)

    def test_params_through_http_api(self):
        self._request(
            "/api/new",
            {"player_count": 2, "starting_knives": 0, "starting_electricity": 0},
        )
        self.server.session.engine.players["A"].add_resource("fish", 1)
        self.server.session.engine.players["A"].add_resource("knives", 1)

        status, body = self._request(
            "/api/submit",
            {
                "player_id": "A",
                "skill_id": "杀",
                "targets": ["B"],
                "amount": 1,
                "params": {"fish": 1},
            },
        )
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertEqual(state["players"][0]["pending"]["params"], {"fish": 1})

        self._request(
            "/api/submit",
            {"player_id": "B", "skill_id": "买刀"},
        )
        status, body = self._request("/api/resolve", {})
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertFalse(state["players"][1]["alive"])
        self.assertEqual(state["history"][0]["final_segments"]["B"], [2])
        self.assertEqual(state["history"][0]["hp_loss"]["B"], 1)
        self.assertEqual(state["winner"], "A")

    def test_use_self_damage_through_http_api(self):
        self._request(
            "/api/new",
            {
                "player_count": 2,
                "starting_knives": 1,
                "starting_electricity": 0,
                "use_example_plugin": False,
            },
        )
        status, body = self._request(
            "/api/submit",
            {
                "player_id": "A",
                "skill_id": "杀",
                "targets": ["B"],
                "amount": 1,
                "use_self_damage": True,
            },
        )
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertTrue(state["players"][0]["pending"]["use_self_damage"])
        self.assertTrue(state["players"][0]["pending"]["self_damage"])

        with self.assertRaises(error.HTTPError) as caught:
            self._request(
                "/api/submit",
                {
                    "player_id": "B",
                    "skill_id": "买刀",
                    "use_self_damage": True,
                },
            )
        self.assertEqual(caught.exception.code, 400)

        self._request(
            "/api/submit",
            {"player_id": "B", "skill_id": "买刀"},
        )
        status, body = self._request("/api/resolve", {})
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertFalse(state["players"][0]["alive"])
        self.assertEqual(state["winner"], "B")
        self.assertTrue(state["history"][0]["actions"]["A"]["use_self_damage"])
        self.assertEqual(state["history"][0]["packets"][0]["damage_type"], "self")


if __name__ == "__main__":
    unittest.main()
