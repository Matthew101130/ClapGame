"""服务端游戏流程控制：与网络传输分离的单局/多局状态机。

``GameFlow`` 只负责“游戏进程”：玩家席位、准备阶段、回合引擎、插件加载、
出招收集、统一结算，以及一局结束 {后重新进入下一局准备阶段。
``OnlineGameServer`` 只负责连接与 JSON Lines 协议，所有游戏规则与阶段
切换都委托给本模块。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Iterable

from ..core.engine import GameEngine
from ..skills.basic import install_builtin_skills
from .serialize import serialize_result, serialize_skill, serialize_state

logger = logging.getLogger("clapgame.online.flow")


class GameFlowError(Exception):
    """游戏流程层面的可预期错误（带协议错误码）。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class TurnOutcome:
    """一次回合结算的完整结果，供网络层广播。"""

    result: Any
    result_data: dict[str, Any]
    state_data: dict[str, Any]
    game_over: bool
    winner: str | None
    rematch_state: dict[str, Any] | None = None


class GameFlow:
    """一局接一局的游戏流程控制（不涉及 socket / asyncio）。"""

    PHASE_LOBBY = "lobby"
    PHASE_READY = "ready"
    PHASE_PLAYING = "playing"
    PHASE_CLOSED = "closed"

    def __init__(
        self,
        max_players: int,
        *,
        starting_knives: int = 0,
        starting_electricity: int = 0,
        plugins: Iterable[str] | None = None,
    ) -> None:
        self.max_players = max_players
        self.starting_knives = starting_knives
        self.starting_electricity = starting_electricity
        self.plugin_specs = [
            str(spec).strip() for spec in (plugins or ()) if str(spec).strip()
        ]

        self.phase = self.PHASE_LOBBY
        self.player_ids: list[str] = []
        self.ready: set[str] = set()
        self.game: GameEngine | None = None
        self.plugin_info: list[dict[str, Any]] = []
        self.match_number = 0

    # ------------------------------------------------------------------
    # 阶段控制
    # ------------------------------------------------------------------
    def prepare_match(self, player_ids: Iterable[str]) -> dict[str, Any]:
        """创建新一局并进入准备阶段（初始满员与每局结束后都调用）。"""

        self.player_ids = list(player_ids)
        self.ready = set()
        self.game = self._create_game()
        self.phase = self.PHASE_READY
        self.match_number += 1
        logger.info(
            "第 %d 局进入准备阶段：玩家 %s，等待所有玩家重新准备",
            self.match_number,
            self.player_ids,
        )
        return self.state_with_plugins()

    def start_game(self) -> dict[str, Any]:
        """所有玩家准备完毕，进入游戏开始时的第 0 回合特殊时间状态。"""

        if self.phase != self.PHASE_READY or self.game is None:
            raise GameFlowError("INVALID_STATE", "当前阶段不能开始游戏")
        self.phase = self.PHASE_PLAYING
        logger.info(
            "第 %d 局开始：第 0 回合（特殊时间状态），出招将从第 1 回合开始",
            self.match_number,
        )
        return self.state_with_plugins()

    def begin_first_turn(self) -> dict[str, Any]:
        """结束第 0 回合特殊时间状态，进入第 1 回合（首个可出招回合）。"""

        if self.game is None:
            raise GameFlowError("INVALID_STATE", "当前没有进行中的对局")
        self.game.begin_first_turn()
        logger.info("第 %d 局：第 1 回合开始", self.match_number)
        return self.state_with_plugins()

    def mark_ready(self, player_id: str) -> bool:
        """记录玩家准备，返回该玩家是否此前已经准备过。"""

        if self.phase != self.PHASE_READY:
            raise GameFlowError(
                "INVALID_STATE", f"当前阶段为 {self.phase}，不能发送准备消息"
            )
        if player_id not in self.player_ids:
            raise GameFlowError("UNKNOWN_PLAYER", "玩家不在本局游戏中")
        already = player_id in self.ready
        self.ready.add(player_id)
        return already

    def all_ready(self) -> bool:
        return bool(self.player_ids) and all(
            player_id in self.ready for player_id in self.player_ids
        )

    def ordered_ready(self) -> list[str]:
        return [pid for pid in self.player_ids if pid in self.ready]

    def ordered_waiting(self) -> list[str]:
        return [pid for pid in self.player_ids if pid not in self.ready]

    # ------------------------------------------------------------------
    # 出招与结算
    # ------------------------------------------------------------------
    def submit_action(
        self,
        player_id: str,
        skill_id: str,
        targets: list[str],
        amount: int,
        use_self_damage: bool = False,
        self_damage: bool | None = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        if self.phase != self.PHASE_PLAYING or self.game is None:
            raise GameFlowError(
                "INVALID_STATE", f"当前阶段为 {self.phase}，不能出招"
            )
        player = self.game.players.get(player_id)
        if player is None:
            raise GameFlowError("UNKNOWN_PLAYER", "玩家不在本局游戏中")
        if not player.alive:
            usable_when_dead = False
            try:
                usable_when_dead = self.game.registry.resolve(
                    skill_id
                ).metadata.usable_when_dead
            except Exception:
                usable_when_dead = False
            if not usable_when_dead:
                raise GameFlowError("PLAYER_DEAD", "你已经死亡，本回合不能出招")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            raise GameFlowError("INVALID_ACTION", "params 必须是对象")
        if player_id in self.game.pending_actions:
            raise GameFlowError(
                "DUPLICATE_ACTION", "本回合你已经提交过出招，不能重复提交"
            )
        return self.game.submit(
            player_id,
            skill_id,
            targets=targets,
            amount=amount,
            params=params,
            use_self_damage=use_self_damage,
            self_damage=self_damage,
        )

    def is_turn_complete(self) -> bool:
        if self.game is None:
            return False
        pending = self.game.pending_actions
        return all(pid in pending for pid in self.game.alive_player_ids)

    def resolve_turn(self) -> TurnOutcome:
        """统一结算当前回合；若本局结束，立即创建下一局并回到准备阶段。"""

        if self.game is None:
            raise GameFlowError("INVALID_STATE", "当前没有进行中的对局")
        result = self.game.resolve_turn()
        result_data = serialize_result(self.game, result)
        state_data = self.state_with_plugins()
        game_over = self.game.game_over
        winner = self.game.winner
        rematch_state: dict[str, Any] | None = None
        if game_over:
            # 仅结束这一局：保留已连接玩家，创建新对局并进入准备阶段。
            rematch_state = self.prepare_match(list(self.player_ids))
        else:
            self.phase = self.PHASE_PLAYING
        return TurnOutcome(
            result=result,
            result_data=result_data,
            state_data=state_data,
            game_over=game_over,
            winner=winner,
            rematch_state=rematch_state,
        )

    # ------------------------------------------------------------------
    # 状态与清理
    # ------------------------------------------------------------------
    def state_with_plugins(self) -> dict[str, Any]:
        if self.game is None:
            raise GameFlowError("INVALID_STATE", "当前没有对局状态")
        state = serialize_state(self.game)
        state["plugins"] = self.plugin_info
        return state

    def _create_game(self) -> GameEngine:
        game = GameEngine()
        for player_id in self.player_ids:
            game.add_player(
                player_id,
                resources={
                    "knives": self.starting_knives,
                    "electricity": self.starting_electricity,
                },
            )
        install_builtin_skills(game)
        self.plugin_info = []
        for spec in self.plugin_specs:
            before = set(game.registry.skills)
            plugin = game.register_plugin(spec)
            added_skills = [
                serialize_skill(skill)
                for skill_id, skill in game.registry.skills.items()
                if skill_id not in before
            ]
            info = {
                "name": getattr(plugin, "name", str(spec)),
                "description": getattr(plugin, "description", ""),
                "skills": added_skills,
            }
            self.plugin_info.append(info)
            logger.info(
                "已启用服务端插件：%s（新增技能：%s）",
                info["name"],
                [skill["skill_id"] for skill in added_skills],
            )
        return game

    def reset_to_lobby(self) -> None:
        """对局中止/断线时回到大厅等待重新满员。"""

        self.phase = self.PHASE_LOBBY
        self.player_ids = []
        self.ready.clear()
        self.game = None
        self.plugin_info = []
        self.match_number = 0

    def close(self) -> None:
        self.phase = self.PHASE_CLOSED
        self.ready.clear()
        self.game = None
        self.player_ids = []
        self.plugin_info = []
