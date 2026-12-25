"""简易前端：纯标准库 HTTP 服务与单页 HTML，由一个人操控所有玩家。"""

from .server import GameSession, create_server, main

__all__ = ["GameSession", "create_server", "main"]
