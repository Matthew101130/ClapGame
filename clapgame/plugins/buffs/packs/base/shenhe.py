"""申鹤·出尘入世。"""

from __future__ import annotations

from clapgame import EventPhase, apply_damage_bonus
from clapgame.plugins.buffs.api import BuffDefinition, BuffSkillDefinition


def _boost(ctx, manager, player_id, buff):
    numbers = manager.effective_numbers(buff.buff_id)
    per_ally = int(numbers.get("per_ally", 1))
    max_allies = int(numbers.get("max_allies", 2))
    if per_ally <= 0 or max_allies <= 0:
        return
    others = sum(
        1
        for pid, player in ctx.players.items()
        if pid != player_id and player.alive
    )
    bonus = min(others, max_allies) * per_ally
    boosted = apply_damage_bonus(
        ctx, bonus, condition=lambda packet, part, index: part.source == player_id
    )
    if boosted:
        ctx.log(
            f"[buff] 玩家 {player_id} 的「仰灵威召将役咒」使每段伤害 +{bonus}"
        )


buff = BuffDefinition(
    buff_id="shenhe",
    character="申鹤",
    title="出尘入世",
    attributes={"阵营": "璃月"},
    numbers={"per_ally": 1, "max_allies": 2},
    skills=(
        BuffSkillDefinition(
            skill_id="yangling",
            name="仰灵威召将役咒",
            kind="passive",
            description=(
                "场上每有一名其他存活玩家，你的每段伤害就增加{per_ally}点，"
                "最多计算{max_allies}人。自伤也享受加成。"
            ),
        ),
    ),
)


def register(api) -> None:
    api.on_buff_event("shenhe", EventPhase.DAMAGE_MODIFIED, _boost)
