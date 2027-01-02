"""运行 python check_segment_immunity.py，验证按伤害来源的当前生命值免疫。"""

import unittest

from clapgame import EventPhase, GameEngine, apply_damage_immunity
from clapgame.skills.basic import install_builtin_skills


def protect_c(ctx):
    def immune(packet, part, index):
        source = part.segments[index].source
        return packet.target == "C" and ctx.players[source].hp >= 3

    apply_damage_immunity(ctx, condition=immune)


class SegmentImmunityCheck(unittest.TestCase):
    def test_source_hp_threshold(self):
        for hp, expected in ((2, (2,)), (3, ())):
            with self.subTest(hp=hp):
                engine = GameEngine()
                engine.add_player("A", max_hp=3, resources={"mana": 1})
                player = engine.add_player("B", max_hp=4, resources={"placed_blade": 1})
                player.hp = hp
                engine.add_player("C", max_hp=5)
                install_builtin_skills(engine)
                engine.register_plugin("example")
                engine.on(EventPhase.REVERSAL_APPLIED, protect_c, priority=1200)
                engine.submit("A", "火球", targets=["C"])
                engine.submit("B", "切割", targets=["A", "C"], params={"placed_blade": 1})
                engine.submit("C", "买刀")
                result = engine.resolve_turn()

                self.assertEqual(result.final_segments["C"], expected)
                self.assertEqual(result.hp_loss.get("C", 0), len(expected))
                self.assertEqual(result.final_damage["C"], sum(expected))
                if expected:
                    hit, = result.final_segments["C"]
                    self.assertEqual(hit.source, "B")
                    self.assertTrue(hit.pierce)
                print(f"来源 A 生命 3，来源 B 生命 {hp}，C 最终伤害段 {result.final_segments['C']}")


if __name__ == "__main__":
    unittest.main()
