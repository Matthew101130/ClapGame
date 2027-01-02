"""技能协议与技能注册表。"""

from __future__ import annotations

from typing import Iterable, Protocol

from .errors import DuplicateSkillError, UnknownSkillError
from .models import Action, Attack, SkillMetadata, TurnContext


class Skill(Protocol):
    """技能协议。"""

    metadata: SkillMetadata

    def validate(self, ctx: TurnContext, action: Action) -> None:
        ...

    def activate(self, ctx: TurnContext, action: Action) -> None:
        ...

    def generate_attacks(self, ctx: TurnContext, action: Action) -> list[Attack]:
        ...


class BaseSkill:
    """技能基类，提供空的默认实现。"""

    metadata: SkillMetadata

    def validate(self, ctx: TurnContext, action: Action) -> None:
        return None

    def activate(self, ctx: TurnContext, action: Action) -> None:
        return None

    def generate_attacks(self, ctx: TurnContext, action: Action) -> list[Attack]:
        return []


class SkillRegistry:
    """按规范 ID、名称或别名解析技能。"""

    def __init__(self) -> None:
        self._skills: dict[str, Skill] = {}
        self._lookup: dict[str, str] = {}

    def register(self, skill: Skill, aliases: Iterable[str] = ()) -> Skill:
        metadata = getattr(skill, "metadata", None)
        if not isinstance(metadata, SkillMetadata):
            raise ValueError("技能必须提供 SkillMetadata 类型的 metadata")
        if isinstance(aliases, str):
            aliases = (aliases,)
        keys = [metadata.skill_id, metadata.name, *aliases]
        seen: set[str] = set()
        for key in keys:
            if not isinstance(key, str) or not key:
                raise ValueError("技能 ID、名称与别名必须是非空字符串")
            if key in seen:
                raise DuplicateSkillError(f"技能键重复: {key}")
            seen.add(key)
            if key in self._lookup:
                existing = self._lookup[key]
                raise DuplicateSkillError(
                    f"技能键 {key!r} 已被技能 {existing!r} 占用"
                )
        self._skills[metadata.skill_id] = skill
        for key in keys:
            self._lookup[key] = metadata.skill_id
        return skill

    def resolve(self, skill_id: str) -> Skill:
        canonical = self._lookup.get(skill_id)
        if canonical is None:
            raise UnknownSkillError(f"未注册的技能: {skill_id}")
        return self._skills[canonical]

    def display_name(self, skill_id: str) -> str:
        """供界面和结算日志使用，兼容插件生成的未注册攻击来源。"""
        if skill_id not in self:
            return "未知技能"
        return self.resolve(skill_id).metadata.name

    def canonical_id(self, skill_id: str) -> str:
        canonical = self._lookup.get(skill_id)
        if canonical is None:
            raise UnknownSkillError(f"未注册的技能: {skill_id}")
        return canonical

    @property
    def skills(self) -> dict[str, Skill]:
        return dict(self._skills)

    def __contains__(self, key: str) -> bool:
        return key in self._lookup

    def __len__(self) -> int:
        return len(self._skills)
