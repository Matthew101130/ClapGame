"""鱼资源、冰冻/烤鱼/吃鱼、改造后的“杀”与复活机制测试。"""

from __future__ import annotations

import unittest

from clapgame import (
    RESOURCE_FISH,
    RESOURCE_ICE_FISH,
    RESOURCE_ROAST_FISH,
    EventPhase,
    GameEngine,
    InsufficientResourceError,
    InvalidActionError,
    PlayerDeadError,
)
from tests.helpers import make_engine


class FishSkillTests(unittest.TestCase):
    def test_buy_fish_adds_one_fish_and_chinese_resource_name(self):
        engine = make_engine(("A", "B"))

        engine.submit("A", "买鱼")
        engine.submit("B", "买刀")
        engine.resolve_turn()

        self.assertEqual(engine.players["A"].get_resource(RESOURCE_FISH), 1)
        self.assertEqual(engine.resource_summary("A"), [("鱼", 1)])

    def test_freeze_converts_fish_to_ice_fish(self):
        engine = make_engine(("A", "B"), {"A": {"fish": 2}})

        engine.submit("A", "冰冻", params={"fish": 2})
        engine.submit("B", "买刀")
        engine.resolve_turn()

        self.assertEqual(engine.players["A"].get_resource(RESOURCE_FISH), 0)
        self.assertEqual(engine.players["A"].get_resource(RESOURCE_ICE_FISH), 2)

    def test_freeze_supports_param_alias_and_requires_fish(self):
        engine = make_engine(("A", "B"), {"A": {"fish": 1}})

        engine.submit("A", "冰冻", params={"鱼": 1})
        engine.submit("B", "买刀")
        engine.resolve_turn()
        self.assertEqual(engine.players["A"].get_resource(RESOURCE_ICE_FISH), 1)

        engine2 = make_engine(("A", "B"))
        with self.assertRaises(InvalidActionError):
            engine2.submit("A", "冰冻", params={"fish": 0})

    def test_roast_converts_fish_to_roast_fish_and_ice_fish_to_fish(self):
        engine = make_engine(
            ("A", "B"),
            {"A": {"fish": 2, "ice_fish": 1}},
        )

        engine.submit("A", "烤鱼", params={"fish": 1, "ice_fish": 1})
        engine.submit("B", "买刀")
        engine.resolve_turn()

        self.assertEqual(engine.players["A"].get_resource(RESOURCE_FISH), 2)
        self.assertEqual(engine.players["A"].get_resource(RESOURCE_ICE_FISH), 0)
        self.assertEqual(engine.players["A"].get_resource(RESOURCE_ROAST_FISH), 1)

    def test_roast_requires_at_least_one_conversion(self):
        engine = make_engine(("A", "B"))

        with self.assertRaises(InvalidActionError):
            engine.submit("A", "烤鱼")

    def test_roast_requires_enough_fish(self):
        engine = make_engine(("A", "B"))

        with self.assertRaises(InsufficientResourceError):
            engine.submit("A", "烤鱼", params={"fish": 1})

    def test_roast_requires_enough_ice_fish(self):
        engine = make_engine(("A", "B"), {"A": {"fish": 1}})

        with self.assertRaises(InsufficientResourceError):
            engine.submit("A", "烤鱼", params={"fish": 1, "ice_fish": 1})


