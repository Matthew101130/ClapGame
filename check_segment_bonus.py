"""运行 python check_segment_bonus.py，验证混合攻击中只给非穿盾伤害增伤。"""

import unittest

from clapgame import DAMAGE_MIXED, DAMAGE_NORMAL, DAMAGE_PIERCE, EventPhase, apply_damage_bonus
from tests.helpers import make_engine


class SegmentBonusCheck(unittest.TestCase):
    def test_mixed_damage(self):
        engine = make_engine(
            ("A", "B", "C"), {"A": {"mana": 1}, "B": {"placed_blade": 1}}, max_hp=5
        )
        engine.register_plugin("example")

        def boost_normal(ctx):
            # 此时第一段同时含有火球和切割，只给火球的两段各加 1 点。
            apply_damage_bonus(
                ctx, 1, condition=lambda packet, part, index: not part.segments[index].pierce
            )

        engine.on(EventPhase.ATTACK_VS_ATTACK_RESOLVED, boost_normal)
        engine.submit("A", "火球", targets=["C"])
        engine.submit("B", "切割", targets=["C"], params={"placed_blade": 1})
        engine.submit("C", "防御")
        result = engine.resolve_turn()

        self.assertEqual(result.packets[0].segments, (5, 3))
        first, second = result.final_segments["C"]
        self.assertEqual(first.damage_type, DAMAGE_MIXED)
        self.assertIsNone(first.source)
        self.assertEqual(
            [(item.source, item.damage_type, item.amount) for item in first.contributions],
            [("A", DAMAGE_NORMAL, 1), ("B", DAMAGE_PIERCE, 2)],
        )
        self.assertEqual((second.source, second.damage_type, second.amount), ("A", DAMAGE_NORMAL, 3))
        self.assertEqual(result.hp_loss["C"], 2)
        print("非穿盾每段 +1，防御前", result.packets[0].segments, "防御后", result.final_segments["C"])
        for item in first.contributions:
            print("第一段", item.source, item.damage_type, item.amount)


if __name__ == "__main__":
    unittest.main()
