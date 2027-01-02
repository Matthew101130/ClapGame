# ClapGame —— 可扩展回合制游戏核心

ClapGame 是用 Python 3.11+ 编写的回合制游戏核心。`clapgame.core` 管理玩家状态、回合、技能注册、事件和伤害结算，`clapgame.skills.basic` 注册 20 个初始技能。核心、单机网页和多人联机服务只依赖 Python 标准库。

[游戏规则](GameRule.md) 和本文的运行、验收示例均以默认对局为准。本文介绍通用扩展接口。各插件的玩法、启用方式和专用接口见[插件目录](clapgame/plugins/)下各自的 `README.md`。

## 项目主要目录

```
ClapGame/
├── README.md
├── GameRule.md
├── AGENTS.md
├── build_exe.py                 # Windows 下安装 PyInstaller 并打包 ClapGame（onedir 文件夹模式）
├── main.py                      # 可选源码入口：等价于 python -m clapgame.online.app
├── .gitignore
├── clapgame/
│   ├── __init__.py              # 对外导出核心 API
│   ├── core/
│   │   ├── __init__.py
│   │   ├── errors.py            # 异常类型
│   │   ├── models.py            # 玩家、出招、攻击、伤害包、回合上下文
│   │   ├── events.py            # 事件阶段与事件总线
│   │   ├── registry.py          # 技能协议与技能注册表
│   │   ├── plugins.py           # 插件协议与插件文件夹加载
│   │   ├── resolver.py          # 攻击对攻击、反转、防御、最终伤害
│   │   └── engine.py            # GameEngine 回合引擎
│   ├── skills/
│   │   ├── __init__.py
│   │   └── basic.py             # 初始技能：买刀、买鱼、买水、买飞刃、杀、冰冻、烤鱼、吃鱼、放电、充电、反转、防御、拜佛、虫洞、黑洞、类星体、布置、切割、喷水、弹反
│   ├── plugins/                 # 每个子目录存放一个插件及其说明
│   ├── web/
│   │   ├── __init__.py
│   │   ├── __main__.py          # python -m clapgame.web 入口
│   │   ├── server.py            # 纯标准库 HTTP 服务与会话封装
│   │   └── static/
│   │       └── index.html       # 简易前端页面（单人操控所有玩家）
│   └── online/
│       ├── __init__.py
│       ├── protocol.py          # 在线 JSON Lines 协议常量与编解码
│       ├── serialize.py         # 在线状态/出招/结算结果序列化
│       ├── game_flow.py         # 游戏流程控制（阶段、准备、结算、下一局重置）
│       ├── server.py            # 多人在线服务端（网络传输 + 协议，默认端口 11451）
│       ├── client.py            # 多人在线交互式客户端（可多开）
│       ├── server_web.py        # 服务端 Web 控制台（默认 11452）
│       ├── client_web.py        # 客户端 Web 图形界面代理（默认 11453）
│       ├── client_desktop.py    # 客户端桌面 WebView 窗口启动器
│       ├── server_gui.py        # 服务端 Tk 图形窗口（日志输出到多行文本控件）
│       ├── app.py               # 桌面启动器，提供客户端、服务端和本地试玩
│       ├── desktop_theme.py     # 桌面主题、启动器画面和席位头像
│       ├── arena.py             # 本地试玩和兼容入口
│       └── static/
│           ├── choice_filters.js # 单机与联机共用的技能参数控件和筛选逻辑
│           ├── game_ui.js       # 牌桌、出招牌、血条、回合外询问和结算动画
│           ├── game_ui.css      # 共享控件样式
│           ├── server_dashboard.html
│           ├── arena/           # 桌面客户端使用的水墨牌桌
│           ├── desktop/         # 启动器和桌面服务端的本地美术资源
│           └── client_web.html  # 浏览器客户端首页
└── tests/
    ├── __init__.py
    ├── helpers.py               # 测试辅助与自定义技能
    ├── test_basic_skills.py
    ├── test_fish_skills.py       # 鱼资源、冰冻/烤鱼/吃鱼、改造后的杀与复活
    ├── test_water_blade_skills.py # 水/飞刃资源、布置、切割（穿盾）、喷水、弹反
    ├── test_damage_resolution.py
    ├── test_reversal_defense.py
    ├── test_turns.py
    ├── test_plugins.py
    ├── test_online.py           # 多人在线端到端测试
    └── test_web.py              # 前端会话与 HTTP 接口测试
```

## 快速开始

```python
from clapgame import GameEngine
from clapgame.skills.basic import install_builtin_skills

engine = GameEngine(players=["A", "B", "C"])
install_builtin_skills(engine)

# 给玩家设置初始资源（也可以在 add_player 时通过 resources 传入）
engine.players["A"].add_resource("knives", 2)
engine.players["B"].add_resource("knives", 2)
engine.players["C"].add_resource("knives", 2)

engine.submit("A", "杀", targets=["C"], params={"knives": 2})
engine.submit("B", "杀", targets=["C"], params={"knives": 2})
engine.submit("C", "杀", targets=["A"], params={"knives": 2})
result = engine.resolve_turn()

print("\n".join(result.logs))
print({pid: p.alive for pid, p in engine.players.items()})
```

技能既可以使用英文 ID（如 `"kill"`），也可以使用中文名称（如 `"杀"`）。注册表会统一解析为规范 ID。

玩家界面、服务端控制台和结算日志显示技能名称。协议和出招数据使用规范 ID。命令行输入 `list` 查看全部技能，输入 `list 伤害` 等命令按类型筛选。

---

## 一、插件扩展指南与技能注册示例

### 1.1 插件接口

**每个插件是一个文件夹**，文件夹内必须有 `__init__.py`，并在其中导出以下任意一种入口：

- `plugin` 对象：实现 `Plugin` 协议（`name` + `install(engine)`）；
- `install(engine)` 函数：核心会自动把它包装为 `FunctionPlugin`（`name` 取文件夹名）。

```python
from typing import Protocol
from clapgame import GameEngine

class Plugin(Protocol):
    name: str
    def install(self, engine: GameEngine) -> None: ...
```

加载器按文件路径读取 `clapgame/plugins/<目录名>/__init__.py`。`clapgame/plugins/` 根目录只存放各插件的文件夹。

注册时可以传入插件目录名、文件夹路径（`str` 或 `Path`），也可以直接传入符合 `Plugin` 协议的对象。例如，已有一个名为 `my_plugin` 的插件目录时，可用以下任意一种方式注册。

```python
from clapgame import GameEngine

engine = GameEngine()
engine.register_plugin("my_plugin")
# 按路径注册时，将上一行换成 engine.register_plugin("path/to/my_plugin")
```

- 同名插件重复注册会抛出 `DuplicatePluginError`；文件夹缺少 `__init__.py` 或未导出入口会抛出 `PluginLoadError`。
- 用 `discover_plugin_folders(directory)` 按名称列出插件文件夹，用 `load_plugin(target)` 单独加载插件。联机服务启动时只加载配置中选定的插件。桌面端的选择窗口通过 `discover_plugins(load=False)` 静态读取内置插件说明。

在 `install(engine)` 中可以使用以下接口。

- 用 `engine.register_skill(skill, aliases=...)` 注册技能。
- 用 `engine.on(phase, handler, priority=0)` 监听事件。优先级数值越小越先执行，同优先级按注册顺序执行。
- 通过 `engine.players` 修改玩家资源或状态。用 `engine.register_resource_name(resource, name)` 为自定义资源注册中文显示名，供 `resource_summary` 和 `resource_overview` 使用。
- 在事件处理器中修改 `ctx.attacks`、`ctx.packets`、`ctx.final_damage`、`ctx.final_segments`、`ctx.defense_pools` 或 `ctx.reversals` 等回合状态。

### 1.2 自定义技能示例

以下示例在独立对局中注册“重击”，只用于演示技能接口。默认对局的技能表见 [GameRule.md](GameRule.md)。

