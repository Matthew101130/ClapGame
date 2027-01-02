"""水、飞刃、切割、喷水与弹反技能测试。"""

from __future__ import annotations

import unittest

from clapgame import (
    BaseSkill,
    CostSpec,
    DAMAGE_NONE,
    EventPhase,
    InsufficientResourceError,
    InvalidActionError,
    InvalidTargetError,
    ResolutionPhase,
    SKILL_TYPE_BASIC_RESOURCE,
    SKILL_TYPE_DAMAGE,
    SKILL_TYPE_OTHER,
    SkillMetadata,
    TargetRule,
)
from tests.helpers import TwoByOneSkill, make_engine


class FixedDefenseSkill(BaseSkill):
    def __init__(self, skill_id: str, name: str, defense: int) -> None:
        self.metadata = SkillMetadata(
            skill_id=skill_id,
            name=name,
            cost=CostSpec(),
            target_rule=TargetRule(
                min_targets=0, max_targets=0, allow_self=False, allow_others=False
            ),
            phase=ResolutionPhase.PREPARE,
            damage_type=DAMAGE_NONE,
            skill_type=SKILL_TYPE_OTHER,
        )
        self._defense = defense

    def activate(self, ctx, action) -> None:
        ctx.defense_pools[action.player_id] = (
            ctx.defense_pools.get(action.player_id, 0) + self._defense
        )


def _resolve(engine, **actions):
    for pid in engine.alive_player_ids:
        spec = actions.get(pid, ("买刀", {}))
        if isinstance(spec, str):
            engine.submit(pid, spec)
        else:
            skill_id, kwargs = spec
            engine.submit(pid, skill_id, **kwargs)
    return engine.resolve_turn()


class BuyAndDeployTests(unittest.TestCase):
    def test_buy_water_and_buy_blade_gain_resources_and_names(self):
        engine = make_engine(("A", "B"))
        engine.submit("A", "买水")
        engine.submit("B", "buy_blade")
        engine.resolve_turn()

        self.assertEqual(engine.players["A"].get_resource("water"), 1)
        self.assertEqual(engine.players["B"].get_resource("blade"), 1)
        self.assertIn(("水", 1), engine.resource_summary("A"))
        self.assertIn(("飞刃", 1), engine.resource_summary("B"))

    def test_buy_water_and_buy_blade_are_basic_resource_without_inputs(self):
        engine = make_engine(("A", "B"))
        self.assertEqual(
            engine.registry.resolve("买水").metadata.skill_type,
            SKILL_TYPE_BASIC_RESOURCE,
        )
        self.assertEqual(
            engine.registry.resolve("买飞刃").metadata.skill_type,
            SKILL_TYPE_BASIC_RESOURCE,
        )
        for name in ("买水", "买飞刃"):
            self.assertEqual(engine.registry.resolve(name).metadata.cost.param_specs, {})
        with self.assertRaises(InvalidActionError):
            engine.submit("A", "买水", use_self_damage=True)

    def test_deploy_converts_both_directions(self):
        engine = make_engine(
            ("A", "B", "C", "E"),
            {
                "A": {"blade": 3},
                "B": {"placed_blade": 2},
                "C": {"blade": 2, "placed_blade": 2},
                "E": {"placed_blade": 1},
            },
        )
        engine.submit("A", "布置", params={"blade": 2})
        engine.submit("B", "布置", params={"m": 2})
        engine.submit("C", "布置", params={"blade": 1, "m": 2})
        engine.submit("E", "布置", params={"飞刃（已布置）": 1})
        engine.resolve_turn()

        self.assertEqual(engine.players["A"].get_resource("blade"), 1)
        self.assertEqual(engine.players["A"].get_resource("placed_blade"), 2)
        self.assertEqual(engine.players["B"].get_resource("blade"), 2)
        self.assertEqual(engine.players["B"].get_resource("placed_blade"), 0)
        self.assertEqual(engine.players["C"].get_resource("blade"), 3)
        self.assertEqual(engine.players["C"].get_resource("placed_blade"), 1)
        self.assertEqual(engine.players["E"].get_resource("blade"), 1)
        self.assertEqual(engine.players["E"].get_resource("placed_blade"), 0)

        engine2 = make_engine(("D", "F"))
        with self.assertRaises(InsufficientResourceError):
            engine2.submit("D", "布置", params={"飞刃": 1})
        with self.assertRaises(InvalidTargetError):
            engine2.submit("D", "布置", targets=["F"])

    def test_deploy_requires_positive_and_enough_resources(self):
        engine = make_engine(
            ("A", "B"),
            {"A": {"blade": 1, "placed_blade": 1}},
        )
        with self.assertRaises(InvalidActionError):
            engine.submit("A", "布置")
        with self.assertRaises(InsufficientResourceError):
            engine.submit("A", "布置", params={"blade": 2})
        with self.assertRaises(InsufficientResourceError):
            engine.submit("A", "布置", params={"placed_blade": 2})

        engine.submit("A", "布置", params={"n": 1, "m": 1})
        engine.submit("B", "买水")
        engine.resolve_turn()
        self.assertEqual(engine.players["A"].get_resource("blade"), 1)
        self.assertEqual(engine.players["A"].get_resource("placed_blade"), 1)
        self.assertFalse(engine.registry.resolve("布置").metadata.skill_type == SKILL_TYPE_DAMAGE)


