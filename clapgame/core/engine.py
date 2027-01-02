"""GameEngine 回合引擎。"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any, Iterable, Mapping

from .errors import (
    DuplicatePlayerError,
    DuplicatePluginError,
    InsufficientResourceError,
    InvalidActionError,
    PlayerDeadError,
    PluginLoadError,
    ResolutionError,
    UnknownPlayerError,
    UnknownSkillError,
)
from .events import EventBus, EventHandler, EventPhase
from .models import (
    DAMAGE_SELF,
    RESOURCE_BLACK_HOLE,
    RESOURCE_BLADE,
    RESOURCE_DISPLAY_NAMES,
    RESOURCE_ELECTRICITY,
    RESOURCE_FISH,
    RESOURCE_ICE_FISH,
    RESOURCE_KNIVES,
    RESOURCE_PLACED_BLADE,
    RESOURCE_QUASAR,
    RESOURCE_ROAST_FISH,
    RESOURCE_WATER,
    RESOURCE_WORMHOLE,
    SKILL_TYPE_DAMAGE,
    Action,
    Attack,
    PlayerState,
    ReviveEvent,
    TurnContext,
    TurnResult,
    is_pierce_damage,
)
from .plugins import Plugin, load_plugin
from .registry import Skill, SkillRegistry
from .resolver import (
    apply_defense,
    apply_reversal,
    build_raw_packets,
    capture_defense_sequences,
    resolve_attack_vs_attack,
    validate_attacks,
    validate_final_damage,
    validate_packets,
)


def _resource_text(resource: str, amount: int) -> str:
    if resource == RESOURCE_KNIVES:
        return f"{amount} 把刀"
    if resource == RESOURCE_ELECTRICITY:
        return f"{amount} 格电"
    if resource == RESOURCE_WORMHOLE:
        return f"{amount} 个虫洞"
    if resource == RESOURCE_BLACK_HOLE:
        return f"{amount} 个黑洞"
    if resource == RESOURCE_QUASAR:
        return f"{amount} 个类星体"
    if resource == RESOURCE_FISH:
        return f"{amount} 条鱼"
    if resource == RESOURCE_ICE_FISH:
        return f"{amount} 条冰鱼"
    if resource == RESOURCE_ROAST_FISH:
        return f"{amount} 条烤鱼"
    if resource == RESOURCE_WATER:
        return f"{amount} 桶水"
    if resource == RESOURCE_BLADE:
        return f"{amount} 根飞刃"
    if resource == RESOURCE_PLACED_BLADE:
        return f"{amount} 根飞刃（已布置）"
    return f"{amount} 个 {resource}"


class GameEngine:
    """可扩展的回合制游戏引擎。"""

    def __init__(self, players: Iterable[str] | None = None) -> None:
        self.players: dict[str, PlayerState] = {}
        self.turn = 0
        self.registry = SkillRegistry()
        self.events = EventBus()
        self.plugins: list[Plugin] = []
        self.resource_names: dict[str, str] = dict(RESOURCE_DISPLAY_NAMES)
        self._pending: dict[str, Action] = {}
        self._turn_ctx: TurnContext | None = None
        self._history: list[TurnResult] = []
        self._last_result: TurnResult | None = None
        if players is not None:
            for player_id in players:
                self.add_player(player_id)

    # ------------------------------------------------------------------
    # 玩家管理
    # ------------------------------------------------------------------
    def add_player(
        self,
        player_id: str,
        max_hp: int = 1,
        resources: Mapping[str, int] | None = None,
        revive_count: int = 0,
    ) -> PlayerState:
        if player_id in self.players:
            raise DuplicatePlayerError(f"玩家已存在: {player_id}")
        player = PlayerState(
            player_id=player_id,
            max_hp=max_hp,
            resources=dict(resources) if resources is not None else None,
            revive_count=revive_count,
        )
        self.players[player_id] = player
        return player

    @property
    def alive_players(self) -> list[PlayerState]:
        return [player for player in self.players.values() if player.alive]

    @property
    def alive_player_ids(self) -> list[str]:
        return [player.player_id for player in self.alive_players]

    @property
    def winner(self) -> str | None:
        """仅剩 1 名存活玩家时返回该玩家 ID，否则返回 None。"""

        alive = self.alive_player_ids
        if len(alive) == 1:
            return alive[0]
        return None

    @property
    def game_over(self) -> bool:
        """存活玩家不超过 1 人时游戏结束。"""

        return bool(self.players) and len(self.alive_player_ids) <= 1

    @property
    def is_special_time_state(self) -> bool:
        """游戏开始时的第 0 回合是特殊时间状态：不接收出招、不结算。

        出招从第 1 回合开始；首次出招或调用 ``begin_first_turn`` 后进入第 1 回合。
        """

        return self.turn == 0

    def begin_first_turn(self) -> None:
        """结束第 0 回合特殊时间状态，进入第 1 回合（首个可出招回合）。"""

        if self.turn > 0:
            return
        self.turn = 1
        self._pending.clear()
        self._turn_ctx = None
        self._ensure_turn_started()

    @property
    def pending_actions(self) -> dict[str, Action]:
        return dict(self._pending)

    @property
    def history(self) -> tuple[TurnResult, ...]:
        return tuple(self._history)

    @property
    def last_result(self) -> TurnResult | None:
        return self._last_result

    def register_resource_name(self, resource: str, name: str) -> None:
        """注册或覆盖资源的中文显示名称（插件自定义资源可用）。"""

        if not isinstance(resource, str) or not resource:
            raise ValueError("资源 ID 必须是非空字符串")
        if not isinstance(name, str) or not name:
            raise ValueError("资源显示名称必须是非空字符串")
        self.resource_names[resource] = name

    def resource_summary(self, player_id: str) -> list[tuple[str, int]]:
        """返回指定玩家当前所有非零资源的中文名称与数量。"""

        self._ensure_player(player_id)
        return self.players[player_id].resource_summary(self.resource_names)

    def resource_overview(self) -> dict[str, list[tuple[str, int]]]:
        """返回所有玩家当前非零资源的中文名称与数量。"""

        return {
            player_id: player.resource_summary(self.resource_names)
            for player_id, player in self.players.items()
        }

    # ------------------------------------------------------------------
    # 扩展接口
    # ------------------------------------------------------------------
    def register_skill(
        self,
        skill: Skill,
        aliases: Iterable[str] = (),
    ) -> Skill:
        return self.registry.register(skill, aliases=aliases)

    def register_plugin(self, plugin: Plugin | str | Path) -> Plugin:
        """注册插件。

        ``plugin`` 可以是插件文件夹路径（``str`` 或 ``Path``）、
        内置插件文件夹名（如 ``"example"``），或已实现 Plugin 协议的对象。
        同名插件重复注册会抛出 :class:`DuplicatePluginError`。
        """

        if isinstance(plugin, (str, Path)):
            resolved = load_plugin(plugin)
        else:
            resolved = plugin
        if not callable(getattr(resolved, "install", None)):
            raise PluginLoadError("插件必须提供 install(engine) 方法")
        name = getattr(resolved, "name", None)
        if not isinstance(name, str) or not name:
            raise PluginLoadError("插件必须提供非空的 name")
        if any(getattr(existing, "name", None) == name for existing in self.plugins):
            raise DuplicatePluginError(f"插件已注册: {name}")
        resolved.install(self)
        self.plugins.append(resolved)
        return resolved

    def on(
        self,
        phase: EventPhase,
        handler: EventHandler,
        priority: int = 0,
    ) -> EventHandler:
        return self.events.on(phase, handler, priority=priority)

    # ------------------------------------------------------------------
    # 出招
    # ------------------------------------------------------------------
    def submit(
        self,
        player_id: str,
        skill_id: str,
        targets: Iterable[str] | str | None = None,
        params: Mapping[str, Any] | None = None,
        use_self_damage: bool = False,
        self_damage: bool | None = None,
    ) -> Action:
        self._ensure_player(player_id)
        player = self.players[player_id]
        if self.game_over:
            if self.winner is not None:
                raise InvalidActionError(
                    f"游戏已结束：玩家 {self.winner} 获胜，不能继续出招"
                )
            raise InvalidActionError("游戏已结束，不能继续出招")

        try:
            skill = self.registry.resolve(skill_id)
        except UnknownSkillError as exc:
            raise UnknownSkillError("未找到该技能，请重新选择") from exc
        metadata = skill.metadata
        if not player.alive and not metadata.usable_when_dead:
            raise PlayerDeadError(f"玩家 {player_id} 已死亡，不能出招")
        if player_id in self._pending:
            raise InvalidActionError(
                f"玩家 {player_id} 本回合已经出招；每人每回合最多使用 1 个技能"
            )

        if self_damage is not None:
            if not isinstance(self_damage, bool):
                raise InvalidActionError("self_damage 必须是布尔值")
            if use_self_damage is not False and use_self_damage != self_damage:
                raise InvalidActionError(
                    "use_self_damage 与 self_damage 的取值不一致"
                )
            use_self_damage = self_damage
        if not isinstance(use_self_damage, bool):
            raise InvalidActionError("use_self_damage 必须是布尔值")

        if use_self_damage and metadata.skill_type != SKILL_TYPE_DAMAGE:
            raise InvalidActionError(
                f"技能「{metadata.name}」不是“伤害”类技能，不能使用自伤"
            )
        resolved_targets = metadata.target_rule.resolve_targets(
            player_id, targets, self.players
        )
        action = Action(
            player_id=player_id,
            skill_id=metadata.skill_id,
            targets=resolved_targets,
            params=metadata.cost.normalize_params(params, keep_extra=True),
            use_self_damage=use_self_damage,
        )
        metadata.target_rule.validate(player_id, action.targets, self.players)

        # 第 0 回合是特殊时间状态，不能出招；首次出招自动进入第 1 回合。
        if self.turn == 0:
            self.begin_first_turn()
        ctx = self._ensure_turn_started()
        skill.validate(ctx, action)
        cost = metadata.cost.cost_for(action)
        self._check_resources(player, cost, metadata.name)
        self._pending[player_id] = action
        return action

    def submit_action(self, action: Action) -> Action:
        if not isinstance(action, Action):
            raise InvalidActionError("submit_action 需要一个 Action 对象")
        return self.submit(
            action.player_id,
            action.skill_id,
            targets=action.targets,
            params=action.params,
            use_self_damage=action.use_self_damage,
        )

    def cancel_action(self, player_id: str) -> Action:
        """撤回本回合尚未结算的出招，允许该玩家重新出招。"""

        self._ensure_player(player_id)
        action = self._pending.pop(player_id, None)
        if action is None:
            raise InvalidActionError(f"玩家 {player_id} 本回合没有待结算的出招")
        return action

    # ------------------------------------------------------------------
    # 回合结算
    # ------------------------------------------------------------------
    def resolve_turn(self, *, absent_players: Iterable[str] = ()) -> TurnResult:
        """缺席者可以空过，但仍参与本回合结算，已提交的出招仍然生效。"""
        if self.turn == 0:
            raise ResolutionError(
                "第 0 回合是特殊时间状态，不能结算；出招从第 1 回合开始"
            )
        alive_ids = self.alive_player_ids
        if not alive_ids:
            raise ResolutionError("没有存活玩家，无法结算回合")
        if len(alive_ids) == 1:
            raise ResolutionError(
                f"游戏已结束：仅剩玩家 {alive_ids[0]}，该玩家已获胜"
            )

        absent = set(absent_players)
        missing = [pid for pid in alive_ids if pid not in self._pending and pid not in absent]
        if missing:
            raise ResolutionError(
                f"以下存活玩家尚未提交出招: {', '.join(missing)}"
            )

        ctx = self._ensure_turn_started()
        ctx.actions = {
            pid: self._pending[pid]
            for pid in self.players
            if pid in self._pending
            and (
                self.players[pid].alive
                or self.registry.resolve(
                    self._pending[pid].skill_id
                ).metadata.usable_when_dead
            )
        }
        for pid in alive_ids:
            if pid in absent and pid not in ctx.actions:
                ctx.log(f"玩家 {pid} 缺席，跳过出招")
        ctx.log("开始同时结算" if absent else "所有存活玩家已出招，开始同时结算")
        self.events.emit(EventPhase.TARGETS_RESOLVED, ctx)

        self._pay_costs(ctx)
        self.events.emit(EventPhase.COSTS_PAID, ctx)

        self._activate_skills(ctx)
        self._generate_attacks(ctx)
        validate_attacks(ctx.attacks, ctx.players)
        self.events.emit(EventPhase.ATTACKS_GENERATED, ctx)

        self.events.emit(EventPhase.ATTACKS_MODIFIED, ctx)
        validate_attacks(ctx.attacks, ctx.players)

        ctx.packets = build_raw_packets(ctx)
        self.events.emit(EventPhase.DAMAGE_MODIFIED, ctx)
        ctx.packets = list(validate_packets(ctx.packets, ctx.players))
        capture_defense_sequences(ctx)
        self.events.emit(EventPhase.BEFORE_ATTACK_VS_ATTACK, ctx)
        ctx.packets = list(validate_packets(ctx.packets, ctx.players))
        ctx.packets = resolve_attack_vs_attack(ctx)
        self.events.emit(EventPhase.ATTACK_VS_ATTACK_RESOLVED, ctx)

        apply_reversal(ctx)
        self.events.emit(EventPhase.REVERSAL_APPLIED, ctx)

        apply_defense(ctx)
        self.events.emit(EventPhase.DEFENSE_APPLIED, ctx)

        self.events.emit(EventPhase.FINAL_DAMAGE, ctx)
        ctx.final_damage = validate_final_damage(ctx.final_damage, ctx.players)

        hp_before_damage = {pid: player.hp for pid, player in ctx.players.items()}
        self._apply_damage(ctx)
        self.events.emit(EventPhase.DAMAGE_APPLIED, ctx)

        self._queue_dying_revives(ctx)
        self._resolve_revive_phase(ctx)

        self._resolve_deaths(ctx)
        self._resolve_winner(ctx)
        self.events.emit(EventPhase.DEATHS_RESOLVED, ctx)

        self.events.emit(EventPhase.TURN_END, ctx)

        result = TurnResult(
            turn=ctx.turn,
            actions=dict(ctx.actions),
            attacks=tuple(ctx.attacks),
            attack_hits=ctx.attack_hits,
            packets=tuple(ctx.packets),
            final_damage=dict(ctx.final_damage),
            hp_loss=dict(ctx.hp_loss),
            hp_before_damage=hp_before_damage,
            ui_events=tuple(ctx.ui_events),
            deaths=tuple(ctx.deaths),
            logs=tuple(ctx.logs),
            winner=self.winner,
            final_segments=dict(ctx.final_segments),
            revives=tuple(ctx.revives),
        )
        self._history.append(result)
        self._last_result = result
        self.turn += 1
        self._pending.clear()
        self._turn_ctx = None
        return result

    # ------------------------------------------------------------------
    # 内部步骤
    # ------------------------------------------------------------------
    def _ensure_player(self, player_id: str) -> None:
        if player_id not in self.players:
            raise UnknownPlayerError(f"玩家不存在: {player_id}")

    def _ensure_turn_started(self) -> TurnContext:
        if self._turn_ctx is None:
            ctx = TurnContext(
                turn=self.turn, players=self.players, skill_name=self.registry.display_name
            )
            self._turn_ctx = ctx
            ctx.log("回合开始")
            try:
                self.events.emit(EventPhase.TURN_START, ctx)
            except Exception:
                self._turn_ctx = None
                raise
        return self._turn_ctx

    def _check_resources(
        self,
        player: PlayerState,
        cost: Mapping[str, int],
        skill_name: str,
    ) -> None:
        for resource, required in cost.items():
            current = player.get_resource(resource)
            if current < required:
                raise InsufficientResourceError(
                    f"玩家 {player.player_id} 使用「{skill_name}」需要 "
                    f"{_resource_text(resource, required)}，当前只有 "
                    f"{_resource_text(resource, current)}"
                )

    def _pay_costs(self, ctx: TurnContext) -> None:
        plans: list[tuple[str, Action, Skill, dict[str, int]]] = []
        for pid, action in ctx.actions.items():
            skill = self.registry.resolve(action.skill_id)
            cost = skill.metadata.cost.cost_for(action)
            self._check_resources(ctx.players[pid], cost, skill.metadata.name)
            plans.append((pid, action, skill, cost))

        for pid, action, skill, cost in plans:
            player = ctx.players[pid]
            parts: list[str] = []
            for resource, amount in cost.items():
                if amount:
                    player.spend_resource(resource, amount)
                    parts.append(_resource_text(resource, amount))
            if parts:
                ctx.log(
                    f"资源消耗：玩家 {pid} 使用「{skill.metadata.name}」支付 "
                    + "、".join(parts)
                )
            else:
                ctx.log(f"资源消耗：玩家 {pid} 使用「{skill.metadata.name}」（无消耗）")

    def _activate_skills(self, ctx: TurnContext) -> None:
        for action in ctx.actions.values():
            skill = self.registry.resolve(action.skill_id)
            skill.activate(ctx, action)

    def _generate_attacks(self, ctx: TurnContext) -> None:
        ctx.attacks = []
        for action in ctx.actions.values():
            skill = self.registry.resolve(action.skill_id)
            attacks = skill.generate_attacks(ctx, action) or []
            if action.use_self_damage:
                if skill.metadata.skill_type != SKILL_TYPE_DAMAGE:
                    raise ResolutionError(
                        f"技能 {skill.metadata.name} 不是“伤害”类技能，"
                        "不能以自伤方式结算"
                    )
                ctx.log(
                    f"自伤结算：玩家 {action.player_id} 的"
                    f"「{skill.metadata.name}」以自伤方式结算"
                )
            for attack in attacks:
                if not isinstance(attack, Attack):
                    raise ResolutionError(
                        f"技能「{skill.metadata.name}」返回了非 Attack 对象: "
                        f"{type(attack).__name__}"
                    )
                if action.use_self_damage:
                    attack = self._to_self_damage_attack(action, attack)
                ctx.attacks.append(attack)
                self._log_attack(ctx, attack)

    @staticmethod
    def _to_self_damage_attack(action: Action, attack: Attack) -> Attack:
        """把伤害类技能生成的攻击改为对施术者自己的自伤攻击。"""

        declared_targets = attack.declared_targets or action.targets
        if attack.damage_type == DAMAGE_SELF:
            return replace(attack, declared_targets=declared_targets)
        return replace(
            attack,
            targets=(action.player_id,),
            damage_type=DAMAGE_SELF,
            pierce=is_pierce_damage(attack),
            declared_targets=declared_targets,
        )

    def _log_attack(self, ctx: TurnContext, attack: Attack) -> None:
        targets = ", ".join(attack.targets) if attack.targets else "(无)"
        kind = (
            "自伤"
            if attack.damage_type == DAMAGE_SELF
            else ("穿盾" if is_pierce_damage(attack) else "普通")
        )
        ctx.log(
            f"攻击生成：玩家 {attack.source} 的「{ctx.skill_name(attack.skill_id)}」生成{kind}攻击，"
            f"目标 [{targets}]，段数 {attack.segment_count}，"
            f"各段 {list(attack.segments)}，总攻击值 {attack.attack_value}"
        )

    def _queue_dying_revives(self, ctx: TurnContext) -> None:
        """生命值降至 0 且拥有复活次数时，登记一次濒死复活。"""

        for pid, player in ctx.players.items():
            if not player.alive or player.hp > 0 or player.revive_count <= 0:
                continue
            if any(
                request.player_id == pid and request.consume_revive
                for request in ctx.revive_requests
            ):
                continue
            ctx.request_revive(
                pid,
                hp_after=1,
                consume_revive=True,
                reason="dying",
                skill_id=None,
            )

    def _resolve_revive_phase(self, ctx: TurnContext) -> None:
        """进入复活阶段：没有复活请求时也触发一次空的 REVIVE 事件。"""

        if not ctx.revive_requests:
            ctx.revive_event = None
            self.events.emit(EventPhase.REVIVE, ctx)
            if not ctx.revive_requests:
                return
        self._apply_revive_requests(ctx)

    def _apply_revive_requests(self, ctx: TurnContext) -> None:
        """依次触发复活事件并应用结果；插件可在 REVIVE 阶段修改事件。"""

        requests = list(ctx.revive_requests)
        ctx.revive_requests.clear()
        for request in requests:
            player = ctx.players.get(request.player_id)
            if player is None:
                raise ResolutionError(
                    f"复活请求指向不存在的玩家: {request.player_id}"
                )
            if request.consume_revive:
                if player.revive_count <= 0:
                    ctx.log(
                        f"复活触发：玩家 {request.player_id} 没有可用复活次数，"
                        "复活未生效"
                    )
                    continue
                count_before = player.revive_count
                count_after = count_before - 1
            else:
                count_before = player.revive_count
                count_after = count_before

            event = ReviveEvent(
                player_id=request.player_id,
                reason=request.reason,
                skill_id=request.skill_id,
                hp_before=player.hp,
                hp_after=request.hp_after,
                revive_count_before=count_before,
                revive_count_after=count_after,
            )
            ctx.revive_event = event
            self.events.emit(EventPhase.REVIVE, ctx)

            if event.cancelled:
                player.revive_count = count_before
                ctx.log(
                    f"复活取消：玩家 {request.player_id} 的复活效果被事件处理器取消"
                )
                continue
            if (
                not isinstance(event.hp_after, int)
                or isinstance(event.hp_after, bool)
                or event.hp_after < 0
            ):
                raise ResolutionError(
                    f"玩家 {request.player_id} 的复活后生命值必须是非负整数"
                )
            if (
                not isinstance(event.revive_count_after, int)
                or isinstance(event.revive_count_after, bool)
                or event.revive_count_after < 0
            ):
                raise ResolutionError(
                    f"玩家 {request.player_id} 的复活后复活次数必须是非负整数"
                )

            new_hp = min(player.max_hp, event.hp_after)
            player.hp = new_hp
            player.revive_count = event.revive_count_after
            player.alive = player.hp > 0
            event.hp_after = new_hp
            if player.hp <= 0:
                ctx.log(
                    f"复活未生效：玩家 {request.player_id} 复活后的生命值仍为 0"
                )
                continue

            ctx.revives.append(event)
            if request.reason == "dying":
                ctx.log(
                    f"濒死复活：玩家 {request.player_id} 消耗 1 点复活次数，"
                    f"生命值回复至 {player.hp}"
                    f"（剩余复活次数 {player.revive_count}）"
                )
            else:
                source = ctx.skill_name(request.skill_id) if request.skill_id else request.reason
                ctx.log(
                    f"复活：玩家 {request.player_id} 触发复活（来源 {source}），"
                    f"生命值调整为 {player.hp}，"
                    f"复活次数 {player.revive_count}"
                )

        # 处理器在 REVIVE 事件中还可以追加新的复活请求；继续处理它们。
        if ctx.revive_requests:
            self._apply_revive_requests(ctx)

    def _apply_damage(self, ctx: TurnContext) -> None:
        """每段最终伤害造成 1 点生命值流失，生命值不会降到 0 以下。"""

        ctx.hp_loss = {}
        for pid, damage in ctx.final_damage.items():
            if damage <= 0:
                continue
            player = ctx.players[pid]
            if not player.alive:
                continue
            segments = ctx.final_segments.get(pid, ())
            segment_count = len(segments)
            if segment_count == 0:
                # 兼容插件在 FINAL_DAMAGE 阶段额外增加最终伤害的情况。
                segment_count = 1
            before = player.hp
            player.hp = max(0, player.hp - segment_count)
            ctx.hp_loss[pid] = before - player.hp
            ctx.log(
                f"伤害结算：玩家 {pid} 受到 {segment_count} 段伤害"
                f"（最终伤害 {damage}），生命值 {before} → {player.hp}"
            )

    def _resolve_deaths(self, ctx: TurnContext) -> None:
        ctx.deaths = []
        for pid, player in ctx.players.items():
            if player.alive and player.hp <= 0:
                player.alive = False
                ctx.deaths.append(pid)
                ctx.log(f"死亡判定：玩家 {pid} 死亡")

    def _resolve_winner(self, ctx: TurnContext) -> None:
        alive = self.alive_player_ids
        if len(alive) == 1:
            ctx.log(f"胜利判定：仅剩玩家 {alive[0]}，玩家 {alive[0]} 获胜")
        elif not alive:
            ctx.log("胜利判定：无存活玩家，本局无胜者")
