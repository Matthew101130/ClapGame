"""伤害结算：攻击合并、攻击对攻击、反转、防御与最终伤害。

普通攻击先按目标合并：多名单段攻击合并为一段（数值相加），多段攻击按
段位从早到晚对齐后逐段相加。随后与目标自身全部普通攻击按段位对齐相减。
合并伤害包通过 ``DamagePart`` 保留每份原始攻击的贡献；自伤攻击不参与
攻击对攻击，也不与普通攻击合并。
"""

from __future__ import annotations

from dataclasses import replace
from typing import Callable, Mapping, Sequence

from .errors import ResolutionError
from .models import (
    DAMAGE_SELF,
    ORIGIN_ATTACK,
    ORIGIN_REFLECTED,
    ORIGIN_SELF,
    ORIGIN_SUICIDE_REDIRECT,
    Attack,
    DamagePacket,
    DamagePart,
    DamageSegment,
    PlayerState,
    TurnContext,
    is_pierce_damage,
)


def _add_segments(target: list[int], segments: Sequence[int]) -> None:
    """把一条攻击段序列按段位对齐累加到目标序列。"""

    while len(target) < len(segments):
        target.append(0)
    for index, value in enumerate(segments):
        target[index] += value


def packet_parts(packet: DamagePacket) -> tuple[DamagePart, ...]:
    """返回伤害包的贡献拆分；未显式拆分的伤害包视为单一贡献。"""

    if packet.parts:
        return packet.parts
    return (
        DamagePart(
            source=packet.source,
            skill_id=packet.skill_id,
            segments=packet.segments,
            damage_type=packet.damage_type,
            origin=packet.origin,
            reversible=packet.reversible,
            declared_targets=packet.declared_targets,
            pierce=packet.pierce,
            attack_index=packet.attack_index,
            original_source=packet.original_source,
        ),
    )


def apply_damage_bonus(
    ctx: TurnContext,
    amount: int,
    *,
    condition: Callable[[DamagePacket, DamagePart, int], bool] | None = None,
) -> list[DamagePacket]:
    """给符合条件的每个非空伤害段增加相同点数，返回本次修改后的伤害包。

    condition 接收伤害包、原攻击份额和从 0 开始的段序号。合并包按各来源
    分别判断，补齐用的零值不参与增伤。全部判断成功后再更新回合状态。
    """

    if not isinstance(amount, int) or isinstance(amount, bool) or amount < 0:
        raise ValueError("增伤数值必须为非负整数")
    if amount == 0:
        return []

    updated = []
    changed = []
    for packet in ctx.packets:
        totals = list(packet.segments)
        parts = []
        for part in packet_parts(packet):
            values = list(part.segments)
            for index, value in enumerate(values):
                if value <= 0 or (condition is not None and not condition(packet, part, index)):
                    continue
                values[index] += amount
                totals[index] += amount
            if packet.parts:
                parts.append(replace(part, segments=tuple(values)))

        segments = tuple(totals)
        if segments != packet.segments:
            packet = replace(packet, segments=segments, parts=tuple(parts))
            changed.append(packet)
        updated.append(packet)

    ctx.packets = updated
    return changed


def apply_damage_immunity(
    ctx: TurnContext,
    *,
    condition: Callable[[DamagePacket, DamagePart, int], bool],
) -> None:
    """移除匹配的伤害份额。同一段剩余来源仍一起结算，整段清空才移除段位。"""

    updated = []
    for packet in ctx.packets:
        remaining = []
        changed = False
        for part in packet_parts(packet):
            values = tuple(
                0 if value and condition(packet, part, index) else value
                for index, value in enumerate(part.segments)
            )
            if values == part.segments:
                remaining.append(part)
                continue
            changed = True
            if any(values):
                remaining.append(replace(part, segments=values))
        if not changed:
            updated.append(packet)
            continue
        if not remaining:
            continue
        if packet.parts:
            kept = packet_from_parts(packet.target, remaining)
            if kept is not None:
                updated.append(kept)
        else:
            values = tuple(value for value in remaining[0].segments if value)
            updated.append(replace(packet, segments=values))
    ctx.packets = updated


