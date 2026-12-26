"""测试辅助工具与自定义技能。"""

from __future__ import annotations

from clapgame import (
    Attack,
    BaseSkill,
    CostSpec,
    DAMAGE_NONE,
    DAMAGE_NORMAL,
    DAMAGE_SELF,
    EventPhase,
    GameEngine,
    ResolutionPhase,
    SkillMetadata,
    TargetRule,
)
from clapgame.skills.basic import install_builtin_skills

NO_TARGET = TargetRule(
    min_targets=0,
    max_targets=0,
    allow_self=False,
    allow_others=False,
)


def make_engine(
    players: tuple[str, ...] = ("A", "B", "C"),
    resources: dict[str, dict[str, int]] | None = None,
    max_hp: int = 1,
    install_builtins: bool = True,
) -> GameEngine:
    engine = GameEngine()
    for player_id in players:
        engine.add_player(player_id, max_hp=max_hp)
    if install_builtins:
        install_builtin_skills(engine)
    if resources:
        for player_id, amounts in resources.items():
            for resource, amount in amounts.items():
                engine.players[player_id].add_resource(resource, amount)
    return engine


class TwoByOneSkill(BaseSkill):
    """生成 2 段、每段 1 点的普通攻击。"""

    metadata = SkillMetadata(
        skill_id="two_by_one",
        name="二段一击",
        description="生成 2 段、每段 1 点的攻击。",
        cost=CostSpec(),
        target_rule=TargetRule(min_targets=1, max_targets=1),
        phase=ResolutionPhase.ATTACK,
        damage_type=DAMAGE_NORMAL,
    )

    def generate_attacks(self, ctx, action):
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


class OneByTwoSkill(BaseSkill):
    """生成 1 段、攻击值 2 的普通攻击。"""

    metadata = SkillMetadata(
        skill_id="one_by_two",
        name="一段二点",
        description="生成 1 段、攻击值 2 的攻击。",
        cost=CostSpec(),
        target_rule=TargetRule(min_targets=1, max_targets=1),
        phase=ResolutionPhase.ATTACK,
        damage_type=DAMAGE_NORMAL,
    )

    def generate_attacks(self, ctx, action):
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


class OneByThreeSkill(BaseSkill):
    """生成 1 段、攻击值 3 的普通攻击。"""

    metadata = SkillMetadata(
        skill_id="one_by_three",
        name="一段三点",
        description="生成 1 段、攻击值 3 的攻击。",
        cost=CostSpec(),
        target_rule=TargetRule(min_targets=1, max_targets=1),
        phase=ResolutionPhase.ATTACK,
        damage_type=DAMAGE_NORMAL,
    )

    def generate_attacks(self, ctx, action):
        return [
            Attack(
                source=action.player_id,
                targets=action.targets,
                segments=(3,),
                skill_id=self.metadata.skill_id,
                damage_type=self.metadata.damage_type,
                declared_targets=action.targets,
            )
        ]


class TwoByTwoSkill(BaseSkill):
    """生成 2 段、每段 2 点的普通攻击。"""

    metadata = SkillMetadata(
        skill_id="two_by_two",
        name="二段二击",
        description="生成 2 段、每段 2 点的攻击。",
        cost=CostSpec(),
        target_rule=TargetRule(min_targets=1, max_targets=1),
        phase=ResolutionPhase.ATTACK,
        damage_type=DAMAGE_NORMAL,
    )

    def generate_attacks(self, ctx, action):
        return [
            Attack(
                source=action.player_id,
                targets=action.targets,
                segments=(2, 2),
                skill_id=self.metadata.skill_id,
                damage_type=self.metadata.damage_type,
                declared_targets=action.targets,
            )
        ]


class ThreeByTwoSkill(BaseSkill):
    """生成 3 段、每段 2 点的普通攻击。"""

    metadata = SkillMetadata(
        skill_id="three_by_two",
        name="三段二击",
        description="生成 3 段、每段 2 点的攻击。",
        cost=CostSpec(),
        target_rule=TargetRule(min_targets=1, max_targets=1),
        phase=ResolutionPhase.ATTACK,
        damage_type=DAMAGE_NORMAL,
    )

    def generate_attacks(self, ctx, action):
        return [
            Attack(
                source=action.player_id,
                targets=action.targets,
                segments=(2, 2, 2),
                skill_id=self.metadata.skill_id,
                damage_type=self.metadata.damage_type,
                declared_targets=action.targets,
            )
        ]


