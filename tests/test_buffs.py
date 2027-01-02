"""buffs 插件测试：包加载、选择流程、数值修改、示例 buff 与 Web/在线接入。"""

from __future__ import annotations

import asyncio
import json
import random
import threading
import time
import types
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from clapgame import EventPhase, InvalidActionError
from clapgame.online.game_flow import GameFlow
from clapgame.online.protocol import encode_message
from clapgame.online.server import OnlineGameServer
from clapgame.plugins.buffs import (
    BuffDefinition,
    BuffManager,
    BuffSkillDefinition,
    PACKS_DIR,
)
from clapgame.web.server import GameSession
from tests.helpers import make_engine


BUFFS = {"furina", "wanderer", "nahida", "shenhe"}


def make_buff_engine(
    players: tuple[str, ...] = ("A", "B", "C"),
    resources: dict[str, dict[str, int]] | None = None,
    max_hp: int = 1,
    order: list[str] | None = None,
):
    engine = make_engine(players, resources=resources, max_hp=max_hp)
    engine.register_plugin("buffs")
    manager = engine.buff_manager
    manager.start_selection(list(players), order=order)
    return engine, manager


def choose_all(manager, choices: dict[str, str]) -> None:
    for pid in list(manager.selection_order):
        manager.choose(pid, choices[pid])