def packet_from_parts(
    target: str,
    parts: Sequence[DamagePart],
    *,
    segments: Sequence[int] | None = None,
) -> DamagePacket | None:
    """把若干贡献合并为一个伤害包，并移除全为 0 的段位。"""

    raw_parts = [part for part in parts if part.amount > 0]
    if not raw_parts:
        return None
    length = max(len(part.segments) for part in raw_parts)
    if length == 0:
        return None
    normalized = [
        replace(
            part,
            segments=tuple(part.segments) + (0,) * (length - len(part.segments)),
        )
        for part in raw_parts
    ]
    if segments is None:
        computed = tuple(
            sum(part.segments[index] for part in normalized)
            for index in range(length)
        )
    else:
        computed = tuple(segments)
        if len(computed) != length:
            raise ResolutionError("合并伤害包的段数与贡献段数不一致")
        if any(
            not isinstance(value, int)
            or isinstance(value, bool)
            or value < 0
            for value in computed
        ):
            raise ResolutionError("合并伤害包的段值必须是非负整数")
    positive = [index for index, value in enumerate(computed) if value > 0]
    if not positive:
        return None
    if len(positive) != length:
        computed = tuple(computed[index] for index in positive)
        normalized = [
            replace(
                part,
                segments=tuple(part.segments[index] for index in positive),
            )
            for part in normalized
        ]
        normalized = [part for part in normalized if part.amount > 0]
        if not normalized:
            return None

    all_pierce = all(is_pierce_damage(part) for part in normalized)
    declared: list[str] = []
    for part in normalized:
        for item in part.declared_targets:
            if item not in declared:
                declared.append(item)
    first = normalized[0]
    origin = (
        first.origin
        if all(part.origin == first.origin for part in normalized)
        else ORIGIN_ATTACK
    )
    return DamagePacket(
        source=first.source,
        target=target,
        segments=computed,
        skill_id=first.skill_id,
        damage_type=first.damage_type,
        origin=origin,
        reversible=any(part.reversible for part in normalized),
        declared_targets=tuple(declared),
        pierce=all_pierce,
        parts=tuple(normalized),
        original_source=first.original_source if len(normalized) == 1 else None,
        attack_index=first.attack_index if len(normalized) == 1 else None,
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


def build_raw_packets(ctx: TurnContext) -> list[DamagePacket]:
    """在伤害修正前，把每次攻击对每个目标展开为单个伤害包。

    普通攻击即使目标为来源自己（伤害转移造成的“自己指向自己”）也保留；
    自伤攻击单独生成 ``damage_type=self`` 的伤害包，不参与后续合并。
    """

    packets: list[DamagePacket] = []
    for attack_index, attack in enumerate(ctx.attacks):
        if attack.damage_type == DAMAGE_SELF:
            targets = attack.targets or (attack.source,)
            for target in dict.fromkeys(targets):
                packet = DamagePacket(
                    source=attack.source,
                    target=target,
                    segments=attack.segments,
                    skill_id=attack.skill_id,
                    damage_type=DAMAGE_SELF,
                    origin=ORIGIN_SELF,
                    reversible=True,
                    declared_targets=attack.declared_targets or attack.targets,
                    pierce=is_pierce_damage(attack),
                    attack_index=attack_index,
                )
                packets.append(packet)
                ctx.log(
                    f"自伤攻击：{attack.source} 的「{ctx.skill_name(attack.skill_id)}」生成自伤伤害包，"
                    f"目标 {target}，段 {list(attack.segments)}，总伤害 {packet.amount}"
                )
            continue
        for target in dict.fromkeys(attack.targets):
            packets.append(
                DamagePacket(
                    source=attack.source,
                    target=target,
                    segments=attack.segments,
                    skill_id=attack.skill_id,
                    damage_type=attack.damage_type,
                    origin=ORIGIN_ATTACK,
                    reversible=True,
                    declared_targets=attack.declared_targets or attack.targets,
                    pierce=is_pierce_damage(attack),
                    attack_index=attack_index,
                )
            )
    return packets


def capture_defense_sequences(ctx: TurnContext) -> dict[str, tuple[int, ...]]:
    """记录伤害修正后各玩家全部普通攻击按段位对齐合并的防守序列。"""

    sequences: dict[str, list[int]] = {pid: [] for pid in ctx.players}
    recorded_attacks: set[int] = set()
    for packet in ctx.packets:
        if packet.damage_type == DAMAGE_SELF:
            continue
        index = packet.attack_index
        if index is not None:
            if index in recorded_attacks:
                continue
            recorded_attacks.add(index)
        if packet.source in sequences:
            _add_segments(sequences[packet.source], packet.segments)
    result = {
        pid: tuple(segments) for pid, segments in sequences.items()
    }
    ctx.metadata["_defense_sequences"] = result
    return result


def defense_sequences(ctx: TurnContext) -> dict[str, tuple[int, ...]]:
    """返回本回合各玩家的防守序列；未记录时按当前攻击计算。"""

    stored = ctx.metadata.get("_defense_sequences")
    if isinstance(stored, Mapping):
        return {pid: tuple(segments) for pid, segments in stored.items()}
    sequences: dict[str, list[int]] = {pid: [] for pid in ctx.players}
    for attack in ctx.attacks:
        if attack.damage_type == DAMAGE_SELF:
            continue
        if attack.source in sequences:
            _add_segments(sequences[attack.source], attack.segments)
    return {pid: tuple(segments) for pid, segments in sequences.items()}


def _cancel_from_front(weights: Sequence[int], cancelled: int) -> list[int]:
    """按原贡献顺序从靠前的份额开始抵消，返回每份剩余值。"""

    remaining = cancelled
    result: list[int] = []
    for weight in weights:
        used = min(weight, remaining)
        remaining -= used
        result.append(weight - used)
    return result


def _attack_vs_attack_breakdown(
    target: str,
    target_packets: Sequence[DamagePacket],
    outgoing_segments: Sequence[int],
) -> tuple[
    list[DamagePart],
    list[int],
    list[int],
    list[int],
]:
    """计算目标来袭合并段、防守段与溢出段。

    来源等于目标的普通攻击（伤害被转移回自己）同时计入了该玩家的防守
    序列和指向自己的来袭序列，因此在此直接作为普通贡献参与合并与相减；
    它既不是 ``DAMAGE_SELF`` 自伤包，也不会被跳过。
    """

    contributions: list[DamagePart] = []
    for raw in target_packets:
        for part in packet_parts(raw):
            if part.damage_type == DAMAGE_SELF:
                continue
            contributions.append(part)

    incoming: list[int] = []
    for part in contributions:
        _add_segments(incoming, part.segments)

    outgoing = list(outgoing_segments)
    residual: list[int] = []
    for index in range(len(incoming)):
        defended = outgoing[index] if index < len(outgoing) else 0
        residual.append(max(0, incoming[index] - defended))
    return contributions, incoming, outgoing, residual


def preview_attack_vs_attack(
    ctx: TurnContext, player_id: str
) -> tuple[int, ...]:
    """预演玩家在合并攻击对攻击后仍会受到的普通攻击段（不修改状态）。"""

    target_packets = [
        packet
        for packet in ctx.packets
        if packet.target == player_id and packet.damage_type != DAMAGE_SELF
    ]
    _contributions, _incoming, _outgoing, residual = _attack_vs_attack_breakdown(
        player_id,
        target_packets,
        defense_sequences(ctx).get(player_id, ()),
    )
    return tuple(residual)


def resolve_attack_vs_attack(ctx: TurnContext) -> list[DamagePacket]:
    """合并普通攻击并按段位对齐相减，自伤伤害包原样保留。"""

    outgoing_map = defense_sequences(ctx)
    self_packets = [
        packet for packet in ctx.packets if packet.damage_type == DAMAGE_SELF
    ]
    # 在吸收、挡下和转移之后按目标记录受击，保留原始攻击的选定目标。
    ctx.attack_hits = tuple(
        packet for packet in ctx.packets if packet.damage_type != DAMAGE_SELF
    )
    normal_by_target: dict[str, list[DamagePacket]] = {}
    for packet in ctx.attack_hits:
        normal_by_target.setdefault(packet.target, []).append(packet)

    merged_packets: list[DamagePacket] = []
    for target in ctx.players:
        target_packets = normal_by_target.get(target)
        if not target_packets:
            continue
        contributions, incoming, outgoing, residual = (
            _attack_vs_attack_breakdown(
                target,
                target_packets,
                outgoing_map.get(target, ()),
            )
        )
        if not contributions:
            continue

        positive_positions = [
            index for index, value in enumerate(residual) if value > 0
        ]
        if not positive_positions:
            ctx.log(
                f"合并攻击对攻击：玩家 {target} 来袭段 {incoming} 对防守段 "
                f"{outgoing}，无伤害"
            )
            continue

        allocated: list[list[int]] = [
            [0] * len(positive_positions) for _ in contributions
        ]
        for slot, position in enumerate(positive_positions):
            weights = [
                part.segments[position] if position < len(part.segments) else 0
                for part in contributions
            ]
            total_weight = sum(weights)
            cancelled = max(0, total_weight - residual[position])
            survivors = _cancel_from_front(weights, cancelled)
            for index, value in enumerate(survivors):
                allocated[index][slot] = value

        merged_parts: list[DamagePart] = []
        for part, values in zip(contributions, allocated):
            if any(values):
                merged_parts.append(replace(part, segments=tuple(values)))
        packet = packet_from_parts(
            target,
            merged_parts,
            segments=tuple(residual[position] for position in positive_positions),
        )
        if packet is None:
            continue
        merged_packets.append(packet)
        ctx.log(
            f"合并攻击对攻击：玩家 {target} 来袭段 {incoming} 对防守段 {outgoing}，"
            f"溢出段 {list(packet.segments)}，伤害 {packet.amount}"
        )

    return merged_packets + self_packets


def build_packets(ctx: TurnContext) -> list[DamagePacket]:
    """直接由当前攻击生成合并并完成攻击对攻击后的伤害包。"""

    ctx.packets = build_raw_packets(ctx)
    capture_defense_sequences(ctx)
    return resolve_attack_vs_attack(ctx)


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
        for part in packet.parts:
            if part.source not in players:
                raise ResolutionError(f"伤害包贡献来源不存在: {part.source}")
            if len(part.segments) != len(packet.segments):
                raise ResolutionError("伤害包贡献段数与伤害包段数不一致")
            for segment in part.segments:
                if (
                    not isinstance(segment, int)
                    or isinstance(segment, bool)
                    or segment < 0
                ):
                    raise ResolutionError(
                        f"伤害包贡献段值必须是非负整数: {part.segments!r}"
                    )
        if packet.parts:
            summed = tuple(
                sum(part.segments[index] for part in packet.parts)
                for index in range(len(packet.segments))
            )
            if summed != packet.segments:
                raise ResolutionError(
                    "合并伤害包的段值必须等于各贡献段值之和: "
                    f"{packet.segments!r} != {summed!r}"
                )
        result.append(packet)
    return tuple(result)


def reflected_packet(reflector: str, parts: Sequence[DamagePart]) -> DamagePacket:
    """反射同一来源同一技能的各份攻击，保留每份攻击的段位、类型与原始来源。"""

    reflected = [
        replace(
            part,
            source=reflector,
            original_source=part.original_source or part.source,
            origin=ORIGIN_REFLECTED,
            reversible=False,
        )
        for part in parts
    ]
    if not parts:
        raise ResolutionError("反射伤害缺少原攻击")
    packet = packet_from_parts(parts[0].source, reflected)
    if packet is None:
        raise ResolutionError("反射伤害必须至少包含一段有效伤害")
    return packet


def apply_reversal(ctx: TurnContext) -> None:
    """实现反转规则。

    普通伤害按合并后的整股攻击判断反转；反转后按原贡献拆分为分别指向
    各原攻击者的反射伤害。同一来源同一次技能被多人反转时只结算一次。
    自伤伤害包保持自伤语义，只能按声明目标转移给反转玩家。
    """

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
                        f"反转：{packet.source} 的自伤「{ctx.skill_name(packet.skill_id)}」"
                        f"声明目标包含反转玩家 {redirect}，自伤转移给 {redirect}"
                    )
                    continue
            result.append(packet)
            continue

        if packet.target not in ctx.reversals:
            result.append(packet)
            continue

        remaining_parts: list[DamagePart] = []
        grouped_parts: dict[tuple[str, str], list[DamagePart]] = {}
        for part in packet_parts(packet):
            if (
                not part.reversible
                or part.source == packet.target
                or part.damage_type == DAMAGE_SELF
            ):
                remaining_parts.append(part)
                continue
            if not any(value > 0 for value in part.segments):
                continue
            key = (part.source, part.skill_id)
            grouped_parts.setdefault(key, []).append(part)
        for key, group in grouped_parts.items():
            source, skill_id = key
            if key in reflected_keys:
                ctx.log(
                    f"反转：{packet.target} 对 {source} 的"
                    f"「{ctx.skill_name(skill_id)}」不再重复结算，该份伤害无效"
                )
                continue
            reflected_keys.add(key)
            reflected = reflected_packet(packet.target, group)
            result.append(reflected)
            ctx.log(
                f"反转：{packet.target} 将来自 {source} 的"
                f"「{ctx.skill_name(skill_id)}」{reflected.amount} 点伤害反转为"
                f" {packet.target} → {source}"
            )
        if not remaining_parts:
            continue
        if packet.parts:
            remaining = packet_from_parts(packet.target, remaining_parts)
            if remaining is not None:
                result.append(remaining)
        else:
            result.append(packet)

    ctx.packets = result


