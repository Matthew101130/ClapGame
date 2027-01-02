"""回合推进、同时结算与死亡测试。"""

from __future__ import annotations

import unittest

from clapgame import InvalidActionError, PlayerDeadError, ResolutionError
from tests.helpers import (
    BloodRiteSkill,
    MaxHpBoostPlugin,
    SkillPlugin,
    ThreeByTwoSkill,
    TwoByOneSkill,
    TwoByTwoSkill,
    make_engine,
)


class TurnTests(unittest.TestCase):
    def test_turn_zero_special_time_state_and_first_action_turn_is_one(self):
        engine = make_engine(("A", "B"))

        self.assertEqual(engine.turn, 0)
        self.assertTrue(engine.is_special_time_state)
        # 第 0 回合是特殊时间状态，不能结算。
        with self.assertRaises(ResolutionError):
            engine.resolve_turn()

        engine.submit("A", "买刀")
        self.assertEqual(engine.turn, 1)
        self.assertFalse(engine.is_special_time_state)
        engine.submit("B", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.turn, 1)
        self.assertEqual(engine.turn, 2)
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

        engine.submit("A", "杀", targets=["B"], params={"knives": 2})
        engine.submit("B", "杀", targets=["C"], params={"knives": 1})
        engine.submit("C", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(set(result.actions), {"A", "B", "C"})
        self.assertEqual(result.final_damage["A"], 0)
        self.assertEqual(result.final_damage["B"], 1)
        self.assertEqual(result.final_damage["C"], 1)
        self.assertEqual(result.deaths, ("B", "C"))
        self.assertTrue(engine.players["A"].alive)

    def test_mutual_self_damage_kills_both_simultaneously(self):
        engine = make_engine(
            ("A", "B"),
            {"A": {"knives": 1}, "B": {"knives": 1}},
        )

        engine.submit("A", "杀", targets=["B"], params={"knives": 1}, use_self_damage=True)
        engine.submit("B", "杀", targets=["A"], params={"knives": 1}, use_self_damage=True)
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

        engine.submit("A", "杀", targets=["B"], params={"knives": 2})
        engine.submit("B", "杀", targets=["C"], params={"knives": 1})
        engine.submit("C", "杀", targets=["A"], params={"knives": 1})
        engine.resolve_turn()

        self.assertFalse(engine.players["B"].alive)
        self.assertTrue(engine.players["A"].alive)
        self.assertTrue(engine.players["C"].alive)

        with self.assertRaises(PlayerDeadError):
            engine.submit("B", "买刀")

        engine.submit("A", "充电")
        engine.submit("C", "充电")
        result = engine.resolve_turn()

        self.assertEqual(result.turn, 2)
        self.assertEqual(set(result.actions), {"A", "C"})

    def test_dead_player_excluded_from_default_targets(self):
        engine = make_engine(("A", "B", "C"), {"A": {"knives": 3}})

        engine.submit("A", "杀", targets=["B"], params={"knives": 2})
        engine.submit("B", "买刀")
        engine.submit("C", "买刀")
        engine.resolve_turn()

        self.assertFalse(engine.players["B"].alive)
        self.assertEqual(engine.players["A"].knives, 1)

        engine.submit("A", "杀", params={"knives": 1})
        engine.submit("C", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.actions["A"].targets, ("C",))
        self.assertEqual(result.final_damage["C"], 1)
        self.assertFalse(engine.players["C"].alive)
        self.assertTrue(engine.players["A"].alive)

    def test_each_damage_segment_causes_one_hp_loss(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"B": {"knives": 2}, "C": {"knives": 1}},
            max_hp=2,
        )

        engine.submit("A", "充电")
        engine.submit("B", "杀", targets=["A"], params={"knives": 2})
        engine.submit("C", "杀", targets=["A"], params={"knives": 1})
        result = engine.resolve_turn()

        # B、C 各自的单段攻击合并为 1 段：2 + 1 = 3。
        self.assertEqual(result.final_segments["A"], (3,))
        self.assertEqual(result.final_damage["A"], 3)
        self.assertEqual(result.hp_loss, {"A": 1})
        self.assertEqual(engine.players["A"].hp, 1)
        self.assertTrue(engine.players["A"].alive)

    def test_plugin_multi_segment_attack_kills_player_with_bonus_max_hp(self):
        engine = make_engine(("A", "B"), {"B": {"knives": 1}})
        engine.register_plugin(SkillPlugin(TwoByTwoSkill()))
        engine.register_plugin(MaxHpBoostPlugin("B", 1))

        self.assertEqual(engine.players["B"].max_hp, 2)
        self.assertEqual(engine.players["B"].hp, 2)

        engine.submit("A", "two_by_two", targets=["B"])
        engine.submit("B", "杀", targets=["A"], params={"knives": 1})
        result = engine.resolve_turn()

        # A 的 (2, 2) 与 B 的防守段 (1,) 按段位对齐相减：溢出 (1, 2)。
        b_packets = [packet for packet in result.packets if packet.target == "B"]
        self.assertEqual(len(b_packets), 1)
        self.assertEqual(b_packets[0].segments, (1, 2))
        self.assertEqual(result.final_segments["B"], (1, 2))
        self.assertEqual(result.final_damage["B"], 3)
        self.assertEqual(result.hp_loss["B"], 2)
        self.assertEqual(engine.players["B"].hp, 0)
        self.assertFalse(engine.players["B"].alive)
        self.assertEqual(result.hp_loss.get("A", 0), 0)
        self.assertTrue(engine.players["A"].alive)
        self.assertEqual(result.winner, "A")

    def test_single_segment_high_damage_causes_only_one_hp_loss(self):
        engine = make_engine(
            ("A", "B"),
            {"A": {"knives": 3}},
            max_hp=3,
        )

        engine.submit("A", "杀", targets=["B"], params={"knives": 3})
        engine.submit("B", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.final_segments["B"], (3,))
        self.assertEqual(result.final_damage["B"], 3)
        self.assertEqual(result.hp_loss, {"B": 1})
        self.assertEqual(engine.players["B"].hp, 2)
        self.assertTrue(engine.players["B"].alive)

    def test_defense_reduces_segments_in_order(self):
        engine = make_engine(
            ("A", "B"),
            {"B": {"electricity": 1}},
            max_hp=2,
        )
        engine.register_skill(TwoByTwoSkill())

        engine.submit("A", "two_by_two", targets=["B"])
        engine.submit("B", "防御", params={"electricity": 1})  # 1 + 2 = 3 点防御系数
        result = engine.resolve_turn()

        # 伤害段 (2, 2)：第一段被完全抵消，第二段剩 1 点，仍算 1 段。
        self.assertEqual(result.final_segments["B"], (1,))
        self.assertEqual(result.final_damage["B"], 1)
        self.assertEqual(result.hp_loss, {"B": 1})
        self.assertEqual(engine.players["B"].hp, 1)
        self.assertTrue(engine.players["B"].alive)

    def test_multi_segment_attack_vs_defense_reduces_segments_in_order(self):
        engine = make_engine(
            ("A", "B"),
            {"B": {"electricity": 1}},
            max_hp=3,
        )
        engine.register_skill(ThreeByTwoSkill())

        engine.submit("A", "three_by_two", targets=["B"])
        engine.submit("B", "防御", params={"electricity": 1})  # 3 点防御系数
        result = engine.resolve_turn()

        # 伤害段 (2, 2, 2)：第一段被完全抵消；第二段被抵扣 1 点剩 1；
        # 第三段没有防御，保留 2。最终伤害段为 (1, 2)。
        self.assertEqual(result.final_segments["B"], (1, 2))
        self.assertEqual(result.final_damage["B"], 3)
        self.assertEqual(result.hp_loss, {"B": 2})
        self.assertEqual(engine.players["B"].hp, 1)
        self.assertTrue(engine.players["B"].alive)

    def test_defense_can_fully_cancel_all_segments(self):
        engine = make_engine(
            ("A", "B"),
            {"B": {"electricity": 1}},
            max_hp=2,
        )
        engine.register_skill(TwoByOneSkill())

        engine.submit("A", "two_by_one", targets=["B"])
        engine.submit("B", "防御", params={"electricity": 1})  # 3 点防御系数抵消 2 段各 1 点
        result = engine.resolve_turn()

        self.assertEqual(result.final_segments["B"], ())
        self.assertEqual(result.final_damage["B"], 0)
        self.assertEqual(result.hp_loss, {})
        self.assertEqual(engine.players["B"].hp, 2)
        self.assertTrue(engine.players["B"].alive)

    def test_multi_segment_self_damage_causes_one_hp_loss_per_segment(self):
        engine = make_engine(("A", "B"), {"A": {"knives": 1}}, max_hp=2)
        engine.register_skill(BloodRiteSkill())

        engine.submit("A", "blood_rite")
        engine.submit("B", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.final_segments["A"], (1, 1))
        self.assertEqual(result.hp_loss, {"A": 2})
        self.assertEqual(engine.players["A"].hp, 0)
        self.assertFalse(engine.players["A"].alive)

    def test_no_alive_players_cannot_resolve_next_turn(self):
        engine = make_engine(
            ("A", "B"),
            {"A": {"knives": 1}, "B": {"knives": 1}},
        )

        engine.submit("A", "杀", targets=["B"], params={"knives": 1}, use_self_damage=True)
        engine.submit("B", "杀", targets=["A"], params={"knives": 1}, use_self_damage=True)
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

        engine.submit("A", "杀", targets=["B"], params={"knives": 1})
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

        engine.submit("A", "杀", targets=["B"], params={"knives": 1}, self_damage=True)
        engine.submit("B", "杀", targets=["A"], params={"knives": 1}, self_damage=True)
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
