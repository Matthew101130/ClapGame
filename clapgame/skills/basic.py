"""初始技能。

初始技能：买刀、买鱼、杀、冰冻、烤鱼、吃鱼、放电、充电、反转、防御、
拜佛、虫洞、黑洞、类星体。

这些技能只通过注册表接入核心，核心模块不硬编码它们的任何规则。
“伤害”类技能（杀、放电、黑洞、类星体）在提交时可通过“使用自伤”选项
以自伤方式结算；“吃鱼”允许死亡玩家在游戏尚未结束时使用。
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
    RESOURCE_FISH,
    RESOURCE_ICE_FISH,
    RESOURCE_KNIVES,
    RESOURCE_QUASAR,
    RESOURCE_ROAST_FISH,
    RESOURCE_WORMHOLE,
    SKILL_TYPE_BASIC_RESOURCE,
    SKILL_TYPE_DAMAGE,
    SKILL_TYPE_OTHER,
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
        skill_type=SKILL_TYPE_BASIC_RESOURCE,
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


class BuyFishSkill(BaseSkill):
    """买鱼：获得 1 条鱼。"""

    metadata = SkillMetadata(
        skill_id="buy_fish",
        name="买鱼",
        description="获得 1 条鱼。",
        cost=CostSpec(),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
        skill_type=SKILL_TYPE_BASIC_RESOURCE,
    )

    def validate(self, ctx: TurnContext, action: Action) -> None:
        _require_zero_amount(action)

    def activate(self, ctx: TurnContext, action: Action) -> None:
        player = ctx.players[action.player_id]
        player.add_resource(RESOURCE_FISH, 1)
        ctx.log(
            f"技能准备：玩家 {action.player_id} 使用「买鱼」，"
            f"获得 1 条鱼（当前 {player.get_resource(RESOURCE_FISH)} 条）"
        )


class KillSkill(BaseSkill):
    """杀：使用刀、鱼、冰鱼、烤鱼发动攻击，所有资源合并为 1 段攻击。

    ``Action.amount`` 表示刀数；``Action.params`` 可提供刀、鱼、冰鱼、烤鱼的
    数量（也支持参数别名，如 ``ice`` / 中文资源名）。无论使用几种资源，
    对每个目标都只生成 1 段攻击：刀、鱼、烤鱼每单位 1 点伤害；冰鱼每单位
    2 点伤害，命中本回合拥有防御系数的目标时每单位额外 +1 点伤害。
    """

    _PARAM_ALIASES = {
        "刀": "knives",
        "鱼": "fish",
        "冰鱼": "ice_fish",
        "烤鱼": "roast_fish",
        "ice": "ice_fish",
        "icefish": "ice_fish",
        "ice_fish_count": "ice_fish",
        "fish_count": "fish",
        "roast": "roast_fish",
        "roasted": "roast_fish",
        "roasted_fish": "roast_fish",
        "roast_fish_count": "roast_fish",
    }

    metadata = SkillMetadata(
        skill_id="kill",
        name="杀",
        description=(
            "同时使用刀、鱼、冰鱼、烤鱼发动攻击：amount 为刀数，params 可指定 "
            "knives/fish/ice_fish/roast_fish 数量。无论使用几种资源，对每个"
            "目标都只生成 1 段攻击：每把刀、每条鱼、每条烤鱼各 1 点伤害；"
            "每条冰鱼 2 点伤害，命中本回合拥有防御系数的目标时每条冰鱼"
            "额外 +1 点伤害。默认目标为所有其他存活玩家。"
        ),
        cost=CostSpec(
            amount_resource=RESOURCE_KNIVES,
            amount_minimum=0,
            param_costs={
                "knives": RESOURCE_KNIVES,
                "fish": RESOURCE_FISH,
                "ice_fish": RESOURCE_ICE_FISH,
                "roast_fish": RESOURCE_ROAST_FISH,
            },
            param_aliases={
                **_PARAM_ALIASES,
                "knife": "knives",
            },
        ),
        target_rule=TargetRule(
            min_targets=1,
            max_targets=None,
            allow_self=False,
            allow_others=True,
            default_all_others=True,
        ),
        phase=ResolutionPhase.ATTACK,
        damage_type=DAMAGE_NORMAL,
        skill_type=SKILL_TYPE_DAMAGE,
    )

    def _costs(
        self, action: Action
    ) -> tuple[int, int, int, int]:
        params = self.metadata.cost.normalize_params(action.params)
        return (
            action.amount + params.get("knives", 0),
            params.get("fish", 0),
            params.get("ice_fish", 0),
            params.get("roast_fish", 0),
        )

    def validate(self, ctx: TurnContext, action: Action) -> None:
        knives, fish, ice_fish, roast_fish = self._costs(action)
        if knives + fish + ice_fish + roast_fish <= 0:
            raise InvalidActionError(
                "「杀」至少需要使用 1 把刀、1 条鱼、1 条冰鱼或 1 条烤鱼"
            )

    def generate_attacks(self, ctx: TurnContext, action: Action) -> list[Attack]:
        knives, fish, ice_fish, roast_fish = self._costs(action)

        def segment_value(has_defense: bool) -> int:
            value = knives + fish + roast_fish
            if ice_fish:
                # 冰鱼每单位 2 点；命中本回合具有防御系数的目标时每单位额外 +1。
                value += ice_fish * (3 if has_defense else 2)
            return value

        if action.use_self_damage:
            # 自伤时核心会把攻击改为对施术者的自伤攻击；只生成一个攻击、
            # 1 段，避免因声明目标数量而复制自伤伤害。冰鱼加成按实际承受者
            # （施术者）本回合的防御系数判定。
            value = segment_value(ctx.defense_pools.get(action.player_id, 0) > 0)
            if not value:
                return []
            return [
                Attack(
                    source=action.player_id,
                    targets=action.targets,
                    segments=(value,),
                    skill_id=self.metadata.skill_id,
                    damage_type=self.metadata.damage_type,
                    declared_targets=action.targets,
                )
            ]

        # 无论使用几种资源，同一次“杀”对每个目标只产生 1 段攻击。
        # 只有冰鱼加成因目标是否具有防御系数而不同，才按该条件给目标分组；
        # 每个目标仍然只属于其中一个攻击，因此不会因分组而增加攻击段数。
        if not ice_fish:
            return [
                Attack(
                    source=action.player_id,
                    targets=action.targets,
                    segments=(segment_value(False),),
                    skill_id=self.metadata.skill_id,
                    damage_type=self.metadata.damage_type,
                    declared_targets=action.targets,
                )
            ]

        groups: dict[bool, list[str]] = {}
        order: list[bool] = []
        for target in action.targets:
            has_defense = ctx.defense_pools.get(target, 0) > 0
            if has_defense not in groups:
                groups[has_defense] = []
                order.append(has_defense)
            groups[has_defense].append(target)
        attacks: list[Attack] = []
        for has_defense in order:
            attacks.append(
                Attack(
                    source=action.player_id,
                    targets=tuple(groups[has_defense]),
                    segments=(segment_value(has_defense),),
                    skill_id=self.metadata.skill_id,
                    damage_type=self.metadata.damage_type,
                    declared_targets=action.targets,
                )
            )
        return attacks


class FreezeFishSkill(BaseSkill):
    """冰冻：将任意条鱼转为等量的冰鱼。"""

    metadata = SkillMetadata(
        skill_id="freeze",
        name="冰冻",
        description=(
            "将任意条鱼转为等量的冰鱼。数量由 amount 指定（也可用 params 中的 "
            "fish / 鱼 / n 指定，与 amount 累加）；至少需要 1 条鱼。"
        ),
        cost=CostSpec(
            amount_resource=RESOURCE_FISH,
            amount_minimum=0,
            param_costs={"fish": RESOURCE_FISH},
            param_aliases={"鱼": "fish", "n": "fish", "fish_count": "fish"},
        ),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
        skill_type=SKILL_TYPE_OTHER,
    )

    def _fish_count(self, action: Action) -> int:
        params = self.metadata.cost.normalize_params(action.params)
        return action.amount + params.get("fish", 0)

    def validate(self, ctx: TurnContext, action: Action) -> None:
        if self._fish_count(action) <= 0:
            raise InvalidActionError("「冰冻」至少需要 1 条鱼")

    def activate(self, ctx: TurnContext, action: Action) -> None:
        player = ctx.players[action.player_id]
        count = self._fish_count(action)
        player.add_resource(RESOURCE_ICE_FISH, count)
        ctx.log(
            f"技能准备：玩家 {action.player_id} 使用「冰冻」，"
            f"将 {count} 条鱼转为 {count} 条冰鱼"
            f"（当前冰鱼 {player.get_resource(RESOURCE_ICE_FISH)} 条）"
        )


class RoastFishSkill(BaseSkill):
    """烤鱼：将 n 条鱼转为烤鱼，并将 m 条冰鱼转换为鱼。"""

    metadata = SkillMetadata(
        skill_id="roast_fish",
        name="烤鱼",
        description=(
            "将 n 条鱼转为 n 条烤鱼，并将 m 条冰鱼转换为 m 条鱼。"
            "n 由 amount 与 params 中的 fish / 鱼 / n 之和指定，"
            "m 由 params 中的 ice_fish / 冰鱼 / m 指定；n、m 均为非负整数，"
            "且合计至少为 1。"
        ),
        cost=CostSpec(
            amount_resource=RESOURCE_FISH,
            amount_minimum=0,
            param_costs={
                "fish": RESOURCE_FISH,
                "ice_fish": RESOURCE_ICE_FISH,
            },
            param_aliases={
                "鱼": "fish",
                "冰鱼": "ice_fish",
                "n": "fish",
                "m": "ice_fish",
                "ice": "ice_fish",
                "icefish": "ice_fish",
                "fish_count": "fish",
                "ice_fish_count": "ice_fish",
            },
        ),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
        skill_type=SKILL_TYPE_OTHER,
    )

    def _counts(self, action: Action) -> tuple[int, int]:
        params = self.metadata.cost.normalize_params(action.params)
        fish_count = action.amount + params.get("fish", 0)
        ice_count = params.get("ice_fish", 0)
        return fish_count, ice_count

    def validate(self, ctx: TurnContext, action: Action) -> None:
        fish_count, ice_count = self._counts(action)
        if fish_count + ice_count <= 0:
            raise InvalidActionError(
                "「烤鱼」至少需要将 1 条鱼烤成烤鱼，或将 1 条冰鱼转换成鱼"
            )

    def activate(self, ctx: TurnContext, action: Action) -> None:
        player = ctx.players[action.player_id]
        fish_count, ice_count = self._counts(action)
        if fish_count:
            player.add_resource(RESOURCE_ROAST_FISH, fish_count)
        if ice_count:
            player.add_resource(RESOURCE_FISH, ice_count)
        ctx.log(
            f"技能准备：玩家 {action.player_id} 使用「烤鱼」，"
            f"将 {fish_count} 条鱼转为 {fish_count} 条烤鱼，"
            f"将 {ice_count} 条冰鱼转换为 {ice_count} 条鱼"
            f"（当前鱼 {player.get_resource(RESOURCE_FISH)} 条，"
            f"冰鱼 {player.get_resource(RESOURCE_ICE_FISH)} 条，"
            f"烤鱼 {player.get_resource(RESOURCE_ROAST_FISH)} 条）"
        )


_EAT_FISH_LAST_TURN = "eat_fish_last_turn"
_EAT_FISH_REVIVE_GRANTED = "eat_fish_revive_granted"
_EAT_FISH_COOLDOWN_TURNS = 3


class EatFishSkill(BaseSkill):
    """吃鱼：消耗 1 条烤鱼；活着时回复生命，死亡时请求复活。"""

    metadata = SkillMetadata(
        skill_id="eat_fish",
        name="吃鱼",
        description=(
            "每 3 回合最多发动 1 次。消耗 1 条烤鱼：若你活着，回复 1 点生命值；"
            "若本次回复的生命值溢出，则改为复活次数 +1（本技能每名玩家最多"
            "提供 1 次复活）。若你已死亡且游戏尚未结束，可将你复活，生命值"
            "调整为 1。"
        ),
        cost=CostSpec(fixed={RESOURCE_ROAST_FISH: 1}),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
        skill_type=SKILL_TYPE_OTHER,
        usable_when_dead=True,
    )

    def validate(self, ctx: TurnContext, action: Action) -> None:
        _require_zero_amount(action)
        last_turn = ctx.players[action.player_id].flags.get(_EAT_FISH_LAST_TURN)
        if isinstance(last_turn, int) and ctx.turn - last_turn < _EAT_FISH_COOLDOWN_TURNS:
            next_turn = last_turn + _EAT_FISH_COOLDOWN_TURNS
            raise InvalidActionError(
                f"「吃鱼」每 {_EAT_FISH_COOLDOWN_TURNS} 回合最多发动 1 次，"
                f"上次发动于第 {last_turn} 回合，最早可在第 {next_turn} 回合再次使用"
            )

    def activate(self, ctx: TurnContext, action: Action) -> None:
        player = ctx.players[action.player_id]
        player.flags[_EAT_FISH_LAST_TURN] = ctx.turn
        if not player.alive:
            ctx.log(
                f"技能准备：玩家 {action.player_id} 使用「吃鱼」，"
                "请求将自己复活"
            )
            ctx.request_revive(
                action.player_id,
                hp_after=1,
                consume_revive=False,
                reason="skill",
                skill_id=self.metadata.skill_id,
            )
            return

        before = player.hp
        overflow = before >= player.max_hp
        if overflow:
            ctx.log(
                f"技能准备：玩家 {action.player_id} 使用「吃鱼」，"
                f"生命值已满（{before}/{player.max_hp}），本次回复溢出"
            )
            if player.flags.get(_EAT_FISH_REVIVE_GRANTED, False):
                ctx.log(
                    f"吃鱼：玩家 {action.player_id} 的「吃鱼」已提供过 1 次复活，"
                    "本次不再增加复活次数"
                )
            else:
                player.revive_count += 1
                player.flags[_EAT_FISH_REVIVE_GRANTED] = True
                ctx.log(
                    f"吃鱼：玩家 {action.player_id} 回复的生命值溢出，"
                    f"改为复活次数 +1（当前复活次数 {player.revive_count}）"
                )
        else:
            player.hp = min(player.max_hp, before + 1)
            ctx.log(
                f"技能准备：玩家 {action.player_id} 使用「吃鱼」，"
                f"回复 1 点生命值（{before} → {player.hp}）"
            )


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
        skill_type=SKILL_TYPE_DAMAGE,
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
        skill_type=SKILL_TYPE_BASIC_RESOURCE,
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
    """反转：消耗 1 格电，本回合进入反转状态。"""

    metadata = SkillMetadata(
        skill_id="reverse",
        name="反转",
        description="消耗 1 格电，本回合进入反转状态：只反转指向你的那部分伤害；多人反转同一技能只结算一次。",
        cost=CostSpec(fixed={RESOURCE_ELECTRICITY: 1}),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
        skill_type=SKILL_TYPE_OTHER,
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
        skill_type=SKILL_TYPE_OTHER,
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
        skill_type=SKILL_TYPE_OTHER,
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
        skill_type=SKILL_TYPE_OTHER,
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
        skill_type=SKILL_TYPE_DAMAGE,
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
        skill_type=SKILL_TYPE_DAMAGE,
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
        if packet.damage_type == DAMAGE_SELF:
            remaining.append(packet)
            continue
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
    """把十四个初始技能注册到引擎，返回引擎本身便于链式调用。"""

    plugins = (
        (BuyKnifeSkill(), ()),
        (BuyFishSkill(), ()),
        (KillSkill(), ()),
        (FreezeFishSkill(), ("freeze_fish", "ice_fish")),
        (RoastFishSkill(), ("grill_fish", "roast", "grill", "roasted_fish")),
        (EatFishSkill(), ("eat",)),
        (DischargeSkill(), ()),
        (ChargeSkill(), ()),
        (ReverseSkill(), ()),
        (DefendSkill(), ()),
        (WorshipSkill(), ()),
        (WormholeSkill(), ()),
        (BlackHoleSkill(), ()),
        (QuasarSkill(), ()),
    )
    for skill, aliases in plugins:
        engine.register_skill(skill, aliases=aliases)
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
