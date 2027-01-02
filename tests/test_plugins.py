"""插件注册、事件管线与扩展测试。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clapgame import (
    BaseSkill,
    CostSpec,
    DuplicatePluginError,
    DuplicateSkillError,
    EventPhase,
    FunctionPlugin,
    ORIGIN_SUICIDE_REDIRECT,
    ParamSpec,
    PluginLoadError,
    SkillMetadata,
    SKILL_TYPE_BASIC_RESOURCE,
    SKILL_TYPE_DAMAGE,
    discover_plugin_folders,
    load_plugin,
    plugins_dir,
)
from clapgame.online.server_gui import ServerGuiApp
from clapgame.plugins.example import ExamplePlugin, RESOURCE_MANA
from tests.helpers import BloodRiteSkill, StartBonusPlugin, make_engine


class BloodRitePlugin:
    name = "blood_rite_plugin"

    def install(self, engine):
        engine.register_skill(BloodRiteSkill())


class PluginTests(unittest.TestCase):
    def test_custom_inputs_can_share_a_resource_or_have_no_cost(self):
        class ForgeSkill(BaseSkill):
            metadata = SkillMetadata(
                skill_id="forge",
                name="锻造",
                cost=CostSpec(
                    fixed={"knives": 1},
                    param_specs={"style": ParamSpec("样式", minimum=1, maximum=3)},
                    param_costs={"left": "knives", "right": "knives"},
                    param_aliases={"样式": "style"},
                ),
            )

        engine = make_engine(("A", "B"), {"A": {"knives": 4}})
        engine.register_skill(ForgeSkill())
        engine.submit(
            "A", "锻造", params={"left": 1, "right": 2, "样式": 3, "color": "blue"}
        )
        engine.submit("B", "充电")
        result = engine.resolve_turn()
        self.assertEqual(engine.players["A"].knives, 0)
        self.assertEqual(
            result.actions["A"].params,
            {"left": 1, "right": 2, "style": 3, "color": "blue"},
        )

    def test_example_plugin_registers_skills_and_new_resource(self):
        engine = make_engine(("A", "B"))
        plugin = ExamplePlugin()
        engine.register_plugin(plugin)

        self.assertIn(plugin, engine.plugins)
        self.assertEqual(
            engine.registry.resolve("冥想").metadata.skill_id,
            "meditate",
        )
        self.assertEqual(
            engine.registry.resolve("火球").metadata.skill_id,
            "fireball",
        )
        self.assertEqual(
            engine.registry.resolve("冥想").metadata.skill_type,
            SKILL_TYPE_BASIC_RESOURCE,
        )
        self.assertEqual(
            engine.registry.resolve("火球").metadata.skill_type,
            SKILL_TYPE_DAMAGE,
        )

        engine.submit("A", "冥想")
        engine.submit("B", "充电")
        engine.resolve_turn()

        self.assertEqual(engine.players["A"].get_resource(RESOURCE_MANA), 1)
        self.assertIn(RESOURCE_MANA, engine.players["A"].resources)
        self.assertEqual(engine.resource_summary("A"), [("魔力", 1)])

        engine.submit("A", "火球", targets=["B"])
        engine.submit("B", "防御", params={"electricity": 0})
        result = engine.resolve_turn()

        self.assertEqual(engine.players["A"].get_resource(RESOURCE_MANA), 0)
        self.assertEqual(result.final_damage["B"], 2)
        self.assertEqual(result.final_segments["B"], (2,))
        self.assertFalse(engine.players["B"].alive)
        self.assertEqual(result.packets[0].segments, (2, 2))
        self.assertTrue(any("[示例插件]" in log for log in result.logs))

    def test_example_plugin_damage_skill_supports_use_self_damage(self):
        engine = make_engine(("A", "B"))
        engine.register_plugin(ExamplePlugin())

        engine.submit("A", "冥想")
        engine.submit("B", "充电")
        engine.resolve_turn()

        engine.submit("A", "火球", targets=["B"], use_self_damage=True)
        engine.submit("B", "买刀")
        result = engine.resolve_turn()

        self.assertTrue(result.actions["A"].use_self_damage)
        self.assertEqual(result.final_segments["A"], (2, 2))
        self.assertEqual(result.final_damage["A"], 4)
        self.assertFalse(engine.players["A"].alive)
        self.assertEqual(result.final_damage["B"], 0)
        self.assertTrue(any("自伤" in log for log in result.logs))

    def test_plugin_can_add_resource_on_turn_start(self):
        engine = make_engine(("A", "B"))
        engine.register_plugin(StartBonusPlugin())

        engine.submit("A", "杀", targets=["B"], params={"knives": 1})
        engine.submit("B", "充电")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["B"], 1)
        self.assertFalse(engine.players["B"].alive)
        self.assertEqual(engine.players["A"].knives, 0)
        self.assertEqual(engine.players["B"].knives, 1)

    def test_event_handlers_run_by_priority(self):
        engine = make_engine(("A", "B"), {"A": {"knives": 1}})
        calls: list[str] = []

        engine.on(
            EventPhase.DAMAGE_MODIFIED,
            lambda ctx: calls.append("late"),
            priority=10,
        )
        engine.on(
            EventPhase.DAMAGE_MODIFIED,
            lambda ctx: calls.append("early"),
            priority=-5,
        )

        engine.submit("A", "杀", targets=["B"], params={"knives": 1})
        engine.submit("B", "充电")
        engine.resolve_turn()

        self.assertEqual(calls, ["early", "late"])

    def test_event_pipeline_order(self):
        engine = make_engine(("A", "B"), {"A": {"knives": 1}})
        seen: list[EventPhase] = []

        for phase in EventPhase:
            engine.on(
                phase,
                lambda ctx, current=phase: seen.append(current),
            )

        engine.submit("A", "杀", targets=["B"], params={"knives": 1})
        engine.submit("B", "充电")
        engine.resolve_turn()

        self.assertEqual(seen, list(EventPhase))

    def test_plugin_can_register_custom_self_damage_skill(self):
        engine = make_engine(
            ("A", "B", "C"),
            {"A": {"knives": 1}, "B": {"electricity": 1}},
        )
        engine.register_plugin(BloodRitePlugin())

        engine.submit("A", "blood_rite", targets=["B"])
        engine.submit("B", "反转")
        engine.submit("C", "充电")
        result = engine.resolve_turn()

        self.assertEqual(result.final_damage["A"], 0)
        self.assertEqual(result.final_damage["B"], 2)
        self.assertEqual(result.final_damage["C"], 0)
        self.assertTrue(engine.players["A"].alive)
        self.assertFalse(engine.players["B"].alive)

        packet = result.packets[0]
        self.assertEqual(packet.target, "B")
        self.assertEqual(packet.origin, ORIGIN_SUICIDE_REDIRECT)
        self.assertEqual(packet.segments, (1, 1))
        self.assertEqual(packet.amount, 2)
        self.assertFalse(packet.reversible)

    def test_duplicate_skill_registration_is_rejected(self):
        engine = make_engine(("A", "B"))
        engine.register_skill(BloodRiteSkill())

        with self.assertRaises(DuplicateSkillError):
            engine.register_skill(BloodRiteSkill())

    def test_register_plugin_by_folder_name(self):
        engine = make_engine(("A", "B"))
        plugin = engine.register_plugin("example")

        self.assertEqual(plugin.name, "example")
        self.assertIn(plugin, engine.plugins)
        self.assertEqual(
            engine.registry.resolve("火球").metadata.skill_id,
            "fireball",
        )

        with self.assertRaises(DuplicatePluginError):
            engine.register_plugin("example")

    def test_register_plugin_by_folder_path_with_install_function(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "bonus_plugin"
            folder.mkdir()
            (folder / "__init__.py").write_text(
                "from clapgame import Attack, BaseSkill, CostSpec, "
                "DAMAGE_NORMAL, ResolutionPhase, SkillMetadata, TargetRule\n"
                "\n"
                "class BonusSkill(BaseSkill):\n"
                "    metadata = SkillMetadata(\n"
                "        skill_id='bonus_strike',\n"
                "        name='奖励一击',\n"
                "        cost=CostSpec(),\n"
                "        target_rule=TargetRule(min_targets=1, max_targets=1),\n"
                "        phase=ResolutionPhase.ATTACK,\n"
                "        damage_type=DAMAGE_NORMAL,\n"
                "    )\n"
                "\n"
                "    def generate_attacks(self, ctx, action):\n"
                "        return [Attack(source=action.player_id, "
                "targets=action.targets, segments=(1,), "
                "skill_id='bonus_strike', damage_type=DAMAGE_NORMAL)]\n"
                "\n"
                "def install(engine):\n"
                "    engine.register_skill(BonusSkill())\n",
                encoding="utf-8",
            )

            engine = make_engine(("A", "B"))
            plugin = engine.register_plugin(folder)

            self.assertIsInstance(plugin, FunctionPlugin)
            self.assertEqual(plugin.name, "bonus_plugin")
            self.assertIn("bonus_strike", engine.registry)
            self.assertEqual(
                load_plugin(folder).name,
                "bonus_plugin",
            )

            engine.submit("A", "bonus_strike", targets=["B"])
            engine.submit("B", "充电")
            result = engine.resolve_turn()
            self.assertEqual(result.final_damage["B"], 1)
            self.assertFalse(engine.players["B"].alive)

    def test_plugin_folder_requires_init_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "not_a_plugin"
            folder.mkdir()

            with self.assertRaises(PluginLoadError):
                load_plugin(folder)

            engine = make_engine(("A", "B"))
            with self.assertRaises(PluginLoadError):
                engine.register_plugin(folder)

    def test_plugin_folder_must_export_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "empty_plugin"
            folder.mkdir()
            (folder / "__init__.py").write_text("VALUE = 1\n", encoding="utf-8")

            with self.assertRaises(PluginLoadError):
                load_plugin(folder)

    def test_missing_plugin_is_rejected(self):
        with self.assertRaises(PluginLoadError):
            load_plugin("does_not_exist")

    def test_discover_plugin_folders(self):
        folders = discover_plugin_folders(plugins_dir())
        names = [folder.name for folder in folders]

        self.assertIn("example", names)
        self.assertTrue(all(folder.is_dir() for folder in folders))

    def test_plugin_picker_reads_metadata_without_running_plugins(self):
        gui = ServerGuiApp.__new__(ServerGuiApp)
        gui.selected_plugins = []
        with patch("clapgame.core.plugins.load_plugin") as load:
            entries = {item["spec"]: item for item in gui._discover_plugins()}
        load.assert_not_called()
        self.assertEqual(entries["example"]["name"], ExamplePlugin.name)
        self.assertEqual(entries["example"]["description"], ExamplePlugin.description)
        self.assertIn("角色", entries["buffs"]["description"])

    def test_register_plugin_object_is_still_supported(self):
        engine = make_engine(("A", "B"))
        plugin = ExamplePlugin()
        registered = engine.register_plugin(plugin)

        self.assertIs(registered, plugin)
        self.assertIn(plugin, engine.plugins)


if __name__ == "__main__":
    unittest.main()
