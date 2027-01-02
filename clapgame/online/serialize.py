"""在线模式使用的 JSON 序列化辅助：技能、出招、状态与结算结果。"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, Mapping, Sequence

from ..core.engine import GameEngine
from ..core.models import SKILL_TYPE_DAMAGE, SKILL_TYPE_OTHER, Action, DamageSegment
from ..core.registry import Skill


def serialize_skill(skill: Skill) -> dict[str, Any]:
    """把技能的元数据序列化为客户端可读的字典。"""

    metadata = skill.metadata
    cost = metadata.cost
    rule = metadata.target_rule
    return {
        "skill_id": metadata.skill_id,
        "name": metadata.name,
        "description": metadata.description,
        "phase": metadata.phase.value,
        "damage_type": metadata.damage_type,
        "skill_type": metadata.skill_type or SKILL_TYPE_OTHER,
        "supports_self_damage": metadata.skill_type == SKILL_TYPE_DAMAGE,
        "usable_when_dead": metadata.usable_when_dead,
        "action_usable": getattr(skill, "action_usable", True),
        "cost": {
            "fixed": dict(cost.fixed),
            "param_specs": {
                key: asdict(spec) for key, spec in cost.param_specs.items()
            },
            "param_costs": dict(cost.param_costs),
            "param_aliases": dict(cost.param_aliases),
        },
        "target_rule": {
            "min_targets": rule.min_targets,
            "max_targets": rule.max_targets,
            "allow_self": rule.allow_self,
            "allow_others": rule.allow_others,
            "default_all_others": rule.default_all_others,
        },
    }


def parse_action_params(payload: Mapping[str, Any]) -> dict[str, Any]:
    """检查出招参数的 JSON 结构，避免旧客户端的资源用量被静默丢弃。"""

    if "amount" in payload:
        raise ValueError("出招已移除 amount，请在 params 中按技能参数名填写")
    params = payload.get("params")
    if params is None:
        return {}
    if not isinstance(params, dict) or not all(isinstance(key, str) for key in params):
        raise ValueError("params 必须是键为字符串的对象")
    return params


def serialize_action(engine: GameEngine, action: Action) -> dict[str, Any]:
    """把一次出招序列化；包含技能中文名与“使用自伤”选项。"""

    return {
        "skill_id": action.skill_id,
        "name": engine.registry.display_name(action.skill_id),
        "targets": list(action.targets),
        "params": dict(action.params),
        "use_self_damage": action.use_self_damage,
        "self_damage": action.use_self_damage,
    }


def serialize_revive(revive: Any) -> dict[str, Any]:
    """把一次复活事件序列化为客户端可读的字典。"""

    return {
        "player_id": revive.player_id,
        "reason": revive.reason,
        "skill_id": revive.skill_id,
        "hp_before": revive.hp_before,
        "hp_after": revive.hp_after,
        "revive_count_before": revive.revive_count_before,
        "revive_count_after": revive.revive_count_after,
    }


def serialize_state(engine: GameEngine) -> dict[str, Any]:
    """序列化当前游戏状态（供 game_start 与每回合结算广播使用）。"""

    players: list[dict[str, Any]] = []
    manager = getattr(engine, "buff_manager", None)
    for player in engine.players.values():
        players.append(
            {
                "id": player.player_id,
                "alive": player.alive,
                "hp": player.hp,
                "max_hp": player.max_hp,
                "revive_count": player.revive_count,
                "resources": dict(player.resources),
                "resource_items": [
                    {"name": name, "amount": amount}
                    for name, amount in engine.resource_summary(player.player_id)
                ],
                "buff": (
                    manager.player_view(player.player_id)
                    if manager is not None
                    else None
                ),
            }
        )
    state = {
        "turn": engine.turn,
        "time_state": "special" if engine.turn == 0 else "action",
        "is_special_time_state": engine.turn == 0,
        "players": players,
        "alive_players": engine.alive_player_ids,
        "skills": [
            serialize_skill(skill) for skill in engine.registry.skills.values()
        ],
        "resource_names": dict(engine.resource_names),
        "winner": engine.winner,
        "game_over": engine.game_over,
    }
    if manager is not None:
        state["buff"] = manager.view()
    return state


def _segment_details(segments: Sequence[int]) -> list[dict[str, Any]]:
    """按数值数组的顺序提供各段份额。旧插件直接写入的整数没有可追溯的来源。"""

    details = []
    for segment in segments:
        detail: dict[str, Any] = {"amount": int(segment)}
        if isinstance(segment, DamageSegment):
            detail.update(
                source=segment.source,
                sources=list(segment.sources),
                original_source=segment.original_source,
                damage_type=segment.damage_type,
                pierce=segment.pierce,
                contributions=[asdict(item) for item in segment.contributions],
            )
        details.append(detail)
    return details


def serialize_result(engine: GameEngine, result: Any) -> dict[str, Any]:
    """序列化一个回合的结算结果。"""

    return {
        "turn": result.turn,
        "actions": {
            pid: serialize_action(engine, action)
            for pid, action in result.actions.items()
        },
        "attacks": [
            {"source": attack.source, "targets": list(attack.targets),
             "skill_id": attack.skill_id, "segments": list(attack.segments),
             "damage_type": attack.damage_type}
            for attack in result.attacks
        ],
        "attack_hits": [
            {"source": hit.source, "target": hit.target, "skill_id": hit.skill_id,
             "attack_index": hit.attack_index, "amount": hit.amount}
            for hit in result.attack_hits
        ],
        "hp_before_damage": dict(result.hp_before_damage),
        "ui_events": list(result.ui_events),
        "packets": [
            {
                "source": packet.source,
                "target": packet.target,
                "segments": list(packet.segments),
                "segment_details": _segment_details(packet.segments),
                "amount": packet.amount,
                "skill_id": packet.skill_id,
                "damage_type": packet.damage_type,
                "origin": packet.origin,
                "reversible": packet.reversible,
                "pierce": packet.pierce,
            }
            for packet in result.packets
        ],
        "final_damage": dict(result.final_damage),
        "final_segments": {
            pid: list(segments)
            for pid, segments in getattr(result, "final_segments", {}).items()
        },
        "final_segment_details": {
            pid: _segment_details(segments)
            for pid, segments in getattr(result, "final_segments", {}).items()
        },
        "hp_loss": dict(result.hp_loss),
        "deaths": list(result.deaths),
        "winner": result.winner,
        "logs": list(result.logs),
        "revives": [
            serialize_revive(revive)
            for revive in getattr(result, "revives", ())
        ],
    }
