"""ClapGame 多人在线客户端（交互式命令行）。

启动示例::

    python -m clapgame.online.client
    python -m clapgame.online.client --name A
    python -m clapgame.online.client --host 127.0.0.1 --port 11451

连接后先输入你的玩家名称（或使用 --name 指定）；人数满后输入“准备”或
“ready”发送准备；游戏开始后按提示选择技能、目标、技能参数与是否使用自伤。
"""

from __future__ import annotations

import argparse
import json
import queue
import re
import socket
import sys
import threading
from typing import Any

from .protocol import DEFAULT_HOST, PORT


class OnlineGameClient:
    """基于 TCP + JSON Lines 的同步客户端；后台线程接收推送消息。"""

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = PORT,
        name: str | None = None,
        connect_timeout: float = 5.0,
    ) -> None:
        self.host = host
        self.port = port
        self.name = name
        self.connect_timeout = connect_timeout

        self.sock: socket.socket | None = None
        self._reader_file: Any = None
        self._writer_file: Any = None
        self._write_lock = threading.Lock()
        self._stop = threading.Event()
        self._events: "queue.Queue[dict[str, Any]]" = queue.Queue()
        self._reader_thread: threading.Thread | None = None

        self.player_id: str | None = None
        self.max_players: int | None = None
        self.players: list[str] = []
        self.state: dict[str, Any] | None = None
        self.plugins: list[dict[str, Any]] = []
        self.ready_sent = False
        self.pending_action = False
        self.exit_code = 0

    # ------------------------------------------------------------------
    # 连接与收发
    # ------------------------------------------------------------------
    def connect(self) -> None:
        """连接服务端并发送 hello 消息（此时开始后台接收线程）。"""

        self.sock = socket.create_connection(
            (self.host, self.port), timeout=self.connect_timeout
        )
        self.sock.settimeout(None)
        self._reader_file = self.sock.makefile("r", encoding="utf-8", newline="\n")
        self._writer_file = self.sock.makefile("w", encoding="utf-8", newline="\n")
        self._send({"type": "hello", "name": self.name or ""})
        self._reader_thread = threading.Thread(
            target=self._reader_loop, name="clapgame-online-reader", daemon=True
        )
        self._reader_thread.start()

    def _send(self, payload: dict[str, Any]) -> None:
        if self._writer_file is None:
            raise ConnectionError("尚未连接服务端")
        data = json.dumps(payload, ensure_ascii=False) + "\n"
        with self._write_lock:
            self._writer_file.write(data)
            self._writer_file.flush()

    def _reader_loop(self) -> None:
        try:
            for line in self._reader_file:
                if self._stop.is_set():
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    print("\n[客户端] 收到无法解析的服务端消息，已忽略。")
                    continue
                if not isinstance(message, dict):
                    print("\n[客户端] 收到格式异常的服务端消息，已忽略。")
                    continue
                self._handle_message(message)
                if self._stop.is_set():
                    break
        except (OSError, ValueError):
            pass
        finally:
            if not self._stop.is_set():
                print("\n[连接] 服务端已关闭连接。")
                self.exit_code = self.exit_code or 1
                self._stop.set()
            self._events.put({"kind": "stop"})

    def close(self) -> None:
        self._stop.set()
        for file_obj in (self._reader_file, self._writer_file):
            try:
                if file_obj is not None:
                    file_obj.close()
            except Exception:
                pass
        self._reader_file = None
        self._writer_file = None
        if self.sock is not None:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None

    # ------------------------------------------------------------------
    # 服务端消息处理（后台线程）
    # ------------------------------------------------------------------
    def _handle_message(self, message: dict[str, Any]) -> None:
        message_type = message.get("type")
        if message_type == "welcome":
            self.player_id = message.get("player_id")
            self.max_players = message.get("max_players")
            self.players = list(message.get("players", []))
            print(
                f"\n[连接] 连接成功，你的玩家 ID：{self.player_id}"
                f"（{len(self.players)}/{self.max_players}）"
            )
        elif message_type == "player_joined":
            self.players = list(message.get("players", []))
            self.max_players = message.get("max_players", self.max_players)
            print(
                f"\n[大厅] 玩家 {message.get('player_id')} 加入"
                f"（{len(self.players)}/{self.max_players}）"
            )
        elif message_type == "player_left":
            self.players = list(message.get("players", []))
            self.state = message.get("state", self.state)
            print(f"\n[通知] {message['player_id']}退出游戏")
        elif message_type == "plugins":
            self.plugins = list(message.get("plugins", []))
            print(f"\n[插件] {message.get('message', '服务端插件信息')}")
            if not self.plugins:
                print("  （本局未启用插件）")
            for item in self.plugins:
                description = item.get("description") or "无描述"
                skills = "、".join(
                    f"{skill.get('name')}（{skill.get('skill_type')}）"
                    for skill in item.get("skills", [])
                ) or "无新增技能"
                print(
                    f"  - {item.get('name', '未命名插件')}：{description}；"
                    f"提供技能：{skills}"
                )
        elif message_type == "lobby_full":
            self.players = list(message.get("players", []))
            self.max_players = message.get("max_players", self.max_players)
            if message.get("plugins") and not self.plugins:
                self.plugins = list(message.get("plugins", []))
            print(f"\n[准备] {message.get('message', '人数已满，请准备')}")
            print(f"[准备] 本局玩家：{', '.join(self.players)}")
            if not self.ready_sent:
                self._events.put({"kind": "ready_prompt"})
        elif message_type == "player_ready":
            ready = ", ".join(message.get("ready_players", [])) or "无"
            waiting = ", ".join(message.get("waiting_players", [])) or "无"
            print(
                f"\n[准备] {message.get('message', '')}｜"
                f"已准备：{ready}；未准备：{waiting}"
            )
        elif message_type == "game_start":
            self.state = message.get("state")
            self.pending_action = False
            print("\n==========================================")
            print("游戏开始！" + str(message.get("message", "")))
            if isinstance(self.state, dict) and self.state.get("plugins") and not self.plugins:
                self.plugins = list(self.state["plugins"])
            self._print_state(self.state)
            # 第 0 回合是特殊时间状态，不出招；等待服务端发送 turn_start（第 1 回合）。
        elif message_type == "turn_start":
            self.state = message.get("state")
            self.pending_action = False
            print("\n------------------------------------------")
            print(f"[回合] 第 {message.get('turn', '?')} 回合开始：" +
                  str(message.get("message", "请出招")))
            self._print_state(self.state)
            if self._is_my_turn():
                self._events.put({"kind": "play_prompt"})
        elif message_type == "action_accepted":
            self.pending_action = False
            action = message.get("action", {})
            print(
                f"\n[出招] 已接受：{action.get('name') or '未知技能'}"
                f"｜等待其他玩家提交后统一结算"
            )
        elif message_type == "turn_progress":
            # 兼容旧服务端消息：按规则客户端不展示其他玩家是否已提交。
            pass
        elif message_type == "turn_result":
            self.pending_action = False
            self.state = message.get("state")
            self._print_turn_result(message)
            if message.get("game_over"):
                # 本局结束：客户端不退出，等待服务端发送 rematch 进入下一局准备阶段。
                print("\n[新一局] 本局结束，等待服务端开启下一局准备阶段……")
            elif self._is_my_turn():
                self._events.put({"kind": "play_prompt"})
        elif message_type == "rematch":
            self.state = message.get("state")
            self.pending_action = False
            self.ready_sent = False
            self.max_players = message.get("max_players", self.max_players)
            waiting = message.get("waiting_players")
            if waiting:
                self.players = list(waiting)
            if message.get("plugins") is not None:
                self.plugins = list(message.get("plugins", []))
            print("\n==========================================")
            print(
                f"[新一局] 第 {message.get('match_number', '?')} 局准备阶段："
                f"{message.get('message', '请重新准备')}"
            )
            self._print_state(self.state)
            self._events.put({"kind": "ready_prompt"})
        elif message_type == "game_aborted":
            print(f"\n[中止] 游戏中止（{message.get('code')}）：{message.get('message')}")
            self.exit_code = self.exit_code or 1
            self._stop.set()
            self._events.put({"kind": "stop"})
        elif message_type == "server_shutdown":
            print(f"\n[服务端] {message.get('message', '服务端已关闭')}")
            self._stop.set()
            self._events.put({"kind": "stop"})
        elif message_type == "error":
            code = message.get("code", "ERROR")
            text = message.get("message", "未知错误")
            print(f"\n[错误] {code}：{text}")
            if message.get("fatal"):
                self.exit_code = self.exit_code or 1
                self._stop.set()
                self._events.put({"kind": "stop"})
            elif self.pending_action:
                self.pending_action = False
                if self._is_my_turn():
                    self._events.put({"kind": "play_prompt"})
        elif message_type == "pong":
            print("\n[心跳] pong")
        else:
            print(f"\n[客户端] 收到未知消息类型：{message_type!r}")

    def _is_my_turn(self) -> bool:
        if not self.state or not self.player_id:
            return False
        if self.state.get("game_over"):
            return False
        if self.player_id in self.state.get("alive_players", []):
            return True
        # 死亡玩家默认不能出招；但若持有“死亡时可用”技能的固定消耗资源
        # （如“吃鱼”需要烤鱼），仍可尝试提交该技能以复活。
        if not self.state.get("turn"):
            return False
        player = next(
            (
                item
                for item in self.state.get("players", [])
                if item.get("id") == self.player_id
            ),
            None,
        )
        return any(
            self._skill_affordable(skill, player)
            for skill in self.state.get("skills", [])
            if skill.get("usable_when_dead")
        )

    @staticmethod
    def _skill_affordable(
        skill: dict[str, Any], player: dict[str, Any] | None
    ) -> bool:
        if player is None:
            return False
        resources = player.get("resources", {})
        cost = skill.get("cost", {})
        required = dict(cost.get("fixed") or {})
        specs = cost.get("param_specs", {})
        for key, resource in cost.get("param_costs", {}).items():
            minimum = specs[key]["minimum"]
            required[resource] = required.get(resource, 0) + minimum
        return all(resources.get(key, 0) >= value for key, value in required.items())

    def _my_skills(self) -> list[dict[str, Any]]:
        state = self.state or {}
        buff_id = (state.get("buff") or {}).get("assignments", {}).get(self.player_id)
        skills = [
            skill for skill in state.get("skills", [])
            if skill.get("action_usable", True)
            and (
                not skill["skill_id"].startswith("buff:")
                or (buff_id and skill["skill_id"].startswith(f"buff:{buff_id}:"))
            )
        ]
        if self.player_id in state.get("alive_players", []):
            return skills
        return [skill for skill in skills if skill.get("usable_when_dead")]

    # ------------------------------------------------------------------
    # 打印辅助
    # ------------------------------------------------------------------
    @staticmethod
    def _print_state(state: dict[str, Any] | None) -> None:
        if not state:
            return
        print(
            f"[状态] 第 {state.get('turn')} 回合；"
            f"存活：{', '.join(state.get('alive_players', [])) or '无'}"
        )
        for player in state.get("players", []):
            status = "存活" if player.get("alive") else "死亡"
            items = "、".join(
                f"{item['name']} {item['amount']}"
                for item in player.get("resource_items", [])
            ) or "无资源"
            print(
                f"  {player['id']}: {status}，生命 {player['hp']}/{player['max_hp']}，"
                f"复活次数 {player.get('revive_count', 0)}；{items}"
            )
            display = (player.get("buff") or {}).get("display", {})
            if display.get("full_text"):
                print(display["full_text"])

    @staticmethod
    def _params_text(skill: dict[str, Any], params: dict[str, Any]) -> str:
        specs = skill.get("cost", {}).get("param_specs", {})
        values = "、".join(
            f"{specs[key]['label']} {value}"
            for key, value in params.items()
            if value and key in specs
        )
        return f"｜{values}" if values else ""

    def _print_turn_result(self, message: dict[str, Any]) -> None:
        result = message.get("result", {})
        state = message.get("state") or self.state or {}
        skills = {skill["skill_id"]: skill for skill in state.get("skills", [])}
        print("\n==========================================")
        print(f"第 {result.get('turn')} 回合结算结果")
        print("出招：")
        for pid, action in result.get("actions", {}).items():
            target_text = (
                " → " + ", ".join(action.get("targets", []))
                if action.get("targets")
                else ""
            )
            self_text = "（使用自伤）" if action.get("use_self_damage") else ""
            skill = skills.get(action["skill_id"], {})
            params_text = self._params_text(skill, action.get("params", {}))
            print(
                f"  {pid}: {action.get('name') or '未知技能'}"
                f"{target_text}{params_text}{self_text}"
            )
        print("伤害结算：")
        final_damage = result.get("final_damage", {})
        final_segments = result.get("final_segments", {})
        hp_loss = result.get("hp_loss", {})
        for pid, damage in final_damage.items():
            segments = final_segments.get(pid, [])
            lost = hp_loss.get(pid, 0)
            if damage or segments or lost:
                print(
                    f"  {pid}: 最终伤害 {damage}，最终伤害段 {segments}"
                    + (f"，生命流失 {lost}" if lost else "")
                )
        deaths = result.get("deaths", [])
        print(f"死亡：{', '.join(deaths) if deaths else '无'}")
        winner = message.get("winner")
        print(f"胜者：{winner if winner else '无'}")
        print("日志：")
        for line in result.get("logs", []):
            print("  " + line)
        if message.get("game_over"):
            print("\n========== 游戏结束 ==========")
            if winner:
                print(f"玩家 {winner} 获胜！")
            else:
                print("无存活玩家，本局无胜者。")
        self._print_state(message.get("state"))

    # ------------------------------------------------------------------
    # 交互主循环
    # ------------------------------------------------------------------
    def run_interactive(self) -> None:
        """运行交互循环，直到游戏结束、被中止或服务端关闭。"""

        while not self._stop.is_set():
            try:
                event = self._events.get(timeout=0.2)
            except queue.Empty:
                continue
            kind = event.get("kind")
            if kind == "stop":
                break
            if kind == "ready_prompt":
                if not self._prompt_ready():
                    break
            elif kind == "play_prompt":
                if not self._prompt_action():
                    break

    @staticmethod
    def _read_input(prompt: str) -> str | None:
        try:
            return input(prompt)
        except EOFError:
            print("\n[输入] 标准输入已结束，断开连接。")
            return None
        except KeyboardInterrupt:
            print("\n[连接] 已取消输入，断开与服务器的连接。")
            return None

    def _prompt_ready(self) -> bool:
        while not self._stop.is_set() and not self.ready_sent:
            line = self._read_input("请输入“准备”或 ready 后回车 > ")
            if line is None:
                return False
            if line.strip().lower() in ("准备", "ready", "r", "是", "y", "yes"):
                try:
                    self._send({"type": "ready"})
                except (OSError, ConnectionError) as exc:
                    print(f"\n[错误] 发送准备失败：{exc}")
                    return False
                self.ready_sent = True
                print("[准备] 已发送准备，等待其他玩家……")
                return True
            print("无法识别，请输入“准备”或 ready。")
        return True

    def _prompt_action(self) -> bool:
        if not self._is_my_turn() or self.state is None:
            return True
        print("\n------------------------------------------")
        print(f"第 {self.state.get('turn')} 回合：轮到你出招（玩家 {self.player_id}）")
        self._print_state(self.state)
        skills = self._my_skills()
        by_id = {skill["skill_id"]: skill for skill in skills}
        by_name = {skill["name"]: skill for skill in skills}

        skill: dict[str, Any] | None = None
        while skill is None:
            line = self._read_input(
                "请输入技能名称（输入“技能”查看全部，输入“技能 伤害”只看伤害类）> "
            )
            if line is None:
                return False
            text = line.strip()
            if not text:
                if self.player_id not in self.state.get("alive_players", []):
                    # 死亡玩家的“吃鱼”是可选出招，允许留空跳过。
                    return True
                continue
            command, *args = text.split(maxsplit=1)
            if command.lower() in ("list", "ls", "技能") and text not in by_name:
                matches = [item for item in skills if not args or item["skill_type"] == args[0]]
                if not matches:
                    print("没有该类型的技能，输入“技能”查看全部技能。")
                for item in matches:
                    extra = "，可自伤" if item.get("supports_self_damage") else ""
                    print(f"  - {item['name']}（{item['skill_type']}{extra}）：{item['description']}")
                continue
            if text.lower() in ("state", "状态"):
                self._print_state(self.state)
                continue
            skill = by_id.get(text) or by_name.get(text)
            if skill is None:
                print("没有找到该技能，请重新输入（输入“技能”查看技能列表）。")
        skill_id = skill["skill_id"]

        rule = skill.get("target_rule", {})
        targets: list[str] = []
        if rule.get("max_targets") != 0:
            alive_players = [
                p["id"] for p in self.state.get("players", []) if p.get("alive")
            ]
            candidates = [
                pid
                for pid in alive_players
                if (pid != self.player_id and rule.get("allow_others", True))
                or (pid == self.player_id and rule.get("allow_self"))
            ]
            if rule.get("default_all_others"):
                hint = "留空默认选择所有其他存活玩家"
            elif rule.get("max_targets") == 1:
                hint = "请选择 1 个目标"
            elif rule.get("min_targets", 0) > 0:
                hint = f"至少选择 {rule['min_targets']} 个目标"
            else:
                hint = "可留空"
            line = self._read_input(
                f"选择目标（候选：{', '.join(candidates) or '无'}；{hint}；逗号/空格分隔）> "
            )
            if line is None:
                return False
            text = line.strip()
            if text:
                targets = [part for part in re.split(r"[,，\s]+", text) if part]

        params: dict[str, int] = {}
        for key, spec in skill.get("cost", {}).get("param_specs", {}).items():
            label = spec["label"]
            minimum = spec["minimum"]
            maximum = spec["maximum"]
            limits = f"至少 {minimum}" if maximum is None else f"{minimum}～{maximum}"
            while True:
                line = self._read_input(f"{label}（{limits}，默认 {minimum}）> ")
                if line is None:
                    return False
                try:
                    value = int(line) if line.strip() else minimum
                except ValueError:
                    print(f"{label}必须是整数。")
                    continue
                if value < minimum or (maximum is not None and value > maximum):
                    print(f"{label}应为 {limits}。")
                    continue
                params[key] = value
                break

        use_self_damage = False
        if skill.get("supports_self_damage") or skill.get("skill_type") == "伤害":
            line = self._read_input(
                "使用自伤会由你承受攻击。若所选目标中有人使用“反转”，则由其中排在最前的一人替你承受。\n"
                "是否使用自伤？[y/N] > "
            )
            if line is None:
                return False
            use_self_damage = line.strip().lower() in ("y", "yes", "是", "1", "true")

        payload = {
            "type": "action",
            "skill_id": skill_id,
            "targets": targets,
            "params": params,
            "use_self_damage": use_self_damage,
        }
        try:
            self.pending_action = True
            self._send(payload)
        except (OSError, ConnectionError) as exc:
            self.pending_action = False
            print(f"\n[错误] 发送出招失败：{exc}")
            return False
        self_text = "（使用自伤）" if use_self_damage else ""
        print(
            f"[出招] 已发送：{skill['name']}"
            + (f" → {', '.join(targets)}" if targets else "")
            + f"{self._params_text(skill, params)}{self_text}；等待服务端确认……"
        )
        return True