class SkillPlugin:
    """测试插件：注册给定技能。"""

    def __init__(self, *skills, name: str = "skill_plugin") -> None:
        self.skills = skills
        self.name = name

    def install(self, engine: GameEngine) -> None:
        for skill in self.skills:
            engine.register_skill(skill)


class MaxHpBoostPlugin:
    """测试插件：使指定玩家的生命值上限与当前生命值 +amount。"""

    name = "max_hp_boost"

    def __init__(self, player_id: str = "B", amount: int = 1) -> None:
        self.player_id = player_id
        self.amount = amount

    def install(self, engine: GameEngine) -> None:
        player = engine.players[self.player_id]
        player.max_hp += self.amount
        player.hp += self.amount


class BloodRiteSkill(BaseSkill):
    """自定义自伤技能：消耗 1 把刀，对自己造成 2 段×1 点自伤。"""

    metadata = SkillMetadata(
        skill_id="blood_rite",
        name="血祭",
        description="消耗 1 把刀，对自己造成 2 点自伤；声明目标包含反转玩家时转移。",
        cost=CostSpec(fixed={"knives": 1}),
        target_rule=TargetRule(min_targets=0, max_targets=None, allow_self=True),
        phase=ResolutionPhase.ATTACK,
        damage_type=DAMAGE_SELF,
    )

    def generate_attacks(self, ctx, action):
        return [
            Attack(
                source=action.player_id,
                targets=(action.player_id,),
                segments=(1, 1),
                skill_id=self.metadata.skill_id,
                damage_type=DAMAGE_SELF,
                declared_targets=action.targets,
            )
        ]


class ReverseStrikeSkill(BaseSkill):
    """自定义技能：本回合反转，并生成 1 点攻击。"""

    metadata = SkillMetadata(
        skill_id="reverse_strike",
        name="反击",
        description="本回合进入反转状态，并对一个目标生成 1 点攻击。",
        cost=CostSpec(),
        target_rule=TargetRule(min_targets=1, max_targets=1),
        phase=ResolutionPhase.ATTACK,
        damage_type=DAMAGE_NORMAL,
    )

    def activate(self, ctx, action):
        ctx.reversals.add(action.player_id)

    def generate_attacks(self, ctx, action):
        return [
            Attack(
                source=action.player_id,
                targets=action.targets,
                segments=(1,),
                skill_id=self.metadata.skill_id,
                damage_type=self.metadata.damage_type,
                declared_targets=action.targets,
            )
        ]


class ReverseDefendSkill(BaseSkill):
    """自定义技能：本回合反转，并获得 3 点防御。"""

    metadata = SkillMetadata(
        skill_id="reverse_defend",
        name="反防",
        description="本回合进入反转状态，并获得 3 点防御值。",
        cost=CostSpec(),
        target_rule=NO_TARGET,
        phase=ResolutionPhase.PREPARE,
        damage_type=DAMAGE_NONE,
    )

    def activate(self, ctx, action):
        ctx.reversals.add(action.player_id)
        ctx.defense_pools[action.player_id] = 3


class DefendStrikeSkill(BaseSkill):
    """自定义技能：获得 3 点防御，并生成 1 段、攻击值 2 的攻击。"""

    metadata = SkillMetadata(
        skill_id="defend_strike",
        name="防反斩",
        description="本回合获得 3 点防御值，并对一个目标生成 2 点攻击。",
        cost=CostSpec(),
        target_rule=TargetRule(min_targets=1, max_targets=1),
        phase=ResolutionPhase.ATTACK,
        damage_type=DAMAGE_NORMAL,
    )

    def activate(self, ctx, action):
        ctx.defense_pools[action.player_id] = 3

    def generate_attacks(self, ctx, action):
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


class StartBonusPlugin:
    """测试插件：每回合开始时给所有存活玩家增加资源。"""

    name = "start_bonus"

    def __init__(self, resource: str = "knives", amount: int = 1) -> None:
        self.resource = resource
        self.amount = amount

    def install(self, engine: GameEngine) -> None:
        def on_turn_start(ctx) -> None:
            for player in ctx.players.values():
                if player.alive:
                    player.add_resource(self.resource, self.amount)

        engine.on(EventPhase.TURN_START, on_turn_start)
