"""初始技能：买刀、杀、放电、自杀、充电、反转、防御、拜佛、虫洞、黑洞、类星体。

这些技能只通过注册表接入核心，核心模块不硬编码它们的任何规则。
"""

from __future__ import annotations

from ..core.engine import GameEngine
from ..core.errors import InvalidActionError
from ..core.events import EventPhase
from ..core.models import (
    DAMAGE_NONE,
    DAMAGE_NORMAL,
    DAMAGE_SELF,
    RESOURCE_BLACK_HOLE,
    RESOURCE_ELECTRICITY,
    RESOURCE_KNIVES,
    RESOURCE_QUASAR,
    RESOURCE_WORMHOLE,
    Action,
    Attack,
    CostSpec,
    ResolutionPhase,
    SkillMetadata,
    TargetRule,
    TurnContext,
)
from ..core.registry import BaseSkill

_NO_TARGET = TargetRule(
    min_targets=0,
    max_targets=0,
    allow_self=False,
    allow_others=False,
)

_ALL_OTHERS = TargetRule(
    min_targets=1,
    max_targets=None,
    allow_self=False,
    allow_others=True,
    default_all_others=True,
)

_BLACK_HOLE_SKILL_ID = "black_hole"
_QUASAR_SKILL_ID = "quasar"
_UNCONDITIONAL_DEFENSE_KEY = "unconditional_defense"


def _require_zero_amount(action: Action) -> None:
    if action.amount != 0:
        raise InvalidActionError(
            f"技能 {action.skill_id} 不接受 amount 参数，当前为 {action.amount}"
        )


def _add_defense_coefficient(ctx: TurnContext, player_id: str, amount: int) -> None:
    ctx.defense_pools[player_id] = ctx.defense_pools.get(player_id, 0) + amount


def _grant_unconditional_defense(
    ctx: TurnContext,
    player_id: str,
    skill_id: str,
    count: int | None = None,
) -> None:
    defenses = ctx.metadata.setdefault(_UNCONDITIONAL_DEFENSE_KEY, {})
    entry = defenses.setdefault(player_id, {"all": set(), "one": {}})
    if count is None:
        entry["all"].add(skill_id)
    else:
        entry["one"][skill_id] = entry["one"].get(skill_id, 0) + count


class BuyKnifeSkill(BaseSkill):
    """买刀：获得 1 把刀。"""

    metadata = SkillMetadata(
        skill_id="buy_knife",
        name="买刀",
        description="获得 1 把刀。",
        cost=CostSpec(),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
    )

    def validate(self, ctx: TurnContext, action: Action) -> None:
        _require_zero_amount(action)

    def activate(self, ctx: TurnContext, action: Action) -> None:
        player = ctx.players[action.player_id]
        player.add_resource(RESOURCE_KNIVES, 1)
        ctx.log(
            f"技能准备：玩家 {action.player_id} 使用「买刀」，"
            f"获得 1 把刀（当前 {player.knives} 把）"
        )


class KillSkill(BaseSkill):
    """杀：消耗 n 把刀（n >= 1），生成 1 段、攻击值 n 的攻击。"""

    metadata = SkillMetadata(
        skill_id="kill",
        name="杀",
        description="消耗 n 把刀（n >= 1），生成 1 段、攻击值 n 的攻击；默认目标为所有其他存活玩家。",
        cost=CostSpec(amount_resource=RESOURCE_KNIVES, amount_minimum=1),
        target_rule=TargetRule(
            min_targets=1,
            max_targets=None,
            allow_self=False,
            allow_others=True,
            default_all_others=True,
        ),
        phase=ResolutionPhase.ATTACK,
        damage_type=DAMAGE_NORMAL,
    )

    def generate_attacks(self, ctx: TurnContext, action: Action) -> list[Attack]:
        return [
            Attack(
                source=action.player_id,
                targets=action.targets,
                segments=(action.amount,),
                skill_id=self.metadata.skill_id,
                damage_type=self.metadata.damage_type,
                declared_targets=action.targets,
            )
        ]


