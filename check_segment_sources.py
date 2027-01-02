"""运行 python check_segment_sources.py，验证反射、自伤和跨端结算记录。"""

import json
import unittest

from clapgame import DAMAGE_SELF, ORIGIN_REFLECTED, ORIGIN_SUICIDE_REDIRECT
from clapgame.online.serialize import serialize_result
from tests.helpers import make_engine


class SegmentSourceCheck(unittest.TestCase):
    def test_reflected_damage(self):
        for skill in ("反转", "弹反"):
            with self.subTest(skill=skill):
                engine = make_engine(
                    ("A", "B"), {"A": {"mana": 1}, "B": {"electricity": 1, "water": 2}}, max_hp=4
                )
                engine.register_plugin("example")
                engine.submit("A", "火球", targets=["B"])
                engine.submit("B", skill)
                result = engine.resolve_turn()
                self.assertEqual(result.final_segments["A"], (2, 2))
                for segment in result.final_segments["A"]:
                    hit, = segment.contributions
                    self.assertEqual((hit.source, hit.original_source), ("B", "A"))
                    self.assertEqual((hit.origin, hit.skill_id), (ORIGIN_REFLECTED, "fireball"))
                data = json.loads(json.dumps(serialize_result(engine, result)))
                self.assertEqual(data["final_segments"]["A"], [2, 2])
                self.assertEqual(data["final_segment_details"]["A"], data["packets"][0]["segment_details"])
                print(skill, "后当前来源 B，原攻击者 A，伤害段", result.final_segments["A"])

    def test_redirected_self_damage(self):
        engine = make_engine(("A", "B"), {"A": {"placed_blade": 1}, "B": {"electricity": 1}})
        engine.submit("A", "切割", targets=["B"], params={"placed_blade": 1}, use_self_damage=True)
        engine.submit("B", "反转")
        result = engine.resolve_turn()
        segment, = result.final_segments["B"]
        self.assertEqual((segment.source, segment.damage_type, segment.pierce), ("A", DAMAGE_SELF, True))
        self.assertEqual(segment.contributions[0].origin, ORIGIN_SUICIDE_REDIRECT)
        print("穿盾自伤转给 B，来源", segment.source, "伤害值", segment.amount)


if __name__ == "__main__":
    unittest.main()
