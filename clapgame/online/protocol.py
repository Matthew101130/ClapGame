"""在线多人模式的 JSON Lines 协议常量与编解码辅助。"""

from __future__ import annotations

import json
from typing import Any, Mapping

DEFAULT_PORT = 11451
# 兼容旧名称：默认端口。实际端口由服务端启动时决定（可传 port 或 --port 覆盖）。
PORT = DEFAULT_PORT
DEFAULT_HOST = "127.0.0.1"
MAX_MESSAGE_BYTES = 64 * 1024

# 客户端 -> 服务端
MSG_HELLO = "hello"
MSG_READY = "ready"
MSG_ACTION = "action"
MSG_PING = "ping"
MSG_BUFF_CHOOSE = "buff_choose"
MSG_BUFF_ANSWER = "buff_answer"

# 服务端 -> 客户端
MSG_WELCOME = "welcome"
MSG_PLAYER_JOINED = "player_joined"
MSG_PLAYER_LEFT = "player_left"
MSG_LOBBY_FULL = "lobby_full"
MSG_PLAYER_READY = "player_ready"
MSG_GAME_START = "game_start"
MSG_TURN_START = "turn_start"
MSG_PLUGINS = "plugins"
MSG_REMATCH = "rematch"
MSG_ACTION_ACCEPTED = "action_accepted"
MSG_TURN_PROGRESS = "turn_progress"
MSG_TURN_RESULT = "turn_result"
MSG_GAME_ABORTED = "game_aborted"
MSG_ERROR = "error"
MSG_PONG = "pong"
MSG_SERVER_SHUTDOWN = "server_shutdown"
MSG_BUFF_UPDATE = "buff_update"
MSG_BUFF_QUESTION = "buff_question"
MSG_BUFF_QUESTION_RESULT = "buff_question_result"


class ProtocolError(Exception):
    """消息不符合协议时抛出。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def encode_message(payload: Mapping[str, Any]) -> bytes:
    """把一条消息编码为单行 UTF-8 JSON（以换行结尾）。"""

    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return (text + "\n").encode("utf-8")


def decode_line(raw: bytes) -> dict[str, Any]:
    """解码并校验一行 JSON 消息，返回字典。"""

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ProtocolError("INVALID_ENCODING", "消息不是合法的 UTF-8 文本") from exc
    if not text.strip():
        raise ProtocolError("INVALID_MESSAGE", "消息不能为空")
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProtocolError("INVALID_JSON", f"消息不是合法的 JSON: {exc.msg}") from exc
    if not isinstance(payload, dict):
        raise ProtocolError("INVALID_MESSAGE", "消息必须是 JSON 对象")
    message_type = payload.get("type")
    if not isinstance(message_type, str) or not message_type:
        raise ProtocolError("INVALID_MESSAGE", "消息缺少非空字符串字段 type")
    return payload
