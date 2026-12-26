"""Windows 高 DPI 适配辅助。

默认情况下 Python 程序在 Windows 高缩放（125% / 150% / 200%）下会被系统按位图
拉伸，导致 Tk 窗口和字体模糊。这里在创建任何窗口前声明进程 DPI 感知，并让
Tk 按实际屏幕 DPI 计算字体缩放，从而得到清晰的矢量文本与控件。
"""

from __future__ import annotations

import sys
from typing import Any


def enable_windows_dpi_awareness() -> None:
    """在创建窗口前调用：声明进程为 Per-Monitor DPI Aware（Windows）。

    对非 Windows 系统或调用失败时静默忽略，不影响程序运行。
    """

    if sys.platform != "win32":
        return
    try:
        import ctypes
    except Exception:
        return

    # Windows 10 1703+：Per-Monitor V2（优先级最高，文字最清晰）
    try:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        set_context = getattr(user32, "SetProcessDpiAwarenessContext", None)
        if set_context is not None:
            set_context.argtypes = [ctypes.c_void_p]
            set_context.restype = ctypes.c_int
            # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
            if set_context(ctypes.c_void_p(-4)):
                return
    except Exception:
        pass

    # Windows 8.1+：Per-Monitor Aware
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # type: ignore[attr-defined]
        return
    except Exception:
        pass

    # Windows Vista/7 回退：System DPI Aware
    try:
        ctypes.windll.user32.SetProcessDPIAware()  # type: ignore[attr-defined]
    except Exception:
        pass


def tk_dpi_scale(root: Any) -> float:
    """返回当前 Tk 窗口所在屏幕相对 96 DPI 的缩放比例。"""

    try:
        dpi = float(root.winfo_fpixels("1i"))
        if dpi > 0:
            return max(1.0, dpi / 96.0)
    except Exception:
        pass
    return 1.0


def configure_tk_high_dpi(
    root: Any,
    width: int,
    height: int,
    min_width: int | None = None,
    min_height: int | None = None,
) -> None:
    """设置 Tk 字体缩放并按屏幕 DPI 调整初始窗口尺寸（避免高分辨率下过小/模糊）。"""

    try:
        dpi = float(root.winfo_fpixels("1i"))
        if dpi > 0:
            root.tk.call("tk", "scaling", dpi / 72.0)
    except Exception:
        pass

    scale = tk_dpi_scale(root)
    try:
        screen_w = int(root.winfo_screenwidth())
        screen_h = int(root.winfo_screenheight())
    except Exception:
        screen_w, screen_h = 1920, 1080
    scaled_w = int(width * scale)
    scaled_h = int(height * scale)
    if screen_w > 0:
        scaled_w = min(scaled_w, max(640, int(screen_w * 0.95)))
    if screen_h > 0:
        scaled_h = min(scaled_h, max(480, int(screen_h * 0.90)))
    try:
        root.geometry(f"{scaled_w}x{scaled_h}")
    except Exception:
        pass
    try:
        min_w = int((min_width or width) * scale)
        min_h = int((min_height or height) * scale)
        root.minsize(min(min_w, scaled_w), min(min_h, scaled_h))
    except Exception:
        pass
