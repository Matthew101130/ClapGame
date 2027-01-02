"""事件阶段与事件总线。"""

from __future__ import annotations

from enum import Enum
from typing import Callable

from .models import TurnContext

EventHandler = Callable[[TurnContext], None]


class EventPhase(Enum):
    """结算管线中的事件阶段，按定义顺序执行。"""

    TURN_START = "turn_start"
    TARGETS_RESOLVED = "targets_resolved"
    COSTS_PAID = "costs_paid"
    ATTACKS_GENERATED = "attacks_generated"
    ATTACKS_MODIFIED = "attacks_modified"
    DAMAGE_MODIFIED = "damage_modified"
    BEFORE_ATTACK_VS_ATTACK = "before_attack_vs_attack"
    ATTACK_VS_ATTACK_RESOLVED = "attack_vs_attack_resolved"
    REVERSAL_APPLIED = "reversal_applied"
    DEFENSE_APPLIED = "defense_applied"
    FINAL_DAMAGE = "final_damage"
    DAMAGE_APPLIED = "damage_applied"
    REVIVE = "revive"
    DEATHS_RESOLVED = "deaths_resolved"
    TURN_END = "turn_end"


class EventBus:
    """按优先级分发回合事件。"""

    def __init__(self) -> None:
        self._handlers: dict[EventPhase, list[tuple[int, int, EventHandler]]] = {}
        self._sequence = 0

    def on(
        self,
        phase: EventPhase,
        handler: EventHandler,
        priority: int = 0,
    ) -> EventHandler:
        self._handlers.setdefault(phase, []).append(
            (priority, self._sequence, handler)
        )
        self._sequence += 1
        return handler

    def emit(self, phase: EventPhase, ctx: TurnContext) -> None:
        handlers = sorted(
            self._handlers.get(phase, ()),
            key=lambda item: (item[0], item[1]),
        )
        for _, _, handler in handlers:
            handler(ctx)
