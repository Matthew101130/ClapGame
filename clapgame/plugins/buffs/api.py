"""buff 包（pack）的公共数据模型与注册接口。

buff 包位于 ``clapgame/plugins/buffs/packs/<包名>/``：包内每个 buff 一个
英文文件名的 ``.py``，并由 ``<包名>.json`` 列出全部 buff 文件名（不含后缀）。
每个 buff 文件统一导出 ``buff``（:class:`BuffDefinition`）与 ``register(api)``；
``register`` 接收 :class:`BuffPackAPI`，用于注册数值修改器、事件处理器与技能。
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Callable, Iterable, Mapping


@dataclass(frozen=True)
class BuffSkillDefinition:
    """一个 buff 技能的定义。

    ``tag`` 是可选的技能显示标签，默认为空。``kind`` 决定
    运行方式：``passive`` 为自动生效的被动/触发效果，``active`` 会注册到
    技能选择列表，``triggered`` 为仅在回合外询问的技能。
    ``action_usable`` 为 False 的主动技能仍然会出现在 buff 详情的技能控件中，
    但不能在普通出招阶段主动提交（例如“所闻遍计”只能在即将受到伤害时发动）。
    """

    skill_id: str
    name: str
    tag: str = ""
    description: str = ""
    kind: str = "passive"
    action_usable: bool | None = None
    trigger: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.skill_id, str) or not self.skill_id:
            raise ValueError("buff 技能的 skill_id 不能为空")
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("buff 技能的 name 不能为空")
        if not isinstance(self.tag, str):
            raise ValueError("buff 技能的 tag 必须是字符串")
        if self.kind not in ("passive", "active", "triggered"):
            raise ValueError(f"未知的 buff 技能类型: {self.kind!r}")
        if self.action_usable is None:
            object.__setattr__(
                self,
                "action_usable",
                self.kind == "active" and not self.trigger,
            )
        object.__setattr__(self, "metadata", dict(self.metadata))


@dataclass(frozen=True)
class BuffDefinition:
    """一个可被玩家选择的 buff（角色名、称号、自定义属性与技能列表）。

    ``attributes`` 与 ``numbers`` 中的阿拉伯数字通过 ``{键名}`` 占位符引用，
    其他 buff 可以用 :meth:`BuffPackAPI.modify_number` 修改对应数值。
    """

    buff_id: str
    character: str
    title: str
    attributes: Mapping[str, Any] = field(default_factory=dict)
    skills: tuple[BuffSkillDefinition, ...] = ()
    numbers: Mapping[str, int] = field(default_factory=dict)
    pack: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.buff_id, str) or not self.buff_id:
            raise ValueError("buff_id 不能为空")
        if not isinstance(self.character, str) or not self.character:
            raise ValueError("角色名不能为空")
        if not isinstance(self.title, str) or not self.title:
            raise ValueError("称号不能为空")
        skills = tuple(self.skills)
        seen: set[str] = set()
        for skill in skills:
            if not isinstance(skill, BuffSkillDefinition):
                raise ValueError("buff.skills 只能包含 BuffSkillDefinition")
            if skill.skill_id in seen:
                raise ValueError(f"buff {self.buff_id} 的技能 ID 重复: {skill.skill_id}")
            seen.add(skill.skill_id)
        numbers = dict(self.numbers)
        for key, value in numbers.items():
            if not isinstance(key, str) or not key:
                raise ValueError("buff 数值键不能为空")
            if not isinstance(value, int) or isinstance(value, bool):
                raise ValueError(f"buff 数值 {key} 必须是整数")
        object.__setattr__(self, "attributes", dict(self.attributes))
        object.__setattr__(self, "skills", skills)
        object.__setattr__(self, "numbers", numbers)


NumberDelta = int | Callable[[Any, str, str], int]


@dataclass(frozen=True)
class NumberModifier:
    """其他 buff 对某个 buff 数值的修改。"""

    target_buff_id: str
    key: str
    delta: NumberDelta
    source_buff_id: str | None = None
    description: str = ""


@dataclass
class BuffPackAPI:
    """传给包 ``register(api)`` 的注册接口。"""

    manager: Any
    pack_name: str = ""

    def add_buff(self, buff: BuffDefinition) -> BuffDefinition:
        if not isinstance(buff, BuffDefinition):
            raise TypeError("add_buff 需要 BuffDefinition")
        if not buff.pack and self.pack_name:
            buff = replace(buff, pack=self.pack_name)
        return self.manager.add_buff(buff)

    def add_buffs(self, buffs: Iterable[BuffDefinition]) -> None:
        for buff in buffs:
            self.add_buff(buff)

    def modify_number(
        self,
        target_buff_id: str,
        key: str,
        delta: NumberDelta = 0,
        *,
        source_buff_id: str | None = None,
        description: str = "",
    ) -> NumberModifier:
        """让某个 buff 修改另一个 buff 的数值（delta 可为整数或回调）。

        指定 ``source_buff_id`` 时，只有该来源 buff 已被任意玩家选择后修改
        才生效；不指定时始终生效。
        """

        return self.manager.add_number_modifier(
            target_buff_id,
            key,
            delta,
            source_buff_id=source_buff_id,
            description=description,
        )

    # 常用别名
    add_number_modifier = modify_number

    def on_buff_selected(
        self,
        buff_id: str,
        handler: Callable[[Any, Any, str, BuffDefinition], None],
    ) -> None:
        """所有玩家选择完毕、应用 buff 初始效果时调用。

        回调签名：``handler(engine, manager, player_id, buff)``。
        """

        self.manager.add_buff_selected_handler(buff_id, handler)

    def on_buff_event(
        self,
        buff_id: str,
        phase: Any,
        handler: Callable[[Any, Any, str, BuffDefinition], None],
        priority: int = 0,
    ) -> None:
        """为拥有指定 buff 的每名玩家注册事件处理器。

        回调签名：``handler(ctx, manager, player_id, buff)``。
        """

        self.manager.add_buff_event_handler(buff_id, phase, handler, priority)

    def on_event(
        self,
        phase: Any,
        handler: Callable[[Any, Any], None],
        priority: int = 0,
    ) -> None:
        """注册全局事件处理器 ``handler(ctx, manager)``。"""

        self.manager.add_event_handler(phase, handler, priority)

    def on_active_skill(
        self,
        buff_id: str,
        skill_id: str,
        handler: Callable[[Any, Any, Any, BuffDefinition, BuffSkillDefinition], None],
    ) -> None:
        """为主动技能注册普通出招阶段的执行回调。

        回调签名：``handler(ctx, action, manager, buff, skill_def)``。
        """

        self.manager.add_active_skill_handler(buff_id, skill_id, handler)

    def on_before_damage(
        self,
        buff_id: str,
        handler: Callable[[Any, Any, str, BuffDefinition], None],
    ) -> None:
        """角色即将受到伤害（最终伤害已确定、尚未扣除）时自动调用。

        回调签名：``handler(ctx, manager, player_id, buff)``。
        """

        self.manager.add_before_damage_handler(buff_id, handler)

    def on_triggered_skill(
        self,
        buff_id: str,
        skill_id: str,
        handler: Callable[[Any, Any, str, BuffDefinition, BuffSkillDefinition, Mapping[str, Any]], None],
        *,
        available: Callable[[Any, Any, str, BuffDefinition, BuffSkillDefinition], bool] | None = None,
    ) -> None:
        """注册回合外主动技能：角色即将受伤时由管理器询问玩家。

        ``available`` 返回 False 时不会询问；``handler`` 在玩家同意后执行，
        回调签名 ``handler(ctx, manager, player_id, buff, skill_def, response)``，
        ``response`` 形如 ``{"use": True, "target": "B"}``。
        """

        self.manager.add_triggered_skill_handler(
            buff_id, skill_id, handler, available=available
        )


__all__ = [
    "BuffDefinition",
    "BuffPackAPI",
    "BuffSkillDefinition",
    "NumberDelta",
    "NumberModifier",
]