# ----------------------------------------------------------------------
# 命令行入口
# ----------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="ClapGame 多人在线客户端（默认连接 127.0.0.1:11451）"
    )
    parser.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help=f"服务端地址（默认 {DEFAULT_HOST}）",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=PORT,
        help=f"服务端端口（默认 {PORT}）",
    )
    parser.add_argument(
        "--name",
        default=None,
        help="玩家名称/ID（可选；不填则服务端自动分配 A、B、C……）",
    )
    parser.add_argument(
        "--connect-timeout",
        type=float,
        default=5.0,
        help="连接服务端超时秒数（默认 5）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    client = OnlineGameClient(
        host=args.host,
        port=args.port,
        name=args.name,
        connect_timeout=args.connect_timeout,
    )
    try:
        client.connect()
        client.run_interactive()
    except ConnectionRefusedError:
        print(
            f"[错误] 无法连接服务端 {args.host}:{args.port}：连接被拒绝"
            "（服务端未启动、已关闭或房间已满）。"
        )
        return 1
    except socket.timeout:
        print(f"[错误] 连接服务端 {args.host}:{args.port} 超时。")
        return 1
    except OSError as exc:
        print(f"[错误] 网络错误：{exc}")
        return 1
    except KeyboardInterrupt:
        print("\n[连接] 已断开与服务器的连接。")
        return 0
    finally:
        client.close()
    return client.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