```python
from clapgame import (
    Attack, BaseSkill, CostSpec, DAMAGE_NORMAL, GameEngine, ResolutionPhase,
    SKILL_TYPE_DAMAGE, SkillMetadata, TargetRule,
)
from clapgame.skills.basic import install_builtin_skills

class HeavyStrikeSkill(BaseSkill):
    metadata = SkillMetadata(
        skill_id="heavy_strike",
        name="重击",
        description="消耗 2 把刀，对一个目标造成 3 点攻击（1 段）。",
        cost=CostSpec(fixed={"knives": 2}),
        target_rule=TargetRule(min_targets=1, max_targets=1),
        phase=ResolutionPhase.ATTACK,
        damage_type=DAMAGE_NORMAL,
        skill_type=SKILL_TYPE_DAMAGE,
    )

    def generate_attacks(self, ctx, action):
        return [
            Attack(
                source=action.player_id,
                targets=action.targets,
                segments=(3,),
                skill_id=self.metadata.skill_id,
                damage_type=self.metadata.damage_type,
            )
        ]

def new_game():
    engine = GameEngine(players=["A", "B"])
    install_builtin_skills(engine)
    engine.players["A"].add_resource("knives", 2)
    engine.register_skill(HeavyStrikeSkill())
    return engine

engine = new_game()
engine.submit("A", "heavy_strike", targets=["B"])
engine.submit("B", "防御")
assert engine.resolve_turn().final_damage["B"] == 1
```

#### 自定义技能参数

通过 `Action.params` 传入技能参数。每个技能在 `CostSpec` 中声明自己的输入项。单机网页、联机网页和命令行按声明顺序显示这些输入项。

```python
from clapgame import CostSpec, ParamSpec

# 每次固定消耗 1 把刀。按“连击次数”额外消耗电，“招式”由技能自行读取。
cost = CostSpec(
    fixed={"knives": 1},
    param_specs={
        "hits": ParamSpec("连击次数", minimum=1, maximum=3),
        "style": ParamSpec("招式", minimum=1, maximum=2),
    },
    param_costs={"hits": "electricity"},
    param_aliases={"连击": "hits"},
)
```

- `param_specs` 定义参数名、显示名和整数范围。下限默认为 0，上限默认为 `None`。客户端用下限初始化输入框。核心按 0 校验省略的参数，所以下限大于 0 的参数必须提交。多个参数之间的约束在技能的 `validate` 中检查。
- `param_costs` 把参数名映射到资源名。每个单位消耗 1 份资源，多个参数对应同一资源时与 `fixed` 累加。只在 `param_costs` 中声明的参数会自动生成非负整数输入框。其他参数由技能自行使用，插件还可以在 `params` 中传递额外数据。
- `param_aliases` 把别名映射到规范参数名。引擎在提交时归一化，技能和出招记录都使用规范名。同一参数的多种写法必须取值一致，只计费一次。

| 初始技能 | `params` 键 | 使用规则 |
| --- | --- | --- |
| 杀 | `knives`、`fish`、`ice_fish`、`roast_fish` | 刀、鱼、冰鱼、烤鱼分别指定用量，合计至少 1 个单位，每个目标只受到 1 段攻击 |
| 冰冻 | `fish` | 要冰冻的鱼，至少 1 条 |
| 烤鱼 | `fish`、`ice_fish` | 分别指定烤鱼和解冻冰鱼的用量，合计至少 1 条 |
| 放电、防御 | `electricity` | 放电至少使用 1 格电，防御默认使用 0 格电 |
| 布置 | `blade`、`placed_blade` | 分别指定布置和收回的飞刃，合计至少 1 根 |
| 切割 | `placed_blade` | 使用已布置的飞刃，至少 1 根 |
| 喷水 | `water` | 使用 1～3 桶水 |

```python
engine = new_game()
engine.players["A"].add_resource("fish", 1)
engine.submit("A", "杀", targets=["B"], params={"knives": 2, "fish": 1})
engine.submit("B", "充电")
```

迁移旧调用时，把原来的 `amount` 移入上表对应的参数，例如“杀”用 `params={"knives": 2}`。如旧调用同时在两个位置填写了刀数，请先将两者相加。“充电”等无需输入的技能直接省略 `params`。HTTP 和联机接口会拒绝带旧顶层字段的出招。

### 1.3 技能类型与“使用自伤”选项

技能通过 `SkillMetadata.skill_type` 标注类型：

- `SKILL_TYPE_BASIC_RESOURCE`（“购买基础资源”）：初始技能中的“买刀”“买鱼”“买水”“买飞刃”“充电”；
- `SKILL_TYPE_DAMAGE`（“伤害”）：初始技能中的“杀”“放电”“黑洞”“类星体”“切割”“喷水”；
- `SKILL_TYPE_OTHER`（“其他”）：其余技能（如“冰冻”“烤鱼”“吃鱼”“反转”“防御”“拜佛”“虫洞”“布置”“弹反”）。

只有 `skill_type=SKILL_TYPE_DAMAGE` 的技能允许在提交时使用 `use_self_damage=True`（关键字别名 `self_damage=True`）。启用后，核心会自动把该技能 `generate_attacks` 返回的每个攻击改为对施术者自己的自伤攻击（`targets=(施术者,)`、`damage_type=DAMAGE_SELF`，`declared_targets` 取原攻击的声明目标或 `action.targets`），段数与各段数值不变。技能本身不需要为自伤写额外分支；消耗、目标校验和 `activate` 的准备效果照常执行，所选目标仅用于反转目标转移判定。

```python
engine = new_game()  # 使用 1.2 节的示例
engine.submit("A", "heavy_strike", targets=["B"], use_self_damage=True)
# 等价于 self_damage=True。A 消耗 2 把刀，生成 1 段 3 点的自伤攻击。
```

非“伤害”类技能提交 `use_self_damage=True` 会抛出 `InvalidActionError`。自伤不参与攻击抵消，也不会被无条件防御移除。核心按 `declared_targets` 的顺序将自伤转给第一名处于反转状态的玩家，保留段数和穿盾属性。

核心也识别技能直接生成的 `Attack.damage_type == DAMAGE_SELF`。若要让玩家自行选择是否使用自伤，将技能标注为 `SKILL_TYPE_DAMAGE` 即可。

### 1.3.1 死亡时可用技能、复活与复活事件

`SkillMetadata.usable_when_dead`（默认 `False`）允许技能在玩家已死亡时提交；初始技能中只有“吃鱼”（`eat_fish`）启用了该选项。死亡玩家不需要出招，但可以在其他存活玩家全部提交前提交该技能；引擎会在结算时把其出招纳入本轮（`TurnResult.actions` 也包含死亡玩家的“吃鱼”）。死亡玩家提交其他技能仍抛出 `PlayerDeadError`。

复活是核心机制：

- `PlayerState.revive_count` 保存复活次数（初始 0），`PlayerState.flags` 可供技能保存冷却等持久状态；
- 玩家生命值降至 0 且有复活次数时，核心在伤害扣除后、死亡判定前自动消耗 1 点复活次数并回复 1 点生命值；
- 技能可以调用 `ctx.request_revive(player_id, hp_after=1, consume_revive=False, reason="skill", skill_id=...)` 登记复活请求；复活请求在 `EventPhase.REVIVE` 阶段统一处理；
- 每次复活触发 `REVIVE` 事件，当前事件对象为 `ctx.revive_event`（无复活时为 `None`，该阶段每回合仍会触发一次）。处理器可修改 `hp_after`、`revive_count_after` 或设置 `cancelled=True`。

```python
from clapgame import EventPhase

def on_revive(ctx):
    event = ctx.revive_event
    if event is not None:
        event.hp_after = 2          # 修改复活后的生命值
        # event.cancelled = True    # 或取消本次复活

engine.on(EventPhase.REVIVE, on_revive)
```

### 1.4 事件监听与逐段增伤

在 `DAMAGE_MODIFIED` 阶段调用 `apply_damage_bonus(ctx, amount, *, condition=None)`，可在攻击合并、防守序列记录、反转和防御之前逐段增伤。下面的监听器只增强 1.2 节自定义的“重击”，注册后每段攻击值从 3 点变为 4 点。

```python
from clapgame import EventPhase, apply_damage_bonus

def boost_heavy_strike(ctx):
    apply_damage_bonus(
        ctx, 1, condition=lambda packet, part, index: part.skill_id == "heavy_strike"
    )

engine = new_game()
engine.on(EventPhase.DAMAGE_MODIFIED, boost_heavy_strike)
engine.submit("A", "heavy_strike", targets=["B"])
engine.submit("B", "防御")
assert engine.resolve_turn().final_damage["B"] == 2
```

- `amount` 是每个符合条件的段增加的点数，取非负整数。传入 0 时跳过。多次调用按段累加，例如对 `(1, 2)` 的两段分别加 1，再分别加 2，得到 `(4, 5)`。
- `condition(packet, part, index)` 按原攻击份额逐段判断。`packet.target` 可筛选目标，`part.source` 和 `part.skill_id` 可筛选来源和技能，`index` 从 0 开始。省略条件时所有正值段均可获得加成，补齐的 0 会跳过。
- 核心统一更新 `ctx.packets` 并返回本次修改后的伤害包列表，可用于记录日志。若包已合并，同时更新相应的 `DamagePart.segments` 与包的各段总值，保留来源、穿盾和反转属性。`DamagePacket.amount` 仍为各段总和。