class CutAndPierceTests(unittest.TestCase):
    def test_cut_deals_2n_pierce_ignoring_and_preserving_defense(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"A": {"placed_blade": 2}, "C": {"knives": 2}},
        )
        engine.register_skill(FixedDefenseSkill("def5", "五防", 5))

        engine.submit("A", "切割", targets=["B"], params={"placed_blade": 2})
        engine.submit("B", "def5")
        engine.submit("C", "杀", targets=["B"], params={"knives": 2})
        result = engine.resolve_turn()

        # B 有 5 点防御系数：切割的 4 点穿盾伤害不被抵消、也不消耗防御；
        # C 的 2 点杀伤害随后仍被 5 点防御系数完全抵消。
        self.assertEqual(result.final_damage["B"], 4)
        self.assertEqual(result.final_segments["B"], (4,))
        self.assertEqual(result.hp_loss["B"], 1)
        self.assertEqual(engine.players["A"].get_resource("placed_blade"), 0)
        self.assertFalse(engine.players["B"].alive)

    def test_cut_is_damage_skill_and_consumes_placed_blades_only(self):
        engine = make_engine(("A", "B"), {"A": {"blade": 2}})
        self.assertEqual(
            engine.registry.resolve("切割").metadata.skill_type, SKILL_TYPE_DAMAGE
        )
        with self.assertRaises(InsufficientResourceError):
            engine.submit("A", "切割", targets=["B"], params={"placed_blade": 1})
        with self.assertRaises(InvalidActionError):
            engine.submit("A", "切割", targets=["B"], params={"placed_blade": 0})

        engine.players["A"].add_resource("placed_blade", 2)
        engine.submit("A", "切割", targets=["B"], params={"n": 1})
        engine.submit("B", "买刀")
        result = engine.resolve_turn()
        self.assertEqual(result.final_damage["B"], 2)
        self.assertEqual(engine.players["A"].get_resource("placed_blade"), 1)
        self.assertEqual(engine.players["A"].get_resource("blade"), 2)

    def test_cut_self_damage_and_reverse_interaction(self):
        engine = make_engine(
            ("A", "B"), {"A": {"placed_blade": 1}, "B": {"electricity": 1}}
        )
        engine.submit("A", "切割", targets=["B"], params={"placed_blade": 1}, use_self_damage=True)
        engine.submit("B", "反转")
        result = engine.resolve_turn()
        self.assertEqual(result.final_damage["B"], 2)
        self.assertEqual(result.final_damage["A"], 0)
        self.assertFalse(engine.players["B"].alive)

        engine2 = make_engine(
            ("A", "B"), {"A": {"placed_blade": 1}}, max_hp=3
        )
        engine2.submit("A", "切割", targets=["B"], params={"placed_blade": 1}, use_self_damage=True)
        engine2.submit("B", "买刀")
        result2 = engine2.resolve_turn()
        self.assertEqual(result2.final_damage["A"], 2)
        self.assertEqual(result2.hp_loss["A"], 1)
        self.assertTrue(engine2.players["A"].alive)

    def test_damage_pierce_type_constant_bypasses_defense_without_skill_id(self):
        from clapgame import Attack, DAMAGE_PIERCE

        engine = make_engine(("A", "B"))
        engine.register_skill(FixedDefenseSkill("def9", "九防", 9))

        class CustomPierceSkill(BaseSkill):
            metadata = SkillMetadata(
                skill_id="custom_pierce",
                name="穿甲测试",
                cost=CostSpec(),
                target_rule=TargetRule(min_targets=1, max_targets=1),
                phase=ResolutionPhase.ATTACK,
                damage_type=DAMAGE_PIERCE,
            )

            def generate_attacks(self, ctx, action):
                return [
                    Attack(
                        source=action.player_id,
                        targets=action.targets,
                        segments=(3,),
                        skill_id=self.metadata.skill_id,
                        damage_type=DAMAGE_PIERCE,
                    )
                ]

        engine.register_skill(CustomPierceSkill())
        self.assertEqual(
            engine.registry.resolve("custom_pierce").metadata.skill_type,
            SKILL_TYPE_DAMAGE,
        )
        engine.submit("A", "custom_pierce", targets=["B"])
        engine.submit("B", "def9")
        result = engine.resolve_turn()
        self.assertEqual(result.packets[0].pierce, True)
        self.assertEqual(result.final_damage["B"], 3)

    def test_cut_bypasses_attack_vs_attack_and_unconditional_defense(self):
        engine2 = make_engine(
            ("A", "B"), {"A": {"placed_blade": 1}, "B": {"black_hole": 1}}
        )
        engine2.submit("A", "切割", targets=["B"], params={"placed_blade": 1})
        engine2.submit("B", "黑洞")  # 无条件防御黑洞/类星体，不防切割
        result2 = engine2.resolve_turn()
        # B 的黑洞攻击值 2 与切割攻击值 2 相等，互不溢出；若切割更大则溢出。
        self.assertEqual(result2.final_damage["B"], 0)

        engine3 = make_engine(
            ("A", "B"), {"A": {"placed_blade": 2}, "B": {"black_hole": 1}}
        )
        engine3.submit("A", "切割", targets=["B"], params={"placed_blade": 2})
        engine3.submit("B", "黑洞")
        result3 = engine3.resolve_turn()
        # 4 > 2 溢出 2 点；穿盾伤害不受无条件防御影响（B 的无条件防御只针对黑洞/类星体）。
        self.assertEqual(result3.final_damage["B"], 2)