class KillMixedResourcesTests(unittest.TestCase):
    def test_kill_combines_all_resources_into_one_segment(self):
        engine = make_engine(
            ("A", "B"),
            {
                "A": {
                    "knives": 2,
                    "fish": 1,
                    "ice_fish": 1,
                    "roast_fish": 1,
                }
            },
            max_hp=10,
        )

        engine.submit(
            "A",
            "杀",
            targets=["B"],
            params={"knives": 2, "fish": 1, "ice_fish": 1, "roast_fish": 1},
        )
        engine.submit("B", "买刀")
        result = engine.resolve_turn()

        # 四种资源合计为 2 + 1 + 2 + 1 = 6，但仍只有 1 段攻击。
        self.assertEqual(
            [attack.segments for attack in result.attacks],
            [(6,)],
        )
        self.assertEqual(result.final_segments["B"], (6,))
        self.assertEqual(result.final_damage["B"], 6)
        self.assertEqual(result.hp_loss["B"], 1)
        self.assertEqual(engine.players["A"].get_resource("knives"), 0)
        self.assertEqual(engine.players["A"].get_resource("fish"), 0)
        self.assertEqual(engine.players["A"].get_resource("ice_fish"), 0)
        self.assertEqual(engine.players["A"].get_resource("roast_fish"), 0)

    def test_ice_fish_bonus_with_defense_and_attack_vs_attack_only_b_dies(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"A": {"ice_fish": 1}, "C": {"knives": 2}},
        )

        engine.submit("A", "杀", targets=["B", "C"], params={"ice_fish": 1})
        engine.submit("B", "防御", params={"electricity": 0})
        engine.submit("C", "杀", targets=["A"], params={"knives": 2})
        result = engine.resolve_turn()

        # A→B：B 有防御系数，冰鱼攻击值为 2 + 1 = 3；B 的 2 点防御后
        # 剩 1 段 1 点，B（1 点生命）死亡。
        # A→C：C 无防御系数，冰鱼攻击值为 2，被 C 的 2 点攻击抵消。
        # C→A：A 的可用攻击段为 3 和 2，C 的 2 点攻击无法超过其中任何一个。
        self.assertEqual(result.final_segments["A"], ())
        self.assertEqual(result.final_segments["B"], (1,))
        self.assertEqual(result.final_segments["C"], ())
        self.assertEqual(result.deaths, ("B",))
        self.assertTrue(engine.players["A"].alive)
        self.assertFalse(engine.players["B"].alive)
        self.assertTrue(engine.players["C"].alive)
        self.assertIsNone(result.winner)

    def test_mixed_kill_defense_reduces_the_single_combined_segment(self):
        engine = make_engine(
            ("A", "B"),
            {
                "A": {"knives": 1, "fish": 1, "ice_fish": 1},
                "B": {"electricity": 1},
            },
            max_hp=5,
        )

        engine.submit(
            "A",
            "杀",
            targets=["B"],
            params={"knives": 1, "fish": 1, "ice_fish": 1},
        )
        engine.submit("B", "防御", params={"electricity": 0})  # 2 点防御系数
        result = engine.resolve_turn()

        # 刀 1 + 鱼 1 + 冰鱼 3（B 有防御系数）= 5，仍是 1 段；
        # 2 点防御从这一段中抵扣，剩 1 段 3 点。
        self.assertEqual(result.final_segments["B"], (3,))
        self.assertEqual(result.hp_loss["B"], 1)

    def test_kill_can_use_only_fish(self):
        engine = make_engine(("A", "B"), {"A": {"fish": 2}})

        engine.submit("A", "杀", targets=["B"], params={"fish": 2})
        engine.submit("B", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["B"], 2)
        self.assertFalse(engine.players["B"].alive)

    def test_kill_requires_at_least_one_resource(self):
        engine = make_engine(("A", "B"), {"A": {"knives": 1}})

        with self.assertRaises(InvalidActionError):
            engine.submit("A", "杀", targets=["B"])

    def test_ice_fish_bonus_applies_to_targets_with_defense_coefficient(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"A": {"ice_fish": 1}, "B": {"electricity": 1}},
            max_hp=5,
        )

        engine.submit("A", "杀", targets=["B", "C"], params={"ice_fish": 1})
        engine.submit("B", "防御", params={"electricity": 0})  # 2 点防御系数，也获得冰鱼加成
        engine.submit("C", "买刀")
        result = engine.resolve_turn()

        # B 有防御系数：冰鱼段 3 点，被 2 点防御抵消后剩 1。
        self.assertEqual(result.final_segments["B"], (1,))
        # C 没有防御系数：冰鱼段只有 2 点。
        self.assertEqual(result.final_segments["C"], (2,))
        self.assertEqual(result.final_damage["B"], 1)
        self.assertEqual(result.final_damage["C"], 2)

    def test_mixed_kill_is_fully_reflected_by_a_single_reverse(self):
        engine = make_engine(
            ("A", "B", "C"),
            {
                "A": {"fish": 1, "ice_fish": 1, "roast_fish": 1},
                "B": {"electricity": 1},
            },
            max_hp=5,
        )

        engine.submit(
            "A",
            "杀",
            targets=["B"],
            params={"fish": 1, "ice_fish": 1, "roast_fish": 1},
        )
        engine.submit("B", "反转")
        engine.submit("C", "买刀")
        result = engine.resolve_turn()

        # 同一次“杀”是一个 4 点单段伤害包，整体反转给 A。
        self.assertEqual(result.final_segments["A"], (4,))
        self.assertEqual(result.final_segments["B"], ())
        self.assertEqual(result.hp_loss["A"], 1)

    def test_multi_resource_self_damage_is_one_segment_and_not_duplicated(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"A": {"fish": 1, "ice_fish": 1, "roast_fish": 1}},
            max_hp=5,
        )

        engine.submit(
            "A",
            "杀",
            targets=["B", "C"],
            params={"fish": 1, "ice_fish": 1, "roast_fish": 1},
            use_self_damage=True,
        )
        engine.submit("B", "买刀")
        engine.submit("C", "买刀")
        result = engine.resolve_turn()

        # 鱼 1 + 冰鱼 2 + 烤鱼 1 = 4，合并为 1 段；不会因两个声明目标而复制。
        self.assertEqual(result.final_segments["A"], (4,))
        self.assertEqual(result.hp_loss["A"], 1)