可用事件阶段（按结算顺序）：

| 阶段 | 触发时机 |
|---|---|
| `TURN_START` | 每回合首次提交出招前；插件可增加资源/状态 |
| `TARGETS_RESOLVED` | 所有存活玩家已出招、默认目标已补全 |
| `COSTS_PAID` | 所有资源消耗已扣除 |
| `ATTACKS_GENERATED` | 技能准备效果与攻击生成完成 |
| `ATTACKS_MODIFIED` | 攻击修正阶段，可修改 `ctx.attacks` |
| `DAMAGE_MODIFIED` | 原始伤害包（每次攻击对每个目标一份）生成后、合并前触发，可修改 `ctx.packets` |
| `BEFORE_ATTACK_VS_ATTACK` | 防守序列已记录。内置监听器依次处理无条件防御和放电吸收，随后引擎校验伤害包并进行合并与抵消 |
| `ATTACK_VS_ATTACK_RESOLVED` | `ctx.attack_hits` 已记录合并前的受击。普通攻击按目标合并后与防守序列逐段相减，`ctx.packets` 包含合并伤害包（含 `parts`）与自伤包 |
| `REVERSAL_APPLIED` | 反转处理完成；内置监听器在此处理反转后的伤害包 |
| `DEFENSE_APPLIED` | 防御已按伤害段依次抵扣，`ctx.final_damage` 与 `ctx.final_segments` 已生成 |
| `FINAL_DAMAGE` | 最终伤害确认前，可修改 `ctx.final_damage` 与 `ctx.final_segments` |
| `DAMAGE_APPLIED` | 生命值已按最终伤害段数扣除（每段 -1）；内置监听器在此处理伤害后效果 |
| `REVIVE` | 复活阶段：伤害扣除之后、死亡判定之前；每次实际复活触发一次（无复活时也触发一次，此时 `ctx.revive_event` 为 `None`） |
| `DEATHS_RESOLVED` | 死亡标记与死亡列表已生成 |
| `TURN_END` | 回合结束，结果生成前 |

内置监听器：

- `BEFORE_ATTACK_VS_ATTACK` 阶段的两个内置处理器均为默认优先级 0，按注册顺序执行。`_apply_unconditional_defenses` 先移除无条件防御挡下的普通伤害包。`_absorb_discharge_on_charging_targets` 再移除充电吸收的放电包，记录应补充的电量。两类攻击均保留在来源玩家已记录的防守序列中。
- `ATTACK_VS_ATTACK_RESOLVED` 阶段（默认优先级 0）：`切割` 伤害包穿盾标记处理器（`_mark_cut_pierce_damage`），确保合并包中来自“切割”的 `DamagePart` 带有 `pierce=True`；
- `REVERSAL_APPLIED` 阶段：弹反处理器 `_apply_parry` 优先级为 **800**；切割穿盾标记补正处理器 `_mark_cut_pierce_damage` 优先级为 **1001**；
- `DAMAGE_APPLIED` 阶段：放电充能处理器 `_grant_discharge_electricity` 使用默认优先级 0。

反转与弹反都在合并攻击对攻击之后发生：它们按合并包中的 `DamagePart` 将可反转贡献拆回原来源（同一来源同一技能的多份贡献按段位对齐合并），生成的反射伤害 `origin="reflected"`、`reversible=False`，不再进入攻击对攻击，也不再经过合并前的无条件防御/放电吸收，而是在后续防御阶段由承受者用自己的防御系数抵扣。自伤包不参与合并与攻击对攻击；弹反 < 3 的“免疫所有伤害”会连同指向该玩家的自伤包一并移除，≥ 3 时自伤不被反射。

---

## 二、核心模块说明

本节说明核心接口。默认对局的规则与示例见 [GameRule.md](GameRule.md)。

### `clapgame/core/models.py`

- `PlayerState`：玩家状态。包含 `player_id`、`max_hp`、`hp`、`resources`（默认含 `knives` 与 `electricity`）、`alive`、`revive_count`（复活次数，默认 0）、`flags`（技能可使用的持久状态字典）。提供 `get_resource`、`add_resource`、`spend_resource`、`knives`、`electricity` 等访问方式，以及 `resource_summary(display_names=None)`：返回当前非零资源的中文显示名与数量（数量为 0 的不显示）。
- 资源常量与中文显示名：`RESOURCE_KNIVES`、`RESOURCE_ELECTRICITY`、`RESOURCE_FISH`、`RESOURCE_ICE_FISH`、`RESOURCE_ROAST_FISH`、`RESOURCE_WORMHOLE`、`RESOURCE_BLACK_HOLE`、`RESOURCE_QUASAR`、`RESOURCE_WATER`、`RESOURCE_BLADE`、`RESOURCE_PLACED_BLADE`，以及默认中文映射 `RESOURCE_DISPLAY_NAMES`（刀、电、鱼、冰鱼、烤鱼、虫洞、黑洞、类星体、水、飞刃、飞刃（已布置））。
- 伤害类型常量：`DAMAGE_NONE`、`DAMAGE_NORMAL`、`DAMAGE_MIXED`、`DAMAGE_SELF`、`DAMAGE_PIERCE`（值为 `"pierce"`）。辅助函数 `is_pierce_damage(obj)` 在 `obj.pierce` 为真或 `obj.damage_type == DAMAGE_PIERCE` 时返回 `True`。
- `Action`：一次出招。字段包括 `player_id`、`skill_id`、`targets`、`params`（技能自定义参数，默认 `{}`）、`use_self_damage`（布尔值，默认 `False`；属性 `self_damage` 为同义读取）。只有“伤害”类技能可以使用自伤。
- `Attack`：技能生成的攻击。字段包括 `source`、`targets`、`segments`（各段攻击值）、`skill_id`、`damage_type`、`declared_targets`、`pierce`（布尔值，默认 `False`，为 `True` 时表示穿盾伤害）。属性 `attack_value`、`segment_count`。
- `DamageSegment` 是带来源信息的整数段值。`contributions` 中的每个 `DamageContribution` 记录一次攻击在该段中贡献的点数、来源、原攻击者、技能、攻击序号、伤害类型和穿盾标记。
- `DamagePart`：合并伤害包中来自一次原始攻击的贡献。字段包括 `source`、`skill_id`、`segments`（与所属合并包按段对齐，允许为 0）、`damage_type`、`origin`、`reversible`、`declared_targets`、`pierce`、`attack_index`（来自原始伤害包，用于区分同一技能的多次攻击）。属性 `amount`、`segment_count`。反转、弹反按它拆分反射；穿盾与普通贡献在同一段位中可分别判定。
- `DamagePacket`：伤害包。原始包对应一次攻击对一个目标；合并后每个目标至多有一个普通攻击伤害包，其 `segments` 为按段位对齐合并、相减后的结果，`parts` 记录各原始贡献（自伤包不参与合并）。字段还包括 `source`、`target`、`skill_id`、`damage_type`、`origin`、`reversible`、`declared_targets`、`pierce`（默认 `False`，在原始包中继承自攻击的穿盾标记，合并包上为所有贡献均为穿盾时取 `True`）、`parts`、`attack_index`（原始包记录其来自第几次攻击，供防守序列对多目标攻击去重）。属性 `amount`（段值之和）、`segment_count`。
- `CostSpec`、`ParamSpec`、`TargetRule`、`SkillMetadata`：技能元数据。`CostSpec` 通过 `fixed`、`param_specs`、`param_costs` 和 `param_aliases` 描述固定消耗、输入项、资源映射和别名。`SkillMetadata.skill_type` 标注技能类型：`SKILL_TYPE_BASIC_RESOURCE`（“购买基础资源”）、`SKILL_TYPE_DAMAGE`（“伤害”）、`SKILL_TYPE_OTHER`（“其他”）；`SkillMetadata.usable_when_dead`（默认 `False`）允许死亡玩家提交该技能（初始技能中只有“吃鱼”启用）。未显式标注时，`damage_type` 为 `DAMAGE_NORMAL`、`DAMAGE_SELF` 或 `DAMAGE_PIERCE` 的技能自动归为“伤害”，其余归为“其他”。只有“伤害”类技能可以提交 `use_self_damage=True`。
- `ReviveRequest` / `ReviveEvent`：复活请求与复活事件。请求由技能或核心登记（`TurnContext.request_revive`），事件在 `EventPhase.REVIVE` 阶段通过 `ctx.revive_event` 提供给处理器，`cancelled`、`hp_after`、`revive_count_after` 等字段可被插件修改。
- `TurnContext`：一回合的可变结算上下文，包含 `players`、`actions`、`attacks`、`packets`、`reversals`、`defense_pools`、`final_damage`（最终伤害值）、`final_segments`（防御抵扣后每个玩家的剩余伤害段）、`hp_loss`、`deaths`、`logs`、`metadata`、`revive_requests`、`revive_event`、`revives`；提供 `request_revive(...)` 用于登记复活请求。
- `TurnResult`：不可变的回合结果快照，包含 `turn`、`actions`、`attacks`、`packets`、`final_damage`、`hp_loss`（实际流失的生命值，每段 1 点）、`deaths`、`logs`、`winner`、`final_segments`、`revives`（已应用的复活事件）。
- `TurnContext.attack_hits` 与 `TurnResult.attack_hits` 是按目标记录受击的 `DamagePacket` 元组。无条件防御和放电吸收处理完毕后，核心在合并前记录进入攻击抵消的普通攻击。一次放电选中多个目标时，吸收者仍在 `attacks` 的目标中，只有未吸收的目标计入这次放电的受击记录。

