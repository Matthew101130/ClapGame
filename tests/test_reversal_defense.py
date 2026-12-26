"""反转与防御的交互测试。"""

from __future__ import annotations

import unittest

from clapgame import ORIGIN_REFLECTED, ORIGIN_SELF, ORIGIN_SUICIDE_REDIRECT
from tests.helpers import (
    DefendStrikeSkill,
    ReverseDefendSkill,
    ReverseStrikeSkill,
    make_engine,
)


class ReversalDefenseTests(unittest.TestCase):
    def test_reverse_only_affects_targeted_part(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"A": {"knives": 2}, "C": {"electricity": 1}},
        )

        engine.submit("A", "杀", targets=["B", "C"], amount=2)
        engine.submit("B", "充电")
        engine.submit("C", "反转")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage, {"A": 2, "B": 2, "C": 0})
        self.assertFalse(engine.players["A"].alive)
        self.assertFalse(engine.players["B"].alive)
        self.assertTrue(engine.players["C"].alive)

        reflected = [p for p in result.packets if p.origin == ORIGIN_REFLECTED]
        self.assertEqual(len(reflected), 1)
        self.assertEqual(reflected[0].source, "C")
        self.assertEqual(reflected[0].target, "A")
        self.assertEqual(reflected[0].amount, 2)

    def test_multiple_reversals_of_same_skill_resolve_once(self):
        engine = make_engine(
            ("A", "B", "C"),
            {
                "A": {"knives": 1},
                "B": {"electricity": 1},
                "C": {"electricity": 1},
            },
        )

        engine.submit("A", "杀", targets=["B", "C"], amount=1)
        engine.submit("B", "反转")
        engine.submit("C", "反转")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage, {"A": 1, "B": 0, "C": 0})
        self.assertFalse(engine.players["A"].alive)
        self.assertTrue(engine.players["B"].alive)
        self.assertTrue(engine.players["C"].alive)

        self.assertEqual(len(result.packets), 1)
        packet = result.packets[0]
        self.assertEqual(packet.target, "A")
        self.assertEqual(packet.origin, ORIGIN_REFLECTED)
        self.assertEqual(packet.amount, 1)
        self.assertFalse(packet.reversible)

    def test_reverse_is_not_consumed_by_multiple_attackers(self):
        engine = make_engine(
            ("A", "B", "C"),
            {
                "A": {"knives": 1},
                "B": {"electricity": 1},
                "C": {"knives": 1},
            },
        )

        engine.submit("A", "杀", targets=["B"], amount=1)
        engine.submit("B", "反转")
        engine.submit("C", "杀", targets=["B"], amount=1)
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage, {"A": 1, "B": 0, "C": 1})
        self.assertTrue(engine.players["B"].alive)
        self.assertFalse(engine.players["A"].alive)
        self.assertFalse(engine.players["C"].alive)

    def test_reflected_damage_is_not_reversed_again(self):
        engine = make_engine(("A", "B"), {"A": {"electricity": 1}})
        engine.register_skill(ReverseStrikeSkill())

        engine.submit("A", "反转")
        engine.submit("B", "reverse_strike", targets=["A"])
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage, {"A": 0, "B": 1})
        self.assertTrue(engine.players["A"].alive)
        self.assertFalse(engine.players["B"].alive)

        packet = result.packets[0]
        self.assertEqual(packet.source, "A")
        self.assertEqual(packet.target, "B")
        self.assertEqual(packet.origin, ORIGIN_REFLECTED)
        self.assertFalse(packet.reversible)

    def test_reversal_happens_before_defense(self):
        engine = make_engine(("A", "B", "C"), {"A": {"knives": 2}})
        engine.register_skill(ReverseDefendSkill())

        engine.submit("A", "杀", targets=["C"], amount=2)
        engine.submit("B", "充电")
        engine.submit("C", "reverse_defend")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["A"], 2)
        self.assertEqual(result.final_damage["C"], 0)
        self.assertFalse(engine.players["A"].alive)
        self.assertTrue(engine.players["C"].alive)

        packet = result.packets[0]
        self.assertEqual(packet.target, "A")
        self.assertEqual(packet.origin, ORIGIN_REFLECTED)

    def test_reflected_damage_can_be_defended_by_attacker(self):
        engine = make_engine(("A", "B", "C"), {"C": {"electricity": 1}})
        engine.register_skill(DefendStrikeSkill())

        engine.submit("A", "defend_strike", targets=["C"])
        engine.submit("B", "充电")
        engine.submit("C", "反转")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["A"], 0)
        self.assertEqual(result.final_damage["C"], 0)
        self.assertTrue(engine.players["A"].alive)
        self.assertTrue(engine.players["C"].alive)

    def test_self_harm_is_redirected_to_reverse_target(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"A": {"knives": 1}, "B": {"electricity": 1}},
        )

        engine.submit("A", "杀", targets=["B"], amount=1, use_self_damage=True)
        engine.submit("B", "反转")
        engine.submit("C", "充电")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["A"], 0)
        self.assertEqual(result.final_damage["B"], 1)
        self.assertEqual(result.final_damage["C"], 0)
        self.assertTrue(engine.players["A"].alive)
        self.assertFalse(engine.players["B"].alive)

        packet = result.packets[0]
        self.assertEqual(packet.target, "B")
        self.assertEqual(packet.origin, ORIGIN_SUICIDE_REDIRECT)
        self.assertFalse(packet.reversible)

    def test_self_harm_with_multiple_reverse_targets_only_first(self):
        engine = make_engine(
            ("A", "B", "C"),
            {
                "A": {"knives": 1},
                "B": {"electricity": 1},
                "C": {"electricity": 1},
            },
        )

        engine.submit("A", "杀", targets=["B", "C"], amount=1, use_self_damage=True)
        engine.submit("B", "反转")
        engine.submit("C", "反转")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage, {"A": 0, "B": 1, "C": 0})
        self.assertTrue(engine.players["A"].alive)
        self.assertFalse(engine.players["B"].alive)
        self.assertTrue(engine.players["C"].alive)

        self.assertEqual(len(result.packets), 1)
        self.assertEqual(result.packets[0].target, "B")

    def test_self_harm_without_reverse_target_stays_on_self(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"A": {"knives": 1}, "C": {"electricity": 1}},
        )

        engine.submit("A", "杀", targets=["B"], amount=1, use_self_damage=True)
        engine.submit("B", "充电")
        engine.submit("C", "反转")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["A"], 1)
        self.assertEqual(result.final_damage["B"], 0)
        self.assertEqual(result.final_damage["C"], 0)
        self.assertFalse(engine.players["A"].alive)

        packet = result.packets[0]
        self.assertEqual(packet.target, "A")
        self.assertEqual(packet.origin, ORIGIN_SELF)

    def test_reversal_expires_after_turn(self):
        engine = make_engine(
            ("A", "B"),
            {"A": {"knives": 1}, "B": {"electricity": 1}},
        )

        engine.submit("A", "买刀")
        engine.submit("B", "反转")
        engine.resolve_turn()

        self.assertEqual(engine.players["A"].knives, 2)

        engine.submit("A", "杀", targets=["B"], amount=2)
        engine.submit("B", "充电")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["A"], 0)
        self.assertEqual(result.final_damage["B"], 2)
        self.assertTrue(engine.players["A"].alive)
        self.assertFalse(engine.players["B"].alive)

    def test_defense_expires_after_turn(self):
        engine = make_engine(("A", "B"), {"A": {"knives": 1}})

        engine.submit("A", "买刀")
        engine.submit("B", "防御", amount=0)
        engine.resolve_turn()

        self.assertEqual(engine.players["A"].knives, 2)

        engine.submit("A", "杀", targets=["B"], amount=2)
        engine.submit("B", "充电")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["B"], 2)
        self.assertFalse(engine.players["B"].alive)


if __name__ == "__main__":
    unittest.main()
