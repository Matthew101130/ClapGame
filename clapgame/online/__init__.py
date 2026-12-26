"""ClapGame 多人在线原型（仅使用 Python 标准库）。

启动服务端::

    python -m clapgame.online.server --players 2

启动客户端（可多开）::

    python -m clapgame.online.client --name A
    python -m clapgame.online.client --name B
"""

from __future__ import annotations

from typing import Any

from .protocol import DEFAULT_HOST, DEFAULT_PORT, PORT

__all__ = ["OnlineGameServer", "OnlineGameClient", "PORT", "DEFAULT_PORT", "DEFAULT_HOST"]


def __getattr__(name: str) -> Any:
    """按需导入，避免 ``python -m clapgame.online.server`` 出现 runpy 警告。"""

    if name == "OnlineGameServer":
        from .server import OnlineGameServer

        return OnlineGameServer
    if name == "OnlineGameClient":
        from .client import OnlineGameClient

        return OnlineGameClient
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
