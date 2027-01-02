"""攻击对攻击、攻击对防御与逐段结算测试。"""

from __future__ import annotations

import unittest

from clapgame import (
    DAMAGE_NORMAL,
    Attack,
    BaseSkill,
    CostSpec,
    EventPhase,
    ResolutionPhase,
    SkillMetadata,
    TargetRule,
    apply_damage_bonus,
    validate_packets,
)
from tests.helpers import (
    OneByThreeSkill,
    OneByTwoSkill,
    TwoByTwoSkill,
    TwoByOneSkill,
    make_engine,
)


class OneByOneThreeSkill(BaseSkill):
    """生成 3 段、每段 1 点的普通攻击。"""

    metadata = SkillMetadata(
        skill_id="one_by_one_three",
        name="三段一击",
        description="生成 3 段、每段 1 点的攻击。",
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
                segments=(1, 1, 1),
                skill_id=self.metadata.skill_id,
                damage_type=self.metadata.damage_type,
                declared_targets=action.targets,
            )
        ]


class TwoFormationSkill(BaseSkill):
    """一次技能生成两条攻击：(2,) 与 (1, 2)。"""

    metadata = SkillMetadata(
        skill_id="two_formation",
        name="双阵",
        description="生成 (2,) 与 (1, 2) 两条普通攻击。",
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
            ),
            Attack(
                source=action.player_id,
                targets=action.targets,
                segments=(1, 2),
                skill_id=self.metadata.skill_id,
                damage_type=self.metadata.damage_type,
                declared_targets=action.targets,
            ),
        ]