class DischargeSkill(BaseSkill):
    """放电：消耗 n 格电（n >= 1），生成 1 段、攻击值 n 的攻击。"""

    metadata = SkillMetadata(
        skill_id="discharge",
        name="放电",
        description="消耗 n 格电（n >= 1），生成 1 段、攻击值 n 的攻击；默认目标为所有其他存活玩家。命中本回合使用了「充电」的目标时，放电不对其造成伤害，该目标额外获得等同于其应受伤害值的电。",
        cost=CostSpec(amount_resource=RESOURCE_ELECTRICITY, amount_minimum=1),
        target_rule=TargetRule(
            min_targets=1,
            max_targets=None,
            allow_self=False,
            allow_others=True,
            default_all_others=True,
        ),
        phase=ResolutionPhase.ATTACK,
        damage_type=DAMAGE_NORMAL,
    )

    def generate_attacks(self, ctx: TurnContext, action: Action) -> list[Attack]:
        return [
            Attack(
                source=action.player_id,
                targets=action.targets,
                segments=(action.amount,),
                skill_id=self.metadata.skill_id,
                damage_type=self.metadata.damage_type,
                declared_targets=action.targets,
            )
        ]


class SuicideSkill(BaseSkill):
    """自杀：消耗 1 把刀，对自己造成 1 点自伤。"""

    metadata = SkillMetadata(
        skill_id="suicide",
        name="自杀",
        description="消耗 1 把刀，对自己造成 1 点自伤；声明目标包含反转玩家时转移。",
        cost=CostSpec(fixed={RESOURCE_KNIVES: 1}),
        target_rule=TargetRule(
            min_targets=0,
            max_targets=None,
            allow_self=True,
            allow_others=True,
            default_all_others=False,
        ),
        phase=ResolutionPhase.ATTACK,
        damage_type=DAMAGE_SELF,
    )

    def validate(self, ctx: TurnContext, action: Action) -> None:
        _require_zero_amount(action)

    def generate_attacks(self, ctx: TurnContext, action: Action) -> list[Attack]:
        return [
            Attack(
                source=action.player_id,
                targets=(action.player_id,),
                segments=(1,),
                skill_id=self.metadata.skill_id,
                damage_type=self.metadata.damage_type,
                declared_targets=action.targets,
            )
        ]


class ChargeSkill(BaseSkill):
    """充电：获得 1 格电。"""

    metadata = SkillMetadata(
        skill_id="charge",
        name="充电",
        description="获得 1 格电。",
        cost=CostSpec(),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
    )

    def validate(self, ctx: TurnContext, action: Action) -> None:
        _require_zero_amount(action)

    def activate(self, ctx: TurnContext, action: Action) -> None:
        player = ctx.players[action.player_id]
        player.add_resource(RESOURCE_ELECTRICITY, 1)
        ctx.log(
            f"技能准备：玩家 {action.player_id} 使用「充电」，"
            f"获得 1 格电（当前 {player.electricity} 格）"
        )


class ReverseSkill(BaseSkill):
    """反转：本回合进入反转状态。"""

    metadata = SkillMetadata(
        skill_id="reverse",
        name="反转",
        description="本回合进入反转状态：只反转指向你的那部分伤害；多人反转同一技能只结算一次。",
        cost=CostSpec(),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
    )

    def validate(self, ctx: TurnContext, action: Action) -> None:
        _require_zero_amount(action)

    def activate(self, ctx: TurnContext, action: Action) -> None:
        ctx.reversals.add(action.player_id)
        ctx.log(f"技能准备：玩家 {action.player_id} 使用「反转」，本回合进入反转状态")


class DefendSkill(BaseSkill):
    """防御：消耗 n 格电（n >= 0），本回合获得 n+2 点防御值。"""

    metadata = SkillMetadata(
        skill_id="defend",
        name="防御",
        description="消耗 n 格电（n >= 0），本回合获得 n+2 点防御值。",
        cost=CostSpec(amount_resource=RESOURCE_ELECTRICITY, amount_minimum=0),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
    )

    def activate(self, ctx: TurnContext, action: Action) -> None:
        defense = action.amount + 2
        ctx.defense_pools[action.player_id] = defense
        ctx.log(
            f"技能准备：玩家 {action.player_id} 使用「防御」"
            f"（消耗 {action.amount} 格电），本回合获得 {defense} 点防御值"
        )