class BuffPackAndSelectionTests(unittest.TestCase):
    def test_base_pack_loads_four_buffs(self):
        engine = make_engine(("A", "B"))
        engine.register_plugin("buffs")
        manager = engine.buff_manager

        self.assertEqual(manager.loaded_packs, ["base"])
        self.assertEqual(set(manager.buffs), BUFFS)
        self.assertEqual(
            {buff.character for buff in manager.buffs.values()},
            {"芙宁娜", "流浪者", "纳西妲", "申鹤"},
        )
        for buff in manager.buffs.values():
            self.assertTrue(buff.title)
            self.assertTrue(buff.skills)
            self.assertEqual(buff.pack, "base")
            # 自定义属性只保留“阵营”，不额外添加其他属性。
            self.assertEqual(set(buff.attributes), {"阵营"})
        self.assertEqual(manager.buffs["wanderer"].attributes["阵营"], "无")
        self.assertEqual(manager.buffs["furina"].attributes["阵营"], "枫丹")
        self.assertEqual(manager.buffs["nahida"].attributes["阵营"], "须弥")
        self.assertEqual(manager.buffs["shenhe"].attributes["阵营"], "璃月")
        # 安装插件本身不会自动开始选择。
        self.assertFalse(manager.selection_active)

    def test_base_pack_layout_uses_manifest_and_one_file_per_buff(self):
        folder = Path(PACKS_DIR) / "base"
        manifest = json.loads(
            (folder / "base.json").read_text(encoding="utf-8")
        )

        self.assertEqual(
            manifest, ["furina", "wanderer", "nahida", "shenhe"]
        )
        self.assertEqual(
            sorted(path.stem for path in folder.glob("*.py")),
            sorted(manifest),
        )
        self.assertFalse((folder / "__init__.py").exists())

    def test_manager_ignores_folders_without_pack_manifest(self):
        # buffs 目录下的 packs 文件夹没有 packs/packs.json，应作为非 buff 包忽略。
        engine = make_engine(("A", "B"))
        manager = BuffManager(engine, packs_dir=Path(PACKS_DIR).parent)
        manager.load_packs()

        self.assertEqual(manager.loaded_packs, [])
        self.assertEqual(manager.buffs, {})

    def test_pack_manifest_validation(self):
        folder = Path(PACKS_DIR) / "base"
        cases = [
            "not json",
            "[]",
            json.dumps(["bad-name"]),
            json.dumps(["missing_file"]),
            json.dumps(["furina", "furina"]),
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                with patch.object(Path, "read_text", return_value=payload):
                    with self.assertRaises(ValueError):
                        BuffManager._read_pack_manifest(folder)

    def test_buff_file_requires_uniform_interface(self):
        engine = make_engine(("A", "B"))
        manager = BuffManager(engine)
        with patch(
            "clapgame.plugins.buffs.manager._load_buff_module",
            return_value=types.SimpleNamespace(),
        ):
            with self.assertRaises(ValueError):
                manager.load_packs()
        self.assertEqual(manager.loaded_packs, [])

    def test_selection_order_is_random_and_permutation(self):
        orders = set()
        for seed in range(20):
            engine = make_engine(("A", "B", "C", "D"))
            engine.register_plugin("buffs")
            manager = engine.buff_manager
            manager.start_selection(list(engine.players), rng=random.Random(seed))
            self.assertEqual(sorted(manager.selection_order), ["A", "B", "C", "D"])
            orders.add(tuple(manager.selection_order))
        self.assertGreater(len(orders), 1)

        # 相同种子得到相同顺序。
        expected = ["A", "B", "C", "D"]
        random.Random(123).shuffle(expected)
        engine = make_engine(("A", "B", "C", "D"))
        engine.register_plugin("buffs")
        manager = engine.buff_manager
        manager.start_selection(list(engine.players), rng=random.Random(123))
        self.assertEqual(manager.selection_order, expected)

    def test_choose_enforces_order_and_unique_character(self):
        engine = make_engine(("A", "B"))
        engine.register_plugin("buffs")
        manager = engine.buff_manager
        manager.add_buff(
            BuffDefinition(
                buff_id="furina_alt",
                character="芙宁娜",
                title="测试重复角色",
                pack="test",
            )
        )
        manager.start_selection(list(engine.players), order=["A", "B"])

        with self.assertRaises(InvalidActionError):
            manager.choose("B", "furina")
        with self.assertRaises(InvalidActionError):
            manager.choose("A", "missing")

        manager.choose("A", "furina")
        with self.assertRaises(InvalidActionError):
            manager.choose("B", "furina")
        with self.assertRaises(InvalidActionError):
            manager.choose("B", "furina_alt")

        manager.choose("B", "wanderer")
        self.assertFalse(manager.selection_active)
        self.assertEqual(manager.assignments, {"A": "furina", "B": "wanderer"})
        self.assertEqual(manager.taken_characters, {"芙宁娜", "流浪者"})

    def test_more_players_than_buffs_skip_remaining_players(self):
        engine = make_engine(("A", "B", "C", "D", "E", "F"))
        engine.register_plugin("buffs")
        manager = engine.buff_manager
        manager.start_selection(list(engine.players), order=list("ABCDEF"))
        for pid, buff_id in zip("ABCD", ("furina", "wanderer", "nahida", "shenhe")):
            manager.choose(pid, buff_id)
        self.assertFalse(manager.selection_active)
        self.assertIsNone(manager.buff_id_of("E"))
        self.assertIsNone(manager.buff_id_of("F"))
        self.assertIsNone(manager.player_view("E"))

    def test_describe_buff_and_placeholder_formatting(self):
        engine = make_engine(("A", "B"))
        engine.register_plugin("buffs")
        manager = engine.buff_manager

        for buff_id in BUFFS:
            with self.subTest(buff_id=buff_id):
                for skill in manager.describe_buff(buff_id)["skills"]:
                    self.assertNotIn("tag", skill)
                    self.assertEqual(skill["text"], f"{skill['name']}：{skill['description']}")

        furina = manager.describe_buff("furina")
        self.assertEqual(furina["header"], "芙宁娜·众水的颂诗（阵营：枫丹）")
        self.assertIn("生命值上限+1", furina["skills"][0]["description"])
        self.assertIn("\n正义：本角色生命值上限+1。", furina["full_text"])

        nahida = manager.describe_buff("nahida")
        skill = nahida["skills"][0]
        self.assertEqual(skill["skill_id"], "suowen")
        self.assertEqual(skill["kind"], "active")
        self.assertFalse(skill["action_usable"])
        self.assertEqual(skill["trigger"], "before_damage")
        self.assertIn("3回合最多发动1次", skill["description"])

        wanderer = manager.describe_buff("wanderer")["skills"][0]
        self.assertIn("成为其他人的攻击类技能目标", wanderer["description"])
        self.assertIn("未因此技能受到伤害", wanderer["description"])
        self.assertIn("每回合至多获得1点", wanderer["description"])
        self.assertIn("消耗1点空居", wanderer["description"])
        self.assertIn("多段攻击逐段判断", wanderer["description"])

        # 未声明的占位符保持原样。
        self.assertEqual(manager.format_text("x={unknown}", {"a": 1}), "x={unknown}")

    def test_number_modifiers_change_text_and_effective_values(self):
        engine = make_engine(("A", "B"))
        engine.register_plugin("buffs")
        manager = engine.buff_manager
        manager.add_number_modifier(
            "furina",
            "hp_bonus",
            1,
            source_buff_id="shenhe",
            description="申鹤使芙宁娜生命上限再+1",
        )
        manager.add_number_modifier("shenhe", "per_ally", 1)
        manager.add_number_modifier("nahida", "cooldown", lambda m, b, k: 2)

        self.assertEqual(manager.effective_numbers("furina")["hp_bonus"], 1)
        self.assertEqual(manager.effective_numbers("shenhe")["per_ally"], 2)
        self.assertEqual(manager.effective_numbers("nahida")["cooldown"], 5)

        manager.start_selection(list(engine.players), order=["A", "B"])
        manager.choose("A", "shenhe")
        manager.choose("B", "furina")

        self.assertEqual(manager.effective_numbers("furina")["hp_bonus"], 2)
        furina = manager.describe_buff("furina")
        self.assertEqual(furina["header"], "芙宁娜·众水的颂诗（阵营：枫丹）")
        self.assertIn("生命值上限+2", furina["skills"][0]["description"])
        self.assertEqual(engine.players["B"].max_hp, 3)
        self.assertEqual(engine.players["B"].hp, 3)
        # 数值下限为 0。
        manager.add_number_modifier("wanderer", "kongju_max", -10)
        self.assertEqual(manager.effective_numbers("wanderer")["kongju_max"], 0)


class BaseBuffEffectTests(unittest.TestCase):
    def test_furina_increases_max_and_current_hp(self):
        engine, manager = make_buff_engine(("A", "B"), max_hp=1, order=["A", "B"])
        choose_all(manager, {"A": "furina", "B": "wanderer"})
        self.assertEqual(engine.players["A"].max_hp, 2)
        self.assertEqual(engine.players["A"].hp, 2)
        self.assertEqual(engine.players["B"].max_hp, 1)

    def test_shenhe_boosts_damage_by_other_alive_players_capped(self):
        engine, manager = make_buff_engine(
            ("A", "B", "C"), {"A": {"knives": 1}}, max_hp=5, order=list("ABC")
        )
        choose_all(manager, {"A": "shenhe", "B": "furina", "C": "wanderer"})
        engine.submit("A", "杀", targets=["B"], params={"knives": 1})
        engine.submit("B", "买刀")
        engine.submit("C", "买刀")
        result = engine.resolve_turn()
        # 除自己外有 2 名存活玩家：1 + 2 = 3 点。
        self.assertEqual(result.final_damage["B"], 3)
        self.assertTrue(any("仰灵威召将役咒" in log for log in result.logs))

        # 4 人局：除自己 3 人，但至多计算 2 人。
        engine2, manager2 = make_buff_engine(
            ("A", "B", "C", "D"),
            {"A": {"knives": 1}},
            max_hp=5,
            order=list("ABCD"),
        )
        choose_all(manager2, {"A": "shenhe", "B": "furina", "C": "wanderer", "D": "nahida"})
        engine2.submit("A", "杀", targets=["B"], params={"knives": 1})
        for pid in "BCD":
            engine2.submit(pid, "买刀")
        result2 = engine2.resolve_turn()
        self.assertEqual(result2.final_damage["B"], 3)

    def test_shenhe_and_fireball_boost_each_segment_before_reversal(self):
        for plugins in (("example", "buffs"), ("buffs", "example")):
            with self.subTest(plugins=plugins):
                engine = make_engine(
                    ("A", "B", "C"),
                    {"A": {"mana": 1}, "B": {"knives": 1}, "C": {"electricity": 1}},
                    max_hp=4,
                )
                for plugin in plugins:
                    engine.register_plugin(plugin)
                manager = engine.buff_manager
                manager.start_selection(list("ABC"), order=list("ABC"))
                choose_all(manager, {"A": "shenhe", "B": "furina", "C": "wanderer"})
                engine.submit("A", "火球", targets=["C"])
                engine.submit("B", "杀", targets=["C"], params={"knives": 1})
                engine.submit("C", "反转")
                result = engine.resolve_turn()
                self.assertEqual(result.final_segments, {"A": (4, 4), "B": (1,), "C": ()})
                self.assertEqual(result.hp_loss, {"A": 2, "B": 1})

    def test_shenhe_boost_is_carried_in_her_part_and_splits_on_reversal(self):
        engine, manager = make_buff_engine(
            ("A", "B", "C"),
            {"A": {"knives": 1}, "B": {"knives": 1}, "C": {"electricity": 1}},
            max_hp=5,
            order=list("ABC"),
        )
        choose_all(manager, {"A": "shenhe", "B": "furina", "C": "wanderer"})
        merged: list = []
        engine.on(
            EventPhase.ATTACK_VS_ATTACK_RESOLVED,
            lambda ctx: merged.extend(ctx.packets),
        )

        engine.submit("A", "杀", targets=["C"], params={"knives": 1})
        engine.submit("B", "杀", targets=["C"], params={"knives": 1})
        engine.submit("C", "反转")
        result = engine.resolve_turn()

        # 申鹤 A 的 1 点攻击先在自己的原始伤害包上获得 +2（共 3 点）；
        # 与 B 的 1 点合并为 (4,) 的整股攻击，贡献拆分为 A:3、B:1。
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].segments, (4,))
        self.assertEqual(
            {part.source: part.segments for part in merged[0].parts},
            {"A": (3,), "B": (1,)},
        )
        # C 反转后按原贡献拆回：增伤 2 点只跟随 A 的贡献，A 承受 3，B 承受 1。
        self.assertEqual(result.final_damage, {"A": 3, "B": 1, "C": 0})
        self.assertEqual(result.final_segments["A"], (3,))
        self.assertEqual(result.final_segments["B"], (1,))

    def test_wanderer_gains_kongju_then_immunizes_next_damage(self):
        engine, manager = make_buff_engine(
            ("A", "B"),
            {"B": {"knives": 3}},
            max_hp=1,
            order=["A", "B"],
        )
        choose_all(manager, {"A": "wanderer", "B": "furina"})
        state = manager.player_state("A")

        # 第 1 回合：受到攻击但被防御完全抵消 -> 获得空居。
        engine.submit("A", "防御", params={"electricity": 0})
        engine.submit("B", "杀", targets=["A"], params={"knives": 1})
        result = engine.resolve_turn()
        self.assertEqual(result.final_damage.get("A", 0), 0)
        self.assertEqual(state.get("kongju"), 1)
        self.assertTrue(any("获得“空居”" in log for log in result.logs))

        # 第 2 回合：即将受伤时移除空居并免疫。
        engine.submit("A", "买刀")
        engine.submit("B", "杀", targets=["A"], params={"knives": 1})
        result = engine.resolve_turn()
        self.assertEqual(result.final_damage.get("A", 0), 0)
        self.assertEqual(state.get("kongju"), 0)
        self.assertTrue(engine.players["A"].alive)
        self.assertTrue(any("免疫本次伤害" in log for log in result.logs))

        # 第 3 回合：没有空居，正常受伤死亡。
        engine.submit("A", "买刀")
        engine.submit("B", "杀", targets=["A"], params={"knives": 1})
        result = engine.resolve_turn()
        self.assertEqual(result.final_damage["A"], 1)
        self.assertFalse(engine.players["A"].alive)

    def test_wanderer_does_not_gain_when_not_attacked_or_removal_disabled(self):
        engine, manager = make_buff_engine(
            ("A", "B"),
            {"B": {"knives": 2}},
            max_hp=1,
            order=["A", "B"],
        )
        manager.add_number_modifier("wanderer", "kongju_remove", -1)
        choose_all(manager, {"A": "wanderer", "B": "furina"})
        state = manager.player_state("A")

        # 未被攻击，不获得空居。
        engine.submit("A", "买刀")
        engine.submit("B", "买刀")
        engine.resolve_turn()
        self.assertEqual(state.get("kongju", 0), 0)

        # 获得空居后，消耗点数为 0 时不能免疫。
        engine.submit("A", "防御", params={"electricity": 0})
        engine.submit("B", "杀", targets=["A"], params={"knives": 1})
        engine.resolve_turn()
        self.assertEqual(state.get("kongju"), 1)
        engine.submit("A", "买刀")
        engine.submit("B", "杀", targets=["A"], params={"knives": 1})
        result = engine.resolve_turn()
        self.assertEqual(result.final_damage["A"], 1)
        self.assertFalse(engine.players["A"].alive)
        self.assertEqual(state.get("kongju"), 1)

    def test_nahida_asks_and_transfers_damage_with_cooldown(self):
        engine, manager = make_buff_engine(
            ("A", "B", "C"),
            {"B": {"knives": 2}},
            max_hp=1,
            order=["A", "B", "C"],
        )
        choose_all(manager, {"A": "nahida", "B": "furina", "C": "wanderer"})
        questions: list[dict] = []

        def provider(question, timeout):
            questions.append(dict(question))
            self.assertEqual(timeout, 15.0)
            return {"use": True, "target": "C"}

        manager.question_provider = provider

        # 第 1 回合：B 攻击 A，A 发动所闻遍计把伤害转给 C。
        engine.submit("A", "买刀")
        engine.submit("B", "杀", targets=["A"], params={"knives": 1})
        engine.submit("C", "买刀")
        result = engine.resolve_turn()
        self.assertEqual(len(questions), 1)
        question = questions[0]
        self.assertEqual(question["kind"], "buff_triggered_skill")
        self.assertEqual(question["player_id"], "A")
        self.assertEqual(question["skill_id"], "suowen")
        self.assertNotIn("tag", question)
        self.assertTrue(question["requires_target"])
        self.assertEqual({t["id"] for t in question["targets"]}, {"B", "C"})
        self.assertIn("所闻遍计", question["prompt"])
        self.assertEqual(result.final_damage.get("A", 0), 0)
        self.assertEqual(result.final_damage.get("C", 0), 1)
        self.assertTrue(engine.players["A"].alive)
        self.assertFalse(engine.players["C"].alive)
        self.assertTrue(any("所闻遍计" in log for log in result.logs))

        # 第 2 回合：仍在冷却中（3 回合内最多 1 次），不再询问，A 自己受伤死亡。
        engine.submit("A", "买刀")
        engine.submit("B", "杀", targets=["A"], params={"knives": 1})
        result = engine.resolve_turn()
        self.assertEqual(len(questions), 1)
        self.assertEqual(result.final_damage["A"], 1)
        self.assertFalse(engine.players["A"].alive)

    def test_nahida_decline_and_timeout_do_not_transfer(self):
        engine, manager = make_buff_engine(
            ("A", "B", "C"),
            {"B": {"knives": 1}},
            max_hp=1,
            order=["A", "B", "C"],
        )
        choose_all(manager, {"A": "nahida", "B": "furina", "C": "wanderer"})
        manager.question_provider = lambda question, timeout: None

        engine.submit("A", "买刀")
        engine.submit("B", "杀", targets=["A"], params={"knives": 1})
        engine.submit("C", "买刀")
        result = engine.resolve_turn()
        self.assertEqual(result.final_damage["A"], 1)
        self.assertFalse(engine.players["A"].alive)
        self.assertTrue(any("未发动（超时）" in log for log in result.logs))

        # 放弃（use=False）同样不转移。
        engine2, manager2 = make_buff_engine(
            ("A", "B", "C"),
            {"B": {"knives": 1}},
            max_hp=1,
            order=["A", "B", "C"],
        )
        choose_all(manager2, {"A": "nahida", "B": "furina", "C": "wanderer"})
        manager2.question_provider = lambda question, timeout: {"use": False}
        engine2.submit("A", "买刀")
        engine2.submit("B", "杀", targets=["A"], params={"knives": 1})
        engine2.submit("C", "买刀")
        result2 = engine2.resolve_turn()
        self.assertEqual(result2.final_damage["A"], 1)
        self.assertFalse(engine2.players["A"].alive)
        self.assertTrue(any("未发动（放弃）" in log for log in result2.logs))

    def test_nahida_not_asked_when_merged_attack_vs_attack_leaves_no_damage(self):
        engine, manager = make_buff_engine(
            ("A", "B"),
            {"A": {"knives": 2}, "B": {"knives": 2}},
            max_hp=1,
            order=["A", "B"],
        )
        choose_all(manager, {"A": "nahida", "B": "furina"})
        questions: list[dict] = []
        manager.question_provider = lambda question, timeout: (
            questions.append(dict(question)) or {"use": True, "target": "B"}
        )

        engine.submit("A", "杀", targets=["B"], params={"knives": 2})
        engine.submit("B", "杀", targets=["A"], params={"knives": 2})
        result = engine.resolve_turn()

        # 双方各 2 点单段攻击按段位相减后均为 0，A 原本不会受伤，不询问。
        self.assertEqual(questions, [])
        self.assertEqual(result.final_damage, {"A": 0, "B": 0})
        self.assertTrue(engine.players["A"].alive)
        self.assertTrue(engine.players["B"].alive)

    def test_nahida_not_asked_when_unconditional_defense_cancels_incoming(self):
        engine, manager = make_buff_engine(
            ("A", "B"),
            {"B": {"black_hole": 1}},
            max_hp=1,
            order=["A", "B"],
        )
        choose_all(manager, {"A": "nahida", "B": "furina"})
        questions: list[dict] = []
        manager.question_provider = lambda question, timeout: (
            questions.append(dict(question)) or {"use": True, "target": "B"}
        )

        engine.submit("A", "拜佛")
        engine.submit("B", "黑洞", targets=["A"])
        result = engine.resolve_turn()

        # 只有一次黑洞时，拜佛可以完全挡住，不需要询问。
        self.assertEqual(questions, [])
        self.assertEqual(result.final_damage, {"A": 0, "B": 0})
        self.assertTrue(engine.players["A"].alive)

    def test_nahida_transfers_both_knives_and_the_blocked_black_hole(self):
        engine, manager = make_buff_engine(
            tuple("ABCD"), {"A": {"knives": 2}, "C": {"black_hole": 1}}, max_hp=3
        )
        choose_all(manager, {"A": "furina", "B": "nahida", "C": "wanderer", "D": "shenhe"})
        manager.question_provider = lambda question, timeout: {"use": True, "target": "D"}
        engine.submit("A", "杀", targets=["B"], params={"knives": 2})
        engine.submit("B", "拜佛")
        engine.submit("C", "黑洞", targets=["B"])
        engine.submit("D", "买刀")
        result = engine.resolve_turn()
        self.assertEqual(result.final_segments["B"], ())
        self.assertEqual(result.final_segments["D"], (4,))
        self.assertEqual(result.hp_loss, {"D": 1})
        self.assertEqual(
            [(part.source, part.skill_id, part.amount) for part in result.packets[0].parts],
            [("A", "kill", 2), ("C", "black_hole", 2)],
        )
        self.assertEqual(sum("玩家 B 无视了" in line for line in result.logs), 1)

    def test_nahida_transfer_uses_the_targets_remaining_black_hole_defense(self):
        for targets, damage in ((["B"], 1), (["B", "D"], 3)):
            with self.subTest(targets=targets):
                engine, manager = make_buff_engine(
                    tuple("ABCD"), {"A": {"knives": 2}, "C": {"black_hole": 1}}, max_hp=3
                )
                choose_all(manager, {"A": "furina", "B": "nahida", "C": "wanderer", "D": "shenhe"})
                manager.question_provider = lambda question, timeout: {"use": True, "target": "D"}
                engine.submit("A", "杀", targets=["B"], params={"knives": 2})
                engine.submit("B", "拜佛")
                engine.submit("C", "黑洞", targets=targets)
                engine.submit("D", "拜佛")
                result = engine.resolve_turn()
                # D 若已挡下直接打向自己的黑洞，就只能用 1 点防御系数抵扣转来的攻击。
                self.assertEqual(result.final_segments["D"], (damage,))
                self.assertEqual(sum("玩家 D 无视了" in line for line in result.logs), 1)

    def test_nahida_transfer_preserves_blocked_attack_bonus_and_order(self):
        engine, manager = make_buff_engine(
            tuple("CABD"), {"C": {"black_hole": 1}, "A": {"knives": 2}, "D": {"knives": 2}}
        )
        choose_all(manager, {"A": "furina", "B": "nahida", "C": "shenhe", "D": "wanderer"})
        manager.question_provider = lambda question, timeout: {"use": True, "target": "D"}
        engine.submit("C", "黑洞", targets=["B"])
        engine.submit("A", "杀", targets=["B"], params={"knives": 2})
        engine.submit("B", "拜佛")
        engine.submit("D", "杀", targets=["A"], params={"knives": 2})
        result = engine.resolve_turn()
        # C 的黑洞增伤至 4 点且排在最前，D 的两刀先抵消其中 2 点。
        self.assertEqual(result.final_segments["D"], (4,))
        self.assertEqual(
            [(part.source, part.amount) for part in result.packets[0].parts],
            [("C", 2), ("A", 2)],
        )

    def test_nahida_transfers_only_the_attack_that_breaks_through(self):
        for skill, params in (("防御", {}), ("杀", {"knives": 2})):
            with self.subTest(skill=skill):
                engine, manager = make_buff_engine(
                    tuple("ABCD"), {pid: {"knives": 2} for pid in "ABC"}, max_hp=3
                )
                choose_all(manager, {"A": "nahida", "B": "furina", "C": "wanderer", "D": "shenhe"})
                manager.question_provider = lambda q, t: {"use": True, "target": "D"}
                engine.submit("A", skill, targets=["B"] if skill == "杀" else [], params=params)
                engine.submit("B", "杀", targets=["A"], params={"knives": 1})
                engine.submit("C", "杀", targets=["A"], params={"knives": 2})
                engine.submit("D", "买刀")
                result = engine.resolve_turn()
                self.assertEqual(result.final_segments["A"], ())
                self.assertEqual(result.final_segments["D"], (2,))
                hits = [p for p in result.packets if p.target == "D"]
                self.assertEqual([hit.source for hit in hits], ["C"])

    def test_nahida_distinguishes_two_attacks_from_the_same_skill(self):
        engine, manager = make_buff_engine(
            tuple("ABC"), {"A": {"electricity": 1}, "B": {"knives": 2}}, max_hp=4
        )
        choose_all(manager, {"A": "nahida", "B": "furina", "C": "wanderer"})
        manager.question_provider = lambda q, t: {"use": True, "target": "C"}

        def add_second_attack(ctx):
            ctx.attacks.append(replace(ctx.attacks[0], segments=(1, 2)))

        engine.on(EventPhase.ATTACKS_MODIFIED, add_second_attack)
        engine.submit("A", "防御", params={"electricity": 1})
        engine.submit("B", "杀", targets=["A"], params={"knives": 2})
        engine.submit("C", "买刀")
        result = engine.resolve_turn()
        # 第一段的 3 点全部被挡下。只有第二次攻击的第二段能造成伤害，整次转移。
        self.assertEqual(result.final_segments, {"A": (), "B": (), "C": (1, 2)})

    def test_nahida_preview_does_not_spend_one_use_defense(self):
        engine, manager = make_buff_engine(
            tuple("ABC"), {"B": {"knives": 1}, "C": {"black_hole": 1}}
        )
        choose_all(manager, {"A": "nahida", "B": "furina", "C": "wanderer"})
        manager.question_provider = lambda question, timeout: self.fail(question)
        engine.submit("A", "拜佛")
        engine.submit("B", "杀", targets=["A"], params={"knives": 1})
        engine.submit("C", "黑洞", targets=["A"])
        result = engine.resolve_turn()
        self.assertEqual(result.final_damage["A"], 0)
        self.assertEqual(sum("玩家 A 无视了" in line for line in result.logs), 1)

    def test_nahida_keeps_absorbed_discharge_when_transferring_other_attacks(self):
        engine, manager = make_buff_engine(
            tuple("ABCD"), {"A": {"knives": 2}, "C": {"electricity": 2}}, max_hp=3
        )
        choose_all(manager, {"A": "furina", "B": "nahida", "C": "wanderer", "D": "shenhe"})
        manager.question_provider = lambda question, timeout: {"use": True, "target": "D"}
        engine.submit("A", "杀", targets=["B"], params={"knives": 2})
        engine.submit("B", "充电")
        engine.submit("C", "放电", targets=["B"], params={"electricity": 2})
        engine.submit("D", "买刀")
        result = engine.resolve_turn()
        self.assertEqual(engine.players["B"].electricity, 3)
        self.assertEqual(engine.players["D"].electricity, 0)
        self.assertEqual(result.final_segments["D"], (2,))
        self.assertEqual(result.final_segments["B"], ())
        self.assertEqual([part.skill_id for part in result.packets[0].parts], ["kill"])

    def test_wanderer_gains_for_targeted_discharge_without_a_hit(self):
        engine, manager = make_buff_engine(("A", "B"), {"A": {"electricity": 2}})
        choose_all(manager, {"A": "furina", "B": "wanderer"})
        engine.submit("A", "放电", targets=["B"], params={"electricity": 2})
        engine.submit("B", "充电")
        result = engine.resolve_turn()
        self.assertEqual(engine.players["B"].electricity, 3)
        self.assertEqual(result.attack_hits, ())
        self.assertEqual(result.final_damage["B"], 0)
        self.assertEqual(manager.player_state("B").get("kongju", 0), 1)

    def test_wanderer_gains_once_for_multiple_default_targets_and_caps_at_one(self):
        engine, manager = make_buff_engine(
            tuple("ABC"), {pid: {"electricity": 2} for pid in "AC"}
        )
        choose_all(manager, {"A": "furina", "B": "wanderer", "C": "nahida"})
        for expected_gains in (1, 0):
            engine.submit("A", "放电", params={"electricity": 1})
            engine.submit("B", "充电")
            engine.submit("C", "放电", params={"electricity": 1})
            result = engine.resolve_turn()
            self.assertEqual(manager.player_state("B")["kongju"], 1)
            self.assertEqual(sum("获得“空居”" in log for log in result.logs), expected_gains)

    def test_wanderer_uses_kongju_from_absorption_against_a_simultaneous_kill(self):
        engine, manager = make_buff_engine(
            tuple("ABC"), {"A": {"electricity": 2}, "C": {"knives": 2}}, max_hp=2
        )
        choose_all(manager, {"A": "furina", "B": "wanderer", "C": "nahida"})
        engine.submit("A", "放电", targets=["B"], params={"electricity": 2})
        engine.submit("B", "充电")
        engine.submit("C", "杀", targets=["B"], params={"knives": 1})
        result = engine.resolve_turn()

        self.assertEqual(result.final_segments["B"], ())
        self.assertEqual(engine.players["B"].electricity, 3)
        self.assertEqual(manager.player_state("B")["kongju"], 0)
        self.assertEqual([(p.source, p.skill_id) for p in result.attack_hits], [("C", "kill")])

        engine.submit("A", "买刀")
        engine.submit("B", "买刀")
        engine.submit("C", "杀", targets=["B"], params={"knives": 1})
        result = engine.resolve_turn()
        self.assertEqual(result.final_damage["B"], 1)
        self.assertEqual(manager.player_state("B")["kongju"], 0)

    def test_wanderer_checks_damage_per_caster_after_merged_defense(self):
        # 两人各 2 刀时，A 的贡献被完全抵扣，先获得空居再免疫 C 的贡献。
        for knives, expected_damage, expected_kongju in ((1, 0, 1), (2, 0, 0), (3, 4, 0)):
            with self.subTest(knives=knives):
                engine, manager = make_buff_engine(
                    tuple("ABC"), {pid: {"knives": knives} for pid in "AC"}, max_hp=2
                )
                choose_all(manager, {"A": "furina", "B": "wanderer", "C": "nahida"})
                engine.submit("A", "杀", targets=["B"], params={"knives": knives})
                engine.submit("B", "防御")
                engine.submit("C", "杀", targets=["B"], params={"knives": knives})
                result = engine.resolve_turn()
                self.assertEqual(result.final_damage["B"], expected_damage)
                self.assertEqual(manager.player_state("B").get("kongju", 0), expected_kongju)
                self.assertEqual(sum("获得“空居”" in line for line in result.logs), int(knives <= 2))

    def test_wanderer_gains_then_spends_kongju_when_one_fireball_segment_is_blocked(self):
        for skill, params in (("防御", {}), ("杀", {"knives": 2})):
            with self.subTest(skill=skill):
                engine, manager = make_buff_engine(
                    ("A", "B"), {"A": {"mana": 1}, "B": {"knives": 2}}
                )
                engine.register_plugin("example")
                choose_all(manager, {"A": "furina", "B": "wanderer"})
                engine.submit("A", "火球", targets=["B"])
                engine.submit("B", skill, params=params)
                result = engine.resolve_turn()

                self.assertEqual(result.final_segments["B"], ())
                self.assertEqual(result.final_damage["B"], 0)
                self.assertNotIn("B", result.hp_loss)
                self.assertTrue(engine.players["B"].alive)
                self.assertEqual(manager.player_state("B")["kongju"], 0)
                events = [line for line in result.logs if "「久世」" in line]
                self.assertEqual(len(events), 2)
                self.assertIn("获得“空居”", events[0])
                self.assertIn("消耗 1 点空居", events[1])

    def test_wanderer_partial_reduction_of_a_single_segment_does_not_grant_kongju(self):
        engine, manager = make_buff_engine(("A", "B"), {"A": {"knives": 3}}, max_hp=2)
        choose_all(manager, {"A": "furina", "B": "wanderer"})
        engine.submit("A", "杀", targets=["B"], params={"knives": 3})
        engine.submit("B", "防御")
        result = engine.resolve_turn()
        self.assertEqual(result.final_segments["B"], (1,))
        self.assertEqual(manager.player_state("B").get("kongju", 0), 0)

    def test_nahida_does_not_prompt_for_prevented_damage(self):
        for defense, cost in (
            ("防御", {"electricity": 0}),
            ("反转", {}),
            ("弹反", {}),
            ("充电", {}),
        ):
            with self.subTest(defense=defense):
                engine, manager = make_buff_engine(
                    ("A", "B"),
                    {"A": {"electricity": 1, "water": 2}, "B": {"electricity": 2}},
                    max_hp=3,
                )
                choose_all(manager, {"A": "nahida", "B": "furina"})
                manager.question_provider = lambda question, timeout: self.fail(question)
                engine.submit("A", defense, params=cost)
                engine.submit("B", "放电", targets=["A"], params={"electricity": 2})
                result = engine.resolve_turn()
                self.assertEqual(result.final_damage["A"], 0)
                self.assertNotIn("use_turns", manager.player_state("A"))

    def test_nahida_transfers_self_damage_without_an_incoming_attack(self):
        engine, manager = make_buff_engine(
            ("A", "B"), {"A": {"placed_blade": 1}}, max_hp=3
        )
        choose_all(manager, {"A": "nahida", "B": "furina"})
        questions = []

        def transfer(question, timeout):
            questions.append(question)
            return {"use": True, "target": "B"}

        manager.question_provider = transfer
        engine.submit("A", "切割", params={"placed_blade": 1}, use_self_damage=True)
        engine.submit("B", "防御")
        result = engine.resolve_turn()
        self.assertEqual(len(questions), 1)
        self.assertIn("会对你造成伤害的攻击", questions[0]["description"])
        self.assertIn("自伤", questions[0]["description"])
        self.assertEqual(result.final_segments, {"A": (), "B": (2,)})
        self.assertEqual(result.packets[0].damage_type, "self")
        self.assertTrue(result.packets[0].pierce)
        self.assertEqual(manager.player_state("A")["use_turns"], [1])

    def test_nahida_transfers_ordinary_and_self_damage_together(self):
        engine, manager = make_buff_engine(
            ("A", "B", "C"), {"A": {"knives": 1}, "B": {"knives": 2}}, max_hp=3
        )
        choose_all(manager, {"A": "nahida", "B": "furina", "C": "wanderer"})
        manager.question_provider = lambda question, timeout: {"use": True, "target": "C"}
        engine.submit("A", "杀", params={"knives": 1}, use_self_damage=True)
        engine.submit("B", "杀", targets=["A"], params={"knives": 2})
        engine.submit("C", "买刀")
        result = engine.resolve_turn()
        self.assertEqual(result.final_segments, {"A": (), "B": (), "C": (2, 1)})
        self.assertEqual(result.hp_loss["C"], 2)
        self.assertEqual(manager.player_state("A")["use_turns"], [1])

    def test_nahida_transfers_reflections_but_not_self_damage_already_redirected(self):
        for self_damage in (False, True):
            with self.subTest(self_damage=self_damage):
                engine, manager = make_buff_engine(
                    ("A", "B", "C"), {"A": {"knives": 1}, "B": {"electricity": 1}}, max_hp=3
                )
                choose_all(manager, {"A": "nahida", "B": "furina", "C": "wanderer"})
                questions = []

                def transfer(question, timeout):
                    questions.append(question)
                    return {"use": True, "target": "C"}

                manager.question_provider = transfer
                engine.submit("A", "杀", targets=["B"], params={"knives": 1}, use_self_damage=self_damage)
                engine.submit("B", "反转")
                engine.submit("C", "买刀")
                result = engine.resolve_turn()
                if self_damage:
                    self.assertEqual(questions, [])
                    self.assertEqual(result.final_damage, {"A": 0, "B": 1, "C": 0})
                else:
                    self.assertEqual(len(questions), 1)
                    self.assertEqual(result.final_damage, {"A": 0, "B": 0, "C": 1})

    def test_nahida_asked_when_merged_incoming_exceeds_her_defense(self):
        engine, manager = make_buff_engine(
            ("A", "B", "C"),
            {
                "A": {"knives": 2},
                "B": {"knives": 2},
                "C": {"knives": 2},
            },
            max_hp=2,
            order=list("ABC"),
        )
        choose_all(manager, {"A": "nahida", "B": "furina", "C": "wanderer"})
        questions: list[dict] = []
        manager.question_provider = lambda question, timeout: (
            questions.append(dict(question)) or {"use": False}
        )

        engine.submit("A", "杀", targets=["B"], params={"knives": 2})
        engine.submit("B", "杀", targets=["A"], params={"knives": 2})
        engine.submit("C", "杀", targets=["A"], params={"knives": 2})
        result = engine.resolve_turn()

        # A 的防守序列为 (2,)；B、C 对 A 的各 2 点攻击先合并为 (4,)，
        # 相减后 A 原本会受到 (2,) 的伤害，因此必须询问。
        self.assertEqual(len(questions), 1)
        self.assertEqual(questions[0]["player_id"], "A")
        self.assertEqual(result.final_segments["A"], (2,))
        self.assertEqual(result.final_damage["A"], 2)
        self.assertEqual(result.hp_loss["A"], 1)

    def test_nahida_transfer_retargets_before_merge_and_target_attack_defends(self):
        engine, manager = make_buff_engine(
            ("A", "B", "C"),
            {"B": {"knives": 2}, "C": {"knives": 2}},
            max_hp=5,
            order=["A", "B", "C"],
        )
        choose_all(manager, {"A": "nahida", "B": "furina", "C": "wanderer"})
        manager.question_provider = lambda question, timeout: {
            "use": True,
            "target": "C",
        }

        engine.submit("A", "买刀")
        engine.submit("B", "杀", targets=["A"], params={"knives": 2})
        engine.submit("C", "杀", targets=["B"], params={"knives": 2})
        result = engine.resolve_turn()

        # 转移只把 B→A 改目标为 B→C，合并发生在之后：
        # C 的防守序列含自己的 2 点攻击，抵消转移来的 2 点；
        # B 的 2 点攻击同样抵消 C→B 的 2 点，双方均无最终伤害。
        self.assertEqual(result.final_damage, {"A": 0, "B": 0, "C": 0})
        self.assertEqual(result.packets, ())
        self.assertTrue(any("所闻遍计" in log for log in result.logs))

    def test_nahida_transfer_back_is_resolved_by_merged_subtraction(self):
        # 2 人局：B 对 A 造成 2 点伤害，A 把目标改为 B。
        # 合并后 B 的来袭段和防守段都为 2，按段位相减为 0，不损失生命值。
        engine, manager = make_buff_engine(
            ("A", "B"),
            {"B": {"knives": 2}},
            max_hp=1,
            order=["A", "B"],
        )
        choose_all(manager, {"A": "nahida", "B": "furina"})
        manager.question_provider = lambda question, timeout: {
            "use": True,
            "target": "B",
        }
        engine.submit("A", "买刀")
        engine.submit("B", "杀", targets=["A"], params={"knives": 2})
        result = engine.resolve_turn()
        self.assertEqual(result.final_damage.get("A", 0), 0)
        self.assertEqual(result.final_damage.get("B", 0), 0)
        self.assertTrue(engine.players["B"].alive)
        self.assertEqual(engine.players["B"].hp, 2)
        self.assertEqual(result.packets, ())

        # 3 人局：B→B 的 2 点与 C→B 的 1 点合并为 (3,)，对 B 的防守段 (2,)：
        # 溢出 (1,)，B 受到 1 点伤害（生命值 2 → 1）。
        engine3, manager3 = make_buff_engine(
            ("A", "B", "C"),
            {"B": {"knives": 2}, "C": {"electricity": 1}},
            max_hp=1,
            order=["A", "B", "C"],
        )
        choose_all(manager3, {"A": "nahida", "B": "furina", "C": "wanderer"})
        manager3.question_provider = lambda question, timeout: {
            "use": True,
            "target": "B",
        }
        engine3.submit("A", "买刀")
        engine3.submit("B", "杀", targets=["A"], params={"knives": 2})
        engine3.submit("C", "放电", targets=["B"], params={"electricity": 1})
        result3 = engine3.resolve_turn()
        self.assertEqual(result3.final_damage.get("A", 0), 0)
        self.assertEqual(result3.final_damage.get("B", 0), 1)
        self.assertEqual(result3.final_segments["B"], (1,))
        self.assertEqual(result3.hp_loss.get("B", 0), 1)
        self.assertEqual(engine3.players["B"].hp, 1)
        self.assertTrue(engine3.players["B"].alive)

    def test_ask_defaults_and_provider_timeout_argument(self):
        engine, manager = make_buff_engine(("A", "B"), order=["A", "B"])
        choose_all(manager, {"A": "furina", "B": "wanderer"})
        seen: list[tuple[dict, float]] = []

        def provider(question, timeout):
            seen.append((dict(question), timeout))
            return {"use": True}

        manager.question_provider = provider
        response = manager.ask({"kind": "test", "player_id": "A"})
        self.assertEqual(response, {"use": True})
        self.assertEqual(manager.question_timeout, 15.0)
        self.assertEqual(seen[0][1], 15.0)
        self.assertEqual(seen[0][0]["timeout"], 15.0)
        self.assertTrue(seen[0][0]["id"])

        # 没有 provider 时直接放弃。
        manager.question_provider = None
        self.assertIsNone(manager.ask({"kind": "test"}))

    def test_custom_active_skill_registered_and_usable_by_holder(self):
        engine = make_engine(("A", "B"))
        engine.register_plugin("buffs")
        manager = engine.buff_manager
        calls: list[tuple[str, str]] = []
        tester = BuffDefinition(
            buff_id="tester",
            character="测试者",
            title="主动测试",
            attributes={"定位": "测试"},
            numbers={"bonus": 2},
            skills=(
                BuffSkillDefinition(
                    skill_id="strike",
                    name="测试一击",
                    tag="主动",
                    kind="active",
                    action_usable=True,
                    description="测试主动技能，数值 {bonus}。",
                ),
            ),
        )
        manager.add_buff(tester)
        skill = manager.describe_buff("tester")["skills"][0]
        self.assertEqual(skill["tag"], "主动")
        self.assertTrue(skill["text"].startswith("【主动】测试一击："))

        def handler(ctx, action, mgr, buff, skill_def):
            calls.append((action.player_id, skill_def.skill_id))
            ctx.log("[buff] 测试主动技能已执行")

        manager.add_active_skill_handler("tester", "strike", handler)
        manager.start_selection(list(engine.players), order=["A", "B"])
        manager.choose("A", "tester")
        manager.choose("B", "furina")

        skill_id = "buff:tester:strike"
        self.assertIn(skill_id, engine.registry.skills)
        metadata = engine.registry.resolve(skill_id).metadata
        self.assertEqual(metadata.name, "测试一击")
        self.assertIn("数值 2", metadata.description)

        with self.assertRaises(InvalidActionError):
            engine.submit("B", skill_id)
        engine.submit("A", skill_id)
        engine.submit("B", "买刀")
        result = engine.resolve_turn()
        self.assertEqual(calls, [("A", "strike")])
        self.assertTrue(any("测试主动技能已执行" in log for log in result.logs))

    def test_triggered_only_skill_cannot_be_submitted_in_action_phase(self):
        engine, manager = make_buff_engine(("A", "B"), order=["A", "B"])
        choose_all(manager, {"A": "nahida", "B": "furina"})
        self.assertIn("buff:nahida:suowen", engine.registry.skills)
        with self.assertRaises(InvalidActionError):
            engine.submit("A", "buff:nahida:suowen")


