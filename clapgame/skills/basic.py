"""初始技能。

初始技能：买刀、买鱼、买水、买飞刃、杀、冰冻、烤鱼、吃鱼、放电、充电、
反转、防御、拜佛、虫洞、黑洞、类星体、布置、切割、喷水、弹反。

这些技能只通过注册表接入核心，核心模块不硬编码它们的任何规则。
“伤害”类技能（杀、放电、黑洞、类星体、切割、喷水）在提交时可通过“使用自伤”选项
以自伤方式结算；“吃鱼”允许死亡玩家在游戏尚未结束时使用。
"""

from __future__ import annotations

from dataclasses import replace
from heapq import merge

from ..core import packet_from_parts
from ..core.engine import GameEngine
from ..core.errors import InvalidActionError
from ..core.events import EventPhase
from ..core.models import (
    DAMAGE_NONE,
    DAMAGE_NORMAL,
    DAMAGE_SELF,
    ORIGIN_SELF,
    ORIGIN_SUICIDE_REDIRECT,
    RESOURCE_BLACK_HOLE,
    RESOURCE_BLADE,
    RESOURCE_ELECTRICITY,
    RESOURCE_FISH,
    RESOURCE_ICE_FISH,
    RESOURCE_KNIVES,
    RESOURCE_PLACED_BLADE,
    RESOURCE_QUASAR,
    RESOURCE_ROAST_FISH,
    RESOURCE_WATER,
    RESOURCE_WORMHOLE,
    SKILL_TYPE_BASIC_RESOURCE,
    SKILL_TYPE_DAMAGE,
    SKILL_TYPE_OTHER,
    Action,
    Attack,
    CostSpec,
    DamagePacket,
    DamagePart,
    ParamSpec,
    ResolutionPhase,
    SkillMetadata,
    TargetRule,
    TurnContext,
    is_pierce_damage,
)
from ..core.registry import BaseSkill
from ..core.resolver import (
    apply_reversal,
    defense_breakdown,
    packet_parts,
    reflected_packet,
    resolve_attack_vs_attack,
)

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

    def activate(self, ctx: TurnContext, action: Action) -> None:
        player = ctx.players[action.player_id]
        player.add_resource(RESOURCE_FISH, 1)
        ctx.log(
            f"技能准备：玩家 {action.player_id} 使用「买鱼」，"
            f"获得 1 条鱼（当前 {player.get_resource(RESOURCE_FISH)} 条）"
        )