class DamageResolutionTests(unittest.TestCase):
    def test_three_way_attack_example_c_dies(self):
        engine = make_engine(
            ("A", "B", "C"),
            {
                "A": {"knives": 2},
                "B": {"knives": 2},
                "C": {"knives": 2},
            },
        )

        engine.submit("A", "杀", targets=["C"], params={"knives": 2})
        engine.submit("B", "杀", targets=["C"], params={"knives": 2})
        engine.submit("C", "杀", targets=["A"], params={"knives": 2})
        result = engine.resolve_turn()

        # A、B 的单段攻击先合并为对 C 的 (4,)，再对 C 的 (2,) 防守段相减，
        # 溢出 (2,)：C 死亡；C 对 A 的单段攻击 (2,) 对 A 的防守段 (2,) 抵消。
        self.assertEqual(result.final_damage, {"A": 0, "B": 0, "C": 2})
        self.assertTrue(engine.players["A"].alive)
        self.assertTrue(engine.players["B"].alive)
        self.assertFalse(engine.players["C"].alive)
        self.assertEqual(len(result.packets), 1)
        self.assertEqual(result.packets[0].target, "C")
        self.assertEqual(result.packets[0].segments, (2,))

    def test_attack_vs_defense_sum_example_c_dies(self):
        engine = make_engine(
            ("A", "B", "C"),
            {
                "A": {"knives": 2},
                "B": {"knives": 2},
                "C": {"electricity": 1},
            },
        )

        engine.submit("A", "杀", targets=["C"], params={"knives": 2})
        engine.submit("B", "杀", targets=["C"], params={"knives": 2})
        engine.submit("C", "防御", params={"electricity": 1})
        result = engine.resolve_turn()

        # A、B 的单段攻击合并为对 C 的 (4,)，一个普通伤害包。
        self.assertEqual([packet.amount for packet in result.packets], [4])
        self.assertEqual(result.packets[0].segments, (4,))
        self.assertEqual(result.final_damage["C"], 1)
        self.assertFalse(engine.players["C"].alive)

    def test_defense_fully_blocks_sum(self):
        engine = make_engine(
            ("A", "B", "C"),
            {
                "A": {"knives": 2},
                "B": {"knives": 2},
                "C": {"electricity": 2},
            },
        )

        engine.submit("A", "杀", targets=["C"], params={"knives": 2})
        engine.submit("B", "杀", targets=["C"], params={"knives": 2})
        engine.submit("C", "防御", params={"electricity": 2})
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["C"], 0)
        self.assertTrue(engine.players["C"].alive)

    def test_multi_segment_attack_is_resolved_per_segment(self):
        engine = make_engine(("A", "B"))
        engine.register_skill(TwoByOneSkill())
        engine.register_skill(OneByTwoSkill())

        engine.submit("A", "two_by_one", targets=["B"])
        engine.submit("B", "one_by_two", targets=["A"])
        result = engine.resolve_turn()

        # 逐段按段位对齐：A 的 (1, 1) 对 B 的 (2,)：第一段被抵消，第二段溢出 1；
        # B 的 (2,) 对 A 的 (1, 1)：第一段溢出 1。
        self.assertEqual(result.final_damage["A"], 1)
        self.assertEqual(result.final_damage["B"], 1)
        self.assertFalse(engine.players["A"].alive)
        self.assertFalse(engine.players["B"].alive)

        packets_for_a = [p for p in result.packets if p.target == "A"]
        self.assertEqual(len(packets_for_a), 1)
        self.assertEqual(packets_for_a[0].segments, (1,))
        self.assertEqual(packets_for_a[0].amount, 1)

    def test_incoming_segments_align_with_defense_positions(self):
        engine = make_engine(("A", "B"))
        engine.register_skill(OneByThreeSkill())
        engine.register_skill(TwoByOneSkill())

        engine.submit("A", "one_by_three", targets=["B"])
        engine.submit("B", "two_by_one", targets=["A"])
        result = engine.resolve_turn()

        # B 的 (1, 1) 来袭段对 A 的 (3,) 防守段：第一段抵消，第二段溢出 1。
        # A 的 (3,) 来袭段对 B 的 (1, 1) 防守段：第一段溢出 2。
        self.assertEqual(result.final_damage["A"], 1)
        self.assertEqual(result.final_damage["B"], 2)
        self.assertFalse(engine.players["A"].alive)
        self.assertFalse(engine.players["B"].alive)

    def test_attack_overflow_when_incoming_exceeds_defender_attack(self):
        engine = make_engine(
            ("A", "B"),
            {"A": {"knives": 3}, "B": {"knives": 2}},
        )

        engine.submit("A", "杀", targets=["B"], params={"knives": 3})
        engine.submit("B", "杀", targets=["A"], params={"knives": 2})
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["A"], 0)
        self.assertEqual(result.final_damage["B"], 1)
        self.assertTrue(engine.players["A"].alive)
        self.assertFalse(engine.players["B"].alive)

    def test_defender_attack_counts_even_when_targeting_another_player(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"B": {"knives": 2}, "C": {"knives": 2}},
        )

        engine.submit("B", "杀", targets=["C"], params={"knives": 2})
        engine.submit("C", "杀", targets=["A"], params={"knives": 2})
        engine.submit("A", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["A"], 2)
        self.assertEqual(result.final_damage["B"], 0)
        self.assertEqual(result.final_damage["C"], 0)
        self.assertFalse(engine.players["A"].alive)
        self.assertTrue(engine.players["B"].alive)
        self.assertTrue(engine.players["C"].alive)

    def test_multi_target_attack_segments_counted_once(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"A": {"knives": 3}, "B": {"knives": 4}},
        )

        engine.submit("A", "杀", targets=["B", "C"], params={"knives": 3})
        engine.submit("B", "杀", targets=["A"], params={"knives": 4})
        engine.submit("C", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["A"], 1)
        self.assertEqual(result.final_damage["B"], 0)
        self.assertEqual(result.final_damage["C"], 3)
        self.assertFalse(engine.players["A"].alive)
        self.assertTrue(engine.players["B"].alive)
        self.assertFalse(engine.players["C"].alive)

    def test_self_attack_does_not_participate_in_attack_vs_attack(self):
        engine = make_engine(
            ("A", "B"),
            {"A": {"knives": 1}, "B": {"knives": 1}},
        )

        engine.submit("A", "杀", targets=["B"], params={"knives": 1}, use_self_damage=True)
        engine.submit("B", "杀", targets=["A"], params={"knives": 1})
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["A"], 2)
        self.assertEqual(result.final_damage["B"], 0)
        self.assertEqual(
            len([p for p in result.packets if p.target == "A"]),
            2,
        )
        self.assertFalse(engine.players["A"].alive)
        self.assertTrue(engine.players["B"].alive)

    def test_multi_segment_attacks_merge_by_position(self):
        engine = make_engine(("A", "B", "C"))
        engine.register_skill(OneByOneThreeSkill())
        engine.register_skill(TwoByTwoSkill())

        engine.submit("A", "one_by_one_three", targets=["C"])
        engine.submit("B", "two_by_two", targets=["C"])
        engine.submit("C", "买刀")
        result = engine.resolve_turn()

        c_packets = [p for p in result.packets if p.target == "C"]
        self.assertEqual(len(c_packets), 1)
        self.assertEqual(c_packets[0].segments, (3, 3, 1))
        self.assertEqual(len(c_packets[0].parts), 2)
        self.assertEqual(
            {part.source: part.segments for part in c_packets[0].parts},
            {"A": (1, 1, 1), "B": (2, 2, 0)},
        )
        self.assertEqual(result.final_segments["C"], (3, 3, 1))

    def test_damage_bonus_filters_individual_segments_and_skips_empty_parts(self):
        engine = make_engine(("A", "B", "C"), max_hp=5)
        engine.register_skill(OneByOneThreeSkill())
        engine.register_skill(TwoByTwoSkill())

        def boost(ctx):
            changed = apply_damage_bonus(
                ctx, 3,
                condition=lambda packet, part, index: (
                    packet.target == "C" and part.source == "B" and index > 0
                ),
            )
            self.assertEqual(len(changed), 1)
            validate_packets(ctx.packets, ctx.players)

        engine.on(EventPhase.ATTACK_VS_ATTACK_RESOLVED, boost)
        engine.submit("A", "one_by_one_three", targets=["C"])
        engine.submit("B", "two_by_two", targets=["C"])
        engine.submit("C", "买刀")
        result = engine.resolve_turn()

        # B 只有两段。第二段获得加成，第三段补齐的 0 不能变成伤害。
        self.assertEqual(result.final_segments["C"], (3, 6, 1))
        self.assertEqual(
            {part.source: part.segments for part in result.packets[0].parts},
            {"A": (1, 1, 1), "B": (2, 5, 0)},
        )

    def test_two_two_segment_attacks_merge_per_position(self):
        engine = make_engine(("A", "B", "C"))
        engine.register_skill(TwoByOneSkill())

        engine.submit("A", "two_by_one", targets=["C"])
        engine.submit("B", "two_by_one", targets=["C"])
        engine.submit("C", "买刀")
        result = engine.resolve_turn()

        c_packets = [p for p in result.packets if p.target == "C"]
        self.assertEqual(len(c_packets), 1)
        self.assertEqual(c_packets[0].segments, (2, 2))
        self.assertEqual(
            {part.source: part.segments for part in c_packets[0].parts},
            {"A": (1, 1), "B": (1, 1)},
        )
        self.assertEqual(result.final_segments["C"], (2, 2))
        self.assertEqual(result.final_damage["C"], 4)

    def test_defender_combines_all_normal_attacks_and_aligns_by_position(self):
        engine = make_engine(("A", "B", "C"), max_hp=5)
        engine.register_skill(OneByOneThreeSkill())
        engine.register_skill(TwoByTwoSkill())
        engine.register_skill(TwoFormationSkill())

        engine.submit("A", "one_by_one_three", targets=["C"])
        engine.submit("B", "two_by_two", targets=["C"])
        engine.submit("C", "two_formation", targets=["A"])
        result = engine.resolve_turn()

        # 来袭 (3, 3, 1) 对防守 (2,)+(1, 2) 合并后的 (3, 2)：
        # 溢出 (0, 1, 1)，去掉空段后为 (1, 1)。
        c_packets = [p for p in result.packets if p.target == "C"]
        self.assertEqual(len(c_packets), 1)
        self.assertEqual(c_packets[0].segments, (1, 1))
        self.assertEqual(result.final_segments["C"], (1, 1))
        self.assertEqual(result.final_damage["C"], 2)
        # C 的攻击合并为 (3, 2)；A 的防守段为 (1, 1, 1)：
        # (3-1, 2-1, 0-1) -> (2, 1)。
        self.assertEqual(result.final_segments["A"], (2, 1))
        self.assertEqual(result.final_damage["A"], 3)

    def test_self_targeted_normal_attack_is_an_ordinary_attack(self):
        engine = make_engine(("A", "B"), {"B": {"knives": 1}}, max_hp=2)

        def add_self_targeted_attack(ctx):
            ctx.attacks.append(
                Attack(
                    source="A",
                    targets=("A",),
                    segments=(2,),
                    skill_id="self_targeted_normal",
                    damage_type=DAMAGE_NORMAL,
                    declared_targets=("A",),
                )
            )

        engine.on(EventPhase.ATTACKS_MODIFIED, add_self_targeted_attack)
        engine.submit("A", "买刀")
        engine.submit("B", "杀", targets=["A"], params={"knives": 1})
        result = engine.resolve_turn()

        # 普通攻击指向自己时同时计入自己的防守序列 (2,) 与来袭序列；
        # 与 B→A 的 (1,) 合并为 (3,)，按段位对防守 (2,) 相减，溢出 (1,)。
        # 若把它误当成 use_self_damage 产生的自伤包，段数和伤害都会不同。
        a_packets = [packet for packet in result.packets if packet.target == "A"]
        self.assertEqual(len(a_packets), 1)
        self.assertEqual(a_packets[0].segments, (1,))
        self.assertEqual(result.final_segments["A"], (1,))
        self.assertEqual(result.final_damage["A"], 1)
        self.assertEqual(result.hp_loss["A"], 1)
        self.assertTrue(engine.players["A"].alive)
        self.assertEqual(result.final_damage["B"], 0)


if __name__ == "__main__":
    unittest.main()