class BuffWebSessionTests(unittest.TestCase):
    def test_web_session_selection_and_skill_list(self):
        session = GameSession(player_count=2, starting_knives=1, use_buffs_plugin=True)
        state = session.state()
        buff = state["buff"]
        self.assertTrue(buff["active"])
        self.assertEqual(sorted(buff["order"]), ["A", "B"])
        self.assertFalse(state["can_resolve"])
        with self.assertRaises(ValueError):
            session.submit("A", "买刀")
        with self.assertRaises(ValueError):
            session.resolve()

        picks = {"A": "nahida", "B": "furina"}
        first = buff["current_player"]
        other = next(pid for pid in buff["order"] if pid != first)
        with self.assertRaises(InvalidActionError):
            session.choose_buff(other, picks[other])
        with self.assertRaises(InvalidActionError):
            session.choose_buff(first, "missing")
        for pid in buff["order"]:
            state = session.choose_buff(pid, picks[pid])
            self.assertIn("buff", state["players"][0])
        self.assertFalse(state["buff"]["active"])
        skill_ids = {skill["skill_id"] for skill in state["skills"]}
        self.assertIn("buff:nahida:suowen", skill_ids)
        suowen = next(s for s in state["skills"] if s["skill_id"] == "buff:nahida:suowen")
        self.assertFalse(suowen["action_usable"])
        players = {p["id"]: p for p in state["players"]}
        self.assertEqual(players["A"]["buff"]["buff_id"], "nahida")
        self.assertEqual(players["B"]["buff"]["buff_id"], "furina")
        self.assertEqual(players["B"]["max_hp"], 2)

    def test_web_session_question_flow_between_threads(self):
        session = GameSession(player_count=3, starting_knives=1, use_buffs_plugin=True)
        manager = session.engine.buff_manager
        manager.start_selection(list(session.engine.players), order=["A", "B", "C"])
        session.choose_buff("A", "nahida")
        session.choose_buff("B", "furina")
        session.choose_buff("C", "wanderer")

        session.submit("B", "杀", targets=["A"], params={"knives": 1})
        session.submit("A", "买刀")
        session.submit("C", "买刀")

        result_box: dict[str, object] = {}

        def run_resolve():
            try:
                result_box["state"] = session.resolve()
            except BaseException as exc:  # pragma: no cover - 测试失败时保留异常
                result_box["error"] = exc

        thread = threading.Thread(target=run_resolve, daemon=True)
        thread.start()

        question = None
        deadline = time.time() + 5
        while time.time() < deadline:
            state = session.state()
            question = state["buff"]["question"]
            if question is not None:
                break
            time.sleep(0.02)
        self.assertIsNotNone(question, "应出现待回答的 buff 提问")
        assert question is not None
        self.assertEqual(question["player_id"], "A")
        self.assertGreater(question["remaining"], 0)
        self.assertLessEqual(question["remaining"], 15.0)
        self.assertTrue(question["requires_target"])

        with self.assertRaises(ValueError):
            session.answer_buff({"question_id": "wrong", "use": True, "target": "C"})
        session.answer_buff({"question_id": question["id"], "use": True, "target": "C"})
        thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        if "error" in result_box:
            raise result_box["error"]  # type: ignore[misc]
        final_state = result_box["state"]
        history = final_state["history"][0]  # type: ignore[index]
        self.assertEqual(history["final_damage"].get("A", 0), 0)
        self.assertEqual(history["final_damage"].get("C", 0), 1)
        players = {p["id"]: p for p in final_state["players"]}  # type: ignore[index]
        self.assertTrue(players["A"]["alive"])
        self.assertFalse(players["C"]["alive"])


