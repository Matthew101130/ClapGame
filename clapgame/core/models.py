"""核心数据模型。

这里只描述状态与数据结构，不包含任何具体技能规则。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Iterable, Mapping

from .errors import InsufficientResourceError, InvalidActionError, InvalidTargetError

RESOURCE_KNIVES = "knives"
RESOURCE_ELECTRICITY = "electricity"
RESOURCE_WORMHOLE = "wormhole"
RESOURCE_BLACK_HOLE = "black_hole"
RESOURCE_QUASAR = "quasar"
RESOURCE_FISH = "fish"
RESOURCE_ICE_FISH = "ice_fish"
RESOURCE_ROAST_FISH = "roast_fish"
RESOURCE_WATER = "water"
RESOURCE_BLADE = "blade"
RESOURCE_PLACED_BLADE = "placed_blade"

RESOURCE_DISPLAY_NAMES: dict[str, str] = {
    RESOURCE_KNIVES: "刀",
    RESOURCE_ELECTRICITY: "电",
    RESOURCE_WORMHOLE: "虫洞",
    RESOURCE_BLACK_HOLE: "黑洞",
    RESOURCE_QUASAR: "类星体",
    RESOURCE_FISH: "鱼",
    RESOURCE_ICE_FISH: "冰鱼",
    RESOURCE_ROAST_FISH: "烤鱼",
    RESOURCE_WATER: "水",
    RESOURCE_BLADE: "飞刃",
    RESOURCE_PLACED_BLADE: "飞刃（已布置）",
}

DAMAGE_NONE = "none"
DAMAGE_NORMAL = "normal"
DAMAGE_SELF = "self"
DAMAGE_PIERCE = "pierce"
DAMAGE_MIXED = "mixed"

SKILL_TYPE_BASIC_RESOURCE = "购买基础资源"
SKILL_TYPE_DAMAGE = "伤害"
SKILL_TYPE_OTHER = "其他"

ORIGIN_ATTACK = "attack"
ORIGIN_SELF = "self"
ORIGIN_REFLECTED = "reflected"
ORIGIN_SUICIDE_REDIRECT = "suicide_redirect"


class ResolutionPhase(Enum):
    """技能元数据中的主要结算阶段标签。"""

    PREPARE = "prepare"
    ATTACK = "attack"


def _normalize_targets(targets: Iterable[str] | str | None) -> tuple[str, ...]:
    if targets is None:
        return ()
    if isinstance(targets, str):
        return (targets,)
    return tuple(targets)


def is_pierce_damage(item: Any) -> bool:
    """判断攻击、伤害包或伤害段是否全部穿盾。"""

    if getattr(item, "parts", ()):
        return all(is_pierce_damage(part) for part in item.parts)
    return bool(getattr(item, "pierce", False)) or getattr(
        item, "damage_type", None
    ) == DAMAGE_PIERCE


@dataclass
class PlayerState:
    """玩家状态与资源。"""

    player_id: str
    max_hp: int = 1
    hp: int | None = None
    resources: dict[str, int] = field(
        default_factory=lambda: {RESOURCE_KNIVES: 0, RESOURCE_ELECTRICITY: 0}
    )
    alive: bool = True
    revive_count: int = 0
    flags: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.player_id, str) or not self.player_id:
            raise ValueError("player_id 不能为空")
        if not isinstance(self.max_hp, int) or self.max_hp < 1:
            raise ValueError("max_hp 必须是正整数")
        if self.hp is None:
            self.hp = self.max_hp
        if not isinstance(self.hp, int) or self.hp < 0 or self.hp > self.max_hp:
            raise ValueError("hp 必须在 0 到 max_hp 之间")
        if self.resources is None:
            self.resources = {RESOURCE_KNIVES: 0, RESOURCE_ELECTRICITY: 0}
        elif not isinstance(self.resources, dict):
            self.resources = dict(self.resources)
        self.resources.setdefault(RESOURCE_KNIVES, 0)
        self.resources.setdefault(RESOURCE_ELECTRICITY, 0)
        for resource, amount in self.resources.items():
            if not isinstance(resource, str) or not resource:
                raise ValueError("资源名称不能为空")
            if not isinstance(amount, int) or isinstance(amount, bool) or amount < 0:
                raise ValueError("资源数量必须是非负整数")
        if (
            not isinstance(self.revive_count, int)
            or isinstance(self.revive_count, bool)
            or self.revive_count < 0
        ):
            raise ValueError("复活次数必须是非负整数")
        if self.flags is None:
            self.flags = {}
        elif not isinstance(self.flags, dict):
            self.flags = dict(self.flags)
        self.alive = self.hp > 0

    def get_resource(self, resource: str) -> int:
        return self.resources.get(resource, 0)

    def add_resource(self, resource: str, amount: int) -> int:
        if not isinstance(amount, int) or isinstance(amount, bool):
            raise InvalidActionError("资源变化量必须是整数")
        new_amount = self.get_resource(resource) + amount
        if new_amount < 0:
            raise InsufficientResourceError(
                f"玩家 {self.player_id} 的 {resource} 不足：当前 {self.get_resource(resource)}，变化 {amount}"
            )
        self.resources[resource] = new_amount
        return new_amount

    def spend_resource(self, resource: str, amount: int) -> int:
        if not isinstance(amount, int) or isinstance(amount, bool) or amount < 0:
            raise InvalidActionError("资源消耗必须是非负整数")
        if self.get_resource(resource) < amount:
            raise InsufficientResourceError(
                f"玩家 {self.player_id} 的 {resource} 不足：需要 {amount}，当前 {self.get_resource(resource)}"
            )
        return self.add_resource(resource, -amount)

    @property
    def knives(self) -> int:
        return self.get_resource(RESOURCE_KNIVES)

    @property
    def electricity(self) -> int:
        return self.get_resource(RESOURCE_ELECTRICITY)

    def resource_summary(
        self,
        display_names: Mapping[str, str] | None = None,
    ) -> list[tuple[str, int]]:
        """返回当前非零资源的中文名称与数量（按资源添加顺序，0 不显示）。"""

        names = dict(RESOURCE_DISPLAY_NAMES)
        if display_names:
            names.update(display_names)
        return [
            (names.get(resource, resource), amount)
            for resource, amount in self.resources.items()
            if amount > 0
        ]


@dataclass(frozen=True)
class Action:
    """玩家在一回合中的出招。

    ``use_self_damage`` 仅对“伤害”类技能有效：为 True 时，
    技能生成的攻击改为以自伤方式对施术者结算。
    """

    player_id: str
    skill_id: str
    targets: tuple[str, ...] = ()
    params: Mapping[str, Any] = field(default_factory=dict)
    use_self_damage: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.player_id, str) or not self.player_id:
            raise InvalidActionError("player_id 不能为空")
        if not isinstance(self.skill_id, str) or not self.skill_id:
            raise InvalidActionError("skill_id 不能为空")
        if self.params is not None and not isinstance(self.params, Mapping):
            raise InvalidActionError("params 必须是映射")
        if not isinstance(self.use_self_damage, bool):
            raise InvalidActionError("use_self_damage 必须是布尔值")
        object.__setattr__(self, "targets", _normalize_targets(self.targets))
        object.__setattr__(
            self, "params", dict(self.params) if self.params is not None else {}
        )

    @property
    def self_damage(self) -> bool:
        """``use_self_damage`` 的别名。"""

        return self.use_self_damage


@dataclass(frozen=True, slots=True)
class DamageContribution:
    """一个段位内由同一次攻击提供的伤害。反射后仍保留原攻击者。"""

    amount: int
    source: str
    damage_type: str
    skill_id: str
    origin: str
    pierce: bool
    original_source: str
    attack_index: int | None


class DamageSegment(int):
    """数值兼容旧版段值，contributions 列出实际构成这一段的各份伤害。"""

    contributions: tuple[DamageContribution, ...]

    def __new__(cls, amount: int, contributions: tuple[DamageContribution, ...]):
        if not isinstance(amount, int) or isinstance(amount, bool):
            raise TypeError("伤害段数值必须为整数")
        segment = int.__new__(cls, amount)
        object.__setattr__(segment, "contributions", tuple(contributions))
        return segment

    @classmethod
    def from_contributions(cls, contributions: Iterable[DamageContribution]) -> DamageSegment:
        items = tuple(contributions)
        return cls(sum(item.amount for item in items), items)

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("伤害段不可修改")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("伤害段不可修改")

    def __getnewargs__(self):
        return int(self), self.contributions

    @property
    def amount(self) -> int:
        return int(self)

    @property
    def source(self) -> str | None:
        sources = self.sources
        return sources[0] if len(sources) == 1 else None

    @property
    def sources(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(item.source for item in self.contributions))

    @property
    def original_source(self) -> str | None:
        sources = {item.original_source for item in self.contributions}
        return sources.pop() if len(sources) == 1 else None

    @property
    def damage_type(self) -> str:
        types = {item.damage_type for item in self.contributions}
        if not types:
            return DAMAGE_NONE
        return types.pop() if len(types) == 1 else DAMAGE_MIXED

    @property
    def pierce(self) -> bool:
        return bool(self.contributions) and all(item.pierce for item in self.contributions)


def _damage_segments(
    owner: Attack | DamagePart | DamagePacket,
    parts: tuple[DamagePart, ...] = (),
) -> tuple[DamageSegment, ...]:
    """构造或替换攻击、份额、伤害包时，从当前来源和段值重建逐段信息。"""

    damage_type = owner.damage_type
    pierce = is_pierce_damage(owner)
    if pierce and damage_type == DAMAGE_NORMAL:
        damage_type = DAMAGE_PIERCE
    origin = getattr(owner, "origin", ORIGIN_SELF if damage_type == DAMAGE_SELF else ORIGIN_ATTACK)
    original_source = getattr(owner, "original_source", None) or owner.source
    attack_index = getattr(owner, "attack_index", None)
    segments = []
    for index, value in enumerate(owner.segments):
        # 非法数值交给原有的攻击和伤害包校验，避免 int() 静默截断。
        if not isinstance(value, int) or isinstance(value, bool):
            segments.append(value)
            continue
        if parts:
            contributions = tuple(
                contribution
                for part in parts
                if index < len(part.segments) and isinstance(part.segments[index], DamageSegment)
                for contribution in part.segments[index].contributions
            )
        elif value > 0:
            contributions = (
                DamageContribution(
                    amount=int(value),
                    source=owner.source,
                    damage_type=damage_type,
                    skill_id=owner.skill_id,
                    origin=origin,
                    pierce=pierce,
                    original_source=original_source,
                    attack_index=attack_index,
                ),
            )
        else:
            contributions = ()
        segments.append(DamageSegment(value, contributions))
    return tuple(segments)


@dataclass(frozen=True)
class Attack:
    """技能生成的一次攻击，包含若干攻击段。

    ``pierce`` 为真表示穿盾伤害：无视且不削减防御系数。
    """

    source: str
    targets: tuple[str, ...]
    segments: tuple[int, ...]
    skill_id: str
    damage_type: str = DAMAGE_NORMAL
    declared_targets: tuple[str, ...] = ()
    pierce: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "targets", _normalize_targets(self.targets))
        object.__setattr__(self, "segments", _damage_segments(self))
        object.__setattr__(
            self, "declared_targets", _normalize_targets(self.declared_targets)
        )

    @property
    def attack_value(self) -> int:
        return sum(self.segments)

    @property
    def segment_count(self) -> int:
        return len(self.segments)


@dataclass(frozen=True)
class DamagePart:
    """合并伤害包中来自一次原始攻击的份额。

    ``segments`` 与所属合并伤害包按段对齐，允许包含 0。所有合并伤害包的
    来源、技能、穿盾与可反转信息都保存在各自的 ``DamagePart`` 中。
    """

    source: str
    skill_id: str
    segments: tuple[int, ...]
    damage_type: str = DAMAGE_NORMAL
    origin: str = ORIGIN_ATTACK
    reversible: bool = True
    declared_targets: tuple[str, ...] = ()
    pierce: bool = False
    attack_index: int | None = None
    original_source: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "segments", _damage_segments(self))
        object.__setattr__(
            self, "declared_targets", _normalize_targets(self.declared_targets)
        )

    @property
    def amount(self) -> int:
        return sum(self.segments)

    @property
    def segment_count(self) -> int:
        return len(self.segments)


@dataclass(frozen=True)
class DamagePacket:
    """伤害包。

    合并前每个伤害包对应一次攻击对一个目标；合并后每个目标至多有一个普通
    攻击伤害包，其 ``parts`` 记录按原贡献拆分的份额。自伤伤害包不参与合并。
    """

    source: str
    target: str
    segments: tuple[int, ...]
    skill_id: str
    damage_type: str = DAMAGE_NORMAL
    origin: str = ORIGIN_ATTACK
    reversible: bool = True
    declared_targets: tuple[str, ...] = ()
    pierce: bool = False
    parts: tuple[DamagePart, ...] = ()
    attack_index: int | None = None
    original_source: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "declared_targets", _normalize_targets(self.declared_targets)
        )
        parts = tuple(self.parts)
        for part in parts:
            if not isinstance(part, DamagePart):
                raise ValueError("DamagePacket.parts 只能包含 DamagePart")
        object.__setattr__(self, "parts", parts)
        object.__setattr__(self, "segments", _damage_segments(self, parts))

    @property
    def amount(self) -> int:
        return sum(self.segments)

    @property
    def segment_count(self) -> int:
        return len(self.segments)


@dataclass(frozen=True)
class ParamSpec:
    """技能的整数输入项。客户端用下限作为初始值。"""

    label: str
    minimum: int = 0
    maximum: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.label, str) or not self.label.strip():
            raise ValueError("参数显示名不能为空")
        if type(self.minimum) is not int or self.minimum < 0:
            raise ValueError("参数下限必须是非负整数")
        if self.maximum is not None and (
            type(self.maximum) is not int or self.maximum < self.minimum
        ):
            raise ValueError("参数上限必须是不小于下限的整数")

    def validate(self, value: Any) -> None:
        if not isinstance(value, int) or isinstance(value, bool):
            raise InvalidActionError(f"{self.label}必须是整数")
        if value < self.minimum:
            raise InvalidActionError(f"{self.label}至少为 {self.minimum}")
        if self.maximum is not None and value > self.maximum:
            raise InvalidActionError(f"{self.label}最多为 {self.maximum}")


@dataclass(frozen=True)
class CostSpec:
    """技能的固定消耗、可配置输入项及其资源映射。"""

    fixed: Mapping[str, int] = field(default_factory=dict)
    param_costs: Mapping[str, str] = field(default_factory=dict)
    param_aliases: Mapping[str, str] = field(default_factory=dict)
    param_specs: Mapping[str, ParamSpec] = field(default_factory=dict)

    def __post_init__(self) -> None:
        fixed = dict(self.fixed)
        for resource, amount in fixed.items():
            if not isinstance(resource, str) or not resource:
                raise ValueError("消耗资源名称不能为空")
            if not isinstance(amount, int) or isinstance(amount, bool) or amount < 0:
                raise ValueError("固定消耗必须是非负整数")
        object.__setattr__(self, "fixed", fixed)
        specs = dict(self.param_specs)
        for key, spec in specs.items():
            if not isinstance(key, str) or not key or not isinstance(spec, ParamSpec):
                raise ValueError("param_specs 必须把非空参数名映射到 ParamSpec")
        param_costs = dict(self.param_costs)
        for key, resource in param_costs.items():
            if not isinstance(key, str) or not key:
                raise ValueError("参数型消耗的参数名不能为空")
            if not isinstance(resource, str) or not resource:
                raise ValueError("参数型消耗的资源名不能为空")
            if key not in specs:
                specs[key] = ParamSpec(RESOURCE_DISPLAY_NAMES.get(key, key))
        object.__setattr__(self, "param_specs", specs)
        object.__setattr__(self, "param_costs", param_costs)
        param_aliases = dict(self.param_aliases)
        for alias, canonical in param_aliases.items():
            if not isinstance(alias, str) or not alias:
                raise ValueError("参数别名不能为空")
            if not isinstance(canonical, str) or canonical not in specs:
                raise ValueError(f"参数别名 {alias!r} 指向了未声明的参数 {canonical!r}")
            if alias in specs and alias != canonical:
                raise ValueError(f"参数别名 {alias!r} 与已声明的参数冲突")
        object.__setattr__(self, "param_aliases", param_aliases)

    def normalize_params(
        self, params: Mapping[str, Any] | None, *, keep_extra: bool = False
    ) -> dict[str, Any]:
        """归一化别名并校验输入。出招时保留插件扩展数据，计费时只取声明项。"""

        if params is None:
            params = {}
        if not isinstance(params, Mapping):
            raise InvalidActionError("params 必须是映射")
        result: dict[str, Any] = {}
        for key, value in params.items():
            if not isinstance(key, str):
                raise InvalidActionError("params 的键必须是字符串")
            canonical = self.param_aliases.get(key, key)
            spec = self.param_specs.get(canonical)
            if spec is None:
                if keep_extra:
                    result[key] = value
                continue
            spec.validate(value)
            if canonical in result and result[canonical] != value:
                raise InvalidActionError(f"参数 {key!r} 与同一参数的其他写法取值不一致")
            result[canonical] = value
        for key, spec in self.param_specs.items():
            if key not in result:
                spec.validate(0)
        return result

    def cost_for(self, action: Action) -> dict[str, int]:
        cost = dict(self.fixed)
        params = self.normalize_params(action.params)
        for key, resource in self.param_costs.items():
            value = params.get(key, 0)
            if value:
                cost[resource] = cost.get(resource, 0) + value
        return cost


@dataclass(frozen=True)
class TargetRule:
    """目标选择规则。"""

    min_targets: int = 0
    max_targets: int | None = None
    allow_self: bool = False
    allow_others: bool = True
    default_all_others: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.min_targets, int) or self.min_targets < 0:
            raise ValueError("min_targets 必须是非负整数")
        if self.max_targets is not None:
            if (
                not isinstance(self.max_targets, int)
                or self.max_targets < self.min_targets
            ):
                raise ValueError("max_targets 必须不小于 min_targets")

    def resolve_targets(
        self,
        player_id: str,
        targets: Iterable[str] | str | None,
        players: Mapping[str, PlayerState],
    ) -> tuple[str, ...]:
        normalized = _normalize_targets(targets)
        if not normalized and self.default_all_others:
            return tuple(
                pid for pid, player in players.items() if player.alive and pid != player_id
            )
        return normalized

    def validate(
        self,
        player_id: str,
        targets: tuple[str, ...],
        players: Mapping[str, PlayerState],
    ) -> None:
        for target in targets:
            if not isinstance(target, str) or not target:
                raise InvalidTargetError("目标 ID 必须是非空字符串")
        if len(set(targets)) != len(targets):
            raise InvalidTargetError("目标不能重复")
        if len(targets) < self.min_targets:
            raise InvalidTargetError(
                f"至少需要 {self.min_targets} 个目标，实际 {len(targets)} 个"
            )
        if self.max_targets is not None and len(targets) > self.max_targets:
            raise InvalidTargetError(
                f"最多只能选择 {self.max_targets} 个目标，实际 {len(targets)} 个"
            )
        for target in targets:
            if target not in players:
                raise InvalidTargetError(f"目标不存在: {target}")
            if not players[target].alive:
                raise InvalidTargetError(f"目标已死亡: {target}")
            if target == player_id and not self.allow_self:
                raise InvalidTargetError("不能选择自己作为目标")
            if target != player_id and not self.allow_others:
                raise InvalidTargetError("不能选择其他玩家作为目标")


@dataclass(frozen=True)
class SkillMetadata:
    """技能元数据。

    ``skill_type`` 用于技能类型标注：``购买基础资源``、``伤害`` 或 ``其他``。
    只有类型为 ``伤害`` 的技能可以在提交时选择“使用自伤”。未显式标注时，
    ``damage_type`` 为普通伤害、自伤或穿盾伤害的技能自动归为 ``伤害``，其余归为 ``其他``。
    ``usable_when_dead`` 为真时允许已死亡玩家提交该技能（初始技能中用于“吃鱼”）。
    """

    skill_id: str
    name: str
    description: str = ""
    cost: CostSpec = field(default_factory=CostSpec)
    target_rule: TargetRule = field(default_factory=TargetRule)
    phase: ResolutionPhase = ResolutionPhase.PREPARE
    damage_type: str = DAMAGE_NONE
    skill_type: str | None = None
    usable_when_dead: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.skill_id, str) or not self.skill_id:
            raise ValueError("skill_id 不能为空")
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("name 不能为空")
        if not isinstance(self.description, str):
            raise ValueError("description 必须是字符串")
        if not isinstance(self.phase, ResolutionPhase):
            raise ValueError("phase 必须是 ResolutionPhase")
        if not isinstance(self.damage_type, str) or not self.damage_type:
            raise ValueError("damage_type 不能为空")
        skill_type = self.skill_type
        if skill_type is None:
            if self.damage_type in (DAMAGE_NORMAL, DAMAGE_SELF, DAMAGE_PIERCE):
                skill_type = SKILL_TYPE_DAMAGE
            else:
                skill_type = SKILL_TYPE_OTHER
        if not isinstance(skill_type, str) or not skill_type:
            raise ValueError("skill_type 不能为空")
        object.__setattr__(self, "skill_type", skill_type)
        if not isinstance(self.usable_when_dead, bool):
            raise ValueError("usable_when_dead 必须是布尔值")


@dataclass
class ReviveRequest:
    """一次待处理的复活请求（技能或核心濒死流程均可发起）。"""

    player_id: str
    hp_after: int = 1
    consume_revive: bool = False
    reason: str = "dying"
    skill_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.player_id, str) or not self.player_id:
            raise ValueError("复活请求的 player_id 不能为空")
        if (
            not isinstance(self.hp_after, int)
            or isinstance(self.hp_after, bool)
            or self.hp_after < 0
        ):
            raise ValueError("复活后的生命值必须是非负整数")


@dataclass
class ReviveEvent:
    """独立的复活事件；插件可在 ``EventPhase.REVIVE`` 阶段修改它。

    ``hp_after`` 与 ``revive_count_after`` 是核心准备应用的结果，处理器可修改；
    设置 ``cancelled = True`` 可取消这次复活。``ctx.revive_event`` 指向当前事件。
    """

    player_id: str
    reason: str
    skill_id: str | None
    hp_before: int
    hp_after: int
    revive_count_before: int
    revive_count_after: int
    cancelled: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class TurnContext:
    """一回合的可变结算上下文。"""

    turn: int
    players: dict[str, PlayerState]
    actions: dict[str, Action] = field(default_factory=dict)
    attacks: list[Attack] = field(default_factory=list)
    packets: list[DamagePacket] = field(default_factory=list)
    reversals: set[str] = field(default_factory=set)
    defense_pools: dict[str, int] = field(default_factory=dict)
    final_damage: dict[str, int] = field(default_factory=dict)
    final_segments: dict[str, tuple[DamageSegment, ...]] = field(default_factory=dict)
    hp_loss: dict[str, int] = field(default_factory=dict)
    deaths: list[str] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    revive_requests: list[ReviveRequest] = field(default_factory=list)
    revive_event: ReviveEvent | None = None
    revives: list[ReviveEvent] = field(default_factory=list)
    skill_name: Callable[[str], str] = field(
        default=lambda _: "未知技能", repr=False, compare=False
    )
    # 合并前实际进入攻防结算的普通攻击，每个目标一份。
    attack_hits: tuple[DamagePacket, ...] = ()
    ui_events: list[dict[str, str]] = field(default_factory=list)

    def show_effect(self, player_id: str, text: str, *, source: str = "") -> None:
        """在结算时显示席位短句。提供来源时，同时绘制指向该席位的效果。"""
        if player_id not in self.players or (source and source not in self.players):
            raise ValueError("效果的目标和来源必须是本局玩家")
        self.ui_events.append({"target": player_id, "text": str(text), "source": source})

    def log(self, message: str) -> None:
        self.logs.append(f"[回合 {self.turn}] {message}")

    def request_revive(
        self,
        player_id: str,
        *,
        hp_after: int = 1,
        consume_revive: bool = False,
        reason: str = "skill",
        skill_id: str | None = None,
    ) -> ReviveRequest:
        """登记一次复活请求，由引擎在合适的结算阶段统一触发。"""

        request = ReviveRequest(
            player_id=player_id,
            hp_after=hp_after,
            consume_revive=consume_revive,
            reason=reason,
            skill_id=skill_id,
        )
        self.revive_requests.append(request)
        return request


@dataclass(frozen=True)
class TurnResult:
    """不可变的回合结果快照。"""

    turn: int
    actions: Mapping[str, Action]
    attacks: tuple[Attack, ...]
    packets: tuple[DamagePacket, ...]
    final_damage: Mapping[str, int]
    hp_loss: Mapping[str, int]
    deaths: tuple[str, ...]
    logs: tuple[str, ...]
    winner: str | None = None
    final_segments: Mapping[str, tuple[DamageSegment, ...]] = field(default_factory=dict)
    revives: tuple[ReviveEvent, ...] = ()
    attack_hits: tuple[DamagePacket, ...] = ()
    hp_before_damage: Mapping[str, int] = field(default_factory=dict)
    ui_events: tuple[dict[str, str], ...] = ()