class EatFishTests(unittest.TestCase):
    def test_eat_fish_heals_one_hp_when_not_full(self):
        engine = make_engine(("A", "B"), {"A": {"roast_fish": 1}}, max_hp=2)
        engine.players["A"].hp = 1

        engine.submit("A", "吃鱼")
        engine.submit("B", "买刀")
        engine.resolve_turn()

        self.assertEqual(engine.players["A"].hp, 2)
        self.assertEqual(engine.players["A"].revive_count, 0)
        self.assertEqual(engine.players["A"].get_resource("roast_fish"), 0)

    def test_eat_fish_at_full_hp_grants_one_revive(self):
        engine = make_engine(("A", "B"), {"A": {"roast_fish": 1}})

        engine.submit("A", "吃鱼")
        engine.submit("B", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(engine.players["A"].revive_count, 1)
        self.assertTrue(any("复活次数 +1" in log for log in result.logs))

    def test_eat_fish_provides_at_most_one_revive_ever(self):
        engine = make_engine(("A", "B"), {"A": {"roast_fish": 3}})

        # 第 1 回合：满血溢出，获得 1 点复活次数。
        engine.submit("A", "吃鱼")
        engine.submit("B", "买刀")
        engine.resolve_turn()
        self.assertEqual(engine.players["A"].revive_count, 1)

        # 第 2、3 回合：冷却中，只能使用其他技能。
        for _ in range(2):
            engine.submit("A", "买刀")
            engine.submit("B", "买刀")
            engine.resolve_turn()

        # 第 4 回合：再次满血溢出，但本技能已提供过复活，不再增加。
        engine.submit("A", "吃鱼")
        engine.submit("B", "买刀")
        engine.resolve_turn()
        self.assertEqual(engine.players["A"].revive_count, 1)

    def test_eat_fish_has_three_turn_cooldown(self):
        engine = make_engine(("A", "B"), {"A": {"roast_fish": 3}})

        engine.submit("A", "吃鱼")
        engine.submit("B", "买刀")
        engine.resolve_turn()

        engine.submit("B", "买刀")
        with self.assertRaises(InvalidActionError):
            engine.submit("A", "吃鱼")
        engine.submit("A", "买刀")
        engine.resolve_turn()

        engine.submit("B", "买刀")
        with self.assertRaises(InvalidActionError):
            engine.submit("A", "吃鱼")
        engine.submit("A", "买刀")
        engine.resolve_turn()

        engine.submit("A", "吃鱼")
        engine.submit("B", "买刀")
        engine.resolve_turn()
        self.assertEqual(engine.players["A"].get_resource("roast_fish"), 1)

    def test_eat_fish_requires_roast_fish(self):
        engine = make_engine(("A", "B"))

        with self.assertRaises(InsufficientResourceError):
            engine.submit("A", "吃鱼")

    def test_dead_player_can_only_use_eat_fish(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"A": {"roast_fish": 1}, "B": {"knives": 1}},
        )

        engine.submit("A", "买刀")
        engine.submit("B", "杀", targets=["A"], params={"knives": 1})
        engine.submit("C", "买刀")
        engine.resolve_turn()
        self.assertFalse(engine.players["A"].alive)

        with self.assertRaises(PlayerDeadError):
            engine.submit("A", "买刀")

        engine.submit("A", "吃鱼")
        engine.submit("B", "买刀")
        engine.submit("C", "买刀")
        result = engine.resolve_turn()

        self.assertTrue(engine.players["A"].alive)
        self.assertEqual(engine.players["A"].hp, 1)
        self.assertEqual(result.deaths, ())
        self.assertEqual(result.revives[0].reason, "skill")
        self.assertEqual(result.revives[0].skill_id, "eat_fish")
        self.assertEqual(engine.players["A"].revive_count, 0)