class SprayTests(unittest.TestCase):
    def test_spray_uses_one_to_three_water(self):
        for n in (1, 2, 3):
            engine = make_engine(("A", "B"), {"A": {"water": n}})
            engine.submit("A", "喷水", targets=["B"], params={"water": n})
            engine.submit("B", "买刀")
            result = engine.resolve_turn()
            self.assertEqual(result.final_damage["B"], n)
            self.assertEqual(result.final_segments["B"], (n,))
            self.assertEqual(engine.players["A"].get_resource("water"), 0)
            self.assertFalse(engine.players["B"].alive)

    def test_spray_validates_range_and_resource(self):
        engine = make_engine(("A", "B"), {"A": {"water": 2}})
        for invalid in (0, 4):
            with self.assertRaises(InvalidActionError):
                engine.submit("A", "喷水", targets=["B"], params={"water": invalid})
        with self.assertRaises(InvalidActionError):
            engine.submit("A", "喷水", targets=["B"], params={"water": 2, "水": 1})
        with self.assertRaises(InsufficientResourceError):
            engine.submit("A", "喷水", targets=["B"], params={"水": 3})
        self.assertEqual(
            engine.registry.resolve("喷水").metadata.skill_type, SKILL_TYPE_DAMAGE
        )

    def test_spray_targets_and_attack_vs_attack(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"A": {"water": 3}, "B": {"knives": 2}},
        )
        with self.assertRaises(InvalidTargetError):
            engine.submit("A", "喷水", targets=["A"], params={"water": 1})

        engine.submit("A", "喷水", params={"water": 3})  # 默认所有其他存活玩家
        engine.submit("B", "杀", targets=["A"], params={"knives": 2})
        engine.submit("C", "买刀")
        result = engine.resolve_turn()
        # A→B：3 > 2 溢出 1；A→C：C 有杀？C 只有买刀，无攻击段，受到 3；B→A：2 对 3 不溢出。
        self.assertEqual(result.final_damage["B"], 1)
        self.assertEqual(result.final_damage["C"], 3)
        self.assertEqual(result.final_damage["A"], 0)


