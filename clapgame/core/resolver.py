"""伤害结算：攻击对攻击、反转、防御与最终伤害。"""

from __future__ import annotations

from dataclasses import replace
from typing import Mapping, Sequence

from .errors import ResolutionError
from .models import (
    DAMAGE_SELF,
    ORIGIN_ATTACK,
    ORIGIN_REFLECTED,
    ORIGIN_SELF,
    ORIGIN_SUICIDE_REDIRECT,
    Attack,
    DamagePacket,
    PlayerState,
    TurnContext,
)


def validate_attacks(
    attacks: Sequence[Attack],
    players: Mapping[str, PlayerState],
) -> None:
    """校验攻击来源、目标、段数与攻击值。"""

    for attack in attacks:
        if not isinstance(attack, Attack):
            raise ResolutionError(f"攻击必须是 Attack，实际为 {type(attack).__name__}")
        if attack.source not in players:
            raise ResolutionError(f"攻击来源不存在: {attack.source}")
        if not players[attack.source].alive:
            raise ResolutionError(f"攻击来源已死亡: {attack.source}")
        if not attack.segments:
            raise ResolutionError(f"玩家 {attack.source} 的攻击至少需要 1 段")
        for segment in attack.segments:
            if (
                not isinstance(segment, int)
                or isinstance(segment, bool)
                or segment <= 0
            ):
                raise ResolutionError(f"攻击段值必须是正整数: {attack.segments!r}")
        for target in attack.targets:
            if target not in players:
                raise ResolutionError(f"攻击目标不存在: {target}")
            if not players[target].alive:
                raise ResolutionError(f"攻击目标已死亡: {target}")


def build_packets(ctx: TurnContext) -> list[DamagePacket]:
    """实现攻击对攻击的逐段抵消，并生成自伤伤害包。"""

    normal_by_source: dict[str, list[Attack]] = {
        pid: [] for pid in ctx.players
    }
    self_attacks: list[Attack] = []
    for attack in ctx.attacks:
        if attack.damage_type == DAMAGE_SELF:
            self_attacks.append(attack)
        else:
            normal_by_source.setdefault(attack.source, []).append(attack)

    packets: list[DamagePacket] = []

    for source in ctx.players:
        for attack in normal_by_source.get(source, []):
            for target in attack.targets:
                if target == source:
                    continue
                incoming = list(attack.segments)
                outgoing: list[int] = []
                for out_attack in normal_by_source.get(target, []):
                    outgoing.extend(out_attack.segments)

                overflow: list[int] = []
                if not outgoing:
                    overflow = list(incoming)
                    detail = "目标没有可用攻击段"
                else:
                    for a in incoming:
                        for b in outgoing:
                            if a > b:
                                overflow.append(a - b)
                    detail = f"来袭段 {incoming} 对防守段 {outgoing}"

                if overflow:
                    packet = DamagePacket(
                        source=source,
                        target=target,
                        segments=tuple(overflow),
                        skill_id=attack.skill_id,
                        damage_type=attack.damage_type,
                        origin=ORIGIN_ATTACK,
                        reversible=True,
                        declared_targets=attack.declared_targets or attack.targets,
                    )
                    packets.append(packet)
                    ctx.log(
                        f"攻击对攻击：{source} 的「{attack.skill_id}」→ {target}，"
                        f"{detail}，溢出段 {overflow}，伤害 {packet.amount}"
                    )
                else:
                    ctx.log(
                        f"攻击对攻击：{source} 的「{attack.skill_id}」→ {target}，"
                        f"{detail}，无伤害"
                    )

    for attack in self_attacks:
        targets = attack.targets or (attack.source,)
        for target in targets:
            packet = DamagePacket(
                source=attack.source,
                target=target,
                segments=attack.segments,
                skill_id=attack.skill_id,
                damage_type=DAMAGE_SELF,
                origin=ORIGIN_SELF,
                reversible=True,
                declared_targets=attack.declared_targets or attack.targets,
            )
            packets.append(packet)
            ctx.log(
                f"自伤攻击：{attack.source} 的「{attack.skill_id}」生成自伤伤害包，"
                f"目标 {target}，段 {list(attack.segments)}，总伤害 {packet.amount}"
            )

    return packets