class WorshipSkill(BaseSkill):
    """拜佛：获得 1 点防御系数，无条件防御 1 个黑洞，获得 1 个虫洞。"""

    metadata = SkillMetadata(
        skill_id="worship",
        name="拜佛",
        description="获得 1 点防御系数（可防御 1 点伤害），无条件防御 1 个黑洞，并获得 1 个虫洞。",
        cost=CostSpec(),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
    )

    def validate(self, ctx: TurnContext, action: Action) -> None:
        _require_zero_amount(action)

    def activate(self, ctx: TurnContext, action: Action) -> None:
        player = ctx.players[action.player_id]
        _add_defense_coefficient(ctx, action.player_id, 1)
        _grant_unconditional_defense(
            ctx, action.player_id, _BLACK_HOLE_SKILL_ID, count=1
        )
        player.add_resource(RESOURCE_WORMHOLE, 1)
        ctx.log(
            f"技能准备：玩家 {action.player_id} 使用「拜佛」，"
            f"获得 1 点防御系数，无条件防御 1 个黑洞，"
            f"获得 1 个虫洞（当前 {player.get_resource(RESOURCE_WORMHOLE)} 个）"
        )


class WormholeSkill(BaseSkill):
    """虫洞：消耗 1 个虫洞，获得 2 点防御系数，无条件防御所有黑洞和 1 个类星体，获得 1 个黑洞。"""

    metadata = SkillMetadata(
        skill_id="wormhole",
        name="虫洞",
        description="消耗 1 个虫洞；获得 2 点防御系数，无条件防御所有黑洞和 1 个类星体，并获得 1 个黑洞。",
        cost=CostSpec(fixed={RESOURCE_WORMHOLE: 1}),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
    )

    def validate(self, ctx: TurnContext, action: Action) -> None:
        _require_zero_amount(action)

    def activate(self, ctx: TurnContext, action: Action) -> None:
        player = ctx.players[action.player_id]
        _add_defense_coefficient(ctx, action.player_id, 2)
        _grant_unconditional_defense(ctx, action.player_id, _BLACK_HOLE_SKILL_ID)
        _grant_unconditional_defense(
            ctx, action.player_id, _QUASAR_SKILL_ID, count=1
        )
        player.add_resource(RESOURCE_BLACK_HOLE, 1)
        ctx.log(
            f"技能准备：玩家 {action.player_id} 使用「虫洞」，"
            f"获得 2 点防御系数，无条件防御所有黑洞和 1 个类星体，"
            f"获得 1 个黑洞（当前 {player.get_resource(RESOURCE_BLACK_HOLE)} 个）"
        )


class BlackHoleSkill(BaseSkill):
    """黑洞：消耗 1 个黑洞，对任意数量目标造成 2 点伤害；无条件防御所有黑洞和类星体，获得 1 个类星体。"""

    metadata = SkillMetadata(
        skill_id=_BLACK_HOLE_SKILL_ID,
        name="黑洞",
        description="消耗 1 个黑洞，对任意数量目标造成 2 点伤害；无条件防御所有黑洞和类星体，并获得 1 个类星体。",
        cost=CostSpec(fixed={RESOURCE_BLACK_HOLE: 1}),
        target_rule=_ALL_OTHERS,
        phase=ResolutionPhase.ATTACK,
        damage_type=DAMAGE_NORMAL,
    )

    def validate(self, ctx: TurnContext, action: Action) -> None:
        _require_zero_amount(action)

    def activate(self, ctx: TurnContext, action: Action) -> None:
        player = ctx.players[action.player_id]
        _grant_unconditional_defense(ctx, action.player_id, _BLACK_HOLE_SKILL_ID)
        _grant_unconditional_defense(ctx, action.player_id, _QUASAR_SKILL_ID)
        player.add_resource(RESOURCE_QUASAR, 1)
        ctx.log(
            f"技能准备：玩家 {action.player_id} 使用「黑洞」，"
            f"无条件防御所有黑洞和类星体，获得 1 个类星体"
            f"（当前 {player.get_resource(RESOURCE_QUASAR)} 个）"
        )

    def generate_attacks(self, ctx: TurnContext, action: Action) -> list[Attack]:
        return [
            Attack(
                source=action.player_id,
                targets=action.targets,
                segments=(2,),
                skill_id=self.metadata.skill_id,
                damage_type=self.metadata.damage_type,
                declared_targets=action.targets,
            )
        ]


