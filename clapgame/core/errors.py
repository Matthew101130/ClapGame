"""核心异常类型。"""

from __future__ import annotations


class ClapGameError(Exception):
    """所有游戏核心异常的基类。"""


class DuplicatePlayerError(ClapGameError):
    """添加了重复的玩家 ID。"""


class UnknownPlayerError(ClapGameError):
    """引用了不存在的玩家。"""


class PlayerDeadError(ClapGameError):
    """死亡玩家尝试出招。"""


class UnknownSkillError(ClapGameError):
    """引用了未注册的技能。"""


class DuplicateSkillError(ClapGameError):
    """技能 ID、名称或别名发生冲突。"""


class InvalidActionError(ClapGameError):
    """出招本身不合法。"""


class InvalidTargetError(InvalidActionError):
    """目标选择不满足技能的目标规则。"""


class InsufficientResourceError(ClapGameError):
    """玩家资源不足以支付技能消耗。"""


class ResolutionError(ClapGameError):
    """回合或伤害结算无法继续。"""


class PluginLoadError(ClapGameError):
    """插件文件夹无法加载或不符合约定。"""


class DuplicatePluginError(ClapGameError):
    """重复注册了同名插件。"""