### `clapgame/core/events.py`

- `EventPhase`：事件阶段枚举。除原有的回合阶段外，新增 `REVIVE`（复活阶段，位于伤害扣除之后、死亡判定之前）。
- `EventBus`：`on(phase, handler, priority=0)` 注册处理器，`emit(phase, ctx)` 按优先级触发。

### `clapgame/core/registry.py`

- `Skill` 协议与 `BaseSkill` 基类：技能通过 `metadata`、`validate`、`activate`、`generate_attacks` 接入核心。
- `SkillRegistry`：按规范 ID、中文名称或别名解析技能，并检测重复注册。

### `clapgame/core/plugins.py`

- `Plugin` 协议与 `FunctionPlugin`：`name` + `install(engine)`。
- `plugins_dir`、`is_plugin_folder`、`discover_plugin_folders`：遍历插件目录，发现所有插件文件夹（每个文件夹是一个独立插件；不使用插件根目录 `__init__.py`）。
- `discover_plugins(directory=None, *, load=True)` 返回各插件的 `id`、`name`、`description`、`path`、`error`。默认加载各插件并检查入口。`load=False` 时只解析源码，读取 `plugin = Class()` 对应类中直接赋值的字符串 `name` 和 `description`。动态生成的名称和描述回退到目录名、`install` 或模块的文档首行，入口校验在加载时进行。
- `load_plugin`：按内置插件文件夹名、插件文件夹路径或模块名加载插件；通过文件路径直接加载插件文件夹的 `__init__.py`，要求其导出 `plugin` 对象或 `install(engine)` 函数，否则抛出 `PluginLoadError`。

### `clapgame/core/resolver.py`

- `validate_attacks`：校验攻击来源、目标、段数、攻击值。
- `build_packets`：便捷入口：由当前攻击生成原始伤害包、记录防守序列并执行合并攻击对攻击，返回合并伤害包与自伤伤害包（穿盾普通攻击仍参与攻击对攻击，并在其 `DamagePart` 中保留 `pierce=True`）。
- 引擎实际管线拆分为以下步骤（均可在 `resolver` 中直接调用）：
  - `build_raw_packets(ctx)`：把每个攻击对每个目标展开为原始 `DamagePacket`；普通攻击即使来源等于目标也保留，自伤攻击生成 `DAMAGE_SELF` 包并带 `attack_index`；
  - `capture_defense_sequences(ctx)` / `defense_sequences(ctx)`：按 `attack_index` 去重记录或读取各玩家全部普通攻击按段位对齐相加的防守序列（多目标攻击只记一次，自伤不记）；
  - `preview_attack_vs_attack(ctx, player_id)`：不修改状态，仅预演玩家合并攻击对攻击后剩余的普通来袭段；
  - `resolve_attack_vs_attack(ctx)`：对每个目标合并全部普通来袭包，按段位与防守序列相减 `max(0, 来袭段值 - 防守段值)`，去掉空段位，用 `packet_from_parts` 生成带 `parts` 的合并伤害包；自伤包原样保留；
  - `packet_from_parts(target, parts, *, segments=None)`：将若干 `DamagePart` 按段位对齐合并为 1 个 `DamagePacket`（不传 `segments` 时自动相加；传 `segments` 时要求段数一致且值为非负整数），并去除全 0 段位与金额为 0 的贡献。
- `validate_packets`：校验并过滤插件修改后的伤害包；有 `parts` 时要求每个 `DamagePart` 段值与包段数一致、段值为非负整数，且各贡献按段相加必须等于 `packet.segments`。
- `apply_reversal`：实现反转规则：合并后的普通伤害包按 `DamagePart` 拆分，每个可反转贡献反射给其原来源（同一来源同一技能的多份贡献按段位对齐合并，`origin="reflected"`、`reversible=False`），同一来源同一次技能被多人反转只结算一次、不重复反转；自伤 `DAMAGE_SELF` 包不参与攻击对攻击，只按声明目标转移给反转玩家。
- `apply_defense`：实现防御与最终伤害：对每个目标把剩余伤害包按顺序展开为伤害段，用防御系数依次抵扣非穿盾份额（完全抵消的段消失，部分抵扣的段保留剩余值作为 1 段），生成 `ctx.final_segments` 与 `ctx.final_damage`；合并包中穿盾 `DamagePart` 的份额**直接保留，无视防御系数且不消耗防御系数**，同一段位的普通份额照常抵扣。
- `recompute_final_damage(ctx)`：按当前伤害包与防御系数重新计算最终伤害段与最终伤害值（不写防御日志），供插件在 `FINAL_DAMAGE` 阶段修改后调用。
- `defense_breakdown(packets, defense)`：按段抵扣非穿盾部分，同一段内按原攻击顺序抵扣，返回剩余段值与仍有伤害的攻击份额。预演与实际防御使用同一算法。
- `validate_final_damage`：校验最终伤害字典。

### `clapgame/core/engine.py`

`GameEngine` 提供：

- 玩家管理：`add_player`（可选 `max_hp`、`resources`、`revive_count`）、`players`、`alive_players`、`alive_player_ids`、`winner`、`game_over`；
- 资源显示：`resource_names`、`register_resource_name`、`resource_summary(player_id)`、`resource_overview()`；
- 出招：`submit`、`submit_action`、`cancel_action`、`pending_actions`；`submit` 支持 `use_self_damage=True`（别名 `self_damage=True`）让“伤害”类技能以自伤方式结算；技能参数通过 `params` 提交（例如“杀”的 `{"knives": 2}`）。死亡玩家只能提交 `usable_when_dead` 为真的技能（初始技能中为“吃鱼”）。
- 结算：`resolve_turn`，返回 `TurnResult`；注意引擎初始 `turn == 0` 是特殊时间状态（`is_special_time_state` 为真，不接收出招/结算），出招从第 1 回合开始；首次成功 `submit` 会自动调用 `begin_first_turn()` 进入第 1 回合，也可显式调用。首个 `TurnResult.turn` 为 1；结算管线新增复活阶段，生命值降至 0 且有复活次数时自动复活；
- 伤害管线顺序：`build_raw_packets → DAMAGE_MODIFIED → validate_packets → capture_defense_sequences → BEFORE_ATTACK_VS_ATTACK → validate_packets → resolve_attack_vs_attack → ATTACK_VS_ATTACK_RESOLVED → apply_reversal → REVERSAL_APPLIED → apply_defense → DEFENSE_APPLIED → FINAL_DAMAGE → validate_final_damage → 扣血 → DAMAGE_APPLIED → 复活/死亡/胜负 → TURN_END`；
- 历史：`history`、`last_result`；
- 扩展：`register_skill`、`register_plugin`（支持插件文件夹名、文件夹路径或插件对象）、`on`（`EventPhase.REVIVE` 可监听复活事件）；
- 注册表与事件总线：`registry`、`events`。

### `clapgame/skills/basic.py`