class ParryTests(unittest.TestCase):
    def test_parry_requires_two_water(self):
        engine = make_engine(("A", "B"), {"A": {"water": 1}})
        with self.assertRaises(InsufficientResourceError):
            engine.submit("A", "弹反")
        self.assertEqual(
            engine.registry.resolve("弹反").metadata.skill_type, SKILL_TYPE_OTHER
        )
        with self.assertRaises(InvalidActionError):
            engine.submit("A", "弹反", use_self_damage=True)

    def test_parry_immunizes_all_damage_when_non_pierce_below_three(self):
        engine = make_engine(
            ("A", "B", "C", "D"),
            {
                "A": {"water": 2, "knife": 0},
                "B": {"knives": 2, "placed_blade": 1},
                "C": {"placed_blade": 1},
            },
            max_hp=5,
        )
        # A 弹反；B 杀 A 2 点（非穿盾 2 < 3），C 切割 A 2 点穿盾；B 的黑洞/自伤也不受影响。
        engine.players["C"].add_resource("knives", 0)
        engine.submit("A", "弹反")
        engine.submit("B", "杀", targets=["A"], params={"knives": 2})
        engine.submit("C", "切割", targets=["A"], params={"placed_blade": 1})
        engine.submit("D", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["A"], 0)
        self.assertEqual(result.hp_loss.get("A", 0), 0)
        self.assertTrue(engine.players["A"].alive)
        self.assertEqual(engine.players["A"].get_resource("water"), 0)
        self.assertTrue(
            any("免疫所有伤害" in log for log in result.logs)
        )

    def test_parry_reverses_non_pierce_when_damage_at_least_three(self):
        engine = make_engine(
            ("A", "B", "C", "D"),
            {
                "A": {"water": 2, "placed_blade": 1},
                "B": {"knives": 3},
                "C": {"knives": 2},
                "D": {"placed_blade": 1},
            },
            max_hp=5,
        )
        engine.submit("A", "弹反")
        engine.submit("B", "杀", targets=["A"], params={"knives": 3})
        engine.submit("C", "杀", targets=["A"], params={"knives": 2})
        engine.submit("D", "切割", targets=["A"], params={"placed_blade": 1})  # 2 点穿盾
        result = engine.resolve_turn()

        # B→A 的 3 点与 C→A 的 2 点非穿盾伤害合计 5 >= 3，分别反弹给 B、C；
        # D 的 2 点穿盾伤害不反转，落在 A 身上。
        self.assertEqual(result.final_damage["A"], 2)
        self.assertEqual(result.final_damage["B"], 3)
        self.assertEqual(result.final_damage["C"], 2)
        self.assertEqual(result.final_damage["D"], 0)

    def test_parry_threshold_counts_non_pierce_only_and_does_not_stack_defense(self):
        engine = make_engine(
            ("A", "B", "C", "D"),
            {
                "A": {"water": 2},
                "B": {"knives": 2},
                "C": {"knives": 1},
                "D": {"placed_blade": 2},
            },
            max_hp=5,
        )
        # 非穿盾伤害 = 2 + 1 = 3（达到 3，触发反转），穿盾 4 点不计入阈值。
        engine.submit("A", "弹反")
        engine.submit("B", "杀", targets=["A"], params={"knives": 2})
        engine.submit("C", "杀", targets=["A"], params={"knives": 1})
        engine.submit("D", "切割", targets=["A"], params={"placed_blade": 2})
        result = engine.resolve_turn()
        self.assertEqual(result.final_damage["A"], 4)
        self.assertEqual(result.final_damage["B"], 2)
        self.assertEqual(result.final_damage["C"], 1)

    def test_parry_is_not_hindered_by_self_damage(self):
        engine = make_engine(
            ("A", "B"), {"A": {"water": 2}}, max_hp=5
        )
        from clapgame import Attack, DAMAGE_SELF

        class SelfHurtSkill(BaseSkill):
            metadata = SkillMetadata(
                skill_id="self_hurt",
                name="自伤测试",
                cost=CostSpec(),
                target_rule=TargetRule(
                    min_targets=1, max_targets=1, allow_self=True
                ),
                phase=ResolutionPhase.ATTACK,
                damage_type=DAMAGE_SELF,
                skill_type=SKILL_TYPE_DAMAGE,
            )

            def generate_attacks(self, ctx, action):
                return [
                    Attack(
                        source=action.player_id,
                        targets=(action.player_id,),
                        segments=(5,),
                        skill_id=self.metadata.skill_id,
                        damage_type=DAMAGE_SELF,
                        declared_targets=action.targets,
                    )
                ]

        engine.register_skill(SelfHurtSkill())
        engine.submit("A", "弹反")
        engine.submit("B", "自伤测试", targets=["A"])
        result = engine.resolve_turn()
        self.assertEqual(result.final_damage["A"], 0)
        self.assertEqual(result.final_damage["B"], 5)
        self.assertTrue(engine.players["A"].alive)

        engine3 = make_engine(
            ("A", "B", "C"),
            {"A": {"water": 2}, "B": {"knives": 2}},
            max_hp=5,
        )
        engine3.register_skill(SelfHurtSkill())

        # 用插件让 A 在攻击生成后追加一份指向 A 的自伤（模拟外部自伤效果）。
        def add_self_harm(ctx):
            ctx.attacks.append(
                Attack(
                    source="A",
                    targets=("A",),
                    segments=(5,),
                    skill_id="external_self",
                    damage_type=DAMAGE_SELF,
                    declared_targets=("B",),
                )
            )

        engine3.on(EventPhase.ATTACKS_MODIFIED, add_self_harm)
        engine3.submit("A", "弹反")
        engine3.submit("B", "杀", targets=["A"], params={"knives": 2})
        engine3.submit("C", "买刀")
        result3 = engine3.resolve_turn()
        # 外部非穿盾伤害只有 2（< 3），若自伤 5 点被计入阈值就会错误进入 >= 3 分支。
        # 实际不触发反转，进入 < 3 分支并免疫所有伤害（含指向 A 的自伤）。
        self.assertEqual(result3.final_damage["A"], 0)
        self.assertEqual(result3.final_damage["B"], 0)
        self.assertTrue(engine3.players["A"].alive)

        # 3) 分支 >=3 时自伤不被反转回别人，也不会妨害弹反正常反转敌方伤害。
        engine4 = make_engine(
            ("A", "B"), {"A": {"water": 2}, "B": {"knives": 3}}, max_hp=5
        )

        def add_self_harm4(ctx):
            ctx.attacks.append(
                Attack(
                    source="A",
                    targets=("A",),
                    segments=(5,),
                    skill_id="external_self",
                    damage_type=DAMAGE_SELF,
                    declared_targets=("B",),
                )
            )

        engine4.on(EventPhase.ATTACKS_MODIFIED, add_self_harm4)
        engine4.submit("A", "弹反")
        engine4.submit("B", "杀", targets=["A"], params={"knives": 3})
        result4 = engine4.resolve_turn()
        self.assertEqual(result4.final_damage["B"], 3)
        self.assertEqual(result4.final_damage["A"], 5)  # 自伤保留由 A 自己承担
        self.assertEqual(result4.hp_loss["A"], 1)  # 仅 1 段自伤，生命 -1

    def test_parry_does_not_reflect_already_reflected_damage(self):
        engine = make_engine(
            ("A", "B"),
            {"A": {"water": 2}, "B": {"knives": 3}},
            max_hp=5,
        )
        # 给 A 同时附加反转状态，验证已经被反转回来的伤害不会被弹反再次弹回 A。
        def give_a_reverse(ctx):
            ctx.reversals.add("A")

        engine.on(EventPhase.ATTACKS_MODIFIED, give_a_reverse)
        # B 攻击 A 被 A 的反转弹回 B，A 不会受到指向自己的伤害，因此 A 免疫所有伤害，B 承受反弹。
        engine.submit("A", "弹反")
        engine.submit("B", "杀", targets=["A"], params={"knives": 3})
        result = engine.resolve_turn()
        self.assertEqual(result.final_damage["A"], 0)
        self.assertEqual(result.final_damage["B"], 3)

        # A 通过其他来源受到一份 origin=reflected 且 reversible=False 的伤害（>=3）：
        # 弹反不会二次反弹，该伤害仍结算。
        engine2 = make_engine(("A", "B"), {"A": {"water": 2}}, max_hp=5)

        def inject_reflected(ctx):
            from clapgame import DamagePacket, ORIGIN_REFLECTED

            ctx.packets.append(
                DamagePacket(
                    source="B",
                    target="A",
                    segments=(3,),
                    skill_id="reverse",
                    origin=ORIGIN_REFLECTED,
                    reversible=False,
                )
            )

        engine2.on(EventPhase.REVERSAL_APPLIED, inject_reflected, priority=850)
        engine2.submit("A", "弹反")
        engine2.submit("B", "买刀")
        result2 = engine2.resolve_turn()
        self.assertEqual(result2.final_damage["A"], 3)
        self.assertEqual(result2.final_damage["B"], 0)

    def test_parry_preserves_multisegment_shape_when_reflecting(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"A": {"water": 2}, "C": {"knives": 2}},
            max_hp=5,
        )
        engine.register_skill(TwoByOneSkill())
        # B 用两段 1 点（合计 2 < 3）攻击 A；再加 C 的 2 点使非穿盾总伤害达到 4（>=3）。
        engine.submit("A", "弹反")
        engine.submit("B", "二段一击", targets=["A"])
        engine.submit("C", "杀", targets=["A"], params={"knives": 2})
        result = engine.resolve_turn()
        self.assertEqual(result.final_damage["A"], 0)
        self.assertEqual(result.final_segments["B"], (1, 1))
        self.assertEqual(result.hp_loss["B"], 2)
        self.assertEqual(result.final_damage["C"], 2)

    def test_parry_groups_same_source_skill_reflections_by_aligned_segments(self):
        from clapgame import Attack, DAMAGE_NORMAL

        engine = make_engine(
            ("A", "B"),
            {"A": {"water": 2}},
            max_hp=3,
        )

        def add_b_attacks(ctx):
            ctx.attacks.extend(
                [
                    Attack(
                        source="B",
                        targets=("A",),
                        segments=(1, 1),
                        skill_id="combo",
                        damage_type=DAMAGE_NORMAL,
                        declared_targets=("A",),
                    ),
                    Attack(
                        source="B",
                        targets=("A",),
                        segments=(2,),
                        skill_id="combo",
                        damage_type=DAMAGE_NORMAL,
                        declared_targets=("A",),
                    ),
                ]
            )

        engine.on(EventPhase.ATTACKS_MODIFIED, add_b_attacks)
        engine.submit("A", "弹反")
        engine.submit("B", "买刀")
        result = engine.resolve_turn()

        # B 同一技能的两条攻击先合并为 (3, 1)，非穿盾合计 4 >= 3；
        # 弹反按同一来源同一技能反射回 B 时同样按段位对齐合并为 (1, 1)+(2,) = (3, 1)，
        # 而不是扁平化为三段 (1, 1, 2)。
        self.assertEqual(result.final_damage["A"], 0)
        self.assertEqual(result.final_segments["B"], (3, 1))
        self.assertEqual(result.final_damage["B"], 4)
        self.assertEqual(result.hp_loss["B"], 2)
        self.assertTrue(engine.players["B"].alive)

    def test_parry_is_not_griefed_by_enemy_self_damage_redirect(self):
        # 敌人 B 对 A 使用“使用自伤”并声明目标为 A：
        # 若 A 使用“反转”，B 的自伤会被转移给 A；A 使用“弹反”则不会被自伤妨害。
        engine = make_engine(("A", "B"), {"A": {"water": 2}, "B": {"knives": 1}})
        engine.submit("A", "弹反")
        engine.submit("B", "杀", targets=["A"], params={"knives": 1}, use_self_damage=True)
        result = engine.resolve_turn()
        self.assertEqual(result.final_damage["A"], 0)
        self.assertEqual(result.final_damage["B"], 1)
        self.assertTrue(engine.players["A"].alive)
        self.assertFalse(engine.players["B"].alive)

        # >= 3 分支同理：C 的 3 点普通攻击被弹反给 C，B 的自伤留在 B 自己身上。
        engine2 = make_engine(
            ("A", "B", "C"),
            {"A": {"water": 2}, "B": {"knives": 1}, "C": {"knives": 3}},
        )
        engine2.submit("A", "弹反")
        engine2.submit("B", "杀", targets=["A"], params={"knives": 1}, use_self_damage=True)
        engine2.submit("C", "杀", targets=["A"], params={"knives": 3})
        result2 = engine2.resolve_turn()
        self.assertEqual(result2.final_damage["A"], 0)
        self.assertEqual(result2.final_damage["B"], 1)
        self.assertEqual(result2.final_damage["C"], 3)
        self.assertTrue(engine2.players["A"].alive)


if __name__ == "__main__":
    unittest.main()
