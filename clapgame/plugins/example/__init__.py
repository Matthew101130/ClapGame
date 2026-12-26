"""示例插件文件夹：展示注册技能、监听事件、修改伤害与新增资源。

插件文件夹必须包含 ``__init__.py``，并在其中导出 ``plugin`` 对象
（实现 ``Plugin`` 协议）或 ``install(engine)`` 函数。
"""

from __future__ import annotations

from dataclasses import replace

from ...core.engine import GameEngine
from ...core.errors import InvalidActionError
from ...core.events import EventPhase
from ...core.models import (
    DAMAGE_NONE,
    DAMAGE_NORMAL,
    SKILL_TYPE_BASIC_RESOURCE,
    SKILL_TYPE_DAMAGE,
    Action,
    Attack,
    CostSpec,
    ResolutionPhase,
    SkillMetadata,
    TargetRule,
    TurnContext,
)
from ...core.registry import BaseSkill

RESOURCE_MANA = "mana"

_NO_TARGET = TargetRule(
    min_targets=0,
    max_targets=0,
    allow_self=False,
    allow_others=False,
)


class MeditateSkill(BaseSkill):
    """冥想：无消耗，获得 1 点 mana。"""

    metadata = SkillMetadata(
        skill_id="meditate",
        name="冥想",
        description="无消耗，获得 1 点 mana。",
        cost=CostSpec(),
        target_rule=_NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
        skill_type=SKILL_TYPE_BASIC_RESOURCE,
    )

    def validate(self, ctx: TurnContext, action: Action) -> None:
        if action.amount != 0:
            raise InvalidActionError(
                f"技能 {action.skill_id} 不接受 amount 参数，当前为 {action.amount}"
            )

    def activate(self, ctx: TurnContext, action: Action) -> None:
        player = ctx.players[action.player_id]
        player.add_resource(RESOURCE_MANA, 1)
        ctx.log(
            f"技能准备：玩家 {action.player_id} 使用「冥想」，"
            f"获得 1 点 mana（当前 {player.get_resource(RESOURCE_MANA)} 点）"
        )


class FireballSkill(BaseSkill):
    """火球：消耗 1 点 mana，对 1 个其他存活目标造成 2 段×1 点攻击。"""

    metadata = SkillMetadata(
        skill_id="fireball",
        name="火球",
        description="消耗 1 点 mana，对 1 个其他存活目标造成 2 段×1 点攻击。",
        cost=CostSpec(fixed={RESOURCE_MANA: 1}),
        target_rule=TargetRule(
            min_targets=1,
            max_targets=1,
            allow_self=False,
            allow_others=True,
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
                segments=(1, 1),
                skill_id=self.metadata.skill_id,
                damage_type=self.metadata.damage_type,
                declared_targets=action.targets,
            )
        ]


def _boost_fireball(ctx: TurnContext) -> None:
    """监听伤害修正阶段：给每个火球伤害包的总伤害 +1（加到第一段）。"""

    boosted = []
    for packet in ctx.packets:
        if packet.skill_id == "fireball":
            segments = list(packet.segments)
            if segments:
                segments[0] += 1
            else:
                segments = [1]
            boosted.append(replace(packet, segments=tuple(segments)))
            ctx.log(
                f"[示例插件] 火球伤害 +1：{packet.source} → {packet.target}，"
                f"各段 {segments}"
            )
        else:
            boosted.append(packet)
    ctx.packets = boosted


class ExamplePlugin:
    """示例插件：注册冥想/火球技能、新增 mana 资源、监听并修改伤害。"""

    name = "example"
    description = "示例插件：新增魔力资源与“冥想”“火球”技能，火球伤害 +1"

    def install(self, engine: GameEngine) -> None:
        engine.register_resource_name(RESOURCE_MANA, "魔力")
        engine.register_skill(MeditateSkill())
        engine.register_skill(FireballSkill())
        engine.on(EventPhase.DAMAGE_MODIFIED, _boost_fireball)


# 插件文件夹导出的入口对象。
plugin = ExamplePlugin()