- 内置二十个初始技能与事件监听器；默认对局的技能与规则见 [GameRule.md](GameRule.md)。技能类型：买刀、买鱼、买水、买飞刃、充电为“购买基础资源”；杀、放电、黑洞、类星体、切割、喷水为“伤害”；冰冻、烤鱼、吃鱼、反转、防御、拜佛、虫洞、布置、弹反为“其他”。不再提供“自杀”技能。
- 新资源：`water`（水）、`blade`（飞刃）、`placed_blade`（飞刃（已布置）），均在默认 `RESOURCE_DISPLAY_NAMES` 中带有中文名；买水/买飞刃各获得 1 个对应资源，布置在飞刃与飞刃（已布置）之间双向转换，切割消耗 n 根飞刃（已布置）造成 1 段 2n 点穿盾攻击，喷水消耗 1～3 桶水造成等量攻击，弹反消耗 2 桶水（非穿盾外来伤害 < 3 时免疫所有伤害，≥ 3 时反转非穿盾外来伤害；自伤不计入阈值也不被反射）。
- 新资源：`fish`（鱼）、`ice_fish`（冰鱼）、`roast_fish`（烤鱼）；新增“冰冻”“烤鱼”“吃鱼”，并改造“杀”支持同时使用刀、鱼、冰鱼、烤鱼——无论使用几种资源，对每个目标都只生成 1 段攻击（冰鱼命中具有防御系数的目标时每单位额外 +1 伤害）。
- “吃鱼”每 3 回合最多发动 1 次，消耗 1 条烤鱼；活着时回复生命/溢出增加复活次数（每名玩家每局最多提供 1 次），死亡时可在游戏尚未结束时复活；它是唯一 `usable_when_dead=True` 的初始技能。
- `install_builtin_skills(engine)`：显式把初始技能注册到引擎，并注册 `BEFORE_ATTACK_VS_ATTACK` / `ATTACK_VS_ATTACK_RESOLVED` / `REVERSAL_APPLIED` / `DAMAGE_APPLIED` 监听器。无条件防御、放电吸收和各监听器的优先级见 1.4 节。弹反按合并包的 `DamagePart` 计算非穿盾非自伤阈值并拆分反射（同来源同技能按段位对齐合并）。冰鱼加成的判定发生在“杀”生成攻击时，读取目标本回合的防御系数。

### `clapgame/web/`

- `server.py`：`GameSession`（封装一局游戏并序列化为 JSON）与 `ClapGameRequestHandler` / `ClapGameHTTPServer`（纯标准库 HTTP 服务）。
- `static/index.html`：简易前端页面，无第三方依赖。
- `__main__.py`：命令行入口，支持 `--host`、`--port`、`--players`、`--knives`、`--electricity`。

---

## 三、简易前端（单人操控所有玩家）

前端只依赖 Python 标准库，不需要安装任何第三方包。

启动方式（在项目根目录执行）：

```bash
python -m clapgame.web
```

启动后终端会打印访问地址（默认 `http://127.0.0.1:8000/`），用浏览器打开即可。常用参数：

```bash
python -m clapgame.web --port 8080 --players 4 --knives 2 --electricity 1
```

以下步骤使用默认对局。

1. 在“新游戏设置”中指定玩家数量（1～20）、初始刀数和初始电数（各 0～99）。保留默认选项，点击“开始新游戏”。
2. 页面会为每个玩家显示一张卡片，包含生命值、复活次数、“查看资源/收起资源”按钮、技能下拉框、目标勾选与技能参数输入。资源默认收起：点击“查看资源”展开菜单，每行显示一种资源及其数量（资源数为 0 的不显示），再次点击可收起。技能下拉框与卡片会显示技能类型（“购买基础资源”“伤害”“其他”）；选中“伤害”类技能时，卡片会显示“使用自伤”复选框，勾选后该技能以自伤方式结算。选择“杀”时分别显示刀、鱼、冰鱼和烤鱼的使用量，选择“充电”时可直接提交；已死亡且游戏尚未结束的玩家若可使用“吃鱼”，也会显示该技能表单。
3. 由一个人依次为每个存活玩家选择技能（“伤害”类技能可选择“使用自伤”）并点击“提交出招”；已提交的出招会显示并可“撤回出招”后重新提交。死亡玩家的“吃鱼”也通过同一出招流程提交，且不影响“所有存活玩家已出招”的判断。
4. 所有存活玩家都提交后，“结算本回合”按钮可用；点击后按核心规则同时结算，页面刷新玩家状态并在“结算记录”中展示每回合的出招、伤害、复活、死亡、胜者与完整日志。游戏结束时，页面顶部显示胜者并禁用后续出招与结算（胜负条件见 [GameRule.md](GameRule.md)）。

单机网页的通用 JSON 接口如下。

| 方法与路径 | 说明 |
|---|---|
| `GET /` | 返回前端页面 `index.html` |
| `GET /choice_filters.js` | 返回技能筛选与参数控件脚本，联机客户端也提供此路径 |
| `GET /api/state` | 返回当前回合、玩家状态（含 `resource_items` 和 `revive_count`）、可用技能（含 `skill_type`、`supports_self_damage`、`usable_when_dead`、`action_usable` 和 `cost`）、`resource_names`、`can_resolve`、`winner`、`game_over` 与历史记录 |
| `POST /api/new` | 新建游戏，`player_count` 默认为 3，`starting_knives`、`starting_electricity` 默认为 0 |
| `POST /api/submit` | 提交出招，参数 `player_id`、`skill_id`、`targets`、`params`（JSON 对象，默认 `{}`）、`use_self_damage`（布尔值，默认 `false`；兼容 `self_damage`） |
| `POST /api/cancel` | 撤回某玩家本回合待结算的出招，参数 `player_id` |
| `POST /api/resolve` | 结算当前回合 |

说明：

- 前端一次只维护一局游戏，适合本地单人操作所有玩家；请求校验失败返回 HTTP 400 与 `{"error": "..."}`。
- 状态中 `session_id` 标识对局，`revision` 标识局内状态版本，`resolving` 表示正在结算。页面在每个 POST 请求的 JSON 顶层携带当前 `session_id`（包括新建对局时）。旧局请求返回 HTTP 409，响应中的 `error` 和 `state` 供页面提示并同步当前对局。兼容旧版 API 客户端，省略 `session_id` 时操作服务端当前对局。
- 页面忽略换局前发出的迟到响应和同局中版本落后的状态。
- 玩家 ID 按字母顺序分配，从 `A` 到 `T`，最多 20 人。
- 前端通过 `GameEngine` 的 `submit`、`cancel_action`、`resolve_turn` 驱动核心，不复制任何结算逻辑。
- `resource_items` 由核心 `GameEngine.resource_summary` 生成，只包含非零资源并使用中文显示名（如“刀”“电”“鱼”“冰鱼”“烤鱼”“虫洞”“黑洞”“类星体”“水”“飞刃”“飞刃（已布置）”）；前端据此渲染展开后的资源菜单。
- 游戏结束后 `game_over` 为 `true`、`can_resolve` 为 `false`，页面显示胜者（`winner`，无存活玩家时为 `null`）并停止出招；每条历史记录也包含该回合的 `winner`、`final_segments`、`hp_loss`、`revives`，以及出招中的 `params`、`use_self_damage`。
- 对非“伤害”类技能提交 `use_self_damage: true` 会返回 HTTP 400 与 `{"error": "..."}`；前端只对“伤害”类技能显示“使用自伤”复选框。
- 对已死亡玩家，只有 `usable_when_dead` 为真的技能（“吃鱼”）可以提交；其他技能返回 HTTP 400（`PlayerDeadError`）。

---

## 四、测试运行方式

项目只使用 Python 标准库（`unittest`），不需要安装第三方依赖。

在项目根目录执行：

```bash
python -m unittest discover -s tests -t . -v
```

也可以执行：

```bash
python -m unittest discover -v
```

测试覆盖（游戏规则与示例见 [GameRule.md](GameRule.md)）：

- 核心回合流程、同时结算、每段伤害造成一次生命值流失、死亡与胜利判定；
- 按段位对齐合并（含 `(1,1)+(1,1)→(2,2)`、`1×3段+2×2段→(3,3,1)`）、合并包 `DamagePart` 贡献拆分、`packet_from_parts` 归一化；
- 合并攻击对攻击、攻防按段位相减（含来袭 `(3,3,1)` 对防守 `(2,)+(1,2)→(3,2)` 溢出 `(1,1)`）、普通“自己指向自己”攻击参与攻防抵消与 `DAMAGE_SELF` 自伤包的区别；
- 无条件防御与放电吸收前记录防守序列。被吸收的放电不算受击，充电者保留吸收电量。
- 反转与弹反对合并包按原贡献拆分、同来源同技能反射按段位对齐合并、不重复反转与自伤边界；
- 放电、无条件防御等初始技能规则；
- 初始技能、技能类型标注（购买基础资源/伤害/其他）、资源链与资源中文摘要；
- 水、飞刃与飞刃（已布置）资源，布置双向转换、切割穿盾（无视且不消耗防御系数、自伤与反转交互）、喷水 1～3 数量校验与攻击对攻击、弹反 <3 全免疫（含穿盾）/ ≥3 反转非穿盾伤害、自伤不妨害与不可重复反转边界；
- 鱼资源（买鱼、冰冻、烤鱼）、改造后的“杀”（多资源合并为 1 段、冰鱼防御系数加成）、吃鱼冷却/回血/复活次数上限、死亡玩家使用“吃鱼”、濒死复活与 `REVIVE` 事件插件修改；
- “使用自伤”选项（所有伤害类技能、非伤害类技能拒绝、反转转移、web 提交）；
- 插件文件夹加载、选择窗口静态预览、联机服务只加载已选插件、技能注册、事件监听与伤害修改；
- 游戏会话、HTTP 接口与前端页面，覆盖资源查看与收起、技能类型、“使用自伤”、参数输入、死亡后的“吃鱼”出招和旧局请求拒绝。
- 多人在线服务端/客户端：人数满员与多余连接拒绝、重复名字、准备与开局、出招广播结算、非法消息/超时/断线/服务端关闭、服务端插件下发（依赖“吃鱼”的死亡使用与参数型消耗由核心/前端共享实现）。

