# 魔力技能插件（example）

本插件为对局增加魔力资源和两种技能。基础攻防和自伤规则见 [GameRule.md](../../../GameRule.md)。

## 启用方式

- 单机网页在“新游戏设置”中勾选“启用魔力技能（冥想、火球）”。调用 `POST /api/new` 时将 `use_example_plugin` 设为 `true`，默认值为 `false`。
- 联机由服务端启用。在项目根目录运行 `python -m clapgame.online.server --players 2 --plugin example`。满员后，`plugins` 消息会列出本插件和两种新增技能。只启用本插件时，共有 22 个技能。

## 技能与结算

| 技能 | 类型 | 消耗 | 目标 | 效果 |
|---|---|---|---|---|
| 冥想 | 购买基础资源 | 无 | 无 | 获得 1 点魔力。 |
| 火球 | 伤害 | 1 点魔力 | 1 名其他存活玩家 | 攻击 2 段，每段 2 点（含 1 点加成）。可以使用自伤。 |

第一回合用“冥想”积攒魔力，下一回合即可使用“火球”。两段攻击分别抵消和防御。对手使用不耗电的“防御”时，2 点防御系数正好挡下第一段，第二段仍造成 2 点伤害，扣 1 点生命值。

## 开发与验证

[入口文件](__init__.py) 导出 `plugin = ExamplePlugin()`。安装时通过 `engine.register_resource_name(RESOURCE_MANA, "魔力")` 注册资源 `mana` 的显示名，再注册 `meditate` 和 `fireball`。前者属于 `SKILL_TYPE_BASIC_RESOURCE`，后者属于 `SKILL_TYPE_DAMAGE`，支持 `use_self_damage=True`。

`FireballSkill` 先生成 `segments=(1, 1)`。`_boost_fireball` 监听 `DAMAGE_MODIFIED`，调用 `apply_damage_bonus` 为每个正值段加 1，得到 `(2, 2)`。合并后仍能追溯火球贡献的伤害。插件已注册该监听器，重复注册会叠加增伤。

```python
from clapgame import GameEngine
from clapgame.skills.basic import install_builtin_skills

engine = GameEngine(players=["A", "B"])
install_builtin_skills(engine)
engine.register_plugin("example")

engine.submit("A", "冥想")
engine.submit("B", "买刀")
engine.resolve_turn()

engine.submit("A", "火球", targets=["B"])
engine.submit("B", "防御")
result = engine.resolve_turn()
assert result.final_damage["B"] == 2
assert result.hp_loss["B"] == 1
```

在项目根目录运行 `python -m unittest tests.test_plugins -v`，可检查插件加载、技能注册、资源消耗、逐段增伤与自伤。