def _pierce_amount(packet: DamagePacket) -> int:
    if packet.parts:
        return sum(
            part.amount for part in packet.parts if is_pierce_damage(part)
        )
    return packet.amount if is_pierce_damage(packet) else 0


def defense_breakdown(
    packets: Sequence[DamagePacket], defense: int
) -> tuple[tuple[DamageSegment, ...], set[DamagePart]]:
    """按段、段内按攻击顺序抵扣，返回剩余段值及实际造成伤害的原攻击份额。"""

    surviving: list[DamageSegment] = []
    damaging: set[DamagePart] = set()
    for packet in packets:
        parts = packet_parts(packet)
        for index in range(len(packet.segments)):
            contributions = []
            for part in parts:
                segment = part.segments[index]
                if not segment:
                    continue
                contribution, = segment.contributions
                amount = contribution.amount
                if not contribution.pierce:
                    used = min(defense, amount)
                    amount -= used
                    defense -= used
                if amount > 0:
                    damaging.add(part)
                    contributions.append(replace(contribution, amount=amount))
            if contributions:
                surviving.append(DamageSegment.from_contributions(contributions))
    return tuple(surviving), damaging


def _compute_defense(
    ctx: TurnContext,
) -> tuple[dict[str, int], dict[str, tuple[DamageSegment, ...]]]:
    packets_by_target: dict[str, list[DamagePacket]] = {}
    for packet in ctx.packets:
        packets_by_target.setdefault(packet.target, []).append(packet)
    final_damage: dict[str, int] = {}
    final_segments: dict[str, tuple[DamageSegment, ...]] = {}
    for pid in ctx.players:
        defense = ctx.defense_pools.get(pid, 0)
        if (
            not isinstance(defense, int)
            or isinstance(defense, bool)
            or defense < 0
        ):
            raise ResolutionError(f"玩家 {pid} 的防御值必须是非负整数")
        surviving, _ = defense_breakdown(packets_by_target.get(pid, []), defense)
        final_segments[pid] = surviving
        final_damage[pid] = sum(surviving)
    return final_damage, final_segments