def validate_packets(
    packets: Sequence[DamagePacket],
    players: Mapping[str, PlayerState],
) -> tuple[DamagePacket, ...]:
    """校验并过滤插件修改后的伤害包。"""

    result: list[DamagePacket] = []
    for packet in packets:
        if not isinstance(packet, DamagePacket):
            raise ResolutionError(
                f"伤害包必须是 DamagePacket，实际为 {type(packet).__name__}"
            )
        if packet.source not in players:
            raise ResolutionError(f"伤害包来源不存在: {packet.source}")
        if packet.target not in players:
            raise ResolutionError(f"伤害包目标不存在: {packet.target}")
        if not players[packet.target].alive:
            raise ResolutionError(f"伤害包目标已死亡: {packet.target}")
        if not packet.segments:
            continue
        for segment in packet.segments:
            if (
                not isinstance(segment, int)
                or isinstance(segment, bool)
                or segment <= 0
            ):
                raise ResolutionError(
                    f"伤害包段值必须是正整数: {packet.segments!r}"
                )
        result.append(packet)
    return tuple(result)


def apply_reversal(ctx: TurnContext) -> None:
    """实现反转规则：普通伤害反转、自伤目标转移、同一技能多人反转只结算一次。"""

    result: list[DamagePacket] = []
    reflected_keys: set[tuple[str, str]] = set()

    for packet in ctx.packets:
        if packet.damage_type == DAMAGE_SELF:
            if packet.reversible:
                redirect = next(
                    (
                        candidate
                        for candidate in packet.declared_targets
                        if candidate != packet.source
                        and candidate in ctx.reversals
                    ),
                    None,
                )
                if redirect is not None:
                    new_packet = replace(
                        packet,
                        target=redirect,
                        origin=ORIGIN_SUICIDE_REDIRECT,
                        reversible=False,
                    )
                    result.append(new_packet)
                    ctx.log(
                        f"反转：{packet.source} 的自伤「{packet.skill_id}」"
                        f"声明目标包含反转玩家 {redirect}，自伤转移给 {redirect}"
                    )
                    continue
            result.append(packet)
            continue

        if (
            packet.reversible
            and packet.target in ctx.reversals
            and packet.source != packet.target
        ):
            key = (packet.source, packet.skill_id)
            if key in reflected_keys:
                ctx.log(
                    f"反转：{packet.target} 对 {packet.source} 的"
                    f"「{packet.skill_id}」不再重复结算，该份伤害无效"
                )
                continue
            reflected_keys.add(key)
            new_packet = replace(
                packet,
                source=packet.target,
                target=packet.source,
                origin=ORIGIN_REFLECTED,
                reversible=False,
            )
            result.append(new_packet)
            ctx.log(
                f"反转：{packet.target} 将来自 {packet.source} 的"
                f"「{packet.skill_id}」{packet.amount} 点伤害反转为"
                f" {packet.target} → {packet.source}"
            )
        else:
            result.append(packet)

    ctx.packets = result


def apply_defense(ctx: TurnContext) -> dict[str, int]:
    """按伤害段依次用防御值抵扣，得到最终伤害段与最终伤害值。

    每段伤害的数值大于 0 时保留为一段；被完全抵扣的段消失，
    被部分抵扣的段保留剩余数值。生命值按最终伤害段数流失（每段 -1）。
    """

    segments_by_target: dict[str, list[int]] = {}
    for packet in ctx.packets:
        segments_by_target.setdefault(packet.target, []).extend(packet.segments)

    final_damage: dict[str, int] = {}
    final_segments: dict[str, tuple[int, ...]] = {}
    for pid in ctx.players:
        incoming = segments_by_target.get(pid, [])
        total = sum(incoming)
        defense = ctx.defense_pools.get(pid, 0)
        if (
            not isinstance(defense, int)
            or isinstance(defense, bool)
            or defense < 0
        ):
            raise ResolutionError(f"玩家 {pid} 的防御值必须是非负整数")

        remaining_defense = defense
        surviving: list[int] = []
        for segment in incoming:
            if remaining_defense >= segment:
                remaining_defense -= segment
            elif remaining_defense > 0:
                surviving.append(segment - remaining_defense)
                remaining_defense = 0
            else:
                surviving.append(segment)

        value = sum(surviving)
        final_segments[pid] = tuple(surviving)
        final_damage[pid] = value
        if total or defense:
            ctx.log(
                f"防御结算：玩家 {pid} 攻击总和 {total}（伤害段 {incoming}），"
                f"防御 {defense}，剩余伤害段 {surviving}，最终伤害 {value}"
            )

    ctx.final_segments = final_segments
    ctx.final_damage = final_damage
    return final_damage


def validate_final_damage(
    final_damage: Mapping[str, int],
    players: Mapping[str, PlayerState],
) -> dict[str, int]:
    """校验最终伤害字典。"""

    if not isinstance(final_damage, Mapping):
        raise ResolutionError("最终伤害必须是映射")
    result: dict[str, int] = {}
    for pid, value in final_damage.items():
        if pid not in players:
            raise ResolutionError(f"最终伤害包含未知玩家: {pid}")
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ResolutionError(f"玩家 {pid} 的最终伤害必须是非负整数")
        result[pid] = value
    return result
