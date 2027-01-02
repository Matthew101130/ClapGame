"""桌面窗口共用的水墨牌桌主题。图像由 arena/ink.js 的 paintLake 和 portrait 绘制。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from .dpi import tk_dpi_scale

ART = Path(__file__).resolve().parent / "static" / "desktop"
BG = "#081822"
PANEL = "#102731"
RAISED = "#193843"
FIELD = "#081b24"
LINE = "#897149"
INK = "#fff2d5"
MUTED = "#bdccc9"
GOLD = "#efcf92"
JADE = "#82d6b4"
RED = "#a03723"
CORAL = "#ff9d85"
BODY = "Microsoft YaHei UI"
TITLE = "SimSun"
BRUSH = "STXingkai"


def button(parent: Any, text: str, command: Callable, style: str = "plain", **kwargs: Any) -> Any:
    import tkinter as tk

    colors = {
        "primary": (RED, "#bf4c30", INK),
        "plain": (RAISED, "#27505c", GOLD),
        "gold": (GOLD, "#ffe0a8", BG),
    }
    bg, hover, fg = colors[style]
    bg = kwargs.pop("bg", bg)
    options = dict(
        text=text, command=command, bg=bg, fg=fg, activebackground=hover, activeforeground=fg,
        disabledforeground="#809197", relief="flat", overrelief="flat", borderwidth=0,
        highlightthickness=1, highlightcolor=GOLD, highlightbackground=LINE,
        font=(BODY, 10, "bold"), padx=12, pady=7, cursor="hand2", takefocus=True,
    )
    result = tk.Button(parent, **(options | kwargs))
    result.bind("<Enter>", lambda _: result.configure(bg=hover) if result["state"] == "normal" else None)
    result.bind("<Leave>", lambda _: result.configure(bg=bg))
    result.bind("<Return>", lambda _: result.invoke())
    return result


def brand(parent: Any, caption: str) -> Any:
    """印章、字标和当前窗口名。"""
    import tkinter as tk

    bar = tk.Frame(parent, bg=BG)
    tk.Label(bar, text="拍", font=(BRUSH, 18), bg=RED, fg=INK, relief="ridge",
             bd=2, padx=3).pack(side="left", padx=(18, 8), pady=10)
    tk.Label(bar, text="ClapGame", font=("Georgia", 17, "bold"), bg=BG, fg=GOLD).pack(side="left")
    tk.Label(bar, text="  │  " + caption, font=(TITLE, 13, "bold"), bg=BG, fg=GOLD).pack(side="left")
    return bar


def section(parent: Any, heading: str) -> Any:
    import tkinter as tk

    panel = tk.Frame(parent, bg=PANEL, highlightbackground=LINE, highlightthickness=1)
    head = tk.Frame(panel, bg=RAISED)
    head.pack(fill="x")
    panel.heading = head
    tk.Label(head, text="◇  " + heading, bg=RAISED, fg=GOLD, font=(TITLE, 13, "bold"),
             anchor="w").pack(side="left", padx=13, pady=7)
    tk.Frame(panel, bg=LINE, height=1).pack(fill="x")
    return panel


def _fit(image: Any, width: int, height: int) -> Any:
    """Tk 的 zoom 仅支持整数倍。按列、行拷贝，避免在高 DPI 下放大整数倍再裁切。"""
    import tkinter as tk

    w, h = image.width(), image.height()
    if (width, height) == (w, h):
        return image
    if (width, height) == (w // 2, h // 2):
        return image.subsample(2)
    # PPM 是 Tk 内置的 RGB 格式。一次性导回结果，避免逐行写 Tk 导致反复刷新。
    pixels = image.tk.call(str(image), "data", "-format", "ppm").split(b"\n", 3)[3]
    columns = [x * w // width * 3 for x in range(width)]
    frame = bytearray(f"P6\n{width} {height}\n255\n".encode("ascii"))
    for y in range(height):
        start = y * h // height * w * 3
        row = pixels[start:start + w * 3]
        frame.extend(b"".join(row[x:x + 3] for x in columns))
    return tk.PhotoImage(master=image.tk, data=bytes(frame), format="ppm")


def lake(parent: Any) -> Any:
    """铺满窗口，缩放时合并连续的尺寸事件。"""
    import tkinter as tk

    canvas = tk.Canvas(parent, bg=BG, highlightthickness=0)
    canvas.place(x=0, y=0, relwidth=1, relheight=1)
    source = tk.PhotoImage(master=parent, file=str(ART / "lake.png"))
    scene = canvas.create_image(0, 0, anchor="nw")
    pending = None

    def resize() -> None:
        nonlocal pending
        pending = None
        width, height = canvas.winfo_width(), canvas.winfo_height()
        canvas.scene = _fit(source, width, height)
        canvas.itemconfigure(scene, image=canvas.scene)

    def schedule(_event: Any) -> None:
        nonlocal pending
        if pending is not None:
            canvas.after_cancel(pending)
        pending = canvas.after(70 if hasattr(canvas, "scene") else 0, resize)

    def cancel(_event: Any) -> None:
        if pending is not None:
            canvas.after_cancel(pending)

    canvas.bind("<Configure>", schedule)
    canvas.bind("<Destroy>", cancel)
    return canvas


def seat_images(root: Any) -> list[Any]:
    import tkinter as tk

    atlas = tk.PhotoImage(master=root, file=str(ART / "seats.png"))
    side = int(36 * tk_dpi_scale(root))
    images = []
    for i in range(atlas.width() // atlas.height()):
        tile = tk.PhotoImage(master=root)
        x = atlas.height() * i
        root.tk.call(str(tile), "copy", str(atlas), "-from", x, 0, x + atlas.height(), atlas.height())
        images.append(_fit(tile, side, side))
    return images


def draw_launcher(root: Any, choose: Callable[..., None]) -> None:
    """在月色湖景上绘制标题、云纹分隔线和三个键盘可达的入口。"""
    import tkinter as tk

    root.configure(bg=BG)
    canvas = lake(root)
    scale = tk_dpi_scale(root)

    def title(event: Any) -> None:
        canvas.delete("title")
        w, h = event.width, event.height
        cx, cy = w * .5, h * .265
        size = int(min(w * .095, h * .15, 96 * scale))
        for offset, color in [(4, "#071825"), (0, "#ffdfa0")]:
            canvas.create_text(cx, cy + offset, text="水 墨 牌 桌", fill=color,
                               font=(BRUSH, -size), tags="title")
        y = cy - size * .84
        canvas.create_text(cx, y, text="ClapGame", fill=GOLD, font=("Georgia", -int(size * .36), "bold"),
                           tags="title")
        for sign in (-1, 1):
            x = cx + sign * size * 1.24
            canvas.create_line(x, y, x + sign * size * .9, y, fill=GOLD, tags="title")
            r = size * .055
            canvas.create_polygon(x - r, y, x, y - r, x + r, y, x, y + r, fill=GOLD, tags="title")
        x = canvas.bbox("title")[2] + size * .27
        canvas.create_rectangle(x - size * .21, cy - size * .20, x + size * .21, cy + size * .24,
                                fill=RED, outline=GOLD, tags="title")
        canvas.create_text(x, cy, text="拍", fill=INK, font=(BRUSH, -int(size * .37)), tags="title")

    canvas.bind("<Configure>", title, add="+")
    panel = tk.Frame(root, bg=BG, highlightthickness=1, highlightbackground=GOLD)
    panel.place(relx=.5, rely=.76, anchor="center")
    inner = tk.Frame(panel, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
    inner.pack(fill="both", padx=4, pady=4)
    for i, (name, desc, style, command) in enumerate((
        ("启动客户端", "加入已有牌桌", "primary", ("client",)),
        ("启动服务端", "创建联机房间", "plain", ("server",)),
    )):
        inner.grid_columnconfigure(i, weight=1, uniform="action")
        action = button(inner, name, lambda args=command: choose(*args), style,
                        font=(TITLE, 15, "bold"), width=14, pady=10)
        action.grid(row=0, column=i, padx=16, pady=(18, 5), sticky="ew")
        tk.Label(inner, text=desc, font=(BODY, 10), bg=PANEL, fg=MUTED).grid(row=1, column=i)
    tk.Frame(inner, height=1, bg=LINE).grid(row=2, column=0, columnspan=2, sticky="ew", padx=16, pady=(12, 6))
    button(inner, "本地试玩", lambda: choose("client", "--practice"),
           bg=PANEL, highlightthickness=0, pady=4).grid(row=3, column=0, columnspan=2, pady=(0, 6))
    root.bind("<Escape>", lambda _: root.destroy())
