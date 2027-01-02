"""Tkinter 服务端图形窗口。

服务端在后台线程中运行原有的 ``OnlineGameServer``（asyncio 事件循环），
桌面窗口显示房间设置、席位状态和实时日志。
"""

from __future__ import annotations

import asyncio
import logging
import queue
import re
import threading
from typing import Any

from ..core.plugins import discover_plugins, load_plugin
from .desktop_theme import (
    BG, BODY, BRUSH, CORAL, FIELD, GOLD, INK, JADE, LINE, MUTED, PANEL, RAISED, TITLE,
    brand, button, lake, seat_images, section,
)
from .dpi import configure_tk_high_dpi, enable_windows_dpi_awareness, tk_dpi_scale
from .server import OnlineGameServer

PHASE_NAMES = {
    "lobby": "大厅等待",
    "ready": "准备阶段",
    "time_zero": "开局准备",
    "playing": "游戏进行",
    "finished": "游戏结束",
    "closed": "已关闭",
}


class QueueLogHandler(logging.Handler):
    """把 ``clapgame.online`` 的日志格式化后放入线程安全队列，由 GUI 轮询显示。"""

    def __init__(self, target_queue: "queue.Queue[str]") -> None:
        super().__init__()
        self.target_queue = target_queue
        self.setFormatter(
            logging.Formatter(
                "%(asctime)s  %(levelname)-7s  %(name)s: %(message)s",
                "%H:%M:%S",
            )
        )

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.target_queue.put(self.format(record))
        except Exception:  # pragma: no cover - 防御性兜底
            return