class KillSkill(BaseSkill):
    """杀：使用刀、鱼、冰鱼、烤鱼发动攻击，所有资源合并为 1 段攻击。

    ``Action.params`` 可提供刀、鱼、冰鱼、烤鱼的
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
            "从刀、鱼、冰鱼和烤鱼中任选至少 1 件，可混用。刀、鱼和烤鱼每件提供 1 点攻击值，"
            "每条冰鱼提供 2 点，对有防御系数的目标改为 3 点。所有资源合为 1 段攻击。"
            "不选目标时攻击所有其他存活玩家。"
        ),
        cost=CostSpec(
            param_specs={
                "knives": ParamSpec("刀的使用量"),
                "fish": ParamSpec("鱼的使用量"),
                "ice_fish": ParamSpec("冰鱼的使用量"),
                "roast_fish": ParamSpec("烤鱼的使用量"),
            },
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

    @staticmethod
    def _costs(action: Action) -> tuple[int, int, int, int]:
        return (
            action.params.get("knives", 0),
            action.params.get("fish", 0),
            action.params.get("ice_fish", 0),
            action.params.get("roast_fish", 0),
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
        description="消耗至少 1 条鱼，获得等量的冰鱼。",
        cost=CostSpec(
            param_specs={"fish": ParamSpec("要冰冻的鱼（条）", minimum=1)},
            param_costs={"fish": RESOURCE_FISH},
            param_aliases={"鱼": "fish", "n": "fish", "fish_count": "fish"},
        ),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
        skill_type=SKILL_TYPE_OTHER,
    )

    def activate(self, ctx: TurnContext, action: Action) -> None:
        player = ctx.players[action.player_id]
        count = action.params["fish"]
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
            "把鱼烤成烤鱼，或把冰鱼解冻成鱼。两种操作可同时进行，合计至少 1 条。"
            "刚解冻的鱼要到下回合才能烤。"
        ),
        cost=CostSpec(
            param_specs={
                "fish": ParamSpec("要烤的鱼（条）"),
                "ice_fish": ParamSpec("要解冻的冰鱼（条）"),
            },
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

    @staticmethod
    def _counts(action: Action) -> tuple[int, int]:
        return action.params.get("fish", 0), action.params.get("ice_fish", 0)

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
            "消耗 1 条烤鱼，每 3 回合最多使用 1 次。回复 1 点生命值，满血时改为获得 1 次复活机会"
            "（每人每局限得 1 次）。若你已死亡且本局仍在进行，可直接以 1 点生命值复活。"
        ),
        cost=CostSpec(fixed={RESOURCE_ROAST_FISH: 1}),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
        skill_type=SKILL_TYPE_OTHER,
        usable_when_dead=True,
    )

    def validate(self, ctx: TurnContext, action: Action) -> None:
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
        description=(
            "消耗至少 1 格电，对每个目标攻击 1 段，每格电提供 1 点攻击值。"
            "不选目标时攻击所有其他存活玩家。正在“充电”的玩家免受放电伤害，每吸收 1 点就额外获得 1 格电。"
        ),
        cost=CostSpec(
            param_specs={"electricity": ParamSpec("电的使用量（格）", minimum=1)},
            param_costs={"electricity": RESOURCE_ELECTRICITY},
            param_aliases={"电": "electricity", "n": "electricity"},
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

    def generate_attacks(self, ctx: TurnContext, action: Action) -> list[Attack]:
        return [
            Attack(
                source=action.player_id,
                targets=action.targets,
                segments=(action.params["electricity"],),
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
        description=(
            "获得 1 格电。本回合吸收所有打向你的“放电”，每吸收 1 点就额外获得 1 格电。"
            "被吸收的放电不算受击。"
        ),
        cost=CostSpec(),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
        skill_type=SKILL_TYPE_BASIC_RESOURCE,
    )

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
        description=(
            "消耗 1 格电，本回合将打向你的伤害反弹给各自的攻击者，包括穿盾伤害。"
            "多人反转同一次攻击时，攻击者只承受一次反弹。对方使用自伤时，所选目标中排在最前的反转者会替其承受自伤。"
        ),
        cost=CostSpec(fixed={RESOURCE_ELECTRICITY: 1}),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
        skill_type=SKILL_TYPE_OTHER,
    )

    def activate(self, ctx: TurnContext, action: Action) -> None:
        ctx.reversals.add(action.player_id)
        ctx.log(f"技能准备：玩家 {action.player_id} 使用「反转」，本回合进入反转状态")


class DefendSkill(BaseSkill):
    """防御：消耗 n 格电（n >= 0），本回合获得 n+2 点防御值。"""

    metadata = SkillMetadata(
        skill_id="defend",
        name="防御",
        description="本回合获得 2 点防御系数。可以不耗电，每消耗 1 格电就额外获得 1 点防御系数。",
        cost=CostSpec(
            param_specs={"electricity": ParamSpec("电的使用量（格）")},
            param_costs={"electricity": RESOURCE_ELECTRICITY},
            param_aliases={"电": "electricity", "n": "electricity"},
        ),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
        skill_type=SKILL_TYPE_OTHER,
    )

    def activate(self, ctx: TurnContext, action: Action) -> None:
        electricity = action.params.get("electricity", 0)
        defense = electricity + 2
        ctx.defense_pools[action.player_id] = defense
        ctx.log(
            f"技能准备：玩家 {action.player_id} 使用「防御」"
            f"（消耗 {electricity} 格电），本回合获得 {defense} 点防御值"
        )


class WorshipSkill(BaseSkill):
    """拜佛：获得 1 点防御系数，无条件防御 1 个黑洞，获得 1 个虫洞。"""

    metadata = SkillMetadata(
        skill_id="worship",
        name="拜佛",
        description="获得 1 个虫洞。本回合获得 1 点防御系数，并可完全挡下 1 次“黑洞”。",
        cost=CostSpec(),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
        skill_type=SKILL_TYPE_OTHER,
    )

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
        description="消耗 1 个虫洞，获得 1 个黑洞。本回合获得 2 点防御系数，并可完全挡下所有“黑洞”和 1 次“类星体”。",
        cost=CostSpec(fixed={RESOURCE_WORMHOLE: 1}),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
        skill_type=SKILL_TYPE_OTHER,
    )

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
        description=(
            "消耗 1 个黑洞，对每个目标发动 1 段 2 点攻击。不选目标时攻击所有其他存活玩家。"
            "本回合完全挡下所有“黑洞”和“类星体”，并获得 1 个类星体。"
        ),
        cost=CostSpec(fixed={RESOURCE_BLACK_HOLE: 1}),
        target_rule=_ALL_OTHERS,
        phase=ResolutionPhase.ATTACK,
        damage_type=DAMAGE_NORMAL,
        skill_type=SKILL_TYPE_DAMAGE,
    )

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
    """类星体：消耗 1 个类星体，对任意数量目标造成 4 点伤害；无条件防御所有黑洞和类星体。"""

    metadata = SkillMetadata(
        skill_id=_QUASAR_SKILL_ID,
        name="类星体",
        description=(
            "消耗 1 个类星体，对每个目标发动 1 段 4 点攻击。不选目标时攻击所有其他存活玩家。"
            "本回合无条件防御所有黑洞和类星体。"
        ),
        cost=CostSpec(fixed={RESOURCE_QUASAR: 1}),
        target_rule=_ALL_OTHERS,
        phase=ResolutionPhase.ATTACK,
        damage_type=DAMAGE_NORMAL,
        skill_type=SKILL_TYPE_DAMAGE,
    )

    def activate(self, ctx: TurnContext, action: Action) -> None:
        _grant_unconditional_defense(ctx, action.player_id, _BLACK_HOLE_SKILL_ID)
        _grant_unconditional_defense(ctx, action.player_id, _QUASAR_SKILL_ID)
        ctx.log(
            f"技能准备：玩家 {action.player_id} 使用「类星体」，"
            "无条件防御所有黑洞和类星体"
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


class BuyWaterSkill(BaseSkill):
    """买水：获得 1 桶水。"""

    metadata = SkillMetadata(
        skill_id="buy_water",
        name="买水",
        description="获得 1 桶水。",
        cost=CostSpec(),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
        skill_type=SKILL_TYPE_BASIC_RESOURCE,
    )

    def activate(self, ctx: TurnContext, action: Action) -> None:
        player = ctx.players[action.player_id]
        player.add_resource(RESOURCE_WATER, 1)
        ctx.log(
            f"技能准备：玩家 {action.player_id} 使用「买水」，"
            f"获得 1 桶水（当前 {player.get_resource(RESOURCE_WATER)} 桶）"
        )


class BuyBladeSkill(BaseSkill):
    """买飞刃：获得 1 根飞刃。"""

    metadata = SkillMetadata(
        skill_id="buy_blade",
        name="买飞刃",
        description="获得 1 根飞刃。",
        cost=CostSpec(),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
        skill_type=SKILL_TYPE_BASIC_RESOURCE,
    )

    def activate(self, ctx: TurnContext, action: Action) -> None:
        player = ctx.players[action.player_id]
        player.add_resource(RESOURCE_BLADE, 1)
        ctx.log(
            f"技能准备：玩家 {action.player_id} 使用「买飞刃」，"
            f"获得 1 根飞刃（当前 {player.get_resource(RESOURCE_BLADE)} 根）"
        )


class DeploySkill(BaseSkill):
    """布置：在飞刃与飞刃（已布置）之间双向转换。"""

    metadata = SkillMetadata(
        skill_id="deploy",
        name="布置",
        description=(
            "布置飞刃供“切割”使用，也可收回已布置的飞刃。两种操作可同时进行，合计至少 1 根。"
            "同一根飞刃本回合只能操作一次。"
        ),
        cost=CostSpec(
            param_specs={
                "blade": ParamSpec("要布置的飞刃（根）"),
                "placed_blade": ParamSpec("要收回的飞刃（根）"),
            },
            param_costs={
                "blade": RESOURCE_BLADE,
                "placed_blade": RESOURCE_PLACED_BLADE,
            },
            param_aliases={
                "飞刃": "blade",
                "飞刃（已布置）": "placed_blade",
                "飞刃(已布置)": "placed_blade",
                "已布置飞刃": "placed_blade",
                "n": "blade",
                "m": "placed_blade",
                "blade_count": "blade",
                "placed_blade_count": "placed_blade",
            },
        ),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
        skill_type=SKILL_TYPE_OTHER,
    )

    @staticmethod
    def _counts(action: Action) -> tuple[int, int]:
        return action.params.get("blade", 0), action.params.get("placed_blade", 0)

    def validate(self, ctx: TurnContext, action: Action) -> None:
        deploy_count, retrieve_count = self._counts(action)
        if deploy_count + retrieve_count <= 0:
            raise InvalidActionError(
                "「布置」至少需要转换 1 根飞刃或 1 根飞刃（已布置）"
            )

    def activate(self, ctx: TurnContext, action: Action) -> None:
        player = ctx.players[action.player_id]
        deploy_count, retrieve_count = self._counts(action)
        if deploy_count:
            player.add_resource(RESOURCE_PLACED_BLADE, deploy_count)
        if retrieve_count:
            player.add_resource(RESOURCE_BLADE, retrieve_count)
        ctx.log(
            f"技能准备：玩家 {action.player_id} 使用「布置」，"
            f"将 {deploy_count} 根飞刃转为 {deploy_count} 根飞刃（已布置），"
            f"将 {retrieve_count} 根飞刃（已布置）转为 {retrieve_count} 根飞刃"
            f"（当前飞刃 {player.get_resource(RESOURCE_BLADE)} 根，"
            f"飞刃（已布置）{player.get_resource(RESOURCE_PLACED_BLADE)} 根）"
        )


class CutSkill(BaseSkill):
    """切割：消耗 n 根飞刃（已布置），造成 2n 点穿盾伤害。"""

    metadata = SkillMetadata(
        skill_id="cut",
        name="切割",
        description=(
            "消耗至少 1 根已布置的飞刃，对每个目标发动 1 段穿盾攻击，每根提供 2 点攻击值。"
            "穿盾伤害无视且不消耗防御系数。不选目标时攻击所有其他存活玩家。"
        ),
        cost=CostSpec(
            param_specs={"placed_blade": ParamSpec("已布置飞刃的使用量（根）", minimum=1)},
            param_costs={"placed_blade": RESOURCE_PLACED_BLADE},
            param_aliases={
                "飞刃（已布置）": "placed_blade",
                "飞刃(已布置)": "placed_blade",
                "已布置飞刃": "placed_blade",
                "n": "placed_blade",
                "blade_count": "placed_blade",
            },
        ),
        target_rule=_ALL_OTHERS,
        phase=ResolutionPhase.ATTACK,
        damage_type=DAMAGE_NORMAL,
        skill_type=SKILL_TYPE_DAMAGE,
    )

    def generate_attacks(self, ctx: TurnContext, action: Action) -> list[Attack]:
        value = 2 * action.params["placed_blade"]
        return [
            Attack(
                source=action.player_id,
                targets=action.targets,
                segments=(value,),
                skill_id=self.metadata.skill_id,
                damage_type=self.metadata.damage_type,
                declared_targets=action.targets,
                pierce=True,
            )
        ]


class SpraySkill(BaseSkill):
    """喷水：消耗 1~3 桶水，造成等量伤害。"""

    metadata = SkillMetadata(
        skill_id="spray",
        name="喷水",
        description=(
            "消耗 1～3 桶水，对每个目标攻击 1 段，每桶水提供 1 点攻击值。"
            "不选目标时攻击所有其他存活玩家。"
        ),
        cost=CostSpec(
            param_specs={"water": ParamSpec("水的使用量（桶）", minimum=1, maximum=3)},
            param_costs={"water": RESOURCE_WATER},
            param_aliases={
                "水": "water",
                "n": "water",
                "water_count": "water",
            },
        ),
        target_rule=_ALL_OTHERS,
        phase=ResolutionPhase.ATTACK,
        damage_type=DAMAGE_NORMAL,
        skill_type=SKILL_TYPE_DAMAGE,
    )

    def generate_attacks(self, ctx: TurnContext, action: Action) -> list[Attack]:
        water = action.params["water"]
        return [
            Attack(
                source=action.player_id,
                targets=action.targets,
                segments=(water,),
                skill_id=self.metadata.skill_id,
                damage_type=self.metadata.damage_type,
                declared_targets=action.targets,
            )
        ]


_PARRY_STANCE_KEY = "parry_stance"
_PARRY_DECIDED_KEY = "parry_decided"


class ParrySkill(BaseSkill):
    """弹反：消耗 2 桶水；非穿盾伤害小于 3 时免疫所有伤害，否则反转非穿盾伤害。"""

    metadata = SkillMetadata(
        skill_id="parry",
        name="弹反",
        description=(
            "消耗 2 桶水。计算本回合来袭伤害时，跳过穿盾和自伤。不足 3 点时免疫所有伤害。"
            "达到 3 点或以上时，将计入的伤害弹回给攻击者。已反弹的伤害无法再次反弹。"
        ),
        cost=CostSpec(fixed={RESOURCE_WATER: 2}),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
        skill_type=SKILL_TYPE_OTHER,
    )

    def activate(self, ctx: TurnContext, action: Action) -> None:
        ctx.metadata.setdefault(_PARRY_STANCE_KEY, set()).add(action.player_id)
        ctx.log(
            f"技能准备：玩家 {action.player_id} 使用「弹反」，本回合进入弹反状态"
        )


_DISCHARGE_ABSORBED_KEY = "discharge_absorbed"


def _apply_unconditional_defenses(
    ctx: TurnContext, *, only_target: str | None = None
) -> None:
    """合并前移除被无条件防御（黑洞/类星体）的伤害包。"""

    defenses = ctx.metadata.get(_UNCONDITIONAL_DEFENSE_KEY)
    if not defenses:
        return

    remaining = []
    for packet in ctx.packets:
        entry = defenses.get(packet.target)
        if (
            entry is None
            or packet.damage_type == DAMAGE_SELF
            or (only_target is not None and packet.target != only_target)
        ):
            remaining.append(packet)
            continue
        if packet.skill_id not in entry["all"]:
            count = entry["one"].get(packet.skill_id, 0)
            if count <= 0:
                remaining.append(packet)
                continue
            entry["one"][packet.skill_id] = count - 1

        # 保留增伤后的原包供本回合转移，预演时仍视为已挡下。
        entry.setdefault("blocked", []).append(packet)
        ctx.log(
            f"无条件防御：玩家 {packet.target} 无视了来自 {packet.source} 的"
            f"「{ctx.skill_name(packet.skill_id)}」{packet.amount} 点伤害"
        )
    ctx.packets = remaining


def resolve_transfer_defenses(ctx: TurnContext, player_id: str, target: str) -> None:
    """转移原目标无条件挡下的攻击，再结算新目标剩余的无条件防御。"""

    defenses = ctx.metadata.get(_UNCONDITIONAL_DEFENSE_KEY, {})
    blocked = defenses.get(player_id, {}).pop("blocked", ())
    if blocked:
        redirected = (replace(packet, target=target) for packet in blocked)
        # 抵消按攻击顺序扣除各来源的贡献，补回的攻击也要排在原位。
        ctx.packets = list(
            merge(
                ctx.packets, redirected,
                key=lambda packet: (packet.attack_index is None, packet.attack_index),
            )
        )
    if target in defenses:
        _apply_unconditional_defenses(ctx, only_target=target)


def _absorb_discharge_on_charging_targets(ctx: TurnContext) -> None:
    """在记录受击前吸收打向充电者的放电，并记录应补充的电量。"""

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
            and packet.damage_type != DAMAGE_SELF
            and packet.target in charged
        ):
            absorbed[packet.target] = absorbed.get(packet.target, 0) + packet.amount
            ctx.log(
                f"放电吸收：玩家 {packet.target} 使用「充电」吸收了来自"
                f"玩家 {packet.source} 的 {packet.amount} 点放电"
            )
        else:
            remaining.append(packet)

    if absorbed:
        ctx.packets = remaining
        ctx.metadata[_DISCHARGE_ABSORBED_KEY] = absorbed


def _grant_discharge_electricity(ctx: TurnContext) -> None:
    """按充电者吸收的放电量补充电量。"""

    absorbed = ctx.metadata.get(_DISCHARGE_ABSORBED_KEY, {})
    for pid, extra in absorbed.items():
        if extra <= 0:
            continue
        player = ctx.players[pid]
        player.add_resource(RESOURCE_ELECTRICITY, extra)
        ctx.show_effect(pid, f"吸收 +{extra} 电")
        ctx.log(
            f"放电充能：玩家 {pid} 吸收放电，"
            f"额外获得 {extra} 格电（当前 {player.electricity} 格）"
        )


def _mark_cut_pierce_damage(ctx: TurnContext) -> None:
    """将切割产生的伤害包标记为穿盾伤害。"""

    if not ctx.packets:
        return
    changed = False
    updated = []
    for packet in ctx.packets:
        marked = packet
        if (
            not marked.parts
            and marked.skill_id == CutSkill.metadata.skill_id
            and not is_pierce_damage(marked)
        ):
            marked = replace(marked, pierce=True)
            changed = True
        if marked.parts:
            parts = []
            parts_changed = False
            for part in marked.parts:
                if part.skill_id == CutSkill.metadata.skill_id and not is_pierce_damage(
                    part
                ):
                    part = replace(part, pierce=True)
                    parts_changed = True
                    changed = True
                parts.append(part)
            if parts_changed:
                marked = replace(
                    marked,
                    parts=tuple(parts),
                    pierce=all(is_pierce_damage(part) for part in parts),
                )
        updated.append(marked)
    if changed:
        ctx.packets = updated


def _is_self_harm_part(part: DamagePart) -> bool:
    """判断合并伤害包中的一项贡献是否属于自伤。"""

    return part.damage_type == DAMAGE_SELF or part.origin in (
        ORIGIN_SELF,
        ORIGIN_SUICIDE_REDIRECT,
    )


def _parry_threshold_amount(packet: DamagePacket) -> int:
    """计算弹反阈值：只统计非穿盾、非自伤的外来伤害贡献。"""

    return sum(
        part.amount for part in packet_parts(packet)
        if not _is_self_harm_part(part) and not is_pierce_damage(part)
    )


def _apply_parry(ctx: TurnContext) -> None:
    """对合并后的整股攻击结算弹反；反射时按原贡献拆分给各来源。"""

    parry_players = ctx.metadata.get(_PARRY_STANCE_KEY)
    if not parry_players:
        return
    decided: set[str] = ctx.metadata.setdefault(_PARRY_DECIDED_KEY, set())

    for player_id in sorted(parry_players):
        if player_id in decided or player_id not in ctx.players:
            continue
        if not ctx.players[player_id].alive:
            decided.add(player_id)
            continue

        total_non_pierce = sum(
            _parry_threshold_amount(packet)
            for packet in ctx.packets
            if packet.target == player_id
        )

        if total_non_pierce < 3:
            before_count = len(ctx.packets)
            ctx.packets = [
                packet for packet in ctx.packets if packet.target != player_id
            ]
            removed = before_count - len(ctx.packets)
            ctx.log(
                f"弹反：玩家 {player_id} 本回合受到的非穿盾外来伤害为 "
                f"{total_non_pierce}（< 3），免疫所有伤害"
                + (f"（抵消 {removed} 个伤害包）" if removed else "")
            )
            decided.add(player_id)
            continue

        reflected: dict[tuple[str, str], list[DamagePart]] = {}
        skipped_reflected = 0
        remaining = []

        for packet in ctx.packets:
            if packet.target != player_id:
                remaining.append(packet)
                continue
            parts = packet_parts(packet)
            kept_parts = []
            for part in parts:
                if _is_self_harm_part(part) or is_pierce_damage(part):
                    kept_parts.append(part)
                elif not part.reversible:
                    skipped_reflected += 1
                    kept_parts.append(part)
                else:
                    reflected.setdefault((part.source, part.skill_id), []).append(part)
            if len(kept_parts) == len(parts):
                remaining.append(packet)
            elif kept_parts:
                kept = packet_from_parts(player_id, kept_parts)
                if kept is not None:
                    remaining.append(kept)

        for (source, skill_id), parts in reflected.items():
            bounced = reflected_packet(player_id, parts)
            remaining.append(bounced)
            ctx.log(
                f"弹反：玩家 {player_id} 受到的非穿盾外来伤害为 {total_non_pierce}（>= 3），"
                f"将 {source} 的「{ctx.skill_name(skill_id)}」"
                f"{bounced.amount} 点非穿盾伤害反转为 {player_id} → {source}"
            )
        if skipped_reflected:
            ctx.log(
                f"弹反：玩家 {player_id} 有 {skipped_reflected} 个非穿盾伤害包"
                f"不可重复反转，仍由 {player_id} 承受"
            )

        ctx.packets = remaining
        decided.add(player_id)


def preview_damaging_attacks(ctx: TurnContext, player_id: str) -> set[DamagePart]:
    """在无条件防御、放电吸收后预演，找出仍会对指定玩家造成伤害的攻击。"""

    # 预演不写入本回合的日志，也不消耗正式结算的弹反。
    metadata = dict(ctx.metadata)
    metadata[_PARRY_DECIDED_KEY] = set(metadata.get(_PARRY_DECIDED_KEY, ()))
    preview = replace(ctx, metadata=metadata, logs=[])
    preview.packets = resolve_attack_vs_attack(preview)
    _mark_cut_pierce_damage(preview)
    apply_reversal(preview)
    _apply_parry(preview)
    incoming = [packet for packet in preview.packets if packet.target == player_id]
    _, damaging = defense_breakdown(incoming, preview.defense_pools.get(player_id, 0))
    return damaging


def install_builtin_skills(engine: GameEngine) -> GameEngine:
    """把二十个初始技能注册到引擎，返回引擎本身便于链式调用。"""

    plugins = (
        (BuyKnifeSkill(), ()),
        (BuyFishSkill(), ()),
        (BuyWaterSkill(), ()),
        (BuyBladeSkill(), ()),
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
        (DeploySkill(), ()),
        (CutSkill(), ()),
        (SpraySkill(), ()),
        (ParrySkill(), ()),
    )
    for skill, aliases in plugins:
        engine.register_skill(skill, aliases=aliases)
    engine.on(
        EventPhase.BEFORE_ATTACK_VS_ATTACK,
        _apply_unconditional_defenses,
    )
    engine.on(
        EventPhase.BEFORE_ATTACK_VS_ATTACK,
        _absorb_discharge_on_charging_targets,
    )
    engine.on(EventPhase.ATTACK_VS_ATTACK_RESOLVED, _mark_cut_pierce_damage)
    engine.on(
        EventPhase.REVERSAL_APPLIED,
        _mark_cut_pierce_damage,
        priority=1001,
    )
    engine.on(
        EventPhase.REVERSAL_APPLIED,
        _apply_parry,
        priority=800,
    )
    engine.on(EventPhase.DAMAGE_APPLIED, _grant_discharge_electricity)
    return engine