class RawClient:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader = reader
        self.writer = writer

    async def send(self, payload: dict) -> None:
        self.writer.write(encode_message(payload))
        await self.writer.drain()

    async def recv(self, timeout: float = 3.0) -> dict:
        raw = await asyncio.wait_for(self.reader.readline(), timeout=timeout)
        if not raw:
            raise AssertionError("连接已被服务端关闭")
        return json.loads(raw.decode("utf-8"))

    async def recv_until(self, predicate, timeout: float = 5.0) -> dict:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise AssertionError("等待期望消息超时")
            message = await self.recv(timeout=remaining)
            if predicate(message):
                return message

    async def close(self) -> None:
        self.writer.close()
        try:
            await self.writer.wait_closed()
        except Exception:
            pass


class BuffOnlineTests(unittest.IsolatedAsyncioTestCase):
    async def _connect(self, server: OnlineGameServer, name: str) -> RawClient:
        reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
        client = RawClient(reader, writer)
        self.addAsyncCleanup(client.close)
        await client.send({"type": "hello", "name": name})
        await client.recv_until(lambda m: m.get("type") == "welcome")
        return client

    async def test_online_buff_selection_and_triggered_question(self):
        server = OnlineGameServer(
            host="127.0.0.1",
            port=0,
            max_players=2,
            starting_knives=1,
            plugins=["buffs"],
            hello_timeout=1.0,
            idle_timeout=10.0,
        )
        await server.start()
        self.addAsyncCleanup(server.shutdown)

        client_a = await self._connect(server, "A")
        client_b = await self._connect(server, "B")
        await client_a.recv_until(lambda m: m.get("type") == "lobby_full")
        await client_b.recv_until(lambda m: m.get("type") == "lobby_full")
        await client_a.send({"type": "ready"})
        await client_b.send({"type": "ready"})

        start_a = await client_a.recv_until(lambda m: m.get("type") == "game_start")
        start_b = await client_b.recv_until(lambda m: m.get("type") == "game_start")
        self.assertTrue(start_a["state"]["buff"]["active"])
        self.assertTrue(start_b["state"]["buff"]["active"])
        # 选择期间不会发送 turn_start，也不能出招。
        await client_a.send({"type": "action", "skill_id": "买刀"})
        error = await client_a.recv_until(lambda m: m.get("type") == "error")
        self.assertEqual(error["code"], "INVALID_STATE")

        picks = {"A": "nahida", "B": "furina"}
        order = start_a["state"]["buff"]["order"]
        self.assertEqual(sorted(order), ["A", "B"])
        clients = {"A": client_a, "B": client_b}
        for index, pid in enumerate(order):
            await clients[pid].send({"type": "buff_choose", "buff_id": picks[pid]})
            update_a = await client_a.recv_until(
                lambda m: m.get("type") == "buff_update"
                and m["state"]["buff"]["assignments"].get(pid) == picks[pid]
            )
            await client_b.recv_until(
                lambda m: m.get("type") == "buff_update"
                and m["state"]["buff"]["assignments"].get(pid) == picks[pid]
            )
            self.assertEqual(update_a["selection_active"], index == 0)

        turn_a = await client_a.recv_until(lambda m: m.get("type") == "turn_start")
        turn_b = await client_b.recv_until(lambda m: m.get("type") == "turn_start")
        self.assertEqual(turn_a["state"]["turn"], 1)
        self.assertEqual(turn_b["state"]["turn"], 1)
        players = {p["id"]: p for p in turn_a["state"]["players"]}
        self.assertEqual(players["A"]["buff"]["buff_id"], "nahida")
        self.assertEqual(players["B"]["buff"]["buff_id"], "furina")
        skill_ids = {skill["skill_id"] for skill in turn_a["state"]["skills"]}
        self.assertIn("buff:nahida:suowen", skill_ids)

        # B 用“杀”攻击 A；A 即将受伤时服务端询问，A 选择转移给 B。
        await client_b.send({"type": "action", "skill_id": "杀", "targets": ["A"], "params": {"knives": 1}})
        await client_b.recv_until(lambda m: m.get("type") == "action_accepted")
        await client_a.send({"type": "action", "skill_id": "买刀"})
        await client_a.recv_until(lambda m: m.get("type") == "action_accepted")

        question_msg = await client_a.recv_until(lambda m: m.get("type") == "buff_question")
        question = question_msg["question"]
        self.assertEqual(question["player_id"], "A")
        self.assertEqual(question["skill_id"], "suowen")
        self.assertEqual(question["timeout"], 15.0)
        self.assertGreater(question_msg["expires_at"], time.time())
        await client_a.send(
            {
                "type": "buff_answer",
                "question_id": question["id"],
                "use": True,
                "target": "B",
            }
        )
        result_a = await client_a.recv_until(lambda m: m.get("type") == "turn_result")
        result_b = await client_b.recv_until(lambda m: m.get("type") == "turn_result")
        for message in (result_a, result_b):
            self.assertEqual(message["result"]["final_damage"].get("A", 0), 0)
            # 转移只把 B→A 的目标改为 B→B；合并后来袭段与防守段均为 (1,)，
            # 按段位对齐相减为 0，因此 B 不损失生命值。
            self.assertEqual(message["result"]["final_damage"].get("B", 0), 0)
        players = {p["id"]: p for p in result_a["state"]["players"]}
        self.assertEqual(players["A"]["hp"], 1)
        self.assertEqual(players["B"]["hp"], 2)
        self.assertTrue(any("所闻遍计" in log for log in result_a["result"]["logs"]))
        self.assertEqual(result_a["result"]["ui_events"], [
            {"source": "A", "target": "B", "text": "所闻遍计"}
        ])
        # 结算结束后不再有待回答提问。
        self.assertIsNone(server._buff_question)

    async def test_leave_during_selection_and_question(self):
        server = OnlineGameServer(port=0, max_players=3, starting_knives=1, plugins=["buffs"])
        await server.start()
        self.addAsyncCleanup(server.shutdown)
        clients = {pid: await self._connect(server, pid) for pid in "ABC"}
        for client in clients.values():
            await client.send({"type": "ready"})
        start = await clients["A"].recv_until(lambda m: m["type"] == "game_start")
        first, owner, attacker = start["state"]["buff"]["order"]
        await clients[first].close()
        update = await clients[owner].recv_until(
            lambda m: m["type"] == "buff_update" and m["state"]["buff"]["current_player"] == owner
        )
        self.assertEqual(update["state"]["buff"]["order"], [owner, attacker])
        await clients[owner].send({"type": "buff_choose", "buff_id": "nahida"})
        await clients[attacker].recv_until(
            lambda m: m["type"] == "buff_update" and m["state"]["buff"]["current_player"] == attacker
        )
        await clients[attacker].send({"type": "buff_choose", "buff_id": "furina"})
        await clients[owner].recv_until(lambda m: m["type"] == "turn_start")
        await clients[owner].send({"type": "action", "skill_id": "buy_knife"})
        await clients[attacker].send({
            "type": "action", "skill_id": "kill", "targets": [owner], "params": {"knives": 1},
        })
        await clients[attacker].recv_until(lambda m: m["type"] == "buff_question")
        await clients[owner].close()
        result = await clients[attacker].recv_until(lambda m: m["type"] == "turn_result")
        self.assertEqual(result["winner"], attacker)
        self.assertNotIn(owner, result["state"]["buff"]["assignments"])
        self.assertIsNone(server._buff_question)

    async def test_game_flow_reports_buff_selection(self):
        flow = GameFlow(2, plugins=["buffs"])
        flow.prepare_match(["A", "B"])
        state = flow.start_game()
        self.assertTrue(state["buff"]["active"])
        self.assertTrue(flow.buff_selection_active())
        with self.assertRaises(Exception):
            flow.submit_action("A", "买刀", [])
        for pid in list(flow.game.buff_manager.selection_order):
            flow.choose_buff(pid, "furina" if pid == "A" else "wanderer")
        self.assertFalse(flow.buff_selection_active())
        state = flow.begin_first_turn()
        self.assertEqual(state["turn"], 1)
        self.assertEqual(
            {p["id"]: p["buff"]["buff_id"] for p in state["players"]},
            {"A": "furina", "B": "wanderer"},
        )


if __name__ == "__main__":
    unittest.main()
