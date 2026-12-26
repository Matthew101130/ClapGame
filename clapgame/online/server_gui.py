"""Tkinter 服务端图形窗口。

服务端在后台线程中运行原有的 ``OnlineGameServer``（asyncio 事件循环），
原有日志输出被重定向到窗口下方的多行文本控件（ScrolledText）中，
而不是打印到控制台。窗口提供人数/端口/初始资源/插件等配置与启动、停止按钮。
"""

from __future__ import annotations

import asyncio
import logging
import queue
import re
import threading
from typing import Any

from ..core.plugins import discover_plugins, load_plugin
from .dpi import configure_tk_high_dpi, enable_windows_dpi_awareness
from .server import OnlineGameServer

BG = "#0b1718"
PANEL = "#112829"
LINE = "#2b4c4b"
INK = "#e9f2ea"
MUTED = "#93b3ab"
AMBER = "#f2b84b"
MINT = "#6fd3b0"
CORAL = "#ff7a66"

PHASE_NAMES = {
    "lobby": "大厅等待",
    "ready": "准备阶段",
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
        from tkinter import messagebox, scrolledtext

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

        root.title(str(self.initial.get("title", "ClapGame 服务端")))
        root.configure(bg=BG)
        configure_tk_high_dpi(root, 1040, 760, 860, 600)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        # 顶部标题
        header = tk.Frame(root, bg=BG)
        header.pack(fill="x", padx=16, pady=(14, 6))
        tk.Label(
            header,
            text="ClapGame 服务端",
            bg=BG,
            fg=INK,
            font=("Microsoft YaHei UI", 20, "bold"),
        ).pack(side="left")
        tk.Label(
            header,
            text="默认监听 11451 端口；日志输出在下方多行文本控件中",
            bg=BG,
            fg=MUTED,
            font=("Microsoft YaHei UI", 10),
        ).pack(side="left", padx=(14, 0), pady=(8, 0))

        # 配置区
        form = tk.Frame(root, bg=PANEL, highlightbackground=LINE, highlightthickness=1)
        form.pack(fill="x", padx=16, pady=(6, 8))

        def make_var(key: str, default: Any) -> Any:
            value = self.initial.get(key, default)
            return tk.StringVar(value="" if value is None else str(value))

        self.var_players = make_var("players", 2)
        self.var_host = make_var("host", "127.0.0.1")
        self.var_port = make_var("port", 11451)
        self.var_knives = make_var("knives", 0)
        self.var_electricity = make_var("electricity", 0)
        plugins_initial = self.initial.get("plugins", [])
        if isinstance(plugins_initial, str):
            plugins_initial = [
                part.strip() for part in re.split(r"[,，\s]+", plugins_initial) if part.strip()
            ]
        self.selected_plugins: list[str] = [
            str(spec).strip() for spec in (plugins_initial or []) if str(spec).strip()
        ]
        self.var_hello = make_var("hello_timeout", 10)
        self.var_idle = make_var("idle_timeout", 300)

        self.entries: list[Any] = []

        def add_field(row: int, col: int, label: str, var: Any, width: int) -> Any:
            cell = tk.Frame(form, bg=PANEL)
            cell.grid(row=row, column=col, sticky="w", padx=10, pady=7)
            tk.Label(
                cell,
                text=label,
                bg=PANEL,
                fg=MUTED,
                font=("Microsoft YaHei UI", 9),
            ).pack(anchor="w")
            entry = tk.Entry(
                cell,
                textvariable=var,
                width=width,
                bg="#0b191a",
                fg=INK,
                insertbackground=INK,
                relief="flat",
                highlightthickness=1,
                highlightbackground=LINE,
                highlightcolor=AMBER,
                font=("Consolas", 10),
            )
            entry.pack(anchor="w", pady=(2, 0), ipady=3)
            self.entries.append(entry)
            return entry

        add_field(0, 0, "玩家数 N（≥2）", self.var_players, 6)
        add_field(0, 1, "监听地址", self.var_host, 15)
        add_field(0, 2, "端口", self.var_port, 8)
        add_field(0, 3, "初始刀数", self.var_knives, 6)
        add_field(0, 4, "初始电数", self.var_electricity, 6)

        # 插件选择：按钮统一使用启用时的高亮样式，文字固定为“选择插件”。
        plugin_cell = tk.Frame(form, bg=PANEL)
        plugin_cell.grid(row=1, column=0, sticky="w", padx=10, pady=7)
        tk.Label(
            plugin_cell,
            text="服务端插件",
            bg=PANEL,
            fg=MUTED,
            font=("Microsoft YaHei UI", 9),
        ).pack(anchor="w")
        plugin_row = tk.Frame(plugin_cell, bg=PANEL)
        plugin_row.pack(anchor="w", pady=(2, 0))
        self.plugin_btn = tk.Button(
            plugin_row,
            text="选择插件",
            command=self.open_plugin_window,
            bg=AMBER,
            fg="#10201f",
            activebackground="#ffc766",
            activeforeground="#10201f",
            relief="flat",
            padx=14,
            pady=5,
            font=("Microsoft YaHei UI", 9, "bold"),
            cursor="hand2",
        )
        self.plugin_btn.pack(side="left")
        self._update_plugin_button()

        add_field(1, 1, "握手超时（秒）", self.var_hello, 8)
        add_field(1, 2, "空闲超时（秒）", self.var_idle, 8)

        actions = tk.Frame(form, bg=PANEL)
        actions.grid(row=1, column=3, columnspan=2, sticky="e", padx=10, pady=7)
        self.start_btn = tk.Button(
            actions,
            text="启动服务端",
            command=self.start_server,
            bg=MINT,
            fg="#0b201b",
            activebackground="#8be0c1",
            activeforeground="#0b201b",
            relief="flat",
            padx=16,
            pady=6,
            font=("Microsoft YaHei UI", 10, "bold"),
            cursor="hand2",
        )
        self.start_btn.pack(side="left", padx=(0, 8))
        self.stop_btn = tk.Button(
            actions,
            text="停止服务端",
            command=self.stop_server,
            bg="#223c3d",
            fg=CORAL,
            activebackground="#2e4c4d",
            activeforeground=CORAL,
            relief="flat",
            padx=16,
            pady=6,
            font=("Microsoft YaHei UI", 10),
            state="disabled",
            cursor="hand2",
        )
        self.stop_btn.pack(side="left")

        # 状态行
        status_bar = tk.Frame(root, bg=BG)
        status_bar.pack(fill="x", padx=16, pady=(2, 4))
        self.status_var = tk.StringVar(value="● 未启动")
        self.status_label = tk.Label(
            status_bar,
            textvariable=self.status_var,
            bg=BG,
            fg=AMBER,
            font=("Microsoft YaHei UI", 10, "bold"),
        )
        self.status_label.pack(side="left")
        self.info_var = tk.StringVar(value="")
        tk.Label(
            status_bar,
            textvariable=self.info_var,
            bg=BG,
            fg=MUTED,
            font=("Microsoft YaHei UI", 9),
            anchor="e",
        ).pack(side="right")

        # 日志多行文本控件
        log_title = tk.Label(
            root,
            text="服务端日志",
            bg=BG,
            fg=INK,
            font=("Microsoft YaHei UI", 11, "bold"),
            anchor="w",
        )
        log_title.pack(fill="x", padx=16, pady=(6, 2))

        self.log_text = scrolledtext.ScrolledText(
            root,
            wrap="word",
            state="disabled",
            bg="#081314",
            fg="#b7d8cf",
            insertbackground="#b7d8cf",
            relief="flat",
            highlightthickness=1,
            highlightbackground=LINE,
            font=("Consolas", 10),
            height=28,
        )
        self.log_text.pack(fill="both", expand=True, padx=16, pady=(0, 14))
        self._append_line("等待启动。点击“启动服务端”后，原有服务端日志会显示在此多行文本控件中。")
        self._append_line("提示：游戏结束后服务端保持运行，等待同一批客户端重新准备开启下一局；点击“停止服务端”或关闭本窗口才会关闭。")
        root.after(100, self._tick)

    # ------------------------------------------------------------------
    # 日志与状态
    # ------------------------------------------------------------------
    def _append_line(self, line: str) -> None:
        if self._closing:
            return
        try:
            self.log_text.configure(state="normal")
            self.log_text.insert("end", line + "\n")
            line_count = int(self.log_text.index("end-1c").split(".")[0])
            if line_count > 4000:
                self.log_text.delete("1.0", f"{line_count - 4000}.0")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")
        except Exception:
            pass

    def _drain_logs(self) -> None:
        appended = False
        while True:
            try:
                line = self.log_queue.get_nowait()
            except queue.Empty:
                break
            self._append_line(line)
            appended = True
        # 若无新日志也无需额外处理

    def _update_plugin_button(self) -> None:
        """插件按钮无论是否已选插件，均保持启用时的高亮样式，文字固定为“选择插件”。"""

        if hasattr(self, "plugin_btn"):
            try:
                self.plugin_btn.configure(
                    text="选择插件",
                    bg=AMBER,
                    fg="#10201f",
                    activebackground="#ffc766",
                    activeforeground="#10201f",
                )
            except Exception:
                pass

    def _discover_plugins(self) -> list[dict[str, str]]:
        """运行中遍历 clapgame/plugins 下的插件文件夹（不读取插件根目录 __init__.py）。"""

        items: list[dict[str, str]] = []
        seen: set[str] = set()
        try:
            available = discover_plugins()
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
        """弹出独立的插件选择窗口：插件名称、插件描述、右侧“启用”对钩。"""

        if self.plugin_window is not None:
            try:
                if self.plugin_window.winfo_exists():
                    self.plugin_window.deiconify()
                    self.plugin_window.lift()
                    self.plugin_window.focus_force()
                    return
            except Exception:
                pass
            self.plugin_window = None

        tk = self.tk
        win = tk.Toplevel(self.root)
        self.plugin_window = win
        win.title("选择服务端插件")
        win.configure(bg=BG)
        configure_tk_high_dpi(win, 980, 620, 820, 500)
        win.transient(self.root)

        tk.Label(
            win,
            text="选择服务端插件",
            bg=BG,
            fg=INK,
            font=("Microsoft YaHei UI", 15, "bold"),
            anchor="w",
        ).pack(fill="x", padx=14, pady=(14, 2))
        tk.Label(
            win,
            text="勾选插件右侧的“启用”对钩后点击确定；未勾选的插件不会加载。",
            bg=BG,
            fg=MUTED,
            font=("Microsoft YaHei UI", 9),
            anchor="w",
        ).pack(fill="x", padx=14, pady=(0, 8))

        items = self._discover_plugins()
        self.plugin_checks = []

        table = tk.Frame(win, bg=PANEL, highlightbackground=LINE, highlightthickness=1)
        table.pack(fill="both", expand=True, padx=14, pady=(4, 10))
        table.grid_rowconfigure(1, weight=1)
        table.grid_columnconfigure(0, weight=1)

        header = tk.Frame(table, bg="#173334")
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(0, minsize=200)
        header.grid_columnconfigure(1, weight=1)
        header.grid_columnconfigure(2, minsize=116)
        tk.Label(
            header, text="插件名称", bg="#173334", fg=MUTED,
            font=("Microsoft YaHei UI", 9, "bold"), anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=(12, 8), pady=7)
        tk.Label(
            header, text="插件描述", bg="#173334", fg=MUTED,
            font=("Microsoft YaHei UI", 9, "bold"), anchor="w",
        ).grid(row=0, column=1, sticky="w", padx=8, pady=7)
        tk.Label(
            header, text="启用", bg="#173334", fg=MUTED,
            font=("Microsoft YaHei UI", 9, "bold"), anchor="center",
        ).grid(row=0, column=2, sticky="ew", padx=8, pady=7)

        body_wrap = tk.Frame(table, bg=PANEL)
        body_wrap.grid(row=1, column=0, sticky="nsew")
        body_wrap.grid_rowconfigure(0, weight=1)
        body_wrap.grid_columnconfigure(0, weight=1)

        canvas = tk.Canvas(body_wrap, bg=PANEL, highlightthickness=0, bd=0)
        scrollbar = tk.Scrollbar(body_wrap, orient="vertical", command=canvas.yview)
        canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        canvas.configure(yscrollcommand=scrollbar.set)

        rows = tk.Frame(canvas, bg=PANEL)
        rows.grid_columnconfigure(0, minsize=200)
        rows.grid_columnconfigure(1, weight=1)
        rows.grid_columnconfigure(2, minsize=116)
        canvas_window = canvas.create_window((0, 0), window=rows, anchor="nw")

        def on_rows_configure(_event: Any = None) -> None:
            try:
                canvas.configure(scrollregion=canvas.bbox("all"))
            except Exception:
                pass

        def on_canvas_configure(event: Any) -> None:
            try:
                canvas.itemconfigure(canvas_window, width=event.width)
            except Exception:
                pass

        rows.bind("<Configure>", on_rows_configure)
        canvas.bind("<Configure>", on_canvas_configure)

        if not items:
            tk.Label(
                rows,
                text="未发现可用插件（clapgame/plugins 目录下没有插件文件夹）。",
                bg=PANEL,
                fg=MUTED,
                font=("Microsoft YaHei UI", 10),
            ).grid(row=0, column=0, columnspan=3, sticky="w", padx=12, pady=16)
        else:
            for index, item in enumerate(items):
                row_bg = PANEL if index % 2 == 0 else "#153033"
                name_label = tk.Label(
                    rows,
                    text=item["name"],
                    bg=row_bg,
                    fg=AMBER,
                    font=("Consolas", 10, "bold"),
                    anchor="nw",
                    justify="left",
                    wraplength=170,
                )
                name_label.grid(row=index, column=0, sticky="nsew", padx=(12, 8), pady=9)
                desc_label = tk.Label(
                    rows,
                    text=item["description"],
                    bg=row_bg,
                    fg=INK,
                    font=("Microsoft YaHei UI", 9),
                    anchor="nw",
                    justify="left",
                    wraplength=560,
                )
                desc_label.grid(row=index, column=1, sticky="nsew", padx=8, pady=9)
                var = tk.BooleanVar(value=item["spec"] in self.selected_plugins)
                check = tk.Checkbutton(
                    rows,
                    text="启用",
                    variable=var,
                    bg=row_bg,
                    fg=INK,
                    selectcolor="#0b191a",
                    activebackground=row_bg,
                    activeforeground=AMBER,
                    highlightthickness=0,
                    font=("Microsoft YaHei UI", 9),
                    cursor="hand2",
                )
                check.grid(row=index, column=2, sticky="n", padx=8, pady=6)
                self.plugin_checks.append((item["spec"], var))

        footer = tk.Frame(win, bg=BG)
        footer.pack(fill="x", padx=14, pady=(0, 14))
        tk.Label(
            footer,
            text="提示：插件由服务端决定，启用后会在下一次启动服务端时生效。",
            bg=BG,
            fg=MUTED,
            font=("Microsoft YaHei UI", 9),
        ).pack(side="left")

        def close_window() -> None:
            self.plugin_checks = []
            self.plugin_window = None
            try:
                win.destroy()
            except Exception:
                pass

        def confirm() -> None:
            self.selected_plugins = [
                spec for spec, var in self.plugin_checks if bool(var.get())
            ]
            self._update_plugin_button()
            enabled_text = "、".join(self.selected_plugins) if self.selected_plugins else "无"
            self._append_line(f"[界面] 插件选择已更新：{enabled_text}")
            close_window()

        tk.Button(
            footer,
            text="确定",
            command=confirm,
            bg=MINT,
            fg="#0b201b",
            activebackground="#8be0c1",
            activeforeground="#0b201b",
            relief="flat",
            padx=18,
            pady=5,
            font=("Microsoft YaHei UI", 9, "bold"),
            cursor="hand2",
        ).pack(side="right")
        tk.Button(
            footer,
            text="取消",
            command=close_window,
            bg="#223c3d",
            fg=INK,
            activebackground="#2e4c4d",
            activeforeground=INK,
            relief="flat",
            padx=18,
            pady=5,
            font=("Microsoft YaHei UI", 9),
            cursor="hand2",
        ).pack(side="right", padx=(0, 8))

        win.protocol("WM_DELETE_WINDOW", close_window)

    def _set_inputs_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        for entry in self.entries:
            try:
                entry.configure(state=state)
            except Exception:
                pass
        if hasattr(self, "plugin_btn"):
            try:
                self.plugin_btn.configure(state=state)
                if enabled:
                    self._update_plugin_button()
            except Exception:
                pass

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
        self.status_label.configure(fg=AMBER)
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
        self.status_var.set(f"● 运行中：{config['host']}:{actual_port}")
        self.status_label.configure(fg=MINT)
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
        self.status_label.configure(fg=AMBER)
        self.info_var.set("")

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
        phase = PHASE_NAMES.get(str(snap.get("phase")), str(snap.get("phase")))
        state = snap.get("state") or {}
        turn = state.get("turn")
        turn_text = f"第 {turn} 回合" if turn is not None else "第 — 回合"
        winner = state.get("winner")
        players = snap.get("players") or []
        if state.get("players"):
            pieces = []
            for player in state.get("players", []):
                status = "存活" if player.get("alive") else "死亡"
                pieces.append(f"{player.get('id')}({status})")
            players_text = "、".join(pieces)
        else:
            players_text = "、".join(str(p.get("id")) for p in players) or "无"
        info = (
            f"阶段：{phase} ｜ 玩家：{snap.get('player_count', 0)}/{snap.get('max_players')} "
            f"（{players_text}） ｜ {turn_text}"
        )
        if winner:
            info += f" ｜ 胜者：{winner}"
        self.info_var.set(info)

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