---

## 五、多人在线原型（服务端 + 客户端）

`clapgame.online` 提供基于 TCP + JSON Lines 的多人在线原型：每行一条 UTF-8 JSON 消息，仅使用 Python 标准库。**端口由服务端决定，默认 11451**：服务端可用 `--port` 指定其他端口，`--port 0` 表示由系统自动选择空闲端口并在启动日志中打印实际端口；客户端用 `--host`、`--port` 连接（默认 `127.0.0.1:11451`）。

服务端代码分为两层：`game_flow.py` 的 `GameFlow` 单独控制游戏进程（大厅/准备/游戏阶段、出招收集、统一结算、一局结束后的下一局重置）；`server.py` 只负责连接与 JSON Lines 协议。**一局游戏结束后只结束这一局**：服务端保持运行，客户端不退出，全体自动回到准备阶段（`rematch` 消息），所有人再次准备后开启新一局；只有显式按 `Ctrl+C` 或在 Web 控制台点击“关闭服务端”才会关闭服务端。

此外提供两套图形化 Web 界面：

- **服务端 Web 控制台**：随服务端启动，默认 `http://127.0.0.1:11452/`，展示阶段、玩家、准备状态、插件、对局状态与实时日志，并可关闭服务端。
- **客户端 Web 界面**：运行 `python -m clapgame.online.client_web` 后访问 `http://127.0.0.1:11453/`，浏览器中连接、准备、选技能/目标/技能参数/使用自伤、查看结算；每个客户端 Web 进程代表一名玩家，多开时使用不同 `--web-port`（如 11454、11455）。

### 5.1 启动命令

在项目根目录执行。服务端：

```bash
# 2 人局，默认监听 127.0.0.1:11451，Web 控制台默认 11452
python -m clapgame.online.server --players 2

# 3 人局，每人初始 1 把刀、1 格电
python -m clapgame.online.server --players 3 --knives 1 --electricity 1

# 服务端自行选择端口（0 = 自动分配，启动日志会打印实际端口）；Web 控制台端口也可指定
python -m clapgame.online.server --players 2 --port 0 --web-port 11452

# 不启动服务端 Web 控制台
python -m clapgame.online.server --players 2 --no-web
```

服务端常用参数：`--players N`（必填，N ≥ 2）、`--host`（默认 `127.0.0.1`）、`--port`（默认 11451）、`--knives` / `--electricity`（初始资源，默认 0）、`--plugin`（指定服务端插件，默认不加载，可重复指定或用逗号分隔）、`--hello-timeout`（握手超时秒数，默认 10）、`--idle-timeout`（空闲超时秒数，默认 300，0 表示禁用）、`--web-host` / `--web-port`（服务端控制台，默认 `127.0.0.1:11452`；`--web-port 0` 自动分配）、`--no-web`。

交互式命令行客户端（可多开；不传 `--name` 时由服务端自动分配 `A`、`B`、`C`……）：

```bash
python -m clapgame.online.client
python -m clapgame.online.client --name Alice
python -m clapgame.online.client --host 127.0.0.1 --port 11451 --name Bob
```

图形化客户端 Web 界面（每个进程一名玩家；默认 Web 端口 11453）：

```bash
# 玩家 1：浏览器打开 http://127.0.0.1:11453/
python -m clapgame.online.client_web --server-port 11451 --name Alice

# 玩家 2：使用不同 Web 端口，浏览器打开 http://127.0.0.1:11454/
python -m clapgame.online.client_web --web-port 11454 --server-port 11451 --name Bob
```

`client_web` 参数：`--web-host`（默认 `127.0.0.1`）、`--web-port`（默认 11453）、`--server-host` / `--server-port` / `--name`（仅用于预填页面连接表单）、`--webview`（在桌面 WebView 窗口中打开）。

把客户端装进桌面 WebView 窗口（推荐；可直接多开，默认自动选择本地空闲端口）：

```bash
python -m clapgame.online.client_desktop
python -m clapgame.online.client_desktop --name Alice --server-port 11451
# 也可复用 client_web 的 WebView 模式
python -m clapgame.online.client_web --webview
```

WebView 启动策略：优先使用已安装的 `pywebview`（可执行 `pip install pywebview` 安装，Windows 使用 Edge WebView2）；未安装时自动回退到系统 Edge / Chrome / Chromium 的 `--app` 应用窗口模式；两者都不可用时回退到系统默认浏览器。可用 `--engine auto|pywebview|edge|browser` 强制指定，`--width` / `--height` 设置窗口尺寸，`--title` 设置标题。桌面启动器同样复用 `client_web` 的本地 HTTP 代理与全部客户端页面逻辑。

#### 桌面客户端 · 水墨牌桌

桌面版默认打开水墨牌桌。使用 `python -m clapgame.online.app client`、`python -m clapgame.online.client_desktop` 或 `python -m clapgame.online.client_web --webview` 均进入 `/arena`。原独立命令 `python -m clapgame.online.arena` 继续可用。浏览器访问 `/` 可使用表单选招，出招和结算时也能看到环形牌桌。同一个联机代理的 `/` 与 `/arena` 共用玩家连接，第二位玩家需要另开客户端进程。

在启动窗口点击「本地试玩」，或运行 `python -m clapgame.online.app client --practice`。程序在本机临时端口创建四人局，自动连接并准备。三名电脑玩家按固定策略出招，每人开局有 2 把刀和 1 格电。关闭窗口后试玩服务随客户端退出。

- 点击下方招式牌，在牌桌中央设置用量。选择攻击牌后直接点击玩家牌，数字标记目标顺序。留空时的目标规则见当前招式提示。点「详」查看玩家资源，点招式名查看效果。按 Esc 取消尚未提交的招式。
- 「招式谱」支持查找本局可用的技能。出招后只有自己能看到提交确认。回合揭晓后可展开日志，点击「继续」或等待 60 秒。局末确认战绩后可以重新准备。
- 页面文件位于 `clapgame/online/static/arena/`。使用已有打包环境运行 `python build_arena.py`，单独生成 `dist/ClapGameArena/`。整个目录一起分发，运行 `ClapGameArena.exe` 联机，双击 `本地试玩.cmd` 本地试玩。原有 `dist/ClapGame/` 保持不变。

#### 插件显示接口

服务端插件可以在回合事件处理器里调用 `ctx.show_effect(player_id, text, source="")`。客户端在目标席位上显示短句。提供来源玩家 ID 时，还会绘制从来源指向目标的连线。例子如下。

```python
# 处理器已经完成护盾结算，向目标席位提示本次效果。
ctx.show_effect(target_id, "护盾 +2", source=caster_id)
```

联机页面使用 `game_ui.js` 和 `game_ui.css`。加载 `/arena/ink.js` 后可使用下列控件。服务端下发纯数据，客户端按文本显示玩家名和插件文案。

- `ClapUI.table(container, players, myId, {round})` 绘制席位，传入 `round_result` 时播放结算。返回的函数用于在移除牌桌前解除尺寸监听。
- `ClapUI.health(player)` 和 `ClapUI.playedCard(action, skill, resourceNames)` 返回带数值的血条和出招牌 HTML。插件在 `CostSpec` 中声明消耗和参数名，亮牌时会显示实际用量。
- `ClapUI.question(row, question, myId, answer)` 渲染行内倒计时。重复传入同一询问会保留目标，传入 `null` 收起。回调接收 `{question_id, use, target}`，放弃时省略目标。该控件也供单机网页使用。

### 5.2 交互说明

