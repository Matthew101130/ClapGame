"""回合推进、同时结算与死亡测试。"""

from __future__ import annotations

import unittest

from clapgame import InvalidActionError, PlayerDeadError, ResolutionError
from tests.helpers import make_engine


class TurnTests(unittest.TestCase):
    def test_turn_starts_at_zero_and_increments(self):
        engine = make_engine(("A", "B"))

        self.assertEqual(engine.turn, 0)
        engine.submit("A", "买刀")
        engine.submit("B", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.turn, 0)
        self.assertEqual(engine.turn, 1)
        self.assertEqual(engine.pending_actions, {})

    def test_all_alive_players_must_submit(self):
        engine = make_engine(("A", "B"))

        engine.submit("A", "买刀")
        with self.assertRaises(ResolutionError):
            engine.resolve_turn()

    def test_simultaneous_deaths_and_dead_actions_still_resolve(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"A": {"knives": 2}, "B": {"knives": 1}},
        )

        engine.submit("A", "杀", targets=["B"], amount=2)
        engine.submit("B", "杀", targets=["C"], amount=1)
        engine.submit("C", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(set(result.actions), {"A", "B", "C"})
        self.assertEqual(result.final_damage["A"], 0)
        self.assertEqual(result.final_damage["B"], 1)
        self.assertEqual(result.final_damage["C"], 1)
        self.assertEqual(result.deaths, ("B", "C"))
        self.assertTrue(engine.players["A"].alive)

    def test_mutual_suicide_kills_both_simultaneously(self):
        engine = make_engine(
            ("A", "B"),
            {"A": {"knives": 1}, "B": {"knives": 1}},
        )

        engine.submit("A", "自杀")
        engine.submit("B", "自杀")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage, {"A": 1, "B": 1})
        self.assertEqual(result.deaths, ("A", "B"))
        self.assertFalse(engine.players["A"].alive)
        self.assertFalse(engine.players["B"].alive)

    def test_dead_player_cannot_submit_next_turn(self):
        engine = make_engine(
            ("A", "B", "C"),
            {
                "A": {"knives": 2},
                "B": {"knives": 1},
                "C": {"knives": 1},
            },
        )

        engine.submit("A", "杀", targets=["B"], amount=2)
        engine.submit("B", "杀", targets=["C"], amount=1)
        engine.submit("C", "杀", targets=["A"], amount=1)
        engine.resolve_turn()

        self.assertFalse(engine.players["B"].alive)
        self.assertTrue(engine.players["A"].alive)
        self.assertTrue(engine.players["C"].alive)

        with self.assertRaises(PlayerDeadError):
            engine.submit("B", "买刀")

        engine.submit("A", "充电")
        engine.submit("C", "充电")
        result = engine.resolve_turn()

        self.assertEqual(result.turn, 1)
        self.assertEqual(set(result.actions), {"A", "C"})

    def test_dead_player_excluded_from_default_targets(self):
        engine = make_engine(("A", "B", "C"), {"A": {"knives": 3}})

        engine.submit("A", "杀", targets=["B"], amount=2)
        engine.submit("B", "买刀")
        engine.submit("C", "买刀")
        engine.resolve_turn()

        self.assertFalse(engine.players["B"].alive)
        self.assertEqual(engine.players["A"].knives, 1)

        engine.submit("A", "杀", amount=1)
        engine.submit("C", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.actions["A"].targets, ("C",))
        self.assertEqual(result.final_damage["C"], 1)
        self.assertFalse(engine.players["C"].alive)
        self.assertTrue(engine.players["A"].alive)

    def test_health_loss_is_one_per_damaged_turn(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"B": {"knives": 2}, "C": {"knives": 1}},
            max_hp=2,
        )

        engine.submit("A", "充电")
        engine.submit("B", "杀", targets=["A"], amount=2)
        engine.submit("C", "杀", targets=["A"], amount=1)
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["A"], 3)
        self.assertEqual(result.hp_loss, {"A": 1})
        self.assertEqual(engine.players["A"].hp, 1)
        self.assertTrue(engine.players["A"].alive)

    def test_no_alive_players_cannot_resolve_next_turn(self):
        engine = make_engine(
            ("A", "B"),
            {"A": {"knives": 1}, "B": {"knives": 1}},
        )

        engine.submit("A", "自杀")
        engine.submit("B", "自杀")
        engine.resolve_turn()

        self.assertEqual(engine.alive_player_ids, [])
        with self.assertRaises(ResolutionError):
            engine.resolve_turn()

    def test_cancel_action_allows_resubmit(self):
        engine = make_engine(("A", "B"))

        engine.submit("A", "买刀")
        canceled = engine.cancel_action("A")

        self.assertEqual(canceled.skill_id, "buy_knife")
        self.assertEqual(engine.pending_actions, {})

        engine.submit("A", "充电")
        engine.submit("B", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.actions["A"].skill_id, "charge")
        self.assertEqual(engine.players["A"].electricity, 1)
        self.assertEqual(engine.players["A"].knives, 0)

    def test_cancel_action_requires_pending_action(self):
        engine = make_engine(("A", "B"))

        with self.assertRaises(InvalidActionError):
            engine.cancel_action("A")

    def test_single_remaining_player_wins(self):
        engine = make_engine(("A", "B"), {"A": {"knives": 1}})

        engine.submit("A", "杀", targets=["B"], amount=1)
        engine.submit("B", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.winner, "A")
        self.assertEqual(engine.winner, "A")
        self.assertTrue(engine.game_over)
        self.assertTrue(engine.players["A"].alive)
        self.assertFalse(engine.players["B"].alive)
        self.assertTrue(any("获胜" in log for log in result.logs))

        with self.assertRaises(InvalidActionError):
            engine.submit("A", "买刀")
        with self.assertRaises(ResolutionError):
            engine.resolve_turn()

    def test_no_survivors_has_no_winner(self):
        engine = make_engine(
            ("A", "B"),
            {"A": {"knives": 1}, "B": {"knives": 1}},
        )

        engine.submit("A", "自杀")
        engine.submit("B", "自杀")
        result = engine.resolve_turn()

        self.assertIsNone(result.winner)
        self.assertIsNone(engine.winner)
        self.assertTrue(engine.game_over)

    def test_history_and_last_result(self):
        engine = make_engine(("A", "B"))

        engine.submit("A", "买刀")
        engine.submit("B", "充电")
        result = engine.resolve_turn()

        self.assertEqual(engine.history, (result,))
        self.assertIs(engine.last_result, result)


if __name__ == "__main__":
    unittest.main()