def apply_defense(ctx: TurnContext) -> dict[str, int]:
    """按伤害段依次用防御值抵扣，得到最终伤害段与最终伤害值。

    每段伤害的数值大于 0 时保留为一段；被完全抵扣的段消失，
    被部分抵扣的段保留剩余数值。生命值按最终伤害段数流失（每段 -1）。
    穿盾伤害无视防御系数，且不削减用于抵扣其他伤害的防御系数。
    合并伤害包中的普通伤害与穿盾伤害按各自贡献分别处理。
    """

    packets_by_target: dict[str, list[DamagePacket]] = {}
    for packet in ctx.packets:
        packets_by_target.setdefault(packet.target, []).append(packet)
    final_damage, final_segments = _compute_defense(ctx)
    for pid in ctx.players:
        packets = packets_by_target.get(pid, [])
        incoming = [
            segment for packet in packets for segment in packet.segments
        ]
        total = sum(incoming)
        defense = ctx.defense_pools.get(pid, 0)
        surviving = list(final_segments[pid])
        value = final_damage[pid]
        if total or defense:
            ctx.log(
                f"防御结算：玩家 {pid} 攻击总和 {total}（伤害段 {incoming}），"
                f"防御 {defense}，剩余伤害段 {surviving}，最终伤害 {value}"
            )
        pierce_value = sum(_pierce_amount(packet) for packet in packets)
        if pierce_value:
            ctx.log(
                f"穿盾伤害：玩家 {pid} 受到 {pierce_value} 点穿盾伤害，"
                f"无视防御系数且不削减防御系数"
            )

    ctx.final_segments = final_segments
    ctx.final_damage = final_damage
    return final_damage


def recompute_final_damage(ctx: TurnContext) -> dict[str, int]:
    """按当前伤害包与防御系数重新计算最终伤害段与最终伤害值（不写防御日志）。"""

    final_damage, final_segments = _compute_defense(ctx)
    ctx.final_damage = final_damage
    ctx.final_segments = final_segments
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