1. 客户端连接服务端并发送 `hello`；服务端返回 `welcome`，显示玩家 ID 与当前人数（如 `1/2`）。重名玩家会收到 `DUPLICATE_PLAYER` 错误并被拒绝。
2. 连接人数达到 N 后服务端进入准备阶段：向所有客户端下发 `plugins` 插件信息（插件名、描述、新增技能列表）与 `lobby_full`；此后到达的多余连接会立即收到 `ROOM_FULL` 错误并被拒绝，服务端日志记录“拒绝多余连接”。
3. 每个客户端发送 `ready`（命令行输入 `准备` 或 `ready`，Web 界面点击“准备”）。服务端广播 `player_ready`，列出已准备和未准备的玩家。全员准备后，服务端先广播 `game_start`（`state.turn=0`、`time_state="special"`），默认对局随即广播 `turn_start`（`state.turn=1`、`time_state="action"`）。客户端收到 `turn_start` 后才提示出招。
   Web 和 WebView 客户端可以按技能类型筛选，也可以用关键词搜索。点击卡片或用 ↑↓ 和 Enter 选择技能，点击“重置”清空筛选条件。
4. 游戏开始后，存活玩家选择技能、目标、技能参数（如“杀”的刀和各类鱼的使用量）以及是否“使用自伤”（仅“伤害”类技能）；命令行按提示输入，Web 界面使用表单。已死亡且游戏尚未结束的玩家仍可提交“吃鱼”尝试复活。服务端校验非法出招并返回 `error` 允许重新输入。
5. 服务端收齐在线存活玩家的出招后**立即统一结算**，向所有客户端广播 `turn_result`：包含出招、伤害包、最终伤害段、最终伤害值、生命流失、死亡、胜者、完整日志以及下一回合 `state`。**为保持同时出招的隐蔽性，服务端只向提交者确认自己的出招（`action_accepted`），不广播任何玩家的提交状态或进度；客户端无法看到别人是否已提交技能。**
6. Web 和 WebView 的本方席位固定在下方，其他玩家沿桌面围成一圈。每人朝桌心亮出招式、目标和用量。攻击和反弹连线指向受击席位，受击提示后血条按实际失去的生命收缩，复活时再回升。点击「战报」查看明细。点击「继续」或等待 60 秒后进入下一回合或本局总结果（`POST /api/round_continue`）。阵亡后可观战，有烤鱼时可尝试吃鱼复活。
7. 若 `turn_result` 的 `game_over` 为真，服务端立即发出 `rematch`：本局结束，保留所有连接，创建新一局并回到准备阶段（`phase=ready`、`state` 为全新第 0 回合状态、`waiting_players` 为全部玩家）。客户端不退出，命令行重新提示输入准备；Web 客户端先展示本回合结算结果，再展示“总结果”页面（显著显示胜利/失败，以及最终状态与各回合摘要），点击下方“继续”后进入下一局准备界面（`POST /api/continue`）。所有人再次准备后开启下一局（第 2 局、第 3 局……）。只有服务端被显式关闭时客户端才退出。
8. 在浏览器客户端点击席位查看资源和角色，按 Esc 收起详情。回合外询问在操作区内显示，其他人看到等待提示和倒计时。

### 5.3 消息协议（JSON Lines）

客户端 → 服务端：

| type | 字段 | 说明 |
|---|---|---|
| `hello` | `name`（可选，空则自动分配） | 连接后的第一条消息；超时或非法会被拒绝/提示 |
| `ready` | 无 | 发送准备（每局开始前都需要重新发送） |
| `action` | `skill_id`、`targets`（列表）、`params`（可选对象，如 `{"fish": 1, "ice_fish": 1}`）、`use_self_damage`（可选布尔，兼容 `self_damage`） | 提交本回合出招；死亡玩家仅可提交 `usable_when_dead` 为真的技能 |
| `ping` | 无 | 心跳，服务端回复 `pong` |

服务端 → 客户端：

| type | 说明 |
|---|---|
| `welcome` | 连接成功，含 `player_id`、`max_players`、`players`、`phase` |
| `player_joined` / `player_left` | 在线名单变化。退出通知包含玩家名、在线名单和准备进度 |
| `plugins` | 服务端下发 `plugins: [{name, description, skills: [...]}]`，默认对局的列表为空 |
| `lobby_full` | 首次满员或准备时补位，附带 `plugins`、`state`、`ready_players` 和 `waiting_players` |
| `player_ready` | 准备进度：`ready_players`、`waiting_players` |
| `game_start` | 游戏开始：第 0 回合特殊时间状态，`turn=0`、`state`（`time_state="special"`，含 `skills`、`players`、`plugins` 等） |
| `turn_start` | 第 1 回合开始（首个可出招回合）：`turn=1`、`state`（`time_state="action"`） |
| `action_accepted` | 仅发给提交者：自己的出招已接受，不含其他玩家提交信息 |
| `turn_result` | 本回合结算结果 `result`、下一回合 `state`、`game_over`、`winner` |
| `rematch` | 本局结束后的新一局准备阶段：`phase`、`match_number`、全新 `state`、`plugins`、`ready_players`、`waiting_players` |
| `game_aborted` | 结算异常导致对局中止，服务端重置回大厅 |
| `error` | `code`、`message`、`fatal`（`fatal=true` 后连接会关闭） |
| `pong` / `server_shutdown` | 心跳回复 / 服务端关闭通知 |

客户端可从状态和结果中读取以下字段。

- `state.players[]` 包含复活次数 `revive_count` 和非零资源列表 `resource_items`。`state.resource_names` 提供资源中文名。
- `state.skills[]` 包含 `usable_when_dead`、`action_usable` 和消耗声明。`cost.param_specs` 给出各输入项的 `label`、`minimum`、`maximum`，`cost.param_costs` 给出资源映射，`cost.param_aliases` 给出别名。
- `result.actions` 保留出招时的 `params`，例如“杀”的 `{"knives": 1, "ice_fish": 1}`。`result.revives` 列出本回合实际生效的复活事件。
- `result.attacks` 记录发起的攻击，`attack_hits` 记录进入攻防结算的受击，`ui_events` 保存插件特效。客户端通过 `hp_before_damage`、`hp_loss` 和结算后状态播放扣血与复活。`departed` 保存本回合退出玩家的最后状态，供本轮亮牌使用。
- `result.packets[].segment_details` 和 `result.final_segment_details` 分别记录伤害包和最终伤害的逐段明细。`contributions` 列出每段中各次攻击的贡献。

### 5.4 异常处理

- **人数不足**：保持等待，不开始游戏；客户端显示当前人数与已准备/未准备名单。
- **人数超员**：满员或游戏已开始后，新连接立即收到 `ROOM_FULL`（或 `ROOM_CLOSED`）错误并被关闭，服务端写警告日志。
- **重复连接**：同一名称的第二次 `hello` 返回 `DUPLICATE_PLAYER` 并被关闭，服务端写日志。
- **非法消息**：非法 JSON（`INVALID_JSON`）、缺少 `type`（`INVALID_MESSAGE`）、未知类型（`UNKNOWN_MESSAGE`）返回非致命错误，连接保持可用；非法出招（`INVALID_ACTION`）、重复出招（`DUPLICATE_ACTION`）、死亡玩家出招（`PLAYER_DEAD`）、非出招阶段出招（`INVALID_STATE`）均有明确错误提示。
- **超时消息**：连接后超过 `--hello-timeout` 未发送 `hello` 返回 `HELLO_TIMEOUT` 并断开；玩家超过 `--idle-timeout` 无任何消息返回 `IDLE_TIMEOUT` 并断开，服务端记录日志。
- **玩家断线**时广播 `player_left`，提示“玩家名退出游戏”。准备阶段保留其他人的连接和准备进度，允许补位。至少两人且全员准备即可开局。选角时离开会释放角色并跳过该席位。游戏中已提交的招式照常结算，未出招则空过，回合外询问视为放弃。服务端在下一回合开始前移除该席位并重新判定胜负。所有人离开后房间回到大厅。
- **服务端关闭**：向所有客户端广播 `server_shutdown`，随后关闭连接与监听；客户端打印提示并退出。可通过 Ctrl+C 或服务端 Web 控制台的“关闭服务端”按钮触发；游戏结束不会关闭服务端。
- **插件配置**：插件只由服务端启动参数决定；若指定插件无法加载，服务端启动时输出明确错误并退出。客户端不能自行选择插件，只接收 `plugins` 消息和状态中的 `plugins` 信息。

### 5.5 验收测试步骤

**手动验收（默认端口 11451，2 人局，使用初始技能）**

