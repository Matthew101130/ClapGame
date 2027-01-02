"""独立的水墨牌桌入口。--practice 在回环地址开一桌真实的四人局。"""

from __future__ import annotations

import asyncio
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager

from clapgame.online import client_desktop
from clapgame.online.client_web import ClientWebServer
from clapgame.online.protocol import decode_line, encode_message
from clapgame.online.server import OnlineGameServer


async def _opponent(port: int, name: str, seat: int, app: ClientWebServer) -> None:
    """电脑席位也只走公开协议。使用公开资源和回合号决定行动。"""
    reader, writer = await asyncio.open_connection("127.0.0.1", port, limit=2**20)
    try:
        writer.write(encode_message({"type": "hello", "name": name}))
        while line := await reader.readline():
            msg = decode_line(line)
            kind = msg["type"]
            if kind in ("lobby_full", "rematch"):
                writer.write(encode_message({"type": "ready"}))
            elif kind in ("turn_start", "turn_result") and not msg.get("game_over"):
                state = msg["state"]
                alive = state["alive_players"]
                if name not in alive:
                    continue
                # 真人阵亡后也留出时间看战报，避免电脑连续结算覆盖结果。
                while app.snapshot()["show_round_result_screen"]:
                    await asyncio.sleep(0.25)
                await asyncio.sleep(0.9 + seat * 0.4)
                player = next(p for p in state["players"] if p["id"] == name)
                step = (state["turn"] + seat) % 3
                action = {"type": "action", "skill_id": "defend" if step else "buy_knife"}
                knives = player["resources"].get("knives", 0)
                if state["turn"] > 1 and step == 2 and knives:
                    target = alive[(alive.index(name) + 1) % len(alive)]
                    action.update(skill_id="kill", targets=[target], params={"knives": knives})
                writer.write(encode_message(action))
            elif kind in ("server_shutdown", "game_aborted", "error"):
                return
            await writer.drain()
    finally:
        writer.close()
        await writer.wait_closed()


async def _practice(app: ClientWebServer, ready: Future, stop: threading.Event) -> None:
    server = OnlineGameServer(port=0, max_players=4, starting_knives=2,
                              starting_electricity=1, idle_timeout=0)
    try:
        await server.start()
        app.default_server_port = server.port
        await asyncio.to_thread(app.connect, {"port": server.port, "name": "行舟"})
        names = ("听雨", "长风", "照雪")
        async with asyncio.TaskGroup() as group:
            opponents = [
                group.create_task(_opponent(server.port, name, seat, app))
                for seat, name in enumerate(names)
            ]
            async with asyncio.timeout(8):
                while app.snapshot()["phase"] != "ready":
                    await asyncio.sleep(0.05)
            await asyncio.to_thread(app.ready)
            ready.set_result(None)
            while not stop.is_set() and app.snapshot()["connected"]:
                await asyncio.sleep(0.25)
            await server.shutdown()
            for task in opponents:
                task.cancel()
    except Exception as exc:
        if not ready.done():
            ready.set_exception(exc)
        raise
    finally:
        await server.shutdown()


@contextmanager
def practice_table(app: ClientWebServer):
    """保持 WebView 在主线程，退出窗口时回收电脑连接和临时服务端。"""
    stop = threading.Event()
    ready = Future()
    with ThreadPoolExecutor(max_workers=1) as pool:
        worker = pool.submit(asyncio.run, _practice(app, ready, stop))
        try:
            ready.result(timeout=12)
            yield
        finally:
            stop.set()
            worker.result()


def main(argv: list[str] | None = None) -> int:
    """保留原牌桌启动命令，与正式客户端共用启动和清理流程。"""
    return client_desktop.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