class ReviveTests(unittest.TestCase):
    def test_add_player_can_set_initial_revive_count(self):
        engine = GameEngine()
        player = engine.add_player("A", revive_count=2)

        self.assertEqual(player.revive_count, 2)

    def test_dying_player_consumes_revive_and_returns_to_one_hp(self):
        engine = make_engine(
            ("A", "B"),
            {"B": {"knives": 1}},
        )
        engine.players["A"].revive_count = 1

        engine.submit("A", "买刀")
        engine.submit("B", "杀", targets=["A"], params={"knives": 1})
        result = engine.resolve_turn()

        self.assertTrue(engine.players["A"].alive)
        self.assertEqual(engine.players["A"].hp, 1)
        self.assertEqual(engine.players["A"].revive_count, 0)
        self.assertEqual(result.deaths, ())
        self.assertEqual(len(result.revives), 1)
        self.assertEqual(result.revives[0].reason, "dying")
        self.assertEqual(result.revives[0].revive_count_before, 1)
        self.assertEqual(result.revives[0].revive_count_after, 0)

    def test_plugin_can_modify_revive_effect(self):
        engine = make_engine(
            ("A", "B"),
            {"B": {"knives": 1}},
            max_hp=2,
        )
        engine.players["A"].hp = 1
        engine.players["A"].revive_count = 1
        seen = []

        def modify(ctx):
            if ctx.revive_event is None:
                return
            seen.append(
                (ctx.revive_event.player_id, ctx.revive_event.reason)
            )
            ctx.revive_event.hp_after = 2

        engine.on(EventPhase.REVIVE, modify)
        engine.submit("A", "买刀")
        engine.submit("B", "杀", targets=["A"], params={"knives": 1})
        engine.resolve_turn()

        self.assertEqual(seen, [("A", "dying")])
        self.assertTrue(engine.players["A"].alive)
        self.assertEqual(engine.players["A"].hp, 2)
        self.assertEqual(engine.players["A"].revive_count, 0)

    def test_plugin_can_cancel_revive(self):
        engine = make_engine(
            ("A", "B"),
            {"B": {"knives": 1}},
        )
        engine.players["A"].revive_count = 1

        def cancel(ctx):
            if ctx.revive_event is not None:
                ctx.revive_event.cancelled = True

        engine.on(EventPhase.REVIVE, cancel)
        engine.submit("A", "买刀")
        engine.submit("B", "杀", targets=["A"], params={"knives": 1})
        result = engine.resolve_turn()

        self.assertFalse(engine.players["A"].alive)
        self.assertEqual(engine.players["A"].hp, 0)
        self.assertEqual(engine.players["A"].revive_count, 1)
        self.assertEqual(result.deaths, ("A",))
        self.assertEqual(result.revives, ())


if __name__ == "__main__":
    unittest.main()
