"""流浪者·余火变相。"""

from __future__ import annotations

from collections import Counter

from clapgame import DAMAGE_SELF, SKILL_TYPE_DAMAGE, EventPhase
from clapgame.plugins.buffs.api import BuffDefinition, BuffSkillDefinition


def _before_damage(ctx, manager, player_id, buff):
    numbers = manager.effective_numbers(buff.buff_id)
    cost = int(numbers.get("kongju_remove", 1))
    if cost <= 0:
        return
    state = manager.player_state(player_id)
    current = int(state.get("kongju", 0))
    if current < cost:
        return
    state["kongju"] = current - cost
    # 免疫本次伤害：移除指向该玩家的伤害包，随后管理器重新计算最终伤害。
    ctx.packets = [packet for packet in ctx.packets if packet.target != player_id]
    ctx.log(
        f"[buff] 玩家 {player_id} 的「久世」消耗 {cost} 点空居，"
        f"免疫本次伤害（剩余 {state['kongju']} 点）"
    )


def _has_blocked_segment(ctx, manager, player_id):
    # 抵消后段号可能前移。按原攻击序号统计仍有贡献的段数，部分抵扣仍算一段。
    surviving = Counter()
    for segment in ctx.final_segments.get(player_id, ()):
        surviving.update({part.attack_index for part in segment.contributions})

    # 选定目标在吸收和转移前就已确定，被吸收的放电也在其中。
    registry = manager.engine.registry
    for index, attack in enumerate(ctx.attacks):
        if attack.source == player_id or attack.damage_type == DAMAGE_SELF:
            continue
        if player_id not in attack.targets or surviving[index] >= attack.segment_count:
            continue
        if (
            attack.skill_id in registry
            and registry.resolve(attack.skill_id).metadata.skill_type == SKILL_TYPE_DAMAGE
        ):
            return True
    return False


def _gain(ctx, manager, player_id, buff):
    numbers = manager.effective_numbers(buff.buff_id)
    maximum = int(numbers.get("kongju_max", 1))
    gain = int(numbers.get("kongju_gain", 1))
    if maximum <= 0 or gain <= 0:
        return
    state = manager.player_state(player_id)
    if not ctx.players[player_id].alive:
        return
    if state.get("last_gain_turn") == ctx.turn:
        return
    current = int(state.get("kongju", 0))
    if current >= maximum or not _has_blocked_segment(ctx, manager, player_id):
        return
    state["kongju"] = min(maximum, current + gain)
    state["last_gain_turn"] = ctx.turn
    ctx.log(
        f"[buff] 玩家 {player_id} 成为攻击类技能目标，至少一段未造成伤害，"
        f"「久世」获得“空居”（当前 {state['kongju']} 点）"
    )


buff = BuffDefinition(
    buff_id="wanderer",
    character="流浪者",
    title="余火变相",
    attributes={"阵营": "无"},
    numbers={
        "kongju_max": 1,
        "kongju_gain": 1,
        "kongju_remove": 1,
    },
    skills=(
        BuffSkillDefinition(
            skill_id="jiushi",
            name="久世",
            kind="passive",
            description=(
                "每回合，你成为其他人的攻击类技能目标，但未因此技能受到伤害时，"
                "你获得{kongju_gain}点空居，上限{kongju_max}点，每回合至多获得{kongju_gain}点；"
                "当你即将受到伤害时，消耗{kongju_remove}点空居，你不会因此受到伤害。"
                "多段攻击逐段判断，先获得空居，再结算剩余伤害。"
            ),
        ),
    ),
)


def register(api) -> None:
    # 先按防御后的各段获得空居，再由 FINAL_DAMAGE 结算即将受到的伤害。
    api.on_buff_event("wanderer", EventPhase.DEFENSE_APPLIED, _gain)
    api.on_before_damage("wanderer", _before_damage)
