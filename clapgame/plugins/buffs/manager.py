"""buff 管理器：扫描加载 packs、选择流程、数值修改与结算钩子。

每个包文件夹需提供 ``<包名>.json`` 清单（列出 buff 文件名，不含 .py），
清单中的每个 ``.py`` 必须导出 ``buff``（BuffDefinition）与 ``register(api)``。
"""

from __future__ import annotations

import importlib.util
import json
import random
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, Iterable, Mapping

from ...core import recompute_final_damage
from ...core.engine import GameEngine
from ...core.errors import DuplicateSkillError, InvalidActionError
from ...core.events import EventPhase
from ...core.models import (
    DAMAGE_NONE,
    DAMAGE_SELF,
    SKILL_TYPE_OTHER,
    Action,
    CostSpec,
    ResolutionPhase,
    SkillMetadata,
    TargetRule,
    TurnContext,
)
from ...core.registry import BaseSkill
from ...skills.basic import preview_damaging_attacks
from .api import (
    BuffDefinition,
    BuffPackAPI,
    BuffSkillDefinition,
    NumberModifier,
)

PACKS_DIR = Path(__file__).resolve().parent / "packs"
_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z0-9_]+)\}")
_BUFF_FILE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _load_buff_module(path: Path, module_name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        module_name,
        path,
    )
    if spec is None or spec.loader is None:
        raise ValueError(f"无法加载 buff 文件: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    previous_dont_write = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(module_name, None)
        raise
    finally:
        sys.dont_write_bytecode = previous_dont_write
    return module


class BuffActiveSkill(BaseSkill):
    """由 buff 主动技能动态注册到引擎的技能。"""

    def __init__(
        self,
        manager: "BuffManager",
        buff: BuffDefinition,
        skill_def: BuffSkillDefinition,
    ) -> None:
        self.manager = manager
        self.buff = buff
        self.buff_id = buff.buff_id
        self.skill_def = skill_def
        self.skill_id = f"buff:{buff.buff_id}:{skill_def.skill_id}"
        self.action_usable = bool(skill_def.action_usable)
        self._qualified_name: str | None = None

    @property
    def metadata(self) -> SkillMetadata:
        numbers = self.manager.effective_numbers(self.buff_id)
        name = self.manager.format_text(self.skill_def.name, numbers)
        if self._qualified_name:
            name = self._qualified_name
        return SkillMetadata(
            skill_id=self.skill_id,
            name=name,
            description=self.manager.format_text(
                self.skill_def.description, numbers
            ),
            cost=CostSpec(),
            target_rule=TargetRule(
                min_targets=0,
                max_targets=0,
                allow_self=False,
                allow_others=False,
            ),
            phase=ResolutionPhase.PREPARE,
            damage_type=DAMAGE_NONE,
            skill_type=SKILL_TYPE_OTHER,
        )

    def validate(self, ctx: TurnContext, action: Action) -> None:
        if self.manager.buff_id_of(action.player_id) != self.buff_id:
            raise InvalidActionError(
                f"玩家 {action.player_id} 未持有 buff"
                f"「{self.buff.character}·{self.buff.title}」，"
                f"不能使用「{self.metadata.name}」"
            )
        if not self.action_usable:
            raise InvalidActionError(
                f"「{self.metadata.name}」只能在满足条件时发动，"
                "不能在出牌阶段主动使用"
            )

    def activate(self, ctx: TurnContext, action: Action) -> None:
        handler = self.manager._active_skill_handlers.get(
            (self.buff_id, self.skill_def.skill_id)
        )
        ctx.log(f"[buff] 玩家 {action.player_id} 使用「{self.metadata.name}」")
        if handler is not None:
            handler(ctx, action, self.manager, self.buff, self.skill_def)


class BuffManager:
    """每个引擎实例对应一个 BuffManager。"""

    def __init__(
        self,
        engine: GameEngine,
        *,
        packs_dir: str | Path | None = None,
    ) -> None:
        self.engine = engine
        self.packs_dir = Path(packs_dir) if packs_dir is not None else PACKS_DIR
        self.buffs: dict[str, BuffDefinition] = {}
        self.loaded_packs: list[str] = []
        self.number_modifiers: list[NumberModifier] = []

        self._buff_selected_handlers: dict[str, list[Callable[..., None]]] = {}
        self._buff_event_handlers: list[tuple[Any, int, int, str, Callable[..., None]]] = []
        self._global_event_handlers: list[tuple[Any, int, int, Callable[..., None]]] = []
        self._active_skill_handlers: dict[tuple[str, str], Callable[..., None]] = {}
        self._before_damage_handlers: dict[str, list[Callable[..., None]]] = {}
        self._triggered_skill_handlers: dict[
            tuple[str, str], dict[str, Callable[..., Any] | None]
        ] = {}
        self._registered_buff_skills: set[tuple[str, str]] = set()
        self._seq = 0
        self._hooks_installed = False

        self.assignments: dict[str, str | None] = {}
        self.selection_order: list[str] = []
        self.selection_index = 0
        self.selection_active = False
        self.selection_started = False
        self.taken_characters: set[str] = set()
        self.taken_buffs: set[str] = set()

        self.question_provider: Callable[[dict[str, Any], float], dict[str, Any] | None] | None = None
        self.question_timeout = 15.0
        self._question_seq = 0

    # ------------------------------------------------------------------
    # 包与定义加载
    # ------------------------------------------------------------------
    @staticmethod
    def _read_pack_manifest(folder: Path) -> list[str] | None:
        """读取 ``<包名>.json``；文件夹没有该清单时视为非 buff 包。"""

        manifest_path = folder / f"{folder.name}.json"
        if not manifest_path.is_file():
            return None
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(
                f"buff 包 {folder.name} 的清单 {manifest_path.name} 无法读取或解析: {exc}"
            ) from exc
        if not isinstance(data, list) or not data:
            raise ValueError(
                f"buff 包 {folder.name} 的 {manifest_path.name} 必须是非空的文件名列表"
            )
        names: list[str] = []
        seen: set[str] = set()
        for item in data:
            if not isinstance(item, str) or not _BUFF_FILE_NAME_RE.fullmatch(item):
                raise ValueError(
                    f"buff 包 {folder.name} 的清单包含非法的英文文件名: {item!r}"
                )
            if item in seen:
                raise ValueError(
                    f"buff 包 {folder.name} 的清单重复列出 buff 文件: {item}"
                )
            source = folder / f"{item}.py"
            if not source.is_file():
                raise ValueError(
                    f"buff 包 {folder.name} 缺少清单中列出的文件: {item}.py"
                )
            seen.add(item)
            names.append(item)
        return names

    def load_packs(self) -> None:
        if not self.packs_dir.is_dir():
            return
        for folder in sorted(self.packs_dir.iterdir(), key=lambda p: p.name):
            if not folder.is_dir():
                continue
            names = self._read_pack_manifest(folder)
            if names is None:
                continue
            modules: list[tuple[BuffDefinition, Callable[..., None]]] = []
            for name in names:
                module = _load_buff_module(
                    folder / f"{name}.py",
                    f"_clapgame_buff_{folder.name}_{name}",
                )
                buff = getattr(module, "buff", None)
                register = getattr(module, "register", None)
                if not isinstance(buff, BuffDefinition) or not callable(register):
                    raise ValueError(
                        f"buff 文件 {folder.name}/{name}.py 必须导出 "
                        "buff（BuffDefinition）与 register(api) 函数"
                    )
                modules.append((buff, register))
            api = BuffPackAPI(self, pack_name=folder.name)
            for buff, register in modules:
                api.add_buff(buff)
                register(api)
            self.loaded_packs.append(folder.name)

    def add_buff(self, buff: BuffDefinition) -> BuffDefinition:
        if not isinstance(buff, BuffDefinition):
            raise TypeError("add_buff 需要 BuffDefinition")
        if buff.buff_id in self.buffs:
            raise ValueError(f"buff ID 重复: {buff.buff_id}")
        self._validate_placeholders(buff)
        self.buffs[buff.buff_id] = buff
        return buff

    @staticmethod
    def _validate_placeholders(buff: BuffDefinition) -> None:
        texts: list[str] = []
        for value in buff.attributes.values():
            if isinstance(value, str):
                texts.append(value)
        for skill in buff.skills:
            texts.append(skill.name)
            texts.append(skill.description)
        for text in texts:
            for key in _PLACEHOLDER_RE.findall(text):
                if key not in buff.numbers:
                    raise ValueError(
                        f"buff {buff.buff_id} 的文本引用了未声明的数值 {key!r}"
                    )

    def add_number_modifier(
        self,
        target_buff_id: str,
        key: str,
        delta: int | Callable[[Any, str, str], int] = 0,
        *,
        source_buff_id: str | None = None,
        description: str = "",
    ) -> NumberModifier:
        modifier = NumberModifier(
            target_buff_id=target_buff_id,
            key=key,
            delta=delta,
            source_buff_id=source_buff_id,
            description=description,
        )
        self.number_modifiers.append(modifier)
        return modifier

    def add_buff_selected_handler(self, buff_id: str, handler: Callable[..., None]) -> None:
        self._buff_selected_handlers.setdefault(buff_id, []).append(handler)

    def add_active_skill_handler(
        self, buff_id: str, skill_id: str, handler: Callable[..., None]
    ) -> None:
        self._active_skill_handlers[(buff_id, skill_id)] = handler

    def add_before_damage_handler(self, buff_id: str, handler: Callable[..., None]) -> None:
        self._before_damage_handlers.setdefault(buff_id, []).append(handler)

    def add_triggered_skill_handler(
        self,
        buff_id: str,
        skill_id: str,
        handler: Callable[..., None],
        *,
        available: Callable[..., bool] | None = None,
    ) -> None:
        self._triggered_skill_handlers[(buff_id, skill_id)] = {
            "handler": handler,
            "available": available,
        }

    def add_event_handler(
        self, phase: Any, handler: Callable[..., None], priority: int = 0
    ) -> None:
        self._seq += 1
        self._global_event_handlers.append((phase, priority, self._seq, handler))
        if self._hooks_installed:
            self.engine.on(phase, lambda ctx, h=handler: h(ctx, self), priority=priority)

    def add_buff_event_handler(
        self,
        buff_id: str,
        phase: Any,
        handler: Callable[..., None],
        priority: int = 0,
    ) -> None:
        self._seq += 1
        self._buff_event_handlers.append(
            (phase, priority, self._seq, buff_id, handler)
        )
        if self._hooks_installed:
            self._register_buff_event(buff_id, phase, handler, priority)

    def _register_buff_event(
        self,
        buff_id: str,
        phase: Any,
        handler: Callable[..., None],
        priority: int,
    ) -> None:
        def wrapper(ctx: TurnContext) -> None:
            holder = self.holder_of(buff_id)
            if holder is None:
                return
            buff = self.buffs.get(buff_id)
            if buff is None:
                return
            handler(ctx, self, holder, buff)

        self.engine.on(phase, wrapper, priority=priority)

    # ------------------------------------------------------------------
    # 安装
    # ------------------------------------------------------------------
    def install_hooks(self) -> None:
        if self._hooks_installed:
            return
        self._hooks_installed = True
        self.engine.on(EventPhase.ATTACKS_GENERATED, self._on_attacks_generated)
        self.engine.on(
            EventPhase.BEFORE_ATTACK_VS_ATTACK,
            self._on_before_attack_vs_attack,
            priority=200,
        )
        self.engine.on(EventPhase.FINAL_DAMAGE, self._on_final_damage)
        self.engine.on(EventPhase.TURN_END, self._on_turn_end)
        for phase, priority, _seq, handler in self._global_event_handlers:
            self.engine.on(
                phase,
                lambda ctx, h=handler: h(ctx, self),
                priority=priority,
            )
        for phase, priority, _seq, buff_id, handler in self._buff_event_handlers:
            self._register_buff_event(buff_id, phase, handler, priority)

    # ------------------------------------------------------------------
    # 选择流程
    # ------------------------------------------------------------------
    def has_buffs(self) -> bool:
        return bool(self.buffs)

    @property
    def current_player(self) -> str | None:
        if not self.selection_active:
            return None
        if 0 <= self.selection_index < len(self.selection_order):
            return self.selection_order[self.selection_index]
        return None

    def available_buff_ids(self) -> list[str]:
        return [
            buff_id
            for buff_id, buff in self.buffs.items()
            if buff_id not in self.taken_buffs
            and buff.character not in self.taken_characters
        ]

    def reset_selection(self) -> None:
        """清空选择状态（例如在线模式创建新一局、尚未真正开始时）。"""

        self.selection_order = []
        self.selection_index = 0
        self.selection_active = False
        self.selection_started = False
        self.assignments = {}
        self.taken_characters = set()
        self.taken_buffs = set()
        for player in self.engine.players.values():
            player.flags.pop("buff", None)

    def start_selection(
        self,
        player_ids: Iterable[str],
        *,
        order: Iterable[str] | None = None,
        rng: random.Random | None = None,
    ) -> dict[str, Any]:
        ids = [pid for pid in player_ids if pid in self.engine.players]
        if order is not None:
            order_list = [pid for pid in order if pid in ids]
            for pid in ids:
                if pid not in order_list:
                    order_list.append(pid)
        else:
            order_list = list(ids)
            (rng or random).shuffle(order_list)
        self.selection_order = order_list
        self.selection_index = 0
        self.assignments = {pid: None for pid in ids}
        self.taken_characters = set()
        self.taken_buffs = set()
        self.selection_active = bool(self.buffs) and bool(order_list)
        self.selection_started = True
        for pid in ids:
            player = self.engine.players[pid]
            player.flags.pop("buff", None)
        self._skip_unavailable()
        return self.view()

    def remove_player(self, player_id: str) -> None:
        """释放角色，保留其他玩家的选择和轮次。"""
        buff_id = self.assignments.pop(player_id, None)
        if buff_id:
            self.taken_buffs.discard(buff_id)
            self.taken_characters.discard(self.get_buff(buff_id).character)
        if player_id in self.selection_order:
            index = self.selection_order.index(player_id)
            self.selection_order.pop(index)
            if index < self.selection_index:
                self.selection_index -= 1
            self._skip_unavailable()

    def _skip_unavailable(self) -> None:
        """当可选 buff 已用完时，后续玩家自动跳过（不持有 buff）。"""

        while self.selection_active and self.selection_index < len(self.selection_order):
            if self.available_buff_ids():
                return
            self.assignments[self.selection_order[self.selection_index]] = None
            self.selection_index += 1
        if self.selection_active and self.selection_index >= len(self.selection_order):
            self.selection_active = False
            self._finalize_selection()

    def choose(self, player_id: str, buff_id: str) -> dict[str, Any]:
        if not self.selection_active:
            raise InvalidActionError("buff 选择阶段已结束")
        current = self.current_player
        if current != player_id:
            raise InvalidActionError(
                f"当前应由玩家 {current} 选择 buff，尚未轮到玩家 {player_id}"
            )
        if buff_id not in self.buffs:
            raise InvalidActionError("未找到该角色，请重新选择")
        buff = self.buffs[buff_id]
        if buff_id in self.taken_buffs or buff.character in self.taken_characters:
            raise InvalidActionError(
                f"角色「{buff.character}」的 buff 已被选择，不能重复选择"
            )
        self.assignments[player_id] = buff_id
        self.taken_buffs.add(buff_id)
        self.taken_characters.add(buff.character)
        self.engine.players[player_id].flags["buff"] = {
            "buff_id": buff_id,
            "state": {},
        }
        self.selection_index += 1
        self._skip_unavailable()
        return self.view()

    def _finalize_selection(self) -> None:
        for player_id in self.selection_order:
            buff_id = self.assignments.get(player_id)
            if not buff_id:
                continue
            buff = self.buffs[buff_id]
            for skill_def in buff.skills:
                if skill_def.kind == "active":
                    self._register_active_skill(buff, skill_def)
            for handler in self._buff_selected_handlers.get(buff_id, ()):
                handler(self.engine, self, player_id, buff)

    def _register_active_skill(
        self, buff: BuffDefinition, skill_def: BuffSkillDefinition
    ) -> None:
        key = (buff.buff_id, skill_def.skill_id)
        if key in self._registered_buff_skills:
            return
        skill = BuffActiveSkill(self, buff, skill_def)
        try:
            self.engine.register_skill(skill)
        except DuplicateSkillError:
            numbers = self.effective_numbers(buff.buff_id)
            skill._qualified_name = (
                f"{buff.character}·{self.format_text(skill_def.name, numbers)}"
            )
            self.engine.register_skill(skill)
        self._registered_buff_skills.add(key)

    # ------------------------------------------------------------------
    # 查询与格式化
    # ------------------------------------------------------------------
    def get_buff(self, buff_id: str) -> BuffDefinition:
        return self.buffs[buff_id]

    def buff_id_of(self, player_id: str) -> str | None:
        player = self.engine.players.get(player_id)
        if player is None:
            return None
        entry = player.flags.get("buff")
        if isinstance(entry, Mapping):
            buff_id = entry.get("buff_id")
            if isinstance(buff_id, str):
                return buff_id
        return None

    def player_state(self, player_id: str) -> dict[str, Any]:
        player = self.engine.players[player_id]
        entry = player.flags.setdefault("buff", {"buff_id": None, "state": {}})
        state = entry.setdefault("state", {})
        if not isinstance(state, dict):
            state = {}
            entry["state"] = state
        return state

    def holder_of(self, buff_id: str) -> str | None:
        for pid, selected in self.assignments.items():
            if selected == buff_id:
                return pid
        return None

    def is_buff_selected(self, buff_id: str) -> bool:
        return buff_id in self.assignments.values()

    def effective_numbers(self, buff_id: str) -> dict[str, int]:
        buff = self.buffs.get(buff_id)
        numbers = dict(buff.numbers) if buff is not None else {}
        for modifier in self.number_modifiers:
            if modifier.target_buff_id != buff_id:
                continue
            if modifier.source_buff_id and not self.is_buff_selected(
                modifier.source_buff_id
            ):
                continue
            delta = modifier.delta
            if callable(delta):
                delta = delta(self, buff_id, modifier.key)
            if isinstance(delta, bool) or not isinstance(delta, int):
                try:
                    delta = int(delta)
                except (TypeError, ValueError):
                    continue
            numbers[modifier.key] = numbers.get(modifier.key, 0) + delta
        return {key: max(0, value) for key, value in numbers.items()}

    @staticmethod
    def format_text(text: str, numbers: Mapping[str, int]) -> str:
        if not isinstance(text, str):
            return str(text)

        def repl(match: re.Match[str]) -> str:
            key = match.group(1)
            if key in numbers:
                return str(numbers[key])
            return match.group(0)

        return _PLACEHOLDER_RE.sub(repl, text)

    def describe_buff(self, buff_id: str) -> dict[str, Any]:
        buff = self.buffs[buff_id]
        numbers = self.effective_numbers(buff_id)
        attributes: dict[str, str] = {}
        for name, value in buff.attributes.items():
            if isinstance(value, str):
                attributes[str(name)] = self.format_text(value, numbers)
            else:
                attributes[str(name)] = str(value)
        attributes_text = "，".join(
            f"{name}：{value}" for name, value in attributes.items()
        )
        header = f"{buff.character}·{buff.title}"
        if attributes_text:
            header += f"（{attributes_text}）"
        skills: list[dict[str, Any]] = []
        for skill in buff.skills:
            name = self.format_text(skill.name, numbers)
            description = self.format_text(skill.description, numbers)
            display = {
                "skill_id": skill.skill_id,
                "name": name,
                "kind": skill.kind,
                "action_usable": bool(skill.action_usable),
                "trigger": skill.trigger,
                "description": description,
                "text": f"{name}：{description}",
            }
            if skill.tag:
                display["tag"] = skill.tag
                display["text"] = f"【{skill.tag}】{display['text']}"
            skills.append(display)
        return {
            "buff_id": buff.buff_id,
            "character": buff.character,
            "title": buff.title,
            "pack": buff.pack,
            "attributes": attributes,
            "attributes_text": attributes_text,
            "header": header,
            "numbers": numbers,
            "skills": skills,
            "full_text": header + "".join(
                "\n" + skill["text"] for skill in skills
            ),
        }

    def player_view(self, player_id: str) -> dict[str, Any] | None:
        buff_id = self.buff_id_of(player_id)
        if not buff_id or buff_id not in self.buffs:
            return None
        display = self.describe_buff(buff_id)
        return {
            "buff_id": buff_id,
            "header": display["header"],
            "character": display["character"],
            "title": display["title"],
            "display": display,
            "state": dict(self.player_state(player_id)),
        }

    def view(self) -> dict[str, Any]:
        return {
            "active": self.selection_active,
            "order": list(self.selection_order),
            "index": self.selection_index,
            "current_player": self.current_player,
            "taken_characters": sorted(self.taken_characters),
            "taken_buff_ids": sorted(self.taken_buffs),
            "options": [
                self.describe_buff(buff_id)
                for buff_id in self.available_buff_ids()
            ]
            if self.selection_active
            else [],
            "assignments": dict(self.assignments),
            "players": {
                pid: self.player_view(pid)
                for pid in self.assignments
                if self.buff_id_of(pid)
            },
            "packs": list(self.loaded_packs),
            "timeout": self.question_timeout,
        }

    # ------------------------------------------------------------------
    # 提问
    # ------------------------------------------------------------------
    def ask(
        self, question: dict[str, Any], timeout: float | None = None
    ) -> dict[str, Any] | None:
        timeout = self.question_timeout if timeout is None else timeout
        self._question_seq += 1
        payload = dict(question)
        payload.setdefault("id", f"buffq-{self._question_seq}")
        payload["timeout"] = timeout
        provider = self.question_provider
        if provider is None:
            return None
        return provider(payload, timeout)

    # ------------------------------------------------------------------
    # 结算钩子
    # ------------------------------------------------------------------
    def _on_attacks_generated(self, ctx: TurnContext) -> None:
        info = ctx.metadata.setdefault("buffs", {})
        targeting = info.setdefault("attacks_targeting", {})
        for attack in ctx.attacks:
            if attack.damage_type == DAMAGE_SELF:
                continue
            for target in attack.targets:
                if target == attack.source:
                    continue
                targeting.setdefault(target, []).append(
                    (attack.source, attack.skill_id)
                )

    def attacks_targeting_player(
        self, ctx: TurnContext, player_id: str
    ) -> list[tuple[str, str]]:
        info = ctx.metadata.get("buffs", {})
        targeting = info.get("attacks_targeting", {})
        return list(targeting.get(player_id, ()))

    def _recompute_final(self, ctx: TurnContext) -> None:
        recompute_final_damage(ctx)

    def _on_before_attack_vs_attack(self, ctx: TurnContext) -> None:
        # 目标要在合并前改动，但只有完整攻防结算后仍会受伤的玩家才需要回答。
        for pid in list(ctx.players):
            player = ctx.players[pid]
            if not player.alive:
                continue
            buff_id = self.buff_id_of(pid)
            if not buff_id:
                continue
            buff = self.buffs.get(buff_id)
            if buff is None:
                continue
            for skill_def in buff.skills:
                entry = self._triggered_skill_handlers.get(
                    (buff_id, skill_def.skill_id)
                )
                if entry is None:
                    continue
                damaging = preview_damaging_attacks(ctx, pid)
                if not damaging:
                    break
                available = entry.get("available")
                if available is not None and not available(
                    ctx, self, pid, buff, skill_def
                ):
                    continue
                numbers = self.effective_numbers(buff_id)
                skill_name = self.format_text(skill_def.name, numbers)
                description = self.format_text(skill_def.description, numbers)
                targets = [
                    {"id": other, "label": other}
                    for other, other_player in ctx.players.items()
                    if other_player.alive and other != pid
                ]
                if not targets:
                    continue
                question = {
                    "kind": "buff_triggered_skill",
                    "player_id": pid,
                    "buff_id": buff_id,
                    "buff_character": buff.character,
                    "buff_title": buff.title,
                    "skill_id": skill_def.skill_id,
                    "skill_name": skill_name,
                    "description": description,
                    "prompt": f"玩家 {pid} 即将受到伤害，是否发动「{skill_name}」？",
                    "targets": targets,
                    "requires_target": True,
                    "allow_decline": True,
                    "timeout": self.question_timeout,
                }
                if skill_def.tag:
                    question["tag"] = skill_def.tag
                response = self.ask(question)
                if not response or not response.get("use"):
                    reason = "超时" if response is None else "放弃"
                    ctx.log(
                        f"[buff] 玩家 {pid} 的「{skill_name}」未发动（{reason}）"
                    )
                    continue
                ctx.log(f"[buff] 玩家 {pid} 发动「{skill_name}」")
                ctx.show_effect(response.get("target") or pid, skill_name, source=pid)
                handler = entry.get("handler")
                if handler is not None:
                    info = ctx.metadata.setdefault("buffs", {})
                    info.setdefault("damaging_attacks", {})[pid] = damaging
                    handler(ctx, self, pid, buff, skill_def, response)

    def _on_final_damage(self, ctx: TurnContext) -> None:
        # 自动“即将受到伤害”效果（如久世免疫）。
        for pid in list(ctx.players):
            player = ctx.players[pid]
            if not player.alive or ctx.final_damage.get(pid, 0) <= 0:
                continue
            buff_id = self.buff_id_of(pid)
            if not buff_id:
                continue
            buff = self.buffs.get(buff_id)
            if buff is None:
                continue
            for handler in list(self._before_damage_handlers.get(buff_id, ())):
                if ctx.final_damage.get(pid, 0) <= 0:
                    break
                handler(ctx, self, pid, buff)
                self._recompute_final(ctx)

    def _on_turn_end(self, ctx: TurnContext) -> None:
        for pid in self.assignments:
            if self.buff_id_of(pid) is None:
                continue
            state = self.player_state(pid)
            if "transfer_to" in state:
                state["transfer_to"] = None
                state["transfer_turn"] = None


__all__ = ["BuffActiveSkill", "BuffManager", "PACKS_DIR"]