class QuasarSkill(BaseSkill):
    """类星体：消耗 1 个类星体，对任意数量目标造成 4 点伤害；无条件防御所有类星体。"""

    metadata = SkillMetadata(
        skill_id=_QUASAR_SKILL_ID,
        name="类星体",
        description="消耗 1 个类星体，对任意数量目标造成 4 点伤害；无条件防御所有类星体。",
        cost=CostSpec(fixed={RESOURCE_QUASAR: 1}),
        target_rule=_ALL_OTHERS,
        phase=ResolutionPhase.ATTACK,
        damage_type=DAMAGE_NORMAL,
    )

    def validate(self, ctx: TurnContext, action: Action) -> None:
        _require_zero_amount(action)

    def activate(self, ctx: TurnContext, action: Action) -> None:
        _grant_unconditional_defense(ctx, action.player_id, _QUASAR_SKILL_ID)
        ctx.log(
            f"技能准备：玩家 {action.player_id} 使用「类星体」，"
            f"无条件防御所有类星体"
        )

    def generate_attacks(self, ctx: TurnContext, action: Action) -> list[Attack]:
        return [
            Attack(
                source=action.player_id,
                targets=action.targets,
                segments=(4,),
                skill_id=self.metadata.skill_id,
                damage_type=self.metadata.damage_type,
                declared_targets=action.targets,
            )
        ]


_DISCHARGE_ABSORBED_KEY = "discharge_absorbed"


def _apply_unconditional_defenses(ctx: TurnContext) -> None:
    """移除被无条件防御（黑洞/类星体）的伤害包。"""

    defenses = ctx.metadata.get(_UNCONDITIONAL_DEFENSE_KEY)
    if not defenses:
        return

    remaining = []
    for packet in ctx.packets:
        entry = defenses.get(packet.target)
        blocked = False
        if entry is not None:
            if packet.skill_id in entry["all"]:
                blocked = True
            else:
                count = entry["one"].get(packet.skill_id, 0)
                if count > 0:
                    entry["one"][packet.skill_id] = count - 1
                    blocked = True
        if blocked:
            ctx.log(
                f"无条件防御：玩家 {packet.target} 无视了来自 {packet.source} 的"
                f"「{packet.skill_id}」{packet.amount} 点伤害"
            )
        else:
            remaining.append(packet)
    ctx.packets = remaining


def _absorb_discharge_on_charging_targets(ctx: TurnContext) -> None:
    """放电命中本回合充电的目标时：不造成伤害，并记录应补充的电量。"""

    charged = {
        pid
        for pid, action in ctx.actions.items()
        if action.skill_id == ChargeSkill.metadata.skill_id
    }
    if not charged:
        return

    absorbed: dict[str, int] = {}
    remaining = []
    for packet in ctx.packets:
        if (
            packet.skill_id == DischargeSkill.metadata.skill_id
            and packet.target in charged
        ):
            absorbed[packet.target] = absorbed.get(packet.target, 0) + packet.amount
            ctx.log(
                f"放电吸收：玩家 {packet.target} 本回合使用了「充电」，"
                f"放电不造成伤害（原本应造成 {packet.amount} 点）"
            )
        else:
            remaining.append(packet)

    if absorbed:
        ctx.packets = remaining
        ctx.metadata[_DISCHARGE_ABSORBED_KEY] = absorbed


def _grant_discharge_electricity(ctx: TurnContext) -> None:
    """为被放电命中的充电目标补充电量。"""

    absorbed = ctx.metadata.get(_DISCHARGE_ABSORBED_KEY, {})
    for pid, extra in absorbed.items():
        if extra <= 0:
            continue
        player = ctx.players[pid]
        player.add_resource(RESOURCE_ELECTRICITY, extra)
        ctx.log(
            f"放电充能：玩家 {pid} 本回合使用了「充电」，被放电命中，"
            f"额外获得 {extra} 格电（当前 {player.electricity} 格）"
        )


def install_builtin_skills(engine: GameEngine) -> GameEngine:
    """把十一个初始技能注册到引擎，返回引擎本身便于链式调用。"""

    for skill in (
        BuyKnifeSkill(),
        KillSkill(),
        DischargeSkill(),
        SuicideSkill(),
        ChargeSkill(),
        ReverseSkill(),
        DefendSkill(),
        WorshipSkill(),
        WormholeSkill(),
        BlackHoleSkill(),
        QuasarSkill(),
    ):
        engine.register_skill(skill)
    engine.on(
        EventPhase.REVERSAL_APPLIED,
        _apply_unconditional_defenses,
        priority=900,
    )
    engine.on(
        EventPhase.REVERSAL_APPLIED,
        _absorb_discharge_on_charging_targets,
        priority=1000,
    )
    engine.on(EventPhase.DAMAGE_APPLIED, _grant_discharge_electricity)
    return engine
