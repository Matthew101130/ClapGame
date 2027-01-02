"""纳西妲·月草的赐慧。"""

from __future__ import annotations

from dataclasses import replace

from clapgame import EventPhase, ORIGIN_REFLECTED, ORIGIN_SUICIDE_REDIRECT
from clapgame.plugins.buffs.api import BuffDefinition, BuffSkillDefinition
from clapgame.skills.basic import resolve_transfer_defenses


def _available(ctx, manager, player_id, buff, skill_def):
    numbers = manager.effective_numbers(buff.buff_id)
    cooldown = int(numbers.get("cooldown", 3))
    max_uses = int(numbers.get("max_uses", 1))
    if cooldown <= 0 or max_uses <= 0:
        return False
    state = manager.player_state(player_id)
    used = [
        int(turn)
        for turn in state.get("use_turns", [])
        if ctx.turn - int(turn) < cooldown
    ]
    state["use_turns"] = used
    return len(used) < max_uses


def _use(ctx, manager, player_id, buff, skill_def, response):
    target = response.get("target") if isinstance(response, dict) else None
    if not isinstance(target, str) or target not in ctx.players:
        return
    target_player = ctx.players[target]
    if target == player_id or not target_player.alive:
        return
    state = manager.player_state(player_id)
    state.setdefault("use_turns", []).append(ctx.turn)
    state["transfer_to"] = target
    state["transfer_turn"] = ctx.turn
    _redirect_attacks(ctx, player_id, target, reflected=False)
    ctx.log(f"玩家 {player_id} 用「所闻遍计」将攻击转移给玩家 {target}")
    resolve_transfer_defenses(ctx, player_id, target)


def _attack_key(hit):
    return hit.source, hit.skill_id, hit.attack_index, hit.origin


def _redirect_attacks(ctx, player_id, target, *, reflected):
    # 按预演结果匹配原攻击，保留被抵消或防御系数抵扣的部分。
    damaging = ctx.metadata["buffs"]["damaging_attacks"][player_id]
    keys = {
        _attack_key(part) for part in damaging
        if (part.origin in (ORIGIN_REFLECTED, ORIGIN_SUICIDE_REDIRECT)) == reflected
    }
    for index, packet in enumerate(ctx.packets):
        if packet.target == player_id and any(
            _attack_key(part) in keys for part in packet.parts or (packet,)
        ):
            ctx.packets[index] = replace(packet, target=target)


def _redirect_reflections(ctx, manager, player_id, buff):
    state = manager.player_state(player_id)
    if state.get("transfer_turn") != ctx.turn:
        return
    _redirect_attacks(ctx, player_id, state["transfer_to"], reflected=True)


buff = BuffDefinition(
    buff_id="nahida",
    character="纳西妲",
    title="月草的赐慧",
    attributes={"阵营": "须弥"},
    numbers={"cooldown": 3, "max_uses": 1},
    skills=(
        BuffSkillDefinition(
            skill_id="suowen",
            name="所闻遍计",
            kind="active",
            action_usable=False,
            trigger="before_damage",
            description=(
                "每{cooldown}回合最多发动{max_uses}次。即将受伤时，可将本回合会对你造成伤害的攻击"
                "完整转给另一名存活玩家，包括自伤、穿盾和反弹。无条件防御挡下的攻击一并转移，"
                "充电吸收的放电留给自己。"
            ),
        ),
    ),
)


def register(api) -> None:
    api.on_triggered_skill(
        "nahida",
        "suowen",
        _use,
        available=_available,
    )
    # 反转和弹反可能在攻击合并之后才把伤害指向本角色。
    api.on_buff_event("nahida", EventPhase.REVERSAL_APPLIED, _redirect_reflections, priority=1100)
