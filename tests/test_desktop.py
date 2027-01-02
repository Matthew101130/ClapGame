"""桌面水墨界面与启动参数的回归测试。"""

import time
import unittest
import urllib.request
from unittest.mock import patch

from clapgame.online import app, client_desktop
from clapgame.online.desktop_theme import draw_launcher
from clapgame.online.server_gui import ServerGuiApp


class DesktopEntryTests(unittest.TestCase):
    def test_unified_client_opens_arena_and_preserves_browser_root(self):
        def check(url, title, width, height):
            self.assertTrue(url.endswith("/arena"))
            self.assertEqual((title, width, height), ("夜局", 1100, 720))
            with urllib.request.urlopen(url, timeout=3) as page:
                self.assertIn(b"/arena/arena.js", page.read())
            with urllib.request.urlopen(url.removesuffix("arena"), timeout=3) as page:
                self.assertNotIn(b"/arena/arena.js", page.read())

        with patch.object(client_desktop, "_open_with_pywebview", side_effect=check) as window:
            self.assertEqual(app.main([
                "--mode=client", "--engine", "pywebview", "--title", "夜局",
                "--width", "1100", "--height", "720",
            ]), 0)
            window.assert_called_once()

    def test_desktop_opening_a_root_url_uses_arena(self):
        with patch.object(client_desktop, "_open_with_pywebview") as window:
            client_desktop.open_client_window("http://127.0.0.1:11453/")
            self.assertEqual(window.call_args.args[0], "http://127.0.0.1:11453/arena")

    def test_headless_preserves_web_options(self):
        with patch("clapgame.online.server.main", return_value=0) as run:
            self.assertEqual(app.main(["server", "--headless", "--web-port", "4950"]), 0)
            options = run.call_args.args[0]
            self.assertEqual(options[options.index("--web-port") + 1], "4950")


class DesktopWindowTests(unittest.TestCase):
    def setUp(self):
        try:
            import tkinter as tk
        except ImportError:
            self.skipTest("当前环境无 Tk")
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"无法创建 Tk 窗口：{exc}")
        self.root.withdraw()
        self.addCleanup(self._close_window)
        self.tk = tk

    def _close_window(self):
        if hasattr(self, "gui"):
            self.gui.on_close()
        else:
            self.root.destroy()

    def _button(self, window, text):
        pending = [window]
        while pending:
            widget = pending.pop()
            if isinstance(widget, self.tk.Button) and widget["text"] == text:
                return widget
            pending.extend(widget.winfo_children())
        self.fail(f"未找到 {text}")

    def test_launcher_routes(self):
        choices = []
        draw_launcher(self.root, lambda *cmd: choices.append(cmd))
        for name in ("启动客户端", "启动服务端", "本地试玩"):
            self._button(self.root, name).invoke()
        self.assertEqual(choices, [("client",), ("server",), ("client", "--practice")])

    def test_server_plugin_and_lifecycle(self):
        self.gui = gui = ServerGuiApp(self.root, {"port": 0, "players": 3})
        for label, expected in (("取消", []), ("确定", ["example"])):
            gui.open_plugin_window()
            dict(gui.plugin_checks)["example"].set(True)
            self._button(gui.plugin_window, label).invoke()
            self.assertEqual(gui.selected_plugins, expected)
        with patch.object(gui.messagebox, "showerror") as error:
            gui.start_btn.invoke()
            error.assert_not_called()
        self.assertTrue(gui.runner.is_alive())
        self.assertTrue(gui.runner.server.port)
        self.assertEqual(gui.plugin_btn["state"], "disabled")
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and "0 / 3" not in gui.info_var.get():
            gui._refresh_info()
            time.sleep(.01)
        self.assertIn("0 / 3", gui.info_var.get())
        self.assertIn(str(gui.runner.server.port), gui.status_var.get())
        gui.stop_btn.invoke()
        self.assertIsNone(gui.runner)
        self.assertEqual(gui.start_btn["state"], "normal")
        self.assertEqual(gui.plugin_btn["state"], "normal")
        self.assertIn("已停止", gui.log_text.get("1.0", "end"))
