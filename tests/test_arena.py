"""水墨牌桌为可选客户端，使用与默认页面相同的桥接和联机规则。"""

import time
import unittest
import urllib.error
import urllib.request

from clapgame.online.arena import practice_table
from clapgame.online.client_web import CLIENT_PAGE_FILE, ClientWebServer


class ArenaTests(unittest.TestCase):
    def setUp(self):
        self.app = ClientWebServer(port=0)
        self.app.start()
        self.addCleanup(self.app.stop)
        self.base = f"http://127.0.0.1:{self.app.port}"

    def test_separate_page_and_assets(self):
        with urllib.request.urlopen(self.base + "/", timeout=3) as response:
            self.assertEqual(response.read(), CLIENT_PAGE_FILE.read_bytes())
        for path in ("/arena", "/arena/"):
            with urllib.request.urlopen(self.base + path, timeout=3) as response:
                html = response.read().decode()
                self.assertEqual(response.headers.get_content_type(), "text/html")
            for src, mime in (
                ("/arena/arena.css", "text/css"),
                ("/arena/ink.js", "text/javascript"),
                ("/arena/arena.js", "text/javascript"),
                ("/game_ui.js", "text/javascript"),
                ("/game_ui.css", "text/css"),
                ("/choice_filters.js", "text/javascript"),
            ):
                self.assertIn(src, html)
                with urllib.request.urlopen(self.base + src, timeout=3) as asset:
                    self.assertEqual(asset.headers.get_content_type(), mime)
                    self.assertTrue(asset.read())
        with self.assertRaises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(self.base + "/arena/unknown.js", timeout=3)
        self.assertEqual(error.exception.code, 404)
        error.exception.close()

    def _wait_for(self, condition):
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            state = self.app.snapshot()
            if condition(state):
                return state
            time.sleep(0.02)
        self.fail(f"未等到预计状态，当前阶段 {state['phase']}，错误 {state['error']}")

    def test_practice_uses_online_flow_and_closes_during_result(self):
        with practice_table(self.app):
            start = self._wait_for(lambda s: s["phase"] == "playing")
            self.assertEqual(len(start["players"]), 4)
            self.assertEqual(start["state"]["turn"], 1)
            self.app.action({"skill_id": "buy_fish"})
            result = self._wait_for(lambda s: s["show_round_result_screen"])
            actions = result["round_result"]["result"]["actions"]
            self.assertEqual(set(actions), set(start["players"]))
            self.assertEqual(actions[start["player_id"]]["skill_id"], "buy_fish")
            with self.assertRaisesRegex(ValueError, "结算结果"):
                self.app.action({"skill_id": "buy_knife"})
            self.assertEqual(self.app.continue_round_result()["state"]["turn"], 2)
            self.app.action({"skill_id": "defend"})
            self._wait_for(lambda s: s["show_round_result_screen"])
        self._wait_for(lambda s: not s["connected"])
