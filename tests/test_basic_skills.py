"""初始技能测试。"""

from __future__ import annotations

import unittest
from dataclasses import replace

from clapgame import (
    DAMAGE_NORMAL,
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
    Action,
    Attack,
    apply_damage_bonus,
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

    def test_submit_action_normalizes_aliases_and_charges_each_resource_once(self):
        engine = make_engine(("A", "B"), {"A": {"knives": 2, "fish": 1}})
        engine.submit_action(Action("A", "杀", params={"刀": 2, "knives": 2, "鱼": 1}))
        engine.submit("B", "充电")
        result = engine.resolve_turn()

        self.assertEqual(result.actions["A"].params, {"knives": 2, "fish": 1})
        self.assertEqual(result.actions["B"].params, {})
        self.assertFalse(hasattr(result.actions["B"], "amount"))
        self.assertEqual(engine.resource_summary("A"), [])
        self.assertEqual(result.final_segments["B"], (3,))

    def test_invalid_params_can_be_corrected_before_submission(self):
        engine = make_engine(("A", "B"), {"A": {"electricity": 2}})
        for params in ({}, {"电": 2, "n": 1}, {"电": True}, {"电": -1}, {"电": 1.5}):
            with self.subTest(params=params), self.assertRaises(InvalidActionError):
                engine.submit("A", "放电", params=params)
        self.assertEqual(engine.pending_actions, {})
        engine.submit("A", "放电", params={"电": 2})
        engine.submit("B", "防御")
        result = engine.resolve_turn()
        self.assertEqual(result.actions["A"].params, {"electricity": 2})
        self.assertEqual(engine.players["A"].electricity, 0)
        self.assertEqual(result.final_damage["B"], 0)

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

        engine.submit("A", "杀", targets=["B"], params={"knives": 2})
        engine.submit("B", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.actions["A"].skill_id, "kill")
        self.assertEqual(engine.players["A"].knives, 0)
        self.assertEqual(result.final_damage["B"], 2)
        self.assertFalse(engine.players["B"].alive)
        self.assertEqual(result.deaths, ("B",))

    def test_kill_defaults_to_all_other_alive_players(self):
        engine = make_engine(("A", "B", "C"), {"A": {"knives": 1}})

        engine.submit("A", "杀", params={"knives": 1})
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
            engine.submit("A", "杀", targets=["B"], params={"knives": 1})

    def test_kill_requires_at_least_one_resource(self):
        engine = make_engine(("A", "B"), {"A": {"knives": 1}})

        with self.assertRaises(InvalidActionError):
            engine.submit("A", "杀", targets=["B"], params={"knives": 0})

    def test_kill_rejects_self_target(self):
        engine = make_engine(("A", "B"), {"A": {"knives": 1}})

        with self.assertRaises(InvalidTargetError):
            engine.submit("A", "杀", targets=["A"], params={"knives": 1})

    def test_discharge_consumes_electricity_and_deals_damage(self):
        engine = make_engine(("A", "B"), {"A": {"electricity": 2}})

        engine.submit("A", "放电", targets=["B"], params={"electricity": 2})
        engine.submit("B", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.actions["A"].skill_id, "discharge")
        self.assertEqual(engine.players["A"].electricity, 0)
        self.assertEqual(result.final_damage["B"], 2)
        self.assertFalse(engine.players["B"].alive)
        self.assertEqual(result.deaths, ("B",))

    def test_discharge_defaults_to_all_other_alive_players(self):
        engine = make_engine(("A", "B", "C"), {"A": {"electricity": 1}})

        engine.submit("A", "放电", params={"electricity": 1})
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
            engine.submit("A", "放电", targets=["B"], params={"electricity": 1})

    def test_discharge_requires_positive_electricity(self):
        engine = make_engine(("A", "B"), {"A": {"electricity": 1}})

        with self.assertRaises(InvalidActionError):
            engine.submit("A", "放电", targets=["B"], params={"electricity": 0})

    def test_discharge_rejects_self_target(self):
        engine = make_engine(("A", "B"), {"A": {"electricity": 1}})

        with self.assertRaises(InvalidTargetError):
            engine.submit("A", "放电", targets=["A"], params={"electricity": 1})

    def test_charging_targets_absorb_discharge_without_being_hit(self):
        engine = make_engine(("A", "B", "C"), {"A": {"electricity": 3}})

        engine.submit("A", "放电", targets=["B", "C"], params={"electricity": 3})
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
        self.assertEqual(result.attack_hits, ())
        self.assertEqual(result.attacks[0].targets, ("B", "C"))
        self.assertTrue(any("放电吸收" in log for log in result.logs))
        self.assertTrue(any("放电充能" in log for log in result.logs))
        self.assertFalse(any("被放电命中" in log for log in result.logs))

    def test_discharge_hit_is_recorded_per_target_after_absorption(self):
        engine = make_engine(tuple("ABC"), {"A": {"electricity": 2}}, max_hp=2)
        engine.submit("A", "放电", targets=["B", "C"], params={"electricity": 2})
        engine.submit("B", "充电")
        engine.submit("C", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.attacks[0].targets, ("B", "C"))
        self.assertEqual(
            [(hit.source, hit.target, hit.skill_id) for hit in result.attack_hits],
            [("A", "C", "discharge")],
        )
        self.assertEqual(engine.players["B"].electricity, 3)
        self.assertEqual(result.final_damage, {"A": 0, "B": 0, "C": 2})

    def test_discharge_extra_electricity_uses_modified_damage(self):
        engine = make_engine(("A", "B", "C"), {"A": {"electricity": 3}})

        def boost_damage(ctx):
            apply_damage_bonus(ctx, 1)

        engine.on(EventPhase.DAMAGE_MODIFIED, boost_damage)
        engine.submit("A", "放电", targets=["B", "C"], params={"electricity": 3})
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

        engine.submit("A", "放电", targets=["B"], params={"electricity": 3})
        engine.submit("B", "充电")
        engine.submit("C", "杀", targets=["B"], params={"knives": 2})
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["B"], 2)
        self.assertFalse(engine.players["B"].alive)
        self.assertEqual(engine.players["B"].electricity, 4)

    def test_discharge_absorption_happens_before_merge(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"A": {"electricity": 3}},
            max_hp=2,
        )

        def add_b_attack(ctx):
            ctx.attacks.append(
                Attack(
                    source="B",
                    targets=("C",),
                    segments=(1,),
                    skill_id="b_attack",
                    damage_type=DAMAGE_NORMAL,
                    declared_targets=("C",),
                )
            )

        engine.on(EventPhase.ATTACKS_MODIFIED, add_b_attack)
        engine.submit("A", "放电", targets=["B"], params={"electricity": 3})
        engine.submit("B", "充电")
        engine.submit("C", "买刀")
        result = engine.resolve_turn()

        # 放电在合并前被整份吸收：不参与攻击对攻击、不消耗 B 的防守段，
        # B 的额外电量按完整的 3 点计算，B 的攻击仍能命中 C。
        self.assertEqual(result.final_damage.get("B", 0), 0)
        self.assertEqual(engine.players["B"].electricity, 4)
        self.assertEqual(result.final_damage.get("C", 0), 1)
        self.assertTrue(engine.players["B"].alive)

    def test_discharge_on_non_charging_target_gives_no_electricity(self):
        engine = make_engine(("A", "B"), {"A": {"electricity": 2}})

        engine.submit("A", "放电", targets=["B"], params={"electricity": 2})
        engine.submit("B", "买刀")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["B"], 2)
        self.assertEqual(engine.players["B"].electricity, 0)

    def test_discharge_can_be_reversed(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"A": {"electricity": 1}, "B": {"electricity": 1}},
        )

        engine.submit("A", "放电", targets=["B"], params={"electricity": 1})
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
        engine.submit("B", "杀", targets=["A"], params={"knives": 2})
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

    def test_unconditional_defense_cancels_only_blocked_original_attack(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"A": {"black_hole": 1}, "C": {"knives": 2}},
        )

        engine.submit("A", "黑洞", targets=["B"])
        engine.submit("B", "拜佛")
        engine.submit("C", "杀", targets=["B"], params={"knives": 2})
        result = engine.resolve_turn()

        # 黑洞在合并前被整份取消，不并入 C 的“杀”；拜佛的 1 点防御只抵扣“杀”。
        b_packets = [packet for packet in result.packets if packet.target == "B"]
        self.assertEqual(len(b_packets), 1)
        self.assertEqual(b_packets[0].skill_id, "kill")
        self.assertEqual(b_packets[0].segments, (2,))
        self.assertEqual(result.final_segments["B"], (1,))
        self.assertEqual(result.final_damage["B"], 1)
        self.assertEqual(engine.players["A"].get_resource("quasar"), 1)

    def test_unconditional_defense_cancels_before_merge_but_attacks_still_defend(self):
        engine = make_engine(
            ("A", "B", "C"),
            {
                "A": {"black_hole": 1},
                "B": {"black_hole": 1},
                "C": {"knives": 3},
            },
            max_hp=2,
        )

        engine.submit("A", "黑洞", targets=["B"])
        engine.submit("B", "黑洞", targets=["A"])
        engine.submit("C", "杀", targets=["B"], params={"knives": 3})
        result = engine.resolve_turn()

        # A 的黑洞被 B 的无条件防御在合并前整份取消，不再与 C 的 3 点攻击
        # 合并；B 自己的黑洞攻击仍计入其防守序列（2 点），只抵消 C 的部分攻击：
        # 3 - 2 = 1，B 生命值 2 → 1 存活。
        self.assertEqual(result.final_segments["B"], (1,))
        self.assertEqual(result.final_damage["B"], 1)
        self.assertEqual(result.hp_loss["B"], 1)
        self.assertTrue(engine.players["B"].alive)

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

    def test_quasar_blocks_all_black_holes_before_attack_cancellation(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"A": {"quasar": 1}, "B": {"black_hole": 1}, "C": {"black_hole": 1}},
        )

        engine.submit("A", "类星体")
        engine.submit("B", "黑洞", targets=["A"])
        engine.submit("C", "黑洞", targets=["A"])
        result = engine.resolve_turn()

        # 两次黑洞合计 4 点，单看最终伤害无法区分无条件防御和攻击抵消。
        self.assertEqual(result.attack_hits, ())
        self.assertEqual(result.final_damage, {"A": 0, "B": 0, "C": 0})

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
            "买水": SKILL_TYPE_BASIC_RESOURCE,
            "买飞刃": SKILL_TYPE_BASIC_RESOURCE,
            "充电": SKILL_TYPE_BASIC_RESOURCE,
            "杀": SKILL_TYPE_DAMAGE,
            "喷水": SKILL_TYPE_DAMAGE,
            "切割": SKILL_TYPE_DAMAGE,
            "布置": SKILL_TYPE_OTHER,
            "弹反": SKILL_TYPE_OTHER,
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
            "A", "杀", targets=["B"], params={"knives": 1}, use_self_damage=True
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
            "A", "放电", targets=["B"], params={"electricity": 2}, use_self_damage=True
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

        engine.submit("A", "杀", targets=["B"], params={"knives": 2})
        engine.submit("B", "防御", params={"electricity": 1})
        result = engine.resolve_turn()

        self.assertEqual(engine.players["B"].electricity, 0)
        self.assertEqual(result.final_damage["B"], 0)
        self.assertTrue(engine.players["B"].alive)

    def test_defend_with_zero_electricity_still_gives_two_defense(self):
        engine = make_engine(("A", "B"), {"A": {"knives": 1}})

        engine.submit("A", "杀", targets=["B"], params={"knives": 1})
        engine.submit("B", "防御", params={"electricity": 0})
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["B"], 0)
        self.assertTrue(engine.players["B"].alive)

    def test_defend_requires_electricity(self):
        engine = make_engine(("A", "B"))

        with self.assertRaises(InsufficientResourceError):
            engine.submit("B", "防御", params={"electricity": 1})

    def test_reverse_reflects_single_target_attack(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"A": {"knives": 1}, "B": {"electricity": 1}},
        )

        engine.submit("A", "杀", targets=["B"], params={"knives": 1})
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
            ("buy_water", "buy_water"),
            ("买水", "buy_water"),
            ("buy_blade", "buy_blade"),
            ("买飞刃", "buy_blade"),
            ("deploy", "deploy"),
            ("布置", "deploy"),
            ("cut", "cut"),
            ("切割", "cut"),
            ("spray", "spray"),
            ("喷水", "spray"),
            ("parry", "parry"),
            ("弹反", "parry"),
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