1. 打开终端 1，在项目根目录启动服务端：

   ```bash
   python -m clapgame.online.server --players 2 --knives 1
   ```

   启动日志应显示 `127.0.0.1:11451`、`N=2` 和 `插件=无`。浏览器打开控制台 `http://127.0.0.1:11452/` 可看到“大厅等待”、玩家席位与实时日志。

2. 打开终端 2、终端 3 分别启动两个图形化客户端 Web 界面（或命令行客户端）：

   ```bash
   python -m clapgame.online.client_web --name Alice
   python -m clapgame.online.client_web --web-port 11454 --name Bob
   ```

   浏览器分别打开 `http://127.0.0.1:11453/` 与 `http://127.0.0.1:11454/`，点击“连接服务端”。

   两边应分别显示玩家 ID `Alice` 和 `Bob`。第二个连接成功后，两端都收到空的 `plugins` 列表并出现“准备”按钮，服务端控制台显示两名玩家与“准备阶段”。

3. （可选）再启动一个客户端（或命令行 `python -m clapgame.online.client`）。预期：立即显示 `ROOM_FULL` 错误；服务端日志记录“拒绝多余连接”。

4. 在两个 Web 客户端分别点击“准备”。只有一个人准备时保持等待。两人都准备后，服务端依次发出 `game_start` 和 `turn_start`。第 1 回合的出招表单应列出 20 个初始技能。

5. Alice 选择“杀”，勾选 Bob，使用 1 把刀，不勾选“使用自伤”，然后提交。Bob 看不到 Alice 是否已提交。Bob 选择“充电”并提交后，双方收到 `turn_result`。Bob 承受 1 段 1 点伤害并死亡，Alice 获胜。

6. 服务端自动创建第 2 局并广播 `rematch`。两端连接保持，网页先显示回合结算，再显示本局总结果。依次点击“继续”回到准备界面。双方再次准备后，检查生命值和初始资源是否重置。验证完毕后可在控制台点击“关闭服务端”或在终端 1 按 `Ctrl+C`。

7. 异常分支：重复使用同名启动客户端（预期 `DUPLICATE_PLAYER`）；游戏中途关闭一个客户端，其他人收到退出通知，完成当回合后检查下一回合名单或胜负。

**自动验收**

```bash
python -m unittest tests.test_online -v
```

该测试使用本机回环地址与临时端口，覆盖：完整回合流程与广播、结束后 `rematch` 进入下一局、服务端插件信息下发、满员/重复连接/非法消息、握手与空闲超时、非法/重复出招、准备阶段补位、回合交界处移除离席玩家、服务端控制台与客户端 Web 界面的完整流程、服务端显式关闭通知。

### 5.6 统一桌面程序与 Windows exe（PyInstaller）

统一桌面程序 `clapgame.online.app`（打包后为 `dist/ClapGame/ClapGame.exe` 及同目录 `_internal` 文件夹）提供联机客户端、服务端和本地试玩三个入口。

```bash
# 打开水墨牌桌启动窗口
python -m clapgame.online.app

# 直接作为服务端：打开 Tk 图形窗口，原有服务端日志输出在多行文本控件中
python -m clapgame.online.app server --players 2 --knives 1

# 命令行服务端（含 Web 控制台）
python -m clapgame.online.app server --players 2 --headless

# 直接作为客户端：打开 WebView 桌面客户端窗口
python -m clapgame.online.app client --name Alice --server-port 11451
```

启动窗口和服务端复用牌桌的山水与印章。服务端左侧可设置人数、监听地址、端口、初始资源和超时。点击「选择插件」可查看说明，勾选后点击「确定」应用。运行期间配置锁定，顶部显示实际地址，端口填 0 时可直接复制系统分配的端口。右侧显示各席位的准备情况、生命和存活状态，下方日志可关闭自动滚动。关闭窗口或点击「停止服务端」会结束服务。

在 Windows 上、项目根目录、已激活目标 Python 环境后执行：

```bash
# 自动为当前环境安装/检查 PyInstaller，并打包 ClapGame（onedir 文件夹模式）
python build_exe.py
python build_exe.py --skip-install     # 已安装 PyInstaller 时跳过安装
```

也可以手动执行：

```bash
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean --onedir --windowed --name ClapGame ^
  --paths . --add-data "clapgame/online/static;clapgame/online/static" ^
  --add-data "clapgame/plugins;clapgame/plugins" --collect-submodules clapgame ^
  --collect-all webview --collect-all pythonnet --collect-all clr_loader ^
  --hidden-import clr --hidden-import webview.platforms.winforms ^
  --hidden-import tkinter --hidden-import tkinter.scrolledtext clapgame/online/app.py
```

手动打包时还需在 `ClapGame.exe` 同目录创建 `ClapGame.exe.config`，内容见 `build_exe.py` 中的 `APP_CONFIG_CONTENT`（`build_exe.py` 会自动生成）。

产物：`dist/ClapGame/ClapGame.exe`、同目录下的 `ClapGame.exe.config` 与 `_internal` 文件夹（必须整体分发）。以 `clapgame.online.app` 为打包入口（`build_exe.py` 直接以 `clapgame/online/app.py` 作为 PyInstaller 入口脚本）。`ClapGame.exe.config` 为 .NET Framework 的 `loadFromRemoteSources` 开关，pythonnet 依赖它加载 `Python.Runtime.dll`，缺少该文件时 exe 无法创建 WebView 窗口。

> 打包默认为 **onedir（文件夹）模式** 而不是 onefile：onefile 单文件每次启动都要向系统临时目录解压，部分机器会因临时目录权限/清理策略/杀毒软件拦截而报 `Could not create temporary directory`；onedir 模式直接加载同目录文件，不需要创建临时目录，可避免该错误。构建脚本也会自动清理旧的 `dist/ClapGame.exe` 单文件产物。

同一个程序既可作服务端也可作客户端：

```bat
rem 无参数时打开启动窗口（启动客户端 / 启动服务端 / 本地试玩）
dist\ClapGame\ClapGame.exe

rem 作为服务端（Tk 窗口，日志显示在多行文本控件中）
dist\ClapGame\ClapGame.exe server --players 2 --knives 1

rem 作为客户端（WebView 桌面窗口）
dist\ClapGame\ClapGame.exe client --name Alice --server-port 11451
```

打包脚本直接调用 PyInstaller，不再使用 `build_tools/` 目录与多份 spec；已内嵌 `clapgame/online/static` 页面资源与 `clapgame/plugins` 目录，并收集 `clapgame` 全部子模块。客户端模式已打包 `pywebview` 及其 `pythonnet` / `clr_loader` 依赖（Windows 使用 Edge WebView2 Runtime），与源码运行一致优先使用原生 WebView 窗口；pywebview 不可用时仍回退到系统 Edge / Chrome / Chromium 的 `--app` 应用窗口模式，再不可用才回退到默认浏览器。注意：PyInstaller 不支持跨平台交叉编译，Windows exe 必须在 Windows 环境中构建。

---

## 六、开发注意事项

- 修改前先阅读 README.md 和 GameRule.md。核心接口或默认行为变更时更新 README.md，初始技能或基础规则变更时更新 GameRule.md。
- 插件专属的玩法、接口、消息和验收步骤写在各自目录的 `README.md` 中。默认流程的运行与验收示例应能在未启用插件时复现。
- 基础规则存在歧义时，在 GameRule.md 的“规则说明与边界情况”中记录明确假设，再据此实现和测试。
- 默认使用中文沟通与撰写文档。
- 只使用 Python 标准库，使用 Python 3.11+ 开发和测试。
- 架构与扩展约定以“一、插件扩展指南与技能注册示例”和“二、核心模块说明”为准：核心不硬编码具体技能；技能、插件、事件阶段、插件文件夹结构、技能扩展点和内置监听器均在相应章节说明。
- 现有内置监听器（放电吸收、无条件防御）所在事件阶段和优先级以 1.4 节为准；对应规则见 [GameRule.md](GameRule.md)；修改相关逻辑时不要破坏这些约定。
- 网页端与多人在线服务端只调用核心 API，不复制结算逻辑；页面与接口的资源展示约定见“三、简易前端（单人操控所有玩家）”，在线协议、插件下发与验收步骤见“五、多人在线原型（服务端 + 客户端）”。
- 每次修改后，运行“四、测试运行方式”列出的完整测试。新增或删除初始技能时，同步更新 `tests/test_web.py`、`tests/test_online.py` 中的初始技能数量断言、GameRule.md 的技能表和 README 的测试覆盖。
- 游戏规则与基础流程以 [GameRule.md](GameRule.md) 为准，其他文档引用对应章节。
