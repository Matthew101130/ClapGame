"""攻击对攻击、攻击对防御与逐段结算测试。"""

from __future__ import annotations

import unittest

from tests.helpers import (
    OneByThreeSkill,
    OneByTwoSkill,
    TwoByOneSkill,
    make_engine,
)


class DamageResolutionTests(unittest.TestCase):
    def test_three_way_attack_example_nobody_dies(self):
        engine = make_engine(
            ("A", "B", "C"),
            {
                "A": {"knives": 2},
                "B": {"knives": 2},
                "C": {"knives": 2},
            },
        )

        engine.submit("A", "杀", targets=["C"], amount=2)
        engine.submit("B", "杀", targets=["C"], amount=2)
        engine.submit("C", "杀", targets=["A"], amount=2)
        result = engine.resolve_turn()

        self.assertEqual(result.packets, ())
        self.assertEqual(result.final_damage, {"A": 0, "B": 0, "C": 0})
        for player in engine.players.values():
            self.assertTrue(player.alive)

    def test_attack_vs_defense_sum_example_c_dies(self):
        engine = make_engine(
            ("A", "B", "C"),
            {
                "A": {"knives": 2},
                "B": {"knives": 2},
                "C": {"electricity": 1},
            },
        )

        engine.submit("A", "杀", targets=["C"], amount=2)
        engine.submit("B", "杀", targets=["C"], amount=2)
        engine.submit("C", "防御", amount=1)
        result = engine.resolve_turn()

        self.assertEqual([packet.amount for packet in result.packets], [2, 2])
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

        engine.submit("A", "杀", targets=["C"], amount=2)
        engine.submit("B", "杀", targets=["C"], amount=2)
        engine.submit("C", "防御", amount=2)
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

        self.assertEqual(result.final_damage["A"], 2)
        self.assertEqual(result.final_damage["B"], 0)
        self.assertFalse(engine.players["A"].alive)
        self.assertTrue(engine.players["B"].alive)

        packets_for_a = [p for p in result.packets if p.target == "A"]
        self.assertEqual(len(packets_for_a), 1)
        self.assertEqual(packets_for_a[0].segments, (1, 1))
        self.assertEqual(packets_for_a[0].amount, 2)

    def test_incoming_segment_overflows_each_defense_segment(self):
        engine = make_engine(("A", "B"))
        engine.register_skill(OneByThreeSkill())
        engine.register_skill(TwoByOneSkill())

        engine.submit("A", "one_by_three", targets=["B"])
        engine.submit("B", "two_by_one", targets=["A"])
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["A"], 0)
        self.assertEqual(result.final_damage["B"], 4)
        self.assertTrue(engine.players["A"].alive)
        self.assertFalse(engine.players["B"].alive)

    def test_attack_overflow_when_incoming_exceeds_defender_attack(self):
        engine = make_engine(
            ("A", "B"),
            {"A": {"knives": 3}, "B": {"knives": 2}},
        )

        engine.submit("A", "杀", targets=["B"], amount=3)
        engine.submit("B", "杀", targets=["A"], amount=2)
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

        engine.submit("B", "杀", targets=["C"], amount=2)
        engine.submit("C", "杀", targets=["A"], amount=2)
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

        engine.submit("A", "杀", targets=["B", "C"], amount=3)
        engine.submit("B", "杀", targets=["A"], amount=4)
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

        engine.submit("A", "杀", targets=["B"], amount=1, use_self_damage=True)
        engine.submit("B", "杀", targets=["A"], amount=1)
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["A"], 2)
        self.assertEqual(result.final_damage["B"], 0)
        self.assertEqual(
            len([p for p in result.packets if p.target == "A"]),
            2,
        )
        self.assertFalse(engine.players["A"].alive)
        self.assertTrue(engine.players["B"].alive)


if __name__ == "__main__":
    unittest.main()
