"""在项目根目录运行 python check_fireball.py，查看火球在不同对局中的实际结算。"""

import unittest

from clapgame.plugins.example import RESOURCE_MANA
from tests.helpers import make_engine

TRANSFER_ROLES = {"A": "furina", "B": "nahida", "C": "wanderer"}
SHENHE_ROLES = {"A": "shenhe", "B": "furina", "C": "wanderer"}


class FireballCheck(unittest.TestCase):
    def cast(
        self, response, *, electricity=0, self_damage=False,
        roles=None, question_provider=None, expected_attack=(2, 2),
    ):
        players = tuple(roles) if roles else ("A", "B", "C")
        engine = make_engine(players, resources={"B": {"electricity": 1}}, max_hp=4)
        self.engine = engine
        engine.register_plugin("example")
        if roles:
            engine.register_plugin("buffs")
            manager = engine.buff_manager
            manager.start_selection(list(players), order=list(players))
            for pid, role in roles.items():
                manager.choose(pid, role)
            manager.question_provider = question_provider

        engine.submit("A", "冥想")
        engine.submit("B", "充电")
        for pid in players[2:]:
            engine.submit(pid, "买刀")
        engine.resolve_turn()
        self.assertEqual(engine.players["A"].get_resource(RESOURCE_MANA), 1)

        engine.submit("A", "火球", targets=["B"], use_self_damage=self_damage)
        params = {"electricity": electricity} if response == "防御" else {}
        engine.submit("B", response, params=params)
        for pid in players[2:]:
            engine.submit(pid, "买刀")
        result = engine.resolve_turn()

        # 每局只有火球发起攻击。分别读取原始攻击、防御前的攻击和防御后的伤害。
        attack, = result.attacks
        packet, = result.packets
        target = packet.target
        segments = result.final_segments[target]
        print(
            f"{self.shortDescription()}（{len(players)} 人）｜基础 {attack.segments} → 防御前 {packet.segments}"
            f" → {target} 最终 {segments or '无伤害'}，伤害值 {result.final_damage[target]}，"
            f"失去 {result.hp_loss.get(target, 0)} 点生命"
        )
        self.assertEqual(engine.players["A"].get_resource(RESOURCE_MANA), 0)
        self.assertEqual(attack.segments, (1, 1))
        self.assertEqual(packet.segments, expected_attack)
        return result

    def check_damage(self, result, target, expected):
        self.assertEqual(result.packets[0].target, target)
        for pid, player in self.engine.players.items():
            segments = expected if pid == target else ()
            self.assertEqual(result.final_segments[pid], segments)
            self.assertEqual(result.final_damage[pid], sum(segments))
            self.assertEqual(result.hp_loss.get(pid, 0), len(segments))
            self.assertEqual(player.hp, player.max_hp - len(segments))

    def test_01_direct(self):
        """无防御"""
        self.check_damage(self.cast("买刀"), "B", (2, 2))

    def test_02_worship(self):
        """拜佛，1 点防御"""
        self.check_damage(self.cast("拜佛"), "B", (1, 2))

    def test_03_defense(self):
        """防御，2 点防御"""
        self.check_damage(self.cast("防御"), "B", (2,))

    def test_04_full_defense(self):
        """防御，4 点防御"""
        self.check_damage(self.cast("防御", electricity=2), "B", ())

    def test_05_reverse(self):
        """反转"""
        self.check_damage(self.cast("反转"), "A", (2, 2))

    def test_06_self_damage(self):
        """自伤"""
        self.check_damage(self.cast("买刀", self_damage=True), "A", (2, 2))

    def test_07_reverse_self_damage(self):
        """自伤遇到反转"""
        self.check_damage(self.cast("反转", self_damage=True), "B", (2, 2))

    def test_08_transfer(self):
        """所闻遍计，挡下一段后整次转移"""
        result = self.cast(
            "防御", roles=TRANSFER_ROLES,
            question_provider=lambda question, timeout: {"use": True, "target": "C"},
        )
        self.check_damage(result, "C", (2, 2))

    def test_09_no_transfer(self):
        """所闻遍计，完全挡下时不询问"""
        result = self.cast(
            "防御", electricity=2, roles=TRANSFER_ROLES,
            question_provider=lambda question, timeout: self.fail("完全防御时仍询问发动技能"),
        )
        self.check_damage(result, "B", ())

    def test_10_shenhe(self):
        """申鹤火球，无防御"""
        for roles, expected in (
            ({"A": "shenhe", "B": "furina"}, (3, 3)),
            (SHENHE_ROLES, (4, 4)),
            ({**SHENHE_ROLES, "D": "nahida"}, (4, 4)),
        ):
            with self.subTest(players=len(roles)):
                result = self.cast("买刀", roles=roles, expected_attack=expected)
                self.check_damage(result, "B", expected)

    def test_11_shenhe_defense(self):
        """申鹤火球，3 点防御"""
        result = self.cast(
            "防御", electricity=1, roles=SHENHE_ROLES, expected_attack=(4, 4),
        )
        self.check_damage(result, "B", (1, 4))

    def test_12_shenhe_self_damage(self):
        """申鹤火球，自伤"""
        result = self.cast(
            "买刀", self_damage=True, roles=SHENHE_ROLES, expected_attack=(4, 4),
        )
        self.check_damage(result, "A", (4, 4))


if __name__ == "__main__":
    unittest.main(verbosity=0)
