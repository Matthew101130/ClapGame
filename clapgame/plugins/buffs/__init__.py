"""buffs 插件：从 packs 文件夹加载 buff 包，并在游戏开始时按随机顺序选择。

插件文件夹：``clapgame/plugins/buffs/``
包文件夹：``clapgame/plugins/buffs/packs/<包名>/``，内含 ``<包名>.json``
与若干英文文件名的 buff ``.py``。
"""

from __future__ import annotations

from ...core.engine import GameEngine
from .api import (
    BuffDefinition,
    BuffPackAPI,
    BuffSkillDefinition,
    NumberModifier,
)
from .manager import BuffActiveSkill, BuffManager, PACKS_DIR


class BuffPlugin:
    name = "buffs"
    description = "开局按随机顺序选择角色，获得该角色的专属技能。每个角色每局只能被选择一次。"

    def install(self, engine: GameEngine) -> None:
        manager = BuffManager(engine)
        manager.load_packs()
        manager.install_hooks()
        engine.buff_manager = manager


plugin = BuffPlugin()

__all__ = [
    "BuffActiveSkill",
    "BuffDefinition",
    "BuffManager",
    "BuffPackAPI",
    "BuffPlugin",
    "BuffSkillDefinition",
    "NumberModifier",
    "PACKS_DIR",
    "plugin",
]
