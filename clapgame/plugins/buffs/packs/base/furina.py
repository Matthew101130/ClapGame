"""芙宁娜·众水的颂诗。"""

from __future__ import annotations

from clapgame.plugins.buffs.api import BuffDefinition, BuffSkillDefinition


def _on_selected(engine, manager, player_id, buff):
    player = engine.players[player_id]
    bonus = manager.effective_numbers(buff.buff_id).get("hp_bonus", 1)
    if bonus > 0:
        player.max_hp += bonus
        player.hp += bonus


buff = BuffDefinition(
    buff_id="furina",
    character="芙宁娜",
    title="众水的颂诗",
    attributes={"阵营": "枫丹"},
    numbers={"hp_bonus": 1},
    skills=(
        BuffSkillDefinition(
            skill_id="justice",
            name="正义",
            kind="passive",
            description="本角色生命值上限+{hp_bonus}。当前生命值也增加相同的点数。",
        ),
    ),
)


def register(api) -> None:
    api.on_buff_selected("furina", _on_selected)
