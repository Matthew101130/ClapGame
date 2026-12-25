"""插件实现包：每个插件是一个子文件夹，文件夹内 __init__.py 导出 plugin 对象或 install(engine) 函数。"""

from .example import ExamplePlugin, FireballSkill, MeditateSkill, RESOURCE_MANA

__all__ = ["ExamplePlugin", "FireballSkill", "MeditateSkill", "RESOURCE_MANA"]
