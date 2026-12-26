"""初始技能测试。"""

from __future__ import annotations

import unittest
from dataclasses import replace

from clapgame import (
    DAMAGE_SELF,
    EventPhase,
    InsufficientResourceError,
    InvalidActionError,
    InvalidTargetError,
    ORIGIN_SELF,
    SKILL_TYPE_BASIC_RESOURCE,
    SKILL_TYPE_DAMAGE,
    SKILL_TYPE_OTHER,
    UnknownPlayerError,
    UnknownSkillError,
)
from tests.helpers import make_engine


class BasicSkillsTests(unittest.TestCase):
    def test_buy_knife_and_charge_gain_resources(self):
        engine = make_engine(("A", "B"))

        engine.submit("A", "买刀")
        engine.submit("B", "充电")
        result = engine.resolve_turn()

        self.assertEqual(engine.players["A"].knives, 1)
        self.assertEqual(engine.players["B"].electricity, 1)
        self.assertEqual(result.final_damage, {"A": 0, "B": 0})
        self.assertEqual(result.hp_loss, {})
        self.assertEqual(result.deaths, ())

    def test_resource_summary_uses_chinese_names_and_hides_zero(self):
        engine = make_engine(
            ("A", "B"),
            {"A": {"knives": 2, "wormhole": 1, "black_hole": 2}},
        )

        self.assertEqual(
            engine.resource_summary("A"),
            [("刀", 2), ("虫洞", 1), ("黑洞", 2)],
        )
        self.assertEqual(engine.resource_summary("B"), [])
        self.assertEqual(
            engine.resource_overview(),
            {
                "A": [("刀", 2), ("虫洞", 1), ("黑洞", 2)],
                "B": [],
            },
        )

    def test_kill_consumes_knives_and_deals_damage(self):
        engine = make_engine(("A", "B"), {"A": {"knives": 2}})

        engine.submit("A", "杀", targets=["B"], amount=2)
        engine.submit("B", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.actions["A"].skill_id, "kill")
        self.assertEqual(engine.players["A"].knives, 0)
        self.assertEqual(result.final_damage["B"], 2)
        self.assertFalse(engine.players["B"].alive)
        self.assertEqual(result.deaths, ("B",))

    def test_kill_defaults_to_all_other_alive_players(self):
        engine = make_engine(("A", "B", "C"), {"A": {"knives": 1}})

        engine.submit("A", "杀", amount=1)
        engine.submit("B", "买刀")
        engine.submit("C", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.actions["A"].targets, ("B", "C"))
        self.assertEqual(result.final_damage["B"], 1)
        self.assertEqual(result.final_damage["C"], 1)
        self.assertEqual(set(result.deaths), {"B", "C"})

    def test_kill_requires_knives(self):
        engine = make_engine(("A", "B"))

        with self.assertRaises(InsufficientResourceError):
            engine.submit("A", "杀", targets=["B"], amount=1)

    def test_kill_requires_positive_amount(self):
        engine = make_engine(("A", "B"), {"A": {"knives": 1}})

        with self.assertRaises(InvalidActionError):
            engine.submit("A", "杀", targets=["B"], amount=0)

    def test_kill_rejects_self_target(self):
        engine = make_engine(("A", "B"), {"A": {"knives": 1}})

        with self.assertRaises(InvalidTargetError):
            engine.submit("A", "杀", targets=["A"], amount=1)

    def test_discharge_consumes_electricity_and_deals_damage(self):
        engine = make_engine(("A", "B"), {"A": {"electricity": 2}})

        engine.submit("A", "放电", targets=["B"], amount=2)
        engine.submit("B", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.actions["A"].skill_id, "discharge")
        self.assertEqual(engine.players["A"].electricity, 0)
        self.assertEqual(result.final_damage["B"], 2)
        self.assertFalse(engine.players["B"].alive)
        self.assertEqual(result.deaths, ("B",))

    def test_discharge_defaults_to_all_other_alive_players(self):
        engine = make_engine(("A", "B", "C"), {"A": {"electricity": 1}})

        engine.submit("A", "放电", amount=1)
        engine.submit("B", "买刀")
        engine.submit("C", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.actions["A"].targets, ("B", "C"))
        self.assertEqual(result.final_damage["B"], 1)
        self.assertEqual(result.final_damage["C"], 1)
        self.assertEqual(set(result.deaths), {"B", "C"})

    def test_discharge_requires_electricity(self):
        engine = make_engine(("A", "B"))

        with self.assertRaises(InsufficientResourceError):
            engine.submit("A", "放电", targets=["B"], amount=1)

    def test_discharge_requires_positive_amount(self):
        engine = make_engine(("A", "B"), {"A": {"electricity": 1}})

        with self.assertRaises(InvalidActionError):
            engine.submit("A", "放电", targets=["B"], amount=0)

    def test_discharge_rejects_self_target(self):
        engine = make_engine(("A", "B"), {"A": {"electricity": 1}})

        with self.assertRaises(InvalidTargetError):
            engine.submit("A", "放电", targets=["A"], amount=1)

    def test_discharge_hits_charging_targets_for_extra_electricity(self):
        engine = make_engine(("A", "B", "C"), {"A": {"electricity": 3}})

        engine.submit("A", "放电", targets=["B", "C"], amount=3)
        engine.submit("B", "充电")
        engine.submit("C", "充电")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["B"], 0)
        self.assertEqual(result.final_damage["C"], 0)
        self.assertEqual(engine.players["B"].electricity, 4)
        self.assertEqual(engine.players["C"].electricity, 4)
        self.assertTrue(engine.players["B"].alive)
        self.assertTrue(engine.players["C"].alive)
        self.assertEqual(result.deaths, ())
        self.assertEqual(result.packets, ())
        self.assertTrue(any("放电吸收" in log for log in result.logs))
        self.assertTrue(any("放电充能" in log for log in result.logs))

    def test_discharge_extra_electricity_uses_modified_damage(self):
        engine = make_engine(("A", "B", "C"), {"A": {"electricity": 3}})

        def boost_damage(ctx):
            boosted = []
            for packet in ctx.packets:
                segments = list(packet.segments)
                if segments:
                    segments[0] += 1
                boosted.append(replace(packet, segments=tuple(segments)))
            ctx.packets = boosted

        engine.on(EventPhase.DAMAGE_MODIFIED, boost_damage)
        engine.submit("A", "放电", targets=["B", "C"], amount=3)
        engine.submit("B", "充电")
        engine.submit("C", "充电")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["B"], 0)
        self.assertEqual(result.final_damage["C"], 0)
        self.assertEqual(engine.players["B"].electricity, 5)
        self.assertEqual(engine.players["C"].electricity, 5)
        self.assertTrue(engine.players["B"].alive)
        self.assertTrue(engine.players["C"].alive)
        self.assertTrue(any("放电充能" in log for log in result.logs))

    def test_discharge_absorption_keeps_other_damage(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"A": {"electricity": 3}, "C": {"knives": 2}},
        )

        engine.submit("A", "放电", targets=["B"], amount=3)
        engine.submit("B", "充电")
        engine.submit("C", "杀", targets=["B"], amount=2)
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["B"], 2)
        self.assertFalse(engine.players["B"].alive)
        self.assertEqual(engine.players["B"].electricity, 4)

    def test_discharge_on_non_charging_target_gives_no_electricity(self):
        engine = make_engine(("A", "B"), {"A": {"electricity": 2}})

        engine.submit("A", "放电", targets=["B"], amount=2)
        engine.submit("B", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["B"], 2)
        self.assertEqual(engine.players["B"].electricity, 0)

    def test_discharge_can_be_reversed(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"A": {"electricity": 1}, "B": {"electricity": 1}},
        )

        engine.submit("A", "放电", targets=["B"], amount=1)
        engine.submit("B", "反转")
        engine.submit("C", "充电")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["A"], 1)
        self.assertEqual(result.final_damage["B"], 0)
        self.assertFalse(engine.players["A"].alive)
        self.assertTrue(engine.players["B"].alive)
        self.assertEqual(engine.players["C"].electricity, 1)

    def test_worship_grants_defense_coefficient_and_wormhole(self):
        engine = make_engine(("A", "B"), {"B": {"knives": 2}})

        engine.submit("A", "拜佛")
        engine.submit("B", "杀", targets=["A"], amount=2)
        result = engine.resolve_turn()

        self.assertEqual(result.actions["A"].skill_id, "worship")
        self.assertEqual(engine.players["A"].get_resource("wormhole"), 1)
        self.assertEqual(result.final_damage["A"], 1)
        self.assertFalse(engine.players["A"].alive)

    def test_worship_unconditionally_defends_one_black_hole(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"A": {"black_hole": 1}, "C": {"black_hole": 1}},
        )

        engine.submit("A", "黑洞", targets=["B"])
        engine.submit("B", "拜佛")
        engine.submit("C", "黑洞", targets=["B"])
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["B"], 1)
        self.assertFalse(engine.players["B"].alive)
        self.assertEqual(engine.players["B"].get_resource("wormhole"), 1)
        self.assertTrue(any("无条件防御" in log for log in result.logs))

    def test_wormhole_blocks_all_black_holes_and_gains_black_hole(self):
        engine = make_engine(
            ("A", "B", "C"),
            {
                "A": {"black_hole": 1},
                "B": {"wormhole": 1},
                "C": {"black_hole": 1},
            },
        )

        engine.submit("A", "黑洞", targets=["B"])
        engine.submit("B", "虫洞")
        engine.submit("C", "黑洞", targets=["B"])
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["B"], 0)
        self.assertTrue(engine.players["B"].alive)
        self.assertEqual(engine.players["B"].get_resource("wormhole"), 0)
        self.assertEqual(engine.players["B"].get_resource("black_hole"), 1)

    def test_wormhole_blocks_one_quasar_and_uses_defense_coefficient(self):
        engine = make_engine(
            ("A", "B", "C"),
            {
                "A": {"quasar": 1},
                "B": {"wormhole": 1},
                "C": {"quasar": 1},
            },
        )

        engine.submit("A", "类星体", targets=["B"])
        engine.submit("B", "虫洞")
        engine.submit("C", "类星体", targets=["B"])
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["B"], 2)
        self.assertFalse(engine.players["B"].alive)
        self.assertEqual(engine.players["B"].get_resource("black_hole"), 1)

    def test_black_hole_defaults_to_all_others_and_grants_quasar(self):
        engine = make_engine(("A", "B", "C"), {"A": {"black_hole": 1}})

        engine.submit("A", "黑洞")
        engine.submit("B", "买刀")
        engine.submit("C", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.actions["A"].targets, ("B", "C"))
        self.assertEqual(result.final_damage["B"], 2)
        self.assertEqual(result.final_damage["C"], 2)
        self.assertEqual(set(result.deaths), {"B", "C"})
        self.assertEqual(engine.players["A"].get_resource("black_hole"), 0)
        self.assertEqual(engine.players["A"].get_resource("quasar"), 1)

    def test_black_hole_unconditionally_defends_all_quasars(self):
        engine = make_engine(
            ("A", "B", "C"),
            {
                "A": {"black_hole": 1},
                "B": {"quasar": 1},
                "C": {"quasar": 1},
            },
        )

        engine.submit("A", "黑洞")
        engine.submit("B", "类星体", targets=["A"])
        engine.submit("C", "类星体", targets=["A"])
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage, {"A": 0, "B": 0, "C": 0})
        self.assertEqual(result.packets, ())
        self.assertTrue(engine.players["A"].alive)
        self.assertTrue(engine.players["B"].alive)
        self.assertTrue(engine.players["C"].alive)
        self.assertEqual(engine.players["A"].get_resource("quasar"), 1)

    def test_black_hole_unconditionally_defends_all_black_holes(self):
        engine = make_engine(
            ("A", "B"),
            {"A": {"black_hole": 1}, "B": {"black_hole": 1}},
        )

        def boost_b_black_hole(ctx):
            boosted = []
            for attack in ctx.attacks:
                if attack.source == "B" and attack.skill_id == "black_hole":
                    boosted.append(replace(attack, segments=(3,)))
                else:
                    boosted.append(attack)
            ctx.attacks = boosted

        engine.on(EventPhase.ATTACKS_MODIFIED, boost_b_black_hole)
        engine.submit("A", "黑洞")
        engine.submit("B", "黑洞", targets=["A"])
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage, {"A": 0, "B": 0})
        self.assertEqual(result.packets, ())
        self.assertTrue(any("无条件防御" in log for log in result.logs))

    def test_quasar_unconditionally_defends_all_quasars(self):
        engine = make_engine(
            ("A", "B"),
            {"A": {"quasar": 1}, "B": {"quasar": 1}},
        )

        def boost_b_quasar(ctx):
            boosted = []
            for attack in ctx.attacks:
                if attack.source == "B" and attack.skill_id == "quasar":
                    boosted.append(replace(attack, segments=(5,)))
                else:
                    boosted.append(attack)
            ctx.attacks = boosted

        engine.on(EventPhase.ATTACKS_MODIFIED, boost_b_quasar)
        engine.submit("A", "类星体", targets=["B"])
        engine.submit("B", "类星体", targets=["A"])
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage, {"A": 0, "B": 0})
        self.assertEqual(result.packets, ())
        self.assertTrue(any("无条件防御" in log for log in result.logs))

    def test_quasar_defaults_to_all_others_and_deals_four(self):
        engine = make_engine(("A", "B", "C"), {"A": {"quasar": 1}})

        engine.submit("A", "类星体")
        engine.submit("B", "买刀")
        engine.submit("C", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.actions["A"].targets, ("B", "C"))
        self.assertEqual(result.final_damage["B"], 4)
        self.assertEqual(result.final_damage["C"], 4)
        self.assertEqual(set(result.deaths), {"B", "C"})
        self.assertEqual(engine.players["A"].get_resource("quasar"), 0)

    def test_new_skills_require_their_resources(self):
        engine = make_engine(("A", "B"))

        with self.assertRaises(InsufficientResourceError):
            engine.submit("A", "虫洞")
        with self.assertRaises(InsufficientResourceError):
            engine.submit("A", "黑洞", targets=["B"])
        with self.assertRaises(InsufficientResourceError):
            engine.submit("A", "类星体", targets=["B"])

    def test_skill_types_are_annotated(self):
        engine = make_engine(("A", "B"))
        expected = {
            "买刀": SKILL_TYPE_BASIC_RESOURCE,
            "买鱼": SKILL_TYPE_BASIC_RESOURCE,
            "充电": SKILL_TYPE_BASIC_RESOURCE,
            "杀": SKILL_TYPE_DAMAGE,
            "冰冻": SKILL_TYPE_OTHER,
            "烤鱼": SKILL_TYPE_OTHER,
            "吃鱼": SKILL_TYPE_OTHER,
            "放电": SKILL_TYPE_DAMAGE,
            "黑洞": SKILL_TYPE_DAMAGE,
            "类星体": SKILL_TYPE_DAMAGE,
            "反转": SKILL_TYPE_OTHER,
            "防御": SKILL_TYPE_OTHER,
            "拜佛": SKILL_TYPE_OTHER,
            "虫洞": SKILL_TYPE_OTHER,
        }
        self.assertEqual(
            set(engine.registry.skills),
            {engine.registry.canonical_id(key) for key in expected},
        )
        for key, expected_type in expected.items():
            self.assertEqual(
                engine.registry.resolve(key).metadata.skill_type,
                expected_type,
            )
        # 拜佛虽然获得虫洞，但不应标为“购买基础资源”。
        self.assertNotEqual(
            engine.registry.resolve("拜佛").metadata.skill_type,
            SKILL_TYPE_BASIC_RESOURCE,
        )

    def test_suicide_skill_is_removed(self):
        engine = make_engine(("A", "B"))

        self.assertNotIn("suicide", engine.registry)
        self.assertNotIn("自杀", engine.registry)
        with self.assertRaises(UnknownSkillError):
            engine.submit("A", "自杀")

    def test_kill_with_use_self_damage_deals_self_damage_and_costs_knives(self):
        engine = make_engine(("A", "B"), {"A": {"knives": 1}})

        action = engine.submit(
            "A", "杀", targets=["B"], amount=1, use_self_damage=True
        )
        engine.submit("B", "买刀")
        result = engine.resolve_turn()

        self.assertTrue(action.use_self_damage)
        self.assertEqual(engine.players["A"].knives, 0)
        self.assertEqual(result.final_damage["A"], 1)
        self.assertEqual(result.final_damage["B"], 0)
        self.assertFalse(engine.players["A"].alive)
        self.assertEqual(result.packets[0].origin, ORIGIN_SELF)
        self.assertEqual(result.packets[0].damage_type, DAMAGE_SELF)

    def test_use_self_damage_requires_damage_skill_type(self):
        engine = make_engine(("A", "B"))

        with self.assertRaises(InvalidActionError):
            engine.submit("A", "买刀", use_self_damage=True)

    def test_discharge_with_use_self_damage_hits_self_not_targets(self):
        engine = make_engine(("A", "B"), {"A": {"electricity": 2}})

        engine.submit(
            "A", "放电", targets=["B"], amount=2, use_self_damage=True
        )
        engine.submit("B", "充电")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage, {"A": 2, "B": 0})
        self.assertEqual(result.final_segments["A"], (2,))
        self.assertFalse(engine.players["A"].alive)
        self.assertTrue(engine.players["B"].alive)
        # B 只获得自己“充电”的 1 格电，不会吸收指向 A 的自伤放电。
        self.assertEqual(engine.players["B"].electricity, 1)

    def test_black_hole_self_damage_is_not_blocked_by_own_unconditional_defense(self):
        engine = make_engine(("A", "B"), {"A": {"black_hole": 1}})

        engine.submit("A", "黑洞", targets=["B"], use_self_damage=True)
        engine.submit("B", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["A"], 2)
        self.assertFalse(engine.players["A"].alive)
        self.assertEqual(engine.players["A"].get_resource("quasar"), 1)

    def test_quasar_self_damage_hits_self(self):
        engine = make_engine(("A", "B"), {"A": {"quasar": 1}})

        engine.submit("A", "类星体", targets=["B"], use_self_damage=True)
        engine.submit("B", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["A"], 4)
        self.assertFalse(engine.players["A"].alive)
        self.assertTrue(engine.players["B"].alive)

    def test_defend_blocks_damage_and_consumes_electricity(self):
        engine = make_engine(
            ("A", "B"),
            {"A": {"knives": 2}, "B": {"electricity": 1}},
        )

        engine.submit("A", "杀", targets=["B"], amount=2)
        engine.submit("B", "防御", amount=1)
        result = engine.resolve_turn()

        self.assertEqual(engine.players["B"].electricity, 0)
        self.assertEqual(result.final_damage["B"], 0)
        self.assertTrue(engine.players["B"].alive)

    def test_defend_with_zero_electricity_still_gives_two_defense(self):
        engine = make_engine(("A", "B"), {"A": {"knives": 1}})

        engine.submit("A", "杀", targets=["B"], amount=1)
        engine.submit("B", "防御", amount=0)
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["B"], 0)
        self.assertTrue(engine.players["B"].alive)

    def test_defend_requires_electricity(self):
        engine = make_engine(("A", "B"))

        with self.assertRaises(InsufficientResourceError):
            engine.submit("B", "防御", amount=1)

    def test_reverse_reflects_single_target_attack(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"A": {"knives": 1}, "B": {"electricity": 1}},
        )

        engine.submit("A", "杀", targets=["B"], amount=1)
        engine.submit("B", "反转")
        engine.submit("C", "充电")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["A"], 1)
        self.assertEqual(result.final_damage["B"], 0)
        self.assertFalse(engine.players["A"].alive)
        self.assertTrue(engine.players["B"].alive)
        self.assertEqual(engine.players["B"].electricity, 0)

    def test_reverse_requires_electricity(self):
        engine = make_engine(("A", "B"))

        with self.assertRaises(InsufficientResourceError):
            engine.submit("B", "反转")

    def test_one_skill_per_turn(self):
        engine = make_engine(("A", "B"))

        engine.submit("A", "买刀")
        with self.assertRaises(InvalidActionError):
            engine.submit("A", "充电")

    def test_unknown_player_and_skill_are_rejected(self):
        engine = make_engine(("A", "B"))

        with self.assertRaises(UnknownPlayerError):
            engine.submit("Z", "买刀")
        with self.assertRaises(UnknownSkillError):
            engine.submit("A", "不存在的技能")

    def test_registry_resolves_ids_names_and_reports_unknown(self):
        engine = make_engine(("A", "B"))
        pairs = [
            ("kill", "kill"),
            ("杀", "kill"),
            ("discharge", "discharge"),
            ("放电", "discharge"),
            ("buy_knife", "buy_knife"),
            ("买刀", "buy_knife"),
            ("charge", "charge"),
            ("充电", "charge"),
            ("reverse", "reverse"),
            ("反转", "reverse"),
            ("defend", "defend"),
            ("防御", "defend"),
            ("worship", "worship"),
            ("拜佛", "worship"),
            ("wormhole", "wormhole"),
            ("虫洞", "wormhole"),
            ("black_hole", "black_hole"),
            ("黑洞", "black_hole"),
            ("quasar", "quasar"),
            ("类星体", "quasar"),
        ]

        for key, canonical in pairs:
            self.assertEqual(
                engine.registry.resolve(key).metadata.skill_id,
                canonical,
            )

        with self.assertRaises(UnknownSkillError):
            engine.submit("A", "不存在")


if __name__ == "__main__":
    unittest.main()