class ServerRunner:
    """在独立线程中运行 asyncio 版的 OnlineGameServer。"""

    def __init__(
        self,
        *,
        host: str,
        port: int,
        max_players: int,
        starting_knives: int = 0,
        starting_electricity: int = 0,
        plugins: list[str] | None = None,
        hello_timeout: float = 10.0,
        idle_timeout: float = 300.0,
    ) -> None:
        self.config = {
            "host": host,
            "port": port,
            "max_players": max_players,
            "starting_knives": starting_knives,
            "starting_electricity": starting_electricity,
            "plugins": list(plugins or []),
            "hello_timeout": hello_timeout,
            "idle_timeout": idle_timeout,
        }
        self.server: OnlineGameServer | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.thread: threading.Thread | None = None
        self.error: BaseException | None = None
        self._ready = threading.Event()

    def start(self) -> None:
        self.thread = threading.Thread(
            target=self._run,
            name="clapgame-online-server-gui",
            daemon=True,
        )
        self.thread.start()
        if not self._ready.wait(timeout=10.0):
            raise TimeoutError("服务端启动超时")
        if self.error is not None:
            raise self.error

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        self.loop = loop
        asyncio.set_event_loop(loop)
        try:
            server = OnlineGameServer(**self.config)
            self.server = server
            loop.run_until_complete(server.start())
        except BaseException as exc:  # noqa: BLE001 - 把启动错误反馈给 GUI
            self.error = exc
            self._ready.set()
            try:
                loop.close()
            except Exception:
                pass
            self.loop = None
            return
        self._ready.set()
        try:
            loop.run_until_complete(server.wait_closed())
        except BaseException:  # noqa: BLE001 - 关闭时忽略取消异常
            pass
        finally:
            try:
                loop.close()
            except Exception:
                pass
            self.loop = None

    def stop(self) -> None:
        loop = self.loop
        server = self.server
        if loop is not None and loop.is_running() and server is not None:
            try:
                asyncio.run_coroutine_threadsafe(
                    server.shutdown("通过服务端窗口关闭"), loop
                )
            except Exception:
                pass
        thread = self.thread
        if (
            thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(timeout=5.0)

    def is_alive(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    def snapshot(self) -> dict[str, Any] | None:
        loop = self.loop
        server = self.server
        if loop is None or server is None or not loop.is_running():
            return None
        try:
            future = asyncio.run_coroutine_threadsafe(server.snapshot(), loop)
            return future.result(timeout=0.5)
        except Exception:
            return None


class ServerGuiApp:
    """服务端图形窗口：配置、启动/停止、状态与多行日志文本控件。"""

    def __init__(self, root: Any, initial: dict[str, Any] | None = None) -> None:
        import tkinter as tk
        from tkinter import messagebox, ttk

        self.tk = tk
        self.messagebox = messagebox
        self.root = root
        self.initial = dict(initial or {})
        self.runner: ServerRunner | None = None
        self.log_queue: "queue.Queue[str]" = queue.Queue()
        self.log_handler = QueueLogHandler(self.log_queue)
        self.logger = logging.getLogger("clapgame.online")
        self._old_level = self.logger.level
        self.logger.setLevel(logging.INFO)
        self.logger.addHandler(self.log_handler)
        self._closing = False
        self._tick_count = 0
        self.plugin_window: Any = None
        self.plugin_checks: list[tuple[str, Any]] = []

        root.title(str(self.initial.get("title", "ClapGame · 服务端")))
        root.configure(bg=BG)
        configure_tk_high_dpi(root, 1100, 780, 880, 640)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        style = ttk.Style(root)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure("Vertical.TScrollbar", background=RAISED, troughcolor=FIELD,
                        bordercolor=FIELD, arrowcolor=GOLD, lightcolor=RAISED, darkcolor=RAISED)
        style.map("Vertical.TScrollbar", background=[("active", LINE)])
        self._avatars = seat_images(root)
        self._seat_key = None
        self._address = ""
        self.scene = lake(root)
        self._phase_title = self.scene.create_text(
            0, 0, text="创建房间", fill=GOLD, font=(BRUSH, 28)
        )
        header = brand(root, "服务端")
        header.pack(fill="x")
        self.copy_btn = button(header, "复制地址", self.copy_address, state="disabled", pady=4)
        self.copy_btn.pack(side="right", padx=(10, 18))
        self.status_var = tk.StringVar(value="● 未启动")
        self.status_label = tk.Label(header, textvariable=self.status_var, bg=BG, fg=GOLD,
                                     font=(BODY, 11, "bold"))
        self.status_label.pack(side="right")
        tk.Frame(root, bg=LINE, height=1).pack(fill="x")

        # 面板之间保留湖景，较矮的屏幕优先为操作区留出空间。
        scale = tk_dpi_scale(root)
        self._scale = scale
        gap = int(16 * scale)
        left = section(root, "房间设置")
        seats = section(root, "玩家席位")
        log = section(root, "服务端日志")
        self.info_var = tk.StringVar(value="尚未开房")
        tk.Label(seats.heading, textvariable=self.info_var, bg=RAISED, fg=INK,
                 font=(BODY, 10)).pack(side="right", padx=12)
        self.seats = self._scroll_area(seats)
        self._show_seats([], "启动服务端后，玩家可通过监听地址加入。")

        def make_var(key: str, default: Any) -> Any:
            value = self.initial.get(key, default)
            return tk.StringVar(value="" if value is None else str(value))

        self.var_players = make_var("players", 2)
        self.var_host = make_var("host", "127.0.0.1")
        self.var_port = make_var("port", 11451)
        self.var_knives = make_var("knives", 0)
        self.var_electricity = make_var("electricity", 0)
        self.var_hello = make_var("hello_timeout", 10)
        self.var_idle = make_var("idle_timeout", 300)
        plugins = self.initial.get("plugins", [])
        if isinstance(plugins, str):
            plugins = re.split(r"[,，\s]+", plugins)
        self.selected_plugins = [str(p).strip() for p in plugins or [] if str(p).strip()]

        form = tk.Frame(left, bg=PANEL)
        form.pack(fill="both", expand=True, padx=gap, pady=8)
        form.grid_columnconfigure((0, 1), weight=1, uniform="input")
        self.entries = []
        fields = [
            ("监听地址", self.var_host), ("端口  ·  0 自动分配", self.var_port),
            ("初始刀数", self.var_knives), ("初始电数", self.var_electricity),
            ("握手超时（秒）", self.var_hello), ("空闲超时（秒）", self.var_idle),
            ("玩家人数  ·  至少 2 人", self.var_players),
        ]
        for index, (label, var) in enumerate(fields):
            row, column = divmod(index, 2)
            form.grid_rowconfigure(row, weight=1)
            cell = tk.Frame(form, bg=PANEL)
            cell.grid(row=row, column=column, sticky="ew", padx=5, pady=5)
            tk.Label(cell, text=label, font=(BODY, 10), bg=PANEL, fg=MUTED).pack(anchor="w")
            entry = tk.Entry(cell, textvariable=var, width=10, bg=FIELD, fg=INK,
                             insertbackground=INK, disabledbackground=BG, disabledforeground=MUTED,
                             highlightthickness=1, highlightbackground=LINE, highlightcolor=GOLD,
                             relief="flat", font=("Consolas", 12))
            entry.pack(fill="x", pady=(3, 0), ipady=5)
            self.entries.append(entry)

        plugins_cell = tk.Frame(form, bg=PANEL)
        plugins_cell.grid(row=3, column=1, sticky="ew", padx=5, pady=5)
        self.plugin_summary = tk.StringVar()
        tk.Label(plugins_cell, textvariable=self.plugin_summary, font=(BODY, 10),
                 bg=PANEL, fg=MUTED).pack(anchor="w")
        self.plugin_btn = button(plugins_cell, "选择插件", self.open_plugin_window, "gold", pady=5)
        self.plugin_btn.pack(fill="x", pady=(3, 0))
        self._update_plugin_button()
        tk.Frame(form, bg=LINE, height=1).grid(row=4, column=0, columnspan=2, sticky="ew", padx=5, pady=12)
        self.start_btn = button(form, "启动服务端", self.start_server, "primary", font=(TITLE, 12, "bold"))
        self.stop_btn = button(form, "停止服务端", self.stop_server, state="disabled", font=(TITLE, 12, "bold"))
        for i, action in enumerate((self.start_btn, self.stop_btn)):
            action.grid(row=5, column=i, padx=5, pady=(0, 7), sticky="ew")

        self.follow = tk.BooleanVar(value=True)
        tk.Checkbutton(log.heading, text="自动滚动", variable=self.follow, bg=RAISED, fg=MUTED,
                       activebackground=RAISED, activeforeground=GOLD, selectcolor=FIELD,
                       font=(BODY, 9), cursor="hand2").pack(side="right", padx=10)
        self.log_text = tk.Text(log, wrap="word", state="disabled", bg=FIELD, fg=MUTED,
                                relief="flat", font=(BODY, 10), height=4, width=20,
                                padx=12, pady=8, spacing3=5, highlightthickness=0)
        scrollbar = ttk.Scrollbar(log, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.log_text.pack(fill="both", expand=True)
        for tag, color in (("event", GOLD), ("warning", CORAL), ("time", "#86aea9")):
            self.log_text.tag_configure(tag, foreground=color)
        self._append_line("设置好房间后，点击「启动服务端」。")
        self._append_line("每局结束后房间保持开放，原班玩家重新准备即可再战。")

        def layout(event: Any) -> None:
            if event.widget is not root:
                return
            w, h = event.width, event.height
            margin = min(2 * gap, w // 40)
            top = max(header.winfo_reqheight() + gap, min(int(h * .245), h - left.winfo_reqheight() - gap))
            band = top - header.winfo_reqheight()
            self.scene.coords(self._phase_title, w // 2, top - band // 2)
            self.scene.itemconfigure(self._phase_title, state="normal" if band > 52 * scale else "hidden")
            height = h - top - gap
            width = min(int(w * .37), int(460 * scale))
            right = margin + width + gap
            seat_height = min(int(height * .41), int(255 * scale))
            left.place(x=margin, y=top, width=width, height=height)
            seats.place(x=right, y=top, width=w - right - margin, height=seat_height)
            log.place(x=right, y=top + seat_height + gap, width=w - right - margin,
                      height=height - seat_height - gap)

        root.bind("<Configure>", layout, add="+")
        root.after(100, self._tick)

    def _scroll_area(self, parent: Any) -> Any:
        """给席位列表和插件列表提供同主题的纵向滚动区域。"""
        from tkinter import ttk

        tk = self.tk
        canvas = tk.Canvas(parent, bg=PANEL, highlightthickness=0, width=1, height=1)
        scrollbar = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(fill="both", expand=True)
        rows = tk.Frame(canvas, bg=PANEL)
        item = canvas.create_window(0, 0, window=rows, anchor="nw")
        canvas.bind("<Configure>", lambda ev: canvas.itemconfigure(item, width=ev.width))
        rows.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))

        def bind_wheel(event: Any) -> None:
            # 只绑定此列表内的元素，避免滚动日志时移动席位。
            if str(event.widget).startswith(str(canvas)) and rows.winfo_reqheight() > canvas.winfo_height():
                canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

        parent.winfo_toplevel().bind("<MouseWheel>", bind_wheel, add="+")
        return rows

    def _show_seats(self, players: list[tuple[str, str, str]], empty: str = "") -> None:
        key = (players, empty)
        if self._seat_key == key:
            return
        self._seat_key = key
        tk = self.tk
        for widget in self.seats.winfo_children():
            widget.destroy()
        if not players:
            tk.Label(self.seats, text="◇", bg=PANEL, fg=GOLD, font=(TITLE, 24)).pack(pady=(18, 0))
            tk.Label(self.seats, text=empty, bg=PANEL, fg=MUTED, font=(BODY, 10)).pack(pady=6)
            return
        for i, (name, status, color) in enumerate(players):
            bg = PANEL if i % 2 == 0 else FIELD
            row = tk.Frame(self.seats, bg=bg)
            row.pack(fill="x")
            tk.Label(row, text=f"{i + 1:02}", bg=bg, fg=GOLD, font=("Georgia", 11)).pack(side="left", padx=12)
            tk.Label(row, image=self._avatars[i % len(self._avatars)], bg=LINE, bd=1).pack(side="left", pady=5)
            tk.Label(row, text=status, bg=bg, fg=color, font=(BODY, 10)).pack(side="right", padx=12)
            tk.Label(row, text=name, bg=bg, fg=INK, anchor="w", font=(BODY, 11, "bold")).pack(
                side="left", fill="x", expand=True, padx=10)

    def copy_address(self) -> None:
        if self._address:
            self.root.clipboard_clear()
            self.root.clipboard_append(self._address)
            self._append_line(f"[界面] 已复制监听地址 {self._address}")

    def _append_line(self, line: str) -> None:
        if self._closing:
            return
        text = self.log_text
        text.configure(state="normal")
        if re.match(r"^\d\d:\d\d:\d\d ", line):
            text.insert("end", line[:10], "time")
            line = line[10:]
        tag = "warning" if line.startswith(("WARNING", "ERROR", "CRITICAL", "[错误]")) else (
            "event" if line.startswith("[界面]") else ""
        )
        text.insert("end", line + "\n", tag)
        line_count = int(text.index("end-1c").split(".")[0])
        if line_count > 4000:
            text.delete("1.0", f"{line_count - 3999}.0")
        if self.follow.get():
            text.see("end")
        text.configure(state="disabled")

    def _drain_logs(self) -> None:
        while True:
            try:
                self._append_line(self.log_queue.get_nowait())
            except queue.Empty:
                return

    def _update_plugin_button(self) -> None:
        self.plugin_summary.set(f"插件  ·  已选 {len(self.selected_plugins)} 项")

    def _discover_plugins(self) -> list[dict[str, str]]:
        """运行中遍历 clapgame/plugins 下的插件文件夹（不读取插件根目录 __init__.py）。"""

        items: list[dict[str, str]] = []
        seen: set[str] = set()
        try:
            available = discover_plugins(load=False)
        except Exception:
            available = []
        for entry in available:
            spec = entry["id"]
            seen.add(spec)
            items.append(
                {
                    "spec": spec,
                    "name": entry["name"],
                    "description": entry["description"] or "（无描述）",
                }
            )
        # 当前已选中的外部插件（不在内置插件目录中）也一并列出。
        for spec in self.selected_plugins:
            if spec in seen:
                continue
            seen.add(spec)
            try:
                plugin = load_plugin(spec)
                name = str(getattr(plugin, "name", spec) or spec)
                description = str(getattr(plugin, "description", "") or "").strip()
                if not description:
                    installer = getattr(plugin, "installer", None)
                    doc = str(getattr(installer, "__doc__", "") or "").strip()
                    description = doc.splitlines()[0] if doc else "（无描述）"
                items.append({"spec": spec, "name": name, "description": description})
            except Exception as exc:
                items.append(
                    {
                        "spec": spec,
                        "name": spec,
                        "description": f"（加载失败：{exc}）",
                    }
                )
        return items

    def open_plugin_window(self) -> None:
        """确认后应用插件列表，关闭或取消不影响原选择。"""
        if self.plugin_window is not None:
            self.plugin_window.lift()
            return
        tk = self.tk
        win = tk.Toplevel(self.root)
        self.plugin_window = win
        win.title("ClapGame · 选择服务端插件")
        win.configure(bg=BG)
        configure_tk_high_dpi(win, 810, 500, 660, 390)
        win.transient(self.root)
        brand(win, "选择服务端插件").pack(fill="x")
        footer = tk.Frame(win, bg=BG)
        footer.pack(side="bottom", fill="x", padx=18, pady=14)
        tk.Label(footer, text="所选插件在启动服务端时生效", bg=BG, fg=MUTED,
                 font=(BODY, 10)).pack(side="left")
        table = section(win, "可用插件")
        table.pack(fill="both", expand=True, padx=18, pady=(6, 0))
        rows = self._scroll_area(table)
        rows.grid_columnconfigure(1, weight=1)
        self.plugin_checks = []
        descriptions = []
        for i, item in enumerate(self._discover_plugins()):
            bg = PANEL if i % 2 == 0 else FIELD
            var = tk.BooleanVar(value=item["spec"] in self.selected_plugins)
            self.plugin_checks.append((item["spec"], var))
            tk.Label(rows, text=item["name"], bg=bg, fg=GOLD, font=(BODY, 11, "bold"),
                     wraplength=int(148 * self._scale), anchor="w", justify="left",
                     padx=12, pady=15).grid(row=i, column=0, sticky="nsew")
            desc = tk.Label(rows, text=item["description"], bg=bg, fg=INK, font=(BODY, 10),
                            wraplength=360, anchor="w", justify="left", padx=10, pady=14)
            desc.grid(row=i, column=1, sticky="nsew")
            descriptions.append(desc)
            tk.Checkbutton(rows, text="启用", variable=var, font=(BODY, 10), bg=bg, fg=GOLD,
                           activebackground=bg, activeforeground=INK, selectcolor=FIELD,
                           cursor="hand2", padx=14).grid(row=i, column=2, sticky="nsew")
        if not descriptions:
            tk.Label(rows, text="未发现可用插件", bg=PANEL, fg=MUTED).grid(row=0, column=1, pady=18)

        def resize(_event: Any) -> None:
            width = max(160, rows.grid_bbox(1, 0)[2] - 24)
            for label in descriptions:
                if label.cget("wraplength") != width:
                    label.configure(wraplength=width)

        rows.bind("<Configure>", resize, add="+")

        def close_window(_event: Any = None) -> None:
            self.plugin_checks = []
            self.plugin_window = None
            win.destroy()

        def confirm() -> None:
            self.selected_plugins = [spec for spec, var in self.plugin_checks if var.get()]
            self._update_plugin_button()
            self._append_line("[界面] 已选择插件：" + ("、".join(self.selected_plugins) or "无"))
            close_window()

        button(footer, "确定", confirm, "primary", width=8).pack(side="right")
        button(footer, "取消", close_window, width=8).pack(side="right", padx=10)
        win.bind("<Escape>", close_window)
        win.protocol("WM_DELETE_WINDOW", close_window)
        win.grab_set()

    def _set_inputs_enabled(self, enabled: bool) -> None:
        for widget in [*self.entries, self.plugin_btn]:
            widget.configure(state="normal" if enabled else "disabled")

    def _read_config(self) -> dict[str, Any]:
        def parse_int(var: Any, label: str, minimum: int | None = None, maximum: int | None = None) -> int:
            raw = var.get().strip()
            try:
                value = int(raw)
            except ValueError as exc:
                raise ValueError(f"{label}必须是整数") from exc
            if minimum is not None and value < minimum:
                raise ValueError(f"{label}不能小于 {minimum}")
            if maximum is not None and value > maximum:
                raise ValueError(f"{label}不能大于 {maximum}")
            return value

        def parse_float(var: Any, label: str) -> float:
            raw = var.get().strip()
            try:
                value = float(raw)
            except ValueError as exc:
                raise ValueError(f"{label}必须是数字") from exc
            if value < 0:
                raise ValueError(f"{label}不能为负数")
            return value

        players = parse_int(self.var_players, "玩家数", minimum=2)
        host = self.var_host.get().strip() or "127.0.0.1"
        port = parse_int(self.var_port, "端口", minimum=0, maximum=65535)
        knives = parse_int(self.var_knives, "初始刀数", minimum=0)
        electricity = parse_int(self.var_electricity, "初始电数", minimum=0)
        hello_timeout = parse_float(self.var_hello, "握手超时")
        idle_timeout = parse_float(self.var_idle, "空闲超时")
        plugins = list(self.selected_plugins)
        for spec in plugins:
            try:
                load_plugin(spec)
            except Exception as exc:
                raise ValueError(f"插件配置无效：{spec}（{exc}）") from exc
        return {
            "host": host,
            "port": port,
            "max_players": players,
            "starting_knives": knives,
            "starting_electricity": electricity,
            "plugins": plugins,
            "hello_timeout": hello_timeout,
            "idle_timeout": idle_timeout,
        }

    # ------------------------------------------------------------------
    # 按钮操作
    # ------------------------------------------------------------------
    def start_server(self) -> None:
        if self.runner is not None and self.runner.is_alive():
            return
        try:
            config = self._read_config()
        except ValueError as exc:
            self.messagebox.showerror("配置错误", str(exc), parent=self.root)
            return
        self._append_line("[界面] 正在启动服务端……")
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self._set_inputs_enabled(False)
        self.status_var.set("● 启动中……")
        self.status_label.configure(fg=GOLD)
        runner = ServerRunner(**config)
        self.runner = runner
        try:
            runner.start()
        except Exception as exc:
            self._append_line(f"[错误] 服务端启动失败：{exc}")
            self.messagebox.showerror("启动失败", f"服务端启动失败：\n{exc}", parent=self.root)
            self.runner = None
            self._reset_to_stopped()
            return
        actual_port = runner.server.port if runner.server is not None else config["port"]
        self._address = f"{config['host']}:{actual_port}"
        self.copy_btn.configure(state="normal")
        self.status_var.set(f"● 运行中　{self._address}")
        self.status_label.configure(fg=JADE)
        self.scene.itemconfigure(self._phase_title, text="大厅等待")
        self._append_line(
            f"[界面] 服务端已启动，监听 {config['host']}:{actual_port}（N={config['max_players']}）"
        )

    def stop_server(self) -> None:
        runner = self.runner
        if runner is None:
            return
        self._append_line("[界面] 正在停止服务端……")
        runner.stop()
        self.runner = None
        self._append_line("[界面] 服务端已停止")
        self._reset_to_stopped()

    def _reset_to_stopped(self) -> None:
        self.start_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        self._set_inputs_enabled(True)
        self.status_var.set("● 未启动")
        self.status_label.configure(fg=GOLD)
        self._address = ""
        self.copy_btn.configure(state="disabled")
        self.scene.itemconfigure(self._phase_title, text="创建房间")
        self.info_var.set("尚未开房")
        self._show_seats([], "启动服务端后，玩家可通过监听地址加入。")

    def _tick(self) -> None:
        if self._closing:
            return
        self._drain_logs()
        self._tick_count += 1
        if self._tick_count % 5 == 0:  # 约 500ms 更新一次状态
            self._refresh_info()
        try:
            self.root.after(100, self._tick)
        except Exception:
            pass

    def _refresh_info(self) -> None:
        runner = self.runner
        if runner is None:
            return
        if not runner.is_alive():
            # 服务端线程意外结束
            if runner.error is not None:
                self._append_line(f"[错误] 服务端线程结束：{runner.error}")
            self.runner = None
            self._reset_to_stopped()
            return
        snap = runner.snapshot()
        if not snap:
            return
        phase = PHASE_NAMES.get(snap["phase"], snap["phase"])
        state = snap.get("state") or {}
        roster = {player["id"]: player for player in state.get("players", [])}
        ready = set(snap["ready_players"])
        seats = []
        for player in snap["players"]:
            name = player["id"]
            if snap["phase"] == "ready":
                status, color = ("已准备", JADE) if name in ready else ("等待准备", GOLD)
            elif name in roster:
                p = roster[name]
                if p["alive"]:
                    status, color = f"存活   ♥ {p['hp']} / {p['max_hp']}", JADE
                else:
                    status, color = "已阵亡", CORAL
            else:
                status, color = "已入席", INK
            seats.append((name, status, color))
        self._show_seats(seats, "等待玩家加入牌桌")
        turn = state.get("turn")
        progress = f"第 {snap['match_number']} 局"
        if turn:
            progress += f" · 第 {turn} 回合"
        winner = state.get("winner")
        if winner:
            progress += f" · 胜者 {winner}"
        self.scene.itemconfigure(self._phase_title, text=phase)
        self.info_var.set(f"{progress}　{len(seats)} / {snap['max_players']} 人")

    def on_close(self) -> None:
        if self._closing:
            return
        self._closing = True
        runner = self.runner
        if runner is not None:
            try:
                runner.stop()
            except Exception:
                pass
            self.runner = None
        try:
            self.logger.removeHandler(self.log_handler)
            self.logger.setLevel(self._old_level)
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass


def run_server_gui(initial: dict[str, Any] | None = None) -> int:
    """启动服务端图形窗口（阻塞到窗口关闭）。"""

    enable_windows_dpi_awareness()
    try:
        import tkinter as tk
    except ImportError as exc:  # pragma: no cover - Windows Python 通常自带 tkinter
        print(f"[错误] 当前 Python 环境缺少 tkinter，无法显示服务端窗口：{exc}")
        return 1
    try:
        root = tk.Tk()
    except Exception as exc:  # pragma: no cover - 无显示环境
        print(f"[错误] 无法创建服务端窗口：{exc}")
        return 1
    ServerGuiApp(root, initial or {})
    root.mainloop()
    return 0
