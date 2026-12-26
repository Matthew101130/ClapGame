# ClapGame —— 可扩展回合制游戏核心

本项目是一个纯 Python 3.14.9 的回合制游戏核心。核心模块不依赖 UI、网络或数据库。核心规则引擎与具体技能实现分离：`clapgame.core` 只提供玩家状态、回合引擎、技能注册、事件管线与伤害结算；`clapgame.skills.basic` 通过注册表接入初始技能；插件可以注册新技能、监听结算事件、修改伤害或增加资源，而无需修改核心结算逻辑。另附一个仅用标准库实现的简易前端（`clapgame.web`，由一个人操控所有玩家），以及基于 TCP + JSON Lines 的多人在线原型（`clapgame.online`，服务端 + 可多开客户端，默认端口 11451）。

## 项目目录结构

```
ClapGame/
├── README.md
├── GameRule.md
├── AGENT.md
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
│   │   └── basic.py             # 初始技能：买刀、买鱼、杀、冰冻、烤鱼、吃鱼、放电、充电、反转、防御、拜佛、虫洞、黑洞、类星体
│   ├── plugins/                 # 只存放插件文件夹；根目录不放 __init__.py 等额外文件
│   │   └── example/
│   │       └── __init__.py      # 示例插件（一个插件一个文件夹）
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
│       ├── app.py               # 统一桌面程序入口：角色选择 + server/client 模式
│       └── static/
│           ├── server_dashboard.html
│           └── client_web.html
└── tests/
    ├── __init__.py
    ├── helpers.py               # 测试辅助与自定义技能
    ├── test_basic_skills.py
    ├── test_fish_skills.py       # 鱼资源、冰冻/烤鱼/吃鱼、改造后的杀与复活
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

engine.submit("A", "杀", targets=["C"], amount=2)
engine.submit("B", "杀", targets=["C"], amount=2)
engine.submit("C", "杀", targets=["A"], amount=2)
result = engine.resolve_turn()

print("\n".join(result.logs))
print({pid: p.alive for pid, p in engine.players.items()})
```

技能既可以使用英文 ID（如 `"kill"`），也可以使用中文名称（如 `"杀"`）。注册表会统一解析为规范 ID。

游戏规则与完整机制见 [GameRule.md](GameRule.md)。

---

## 一、插件扩展指南与技能注册示例

### 1.1 插件接口

**每个插件是一个文件夹**，文件夹内必须有 `__init__.py`，并在其中导出以下任意一种入口：

- `plugin` 对象：实现 `Plugin` 协议（`name` + `install(engine)`）；
- `install(engine)` 函数：核心会自动把它包装为 `FunctionPlugin`（`name` 取文件夹名）。

```python
class Plugin(Protocol):
    name: str
    def install(self, engine: GameEngine) -> None: ...
```

插件目录结构：`clapgame/plugins/` 下的**每个文件夹就是一个单独插件**，插件根目录本身不放任何文件或 `__init__.py`；每个插件文件夹内必须有 `__init__.py`，导出 `plugin` 对象或 `install(engine)` 函数。加载时直接按文件路径读取插件文件夹的 `__init__.py`，不会导入/使用 `plugins` 根目录的 `__init__.py`。

```
clapgame/plugins/
└── example/
    └── __init__.py        # 导出 plugin 对象或 install(engine) 函数
```

注册方式：

```python
# 1) 使用内置插件文件夹名（clapgame/plugins/<name>）
engine.register_plugin("example")

# 2) 使用插件文件夹路径（str 或 Path）
engine.register_plugin("path/to/my_plugin")

# 3) 兼容方式：直接传入实现了 Plugin 协议的对象
engine.register_plugin(MyPlugin())
```

说明：

- 同名插件重复注册会抛出 `DuplicatePluginError`；文件夹缺少 `__init__.py` 或未导出入口会抛出 `PluginLoadError`。
- 可用 `discover_plugin_folders(directory)` 列出目录下的所有插件文件夹（按名称排序），用 `load_plugin(target)` 单独加载插件；`discover_plugins(directory=None)` 会遍历插件目录并返回所有可启用插件的 `id / name / description / path / error` 信息（服务端运行时和插件选择窗口即通过它发现插件）。
- 插件可以在 `install(engine)` 中：

- 调用 `engine.register_skill(skill, aliases=...)` 注册新技能；
- 调用 `engine.on(phase, handler, priority=0)` 监听结算事件；
- 直接通过 `engine.players` 修改玩家资源/状态，或在事件中增加资源；
- 在事件处理器中修改 `ctx.attacks`、`ctx.packets`、`ctx.final_damage`、`ctx.final_segments`、`ctx.defense_pools`、`ctx.reversals` 等回合状态；
- 调用 `engine.register_resource_name(resource, name)` 为自定义资源注册中文显示名（供 `resource_summary` / `resource_overview` 使用）。

同一事件的处理器按 `priority` 从小到大执行，优先级相同时按注册顺序执行。

### 1.2 自定义技能示例

```python
from clapgame import (
    Attack, BaseSkill, CostSpec, DAMAGE_NORMAL, ResolutionPhase,
    SKILL_TYPE_DAMAGE, SkillMetadata, TargetRule,
)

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

engine.register_skill(HeavyStrikeSkill())
engine.submit("A", "heavy_strike", targets=["B"])
# “伤害”类技能可额外选择使用自伤：
# engine.submit("A", "heavy_strike", targets=["B"], use_self_damage=True)
```

`CostSpec` 支持固定消耗与按 `Action.amount` 计费的数量型消耗：

```python
# 固定消耗 1 把刀
CostSpec(fixed={"knives": 1})

# 每点 amount 消耗 1 格电，且 amount 至少为 0
CostSpec(amount_resource="electricity", amount_minimum=0)

# 固定消耗 1 把刀，同时 amount 再消耗 amount 把刀
CostSpec(fixed={"knives": 1}, amount_resource="knives", amount_minimum=0)

# 按 Action.params 计费：params 中的 fish / 鱼 / n 都消耗 fish 资源，
# 同时 amount 仍按 amount_resource 消耗 knives
CostSpec(
    amount_resource="knives",
    amount_minimum=0,
    param_costs={"knives": "knives", "fish": "fish", "ice_fish": "ice_fish"},
    param_aliases={"鱼": "fish", "n": "fish", "冰鱼": "ice_fish"},
)
```

`CostSpec.param_costs` 把 `Action.params` 的键映射到资源；`param_aliases` 可以为同一消耗参数声明别名。同一个规范参数与别名同时出现时取值必须一致；未在 `param_costs` / `param_aliases` 中声明的参数不会计费，技能可在其中携带自己的扩展数据。`amount` 与 `params` 指向同一资源时数量相加。初始技能中的示例：

- “冰冻”：`amount_resource="fish"`，`params` 的 `fish` / `鱼` / `n` 也可指定数量，与 `amount` 累加；
- “烤鱼”：`params={"fish": n, "ice_fish": m}`（也支持 `鱼`、`冰鱼`、`n`、`m` 别名；`n` 还可写在 `amount` 中）；
- “杀”：`amount` 仍为刀数，`params` 可指定 `knives` / `fish` / `ice_fish` / `roast_fish`（及 `刀`、`鱼`、`冰鱼`、`烤鱼` 等别名）；**无论使用几种资源，对每个目标都只生成 1 段攻击**，该段攻击值为全部资源伤害之和（冰鱼命中具有防御系数的目标时每单位按 3 点计）。

### 1.3 技能类型与“使用自伤”选项

技能通过 `SkillMetadata.skill_type` 标注类型：

- `SKILL_TYPE_BASIC_RESOURCE`（“购买基础资源”）：初始技能中的“买刀”“买鱼”“充电”；
- `SKILL_TYPE_DAMAGE`（“伤害”）：初始技能中的“杀”“放电”“黑洞”“类星体”；
- `SKILL_TYPE_OTHER`（“其他”）：其余技能（如“冰冻”“烤鱼”“吃鱼”“反转”“防御”“拜佛”“虫洞”）。

只有 `skill_type=SKILL_TYPE_DAMAGE` 的技能允许在提交时使用 `use_self_damage=True`（关键字别名 `self_damage=True`）。启用后，核心会自动把该技能 `generate_attacks` 返回的每个攻击改为对施术者自己的自伤攻击（`targets=(施术者,)`、`damage_type=DAMAGE_SELF`，`declared_targets` 取原攻击的声明目标或 `action.targets`），段数与各段数值不变。技能本身不需要为自伤写额外分支；消耗、目标校验和 `activate` 的准备效果照常执行，所选目标仅用于反转目标转移判定。

```python
engine.submit("A", "heavy_strike", targets=["B"], use_self_damage=True)
# 等价于 self_damage=True。A 消耗 2 把刀，生成 1 段 3 点的自伤攻击。
```

非“伤害”类技能提交 `use_self_damage=True` 会抛出 `InvalidActionError`。自伤攻击不参与攻击对攻击，也不会被无条件防御移除；当 `declared_targets` 中包含处于反转状态的玩家时，核心会把这份自伤转移给该玩家；否则由施术者自己承受。

核心仍识别技能直接生成的 `Attack.damage_type == DAMAGE_SELF`，以兼容自定义自伤技能；但标准做法是把技能标注为 `SKILL_TYPE_DAMAGE`，由玩家在提交时选择“使用自伤”。示例插件中的“冥想”标注为 `SKILL_TYPE_BASIC_RESOURCE`，“火球”标注为 `SKILL_TYPE_DAMAGE`，因此“火球”同样支持“使用自伤”。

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

### 1.4 事件监听与伤害修改示例

```python
from dataclasses import replace
from clapgame import EventPhase

def boost_fireball(ctx):
    boosted = []
    for packet in ctx.packets:
        if packet.skill_id == "fireball":
            segments = list(packet.segments)
            if segments:
                segments[0] += 1
            else:
                segments = [1]
            boosted.append(replace(packet, segments=tuple(segments)))
        else:
            boosted.append(packet)
    ctx.packets = boosted
    ctx.log("[自定义] 火球总伤害 +1")

engine.on(EventPhase.DAMAGE_MODIFIED, boost_fireball)
```

`DamagePacket.amount` 是 `sum(packet.segments)` 的只读属性；修改伤害时请替换 `segments`。

可用事件阶段（按结算顺序）：

| 阶段 | 触发时机 |
|---|---|
| `TURN_START` | 每回合首次提交出招前；插件可增加资源/状态 |
| `TARGETS_RESOLVED` | 所有存活玩家已出招、默认目标已补全 |
| `COSTS_PAID` | 所有资源消耗已扣除 |
| `ATTACKS_GENERATED` | 技能准备效果与攻击生成完成 |
| `ATTACKS_MODIFIED` | 攻击修正阶段，可修改 `ctx.attacks` |
| `ATTACK_VS_ATTACK_RESOLVED` | 逐段攻击对攻击完成，已生成 `ctx.packets` |
| `DAMAGE_MODIFIED` | 伤害修正阶段，可修改 `ctx.packets` |
| `REVERSAL_APPLIED` | 反转处理完成；内置监听器在此处理反转后的伤害包 |
| `DEFENSE_APPLIED` | 防御已按伤害段依次抵扣，`ctx.final_damage` 与 `ctx.final_segments` 已生成 |
| `FINAL_DAMAGE` | 最终伤害确认前，可修改 `ctx.final_damage` 与 `ctx.final_segments` |
| `DAMAGE_APPLIED` | 生命值已按最终伤害段数扣除（每段 -1）；内置监听器在此处理伤害后效果 |
| `REVIVE` | 复活阶段：伤害扣除之后、死亡判定之前；每次实际复活触发一次（无复活时也触发一次，此时 `ctx.revive_event` 为 `None`） |
| `DEATHS_RESOLVED` | 死亡标记与死亡列表已生成 |
| `TURN_END` | 回合结束，结果生成前 |

内置监听器：`REVERSAL_APPLIED` 阶段中，无条件防御处理器优先级为 900，放电吸收处理器优先级为 1000；`DAMAGE_APPLIED` 阶段的放电充能处理器使用默认优先级。

### 1.5 示例插件

`clapgame/plugins/example/__init__.py` 提供 `ExamplePlugin`（导出 `plugin` 对象）：

- 注册技能 `meditate`（冥想）：无消耗，获得 1 点 `mana` 资源；
- 注册技能 `fireball`（火球）：消耗 1 点 `mana`，指定 1 个其他存活目标，生成 `segments=(1, 1)` 的火球攻击（2 段×1 点）；
- 监听 `DAMAGE_MODIFIED`，对每个 `skill_id == "fireball"` 的伤害包总伤害 +1（加到第一段），并写日志；
- 展示如何向核心资源字典中添加 `mana` 这样的新资源，而无需修改核心；
- 调用 `engine.register_resource_name(RESOURCE_MANA, "魔力")` 为自定义资源注册中文显示名。

```python
engine.register_plugin("example")
```

---

## 二、核心模块说明

本节面向开发者；完整的游戏规则与示例见 [GameRule.md](GameRule.md)。

### `clapgame/core/models.py`

- `PlayerState`：玩家状态。包含 `player_id`、`max_hp`、`hp`、`resources`（默认含 `knives` 与 `electricity`）、`alive`、`revive_count`（复活次数，默认 0）、`flags`（技能可使用的持久状态字典）。提供 `get_resource`、`add_resource`、`spend_resource`、`knives`、`electricity` 等访问方式，以及 `resource_summary(display_names=None)`：返回当前非零资源的中文显示名与数量（数量为 0 的不显示）。
- 资源常量与中文显示名：`RESOURCE_KNIVES`、`RESOURCE_ELECTRICITY`、`RESOURCE_FISH`、`RESOURCE_ICE_FISH`、`RESOURCE_ROAST_FISH`、`RESOURCE_WORMHOLE`、`RESOURCE_BLACK_HOLE`、`RESOURCE_QUASAR`，以及默认中文映射 `RESOURCE_DISPLAY_NAMES`（刀、电、鱼、冰鱼、烤鱼、虫洞、黑洞、类星体）。
- `Action`：一次出招。字段包括 `player_id`、`skill_id`、`targets`、`amount`、`params`、`use_self_damage`（布尔值，默认 `False`；属性 `self_damage` 为同义读取）。`use_self_damage` 仅对“伤害”类技能有效，为 `True` 时技能以自伤方式结算。`amount` 对“杀”表示刀数（鱼/冰鱼/烤鱼数量在 `params` 中指定），对“冰冻”表示鱼数，对“烤鱼”表示鱼数（冰鱼数在 `params` 中），对“防御”表示消耗电数；其他技能可使用 `params` 扩展。
- `Attack`：技能生成的攻击。字段包括 `source`、`targets`、`segments`（各段攻击值）、`skill_id`、`damage_type`、`declared_targets`。属性 `attack_value`、`segment_count`。
- `DamagePacket`：经过攻击对攻击后的伤害包。字段包括 `source`、`target`、`segments`、`skill_id`、`damage_type`、`origin`、`reversible`、`declared_targets`。属性 `amount`（段值之和）、`segment_count`。
- `CostSpec`、`TargetRule`、`SkillMetadata`：技能元数据。`CostSpec` 支持 `fixed`、`amount_resource` / `amount_minimum`，以及按 `Action.params` 计费的 `param_costs` / `param_aliases`（`normalize_params` 会把别名归一到规范参数，并对非负整数做校验）。`SkillMetadata.skill_type` 标注技能类型：`SKILL_TYPE_BASIC_RESOURCE`（“购买基础资源”）、`SKILL_TYPE_DAMAGE`（“伤害”）、`SKILL_TYPE_OTHER`（“其他”）；`SkillMetadata.usable_when_dead`（默认 `False`）允许死亡玩家提交该技能（初始技能中只有“吃鱼”启用）。未显式标注时，`damage_type` 为 `DAMAGE_NORMAL` 或 `DAMAGE_SELF` 的技能自动归为“伤害”，其余归为“其他”。只有“伤害”类技能可以提交 `use_self_damage=True`。
- `ReviveRequest` / `ReviveEvent`：复活请求与复活事件。请求由技能或核心登记（`TurnContext.request_revive`），事件在 `EventPhase.REVIVE` 阶段通过 `ctx.revive_event` 提供给处理器，`cancelled`、`hp_after`、`revive_count_after` 等字段可被插件修改。
- `TurnContext`：一回合的可变结算上下文，包含 `players`、`actions`、`attacks`、`packets`、`reversals`、`defense_pools`、`final_damage`（最终伤害值）、`final_segments`（防御抵扣后每个玩家的剩余伤害段）、`hp_loss`、`deaths`、`logs`、`metadata`、`revive_requests`、`revive_event`、`revives`；提供 `request_revive(...)` 用于登记复活请求。
- `TurnResult`：不可变的回合结果快照，包含 `turn`、`actions`、`attacks`、`packets`、`final_damage`、`hp_loss`（实际流失的生命值，每段 1 点）、`deaths`、`logs`、`winner`、`final_segments`、`revives`（已应用的复活事件）。

### `clapgame/core/events.py`

- `EventPhase`：事件阶段枚举。除原有的回合阶段外，新增 `REVIVE`（复活阶段，位于伤害扣除之后、死亡判定之前）。
- `EventBus`：`on(phase, handler, priority=0)` 注册处理器，`emit(phase, ctx)` 按优先级触发。

### `clapgame/core/registry.py`

- `Skill` 协议与 `BaseSkill` 基类：技能通过 `metadata`、`validate`、`activate`、`generate_attacks` 接入核心。
- `SkillRegistry`：按规范 ID、中文名称或别名解析技能，并检测重复注册。

### `clapgame/core/plugins.py`

- `Plugin` 协议与 `FunctionPlugin`：`name` + `install(engine)`。
- `plugins_dir`、`is_plugin_folder`、`discover_plugin_folders`：遍历插件目录，发现所有插件文件夹（每个文件夹是一个独立插件；不使用插件根目录 `__init__.py`）。
- `discover_plugins(directory=None)`：遍历插件目录并返回所有可启用插件的信息列表（`id`、`name`、`description`、`path`、`error`）。
- `load_plugin`：按内置插件文件夹名、插件文件夹路径或模块名加载插件；通过文件路径直接加载插件文件夹的 `__init__.py`，要求其导出 `plugin` 对象或 `install(engine)` 函数，否则抛出 `PluginLoadError`。

### `clapgame/core/resolver.py`

- `validate_attacks`：校验攻击来源、目标、段数、攻击值。
- `build_packets`：实现攻击对攻击逐段抵消与自伤伤害包生成。
- `validate_packets`：校验并过滤插件修改后的伤害包。
- `apply_reversal`：实现反转规则（普通伤害反转、自伤目标转移、同一技能多人反转只结算一次、不重复反转）。
- `apply_defense`：实现多段攻击对防御的结算：伤害段按顺序用防御系数依次抵扣（完全抵消的段消失，部分抵消的段保留剩余值），生成 `ctx.final_segments` 与 `ctx.final_damage`。
- `validate_final_damage`：校验最终伤害字典。

### `clapgame/core/engine.py`

`GameEngine` 提供：

- 玩家管理：`add_player`（可选 `max_hp`、`resources`、`revive_count`）、`players`、`alive_players`、`alive_player_ids`、`winner`、`game_over`；
- 资源显示：`resource_names`、`register_resource_name`、`resource_summary(player_id)`、`resource_overview()`；
- 出招：`submit`、`submit_action`、`cancel_action`、`pending_actions`；`submit` 支持 `use_self_damage=True`（别名 `self_damage=True`）让“伤害”类技能以自伤方式结算；`submit` 还接受 `params`（例如“杀”的鱼/冰鱼/烤鱼数量、“烤鱼”的冰鱼数量）。死亡玩家只能提交 `usable_when_dead` 为真的技能（初始技能中为“吃鱼”）。
- 结算：`resolve_turn`，返回 `TurnResult`；注意引擎初始 `turn == 0` 是特殊时间状态（`is_special_time_state` 为真，不接收出招/结算），出招从第 1 回合开始；首次成功 `submit` 会自动调用 `begin_first_turn()` 进入第 1 回合，也可显式调用。首个 `TurnResult.turn` 为 1；结算管线新增复活阶段，生命值降至 0 且有复活次数时自动复活；
- 历史：`history`、`last_result`；
- 扩展：`register_skill`、`register_plugin`（支持插件文件夹名、文件夹路径或插件对象）、`on`（`EventPhase.REVIVE` 可监听复活事件）；
- 注册表与事件总线：`registry`、`events`。

### `clapgame/skills/basic.py`

- 内置十四个初始技能与事件监听器；完整技能与游戏规则见 [GameRule.md](GameRule.md)。技能类型：买刀、买鱼、充电为“购买基础资源”；杀、放电、黑洞、类星体为“伤害”；冰冻、烤鱼、吃鱼、反转、防御、拜佛、虫洞为“其他”。不再提供“自杀”技能。
- 新资源：`fish`（鱼）、`ice_fish`（冰鱼）、`roast_fish`（烤鱼）；新增“冰冻”“烤鱼”“吃鱼”，并改造“杀”支持同时使用刀、鱼、冰鱼、烤鱼——无论使用几种资源，对每个目标都只生成 1 段攻击（冰鱼命中具有防御系数的目标时每单位额外 +1 伤害）。
- “吃鱼”每 3 回合最多发动 1 次，消耗 1 条烤鱼；活着时回复生命/溢出增加复活次数（每名玩家每局最多提供 1 次），死亡时可在游戏尚未结束时复活；它是唯一 `usable_when_dead=True` 的初始技能。
- `install_builtin_skills(engine)`：显式把初始技能注册到引擎，并注册 `REVERSAL_APPLIED` / `DAMAGE_APPLIED` 监听器；监听器阶段与优先级见 1.4 节。无条件防御监听器不会移除自伤伤害包。冰鱼加成的判定发生在“杀”生成攻击时，读取目标本回合的防御系数。

### `clapgame/plugins/example/`

- `__init__.py`：示例插件文件夹，导出 `plugin = ExamplePlugin()`；冥想为“购买基础资源”，火球为“伤害”（因此火球支持 `use_self_damage=True`）。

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

使用流程：

1. 在“新游戏设置”中指定玩家数量（1–20）与所有玩家的初始刀数、初始电数，可选是否启用示例插件（冥想/火球）；点击“开始新游戏”。
2. 页面会为每个玩家显示一张卡片，包含生命值、复活次数、“查看资源/收起资源”按钮、技能下拉框、目标勾选与数量输入。资源默认收起：点击“查看资源”展开菜单，每行显示一种资源及其数量（资源数为 0 的不显示），再次点击可收起。技能下拉框与卡片会显示技能类型（“购买基础资源”“伤害”“其他”）；选中“伤害”类技能时，卡片会显示“使用自伤”复选框，勾选后该技能以自伤方式结算。带参数型消耗的技能（“杀”的鱼/冰鱼/烤鱼、“烤鱼”的冰鱼）会额外显示数量输入框；已死亡且游戏尚未结束的玩家若可使用“吃鱼”，也会显示该技能表单。
3. 由一个人依次为每个存活玩家选择技能（“伤害”类技能可选择“使用自伤”）并点击“提交出招”；已提交的出招会显示并可“撤回出招”后重新提交。死亡玩家的“吃鱼”也通过同一出招流程提交，且不影响“所有存活玩家已出招”的判断。
4. 所有存活玩家都提交后，“结算本回合”按钮可用；点击后按核心规则同时结算，页面刷新玩家状态并在“结算记录”中展示每回合的出招、伤害、复活、死亡、胜者与完整日志。游戏结束时，页面顶部显示胜者并禁用后续出招与结算（胜负条件见 [GameRule.md](GameRule.md)）。

接口（JSON）：

| 方法与路径 | 说明 |
|---|---|
| `GET /` | 返回前端页面 `index.html` |
| `GET /api/state` | 返回当前回合、玩家状态（含每名玩家的 `resource_items`、`revive_count`）、可用技能（含 `skill_type`、`supports_self_damage`、`usable_when_dead` 与 `cost.param_costs`）、资源中文名 `resource_names`、是否可结算、`winner`、`game_over` 与历史记录 |
| `POST /api/new` | 新建游戏，参数 `player_count`、`starting_knives`、`starting_electricity`、`use_example_plugin` |
| `POST /api/submit` | 提交出招，参数 `player_id`、`skill_id`、`targets`、`amount`、`params`（JSON 对象，默认 `{}`）、`use_self_damage`（布尔值，默认 `false`；兼容 `self_damage`） |
| `POST /api/cancel` | 撤回某玩家本回合待结算的出招，参数 `player_id` |
| `POST /api/resolve` | 结算当前回合 |

说明：

- 前端一次只维护一局游戏，适合本地单人操作所有玩家；请求校验失败返回 HTTP 400 与 `{"error": "..."}`。
- 玩家 ID 依次为 `A`、`B`、`C`……（超过 26 个后为 `P27` 等）。
- 前端通过 `GameEngine` 的 `submit`、`cancel_action`、`resolve_turn` 驱动核心，不复制任何结算逻辑。
- `resource_items` 由核心 `GameEngine.resource_summary` 生成，只包含非零资源并使用中文显示名（如“刀”“电”“鱼”“冰鱼”“烤鱼”“虫洞”“黑洞”“类星体”）；前端据此渲染展开后的资源菜单。
- 游戏结束后 `game_over` 为 `true`、`can_resolve` 为 `false`，页面显示胜者（`winner`，无存活玩家时为 `null`）并停止出招；每条历史记录也包含该回合的 `winner`、`final_segments`、`hp_loss`、`revives`，以及出招中的 `amount`、`params`、`use_self_damage`。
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
- 攻击对攻击、反转、防御、放电、无条件防御等规则；
- 初始技能、技能类型标注（购买基础资源/伤害/其他）、资源链与资源中文摘要；
- 鱼资源（买鱼、冰冻、烤鱼）、改造后的“杀”（多资源合并为 1 段、冰鱼防御系数加成）、吃鱼冷却/回血/复活次数上限、死亡玩家使用“吃鱼”、濒死复活与 `REVIVE` 事件插件修改；
- “使用自伤”选项（所有伤害类技能、非伤害类技能拒绝、反转转移、web 提交）；
- 插件文件夹加载、技能注册、事件监听与伤害修改；
- 游戏会话、HTTP 接口与前端页面（含资源查看/收起、技能类型、“使用自伤”、参数输入、死亡玩家的“吃鱼”出招）；
- 多人在线服务端/客户端：人数满员与多余连接拒绝、重复名字、准备与开局、出招广播结算、非法消息/超时/断线/服务端关闭、服务端插件下发（依赖“吃鱼”的死亡使用与参数型消耗由核心/前端共享实现）。

---

## 五、多人在线原型（服务端 + 客户端）

`clapgame.online` 提供基于 TCP + JSON Lines 的多人在线原型：每行一条 UTF-8 JSON 消息，仅使用 Python 标准库。**端口由服务端决定，默认 11451**：服务端可用 `--port` 指定其他端口，`--port 0` 表示由系统自动选择空闲端口并在启动日志中打印实际端口；客户端用 `--host`、`--port` 连接（默认 `127.0.0.1:11451`）。

服务端代码分为两层：`game_flow.py` 的 `GameFlow` 单独控制游戏进程（大厅/准备/游戏阶段、出招收集、统一结算、一局结束后的下一局重置）；`server.py` 只负责连接与 JSON Lines 协议。**一局游戏结束后只结束这一局**：服务端保持运行，客户端不退出，全体自动回到准备阶段（`rematch` 消息），所有人再次准备后开启新一局；只有显式按 `Ctrl+C` 或在 Web 控制台点击“关闭服务端”才会关闭服务端。

此外提供两套图形化 Web 界面：

- **服务端 Web 控制台**：随服务端启动，默认 `http://127.0.0.1:11452/`，展示阶段、玩家、准备状态、插件、对局状态与实时日志，并可关闭服务端。
- **客户端 Web 界面**：运行 `python -m clapgame.online.client_web` 后访问 `http://127.0.0.1:11453/`，浏览器中连接、准备、选技能/目标/数量/使用自伤、查看结算；每个客户端 Web 进程代表一名玩家，多开时使用不同 `--web-port`（如 11454、11455）。

### 5.1 启动命令

在项目根目录执行。服务端：

```bash
# 2 人局，默认监听 127.0.0.1:11451，Web 控制台默认 11452
python -m clapgame.online.server --players 2

# 3 人局，初始 1 把刀、1 格电，启用服务端插件 example
python -m clapgame.online.server --players 3 --knives 1 --electricity 1 --plugin example

# 服务端自行选择端口（0 = 自动分配，启动日志会打印实际端口）；Web 控制台端口也可指定
python -m clapgame.online.server --players 2 --port 0 --web-port 11452

# 不启动服务端 Web 控制台
python -m clapgame.online.server --players 2 --no-web
```

服务端常用参数：`--players N`（必填，N ≥ 2）、`--host`（默认 `127.0.0.1`）、`--port`（默认 11451）、`--knives` / `--electricity`（初始资源，默认 0）、`--plugin`（服务端插件，可重复指定或用逗号分隔，如 `--plugin example`）、`--hello-timeout`（握手超时秒数，默认 10）、`--idle-timeout`（空闲超时秒数，默认 300，0 表示禁用）、`--web-host` / `--web-port`（服务端控制台，默认 `127.0.0.1:11452`；`--web-port 0` 自动分配）、`--no-web`。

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

### 5.2 交互说明

1. 客户端连接服务端并发送 `hello`；服务端返回 `welcome`，显示玩家 ID 与当前人数（如 `1/2`）。重名玩家会收到 `DUPLICATE_PLAYER` 错误并被拒绝。
2. 连接人数达到 N 后服务端进入准备阶段：向所有客户端下发 `plugins` 插件信息（插件名、描述、新增技能列表）与 `lobby_full`；此后到达的多余连接会立即收到 `ROOM_FULL` 错误并被拒绝，服务端日志记录“拒绝多余连接”。
3. 每个客户端发送 `ready`（命令行输入 `准备` 或 `ready`，Web 界面点击“准备”）；服务端广播 `player_ready`（已准备/未准备名单）。未全员准备时保持等待；全部 N 人准备后广播 `game_start`（第 0 回合特殊时间状态，`state.turn=0`、`time_state="special"`，此时不出招），随后立即广播 `turn_start`（第 1 回合开始，`state.turn=1`、`time_state="action"`，客户端从此时起提示出招）。
4. 游戏开始后，存活玩家选择技能、目标、数量（按数量消耗资源的技能）、参数（如“杀”的鱼/冰鱼/烤鱼数量、“烤鱼”的冰鱼数量）以及是否“使用自伤”（仅“伤害”类技能）；命令行按提示输入，Web 界面使用表单。已死亡且游戏尚未结束的玩家仍可提交“吃鱼”尝试复活。服务端校验非法出招并返回 `error` 允许重新输入。
5. 服务端收齐所有存活玩家的出招后**立即统一结算**，向所有客户端广播 `turn_result`：包含出招、伤害包、最终伤害段、最终伤害值、生命流失、死亡、胜者、完整日志以及下一回合 `state`。**为保持同时出招的隐蔽性，服务端只向提交者确认自己的出招（`action_accepted`），不广播任何玩家的提交状态或进度；客户端无法看到别人是否已提交技能。**
6. 每回合结算后，Web/WebView 客户端先切换到“第 N 回合结算结果”新界面：展示本回合出招、最终伤害段、生命流失、死亡与日志，下方有“继续”按钮；若不点击，**60 秒后自动继续**（倒计时显示在界面上）。点击“继续”或倒计时结束（`POST /api/round_continue`）后才进入下一界面：普通情况回到下一回合出招界面；若你在本回合死亡则显示“你已死亡”提示；若本局结束则显示胜利/失败总结果页面。未确认本回合结算结果前，后端会拒绝新的出招或准备请求。
7. 若 `turn_result` 的 `game_over` 为真，服务端立即发出 `rematch`：本局结束，保留所有连接，创建新一局并回到准备阶段（`phase=ready`、`state` 为全新第 0 回合状态、`waiting_players` 为全部玩家）。客户端不退出，命令行重新提示输入准备；Web 客户端先展示本回合结算结果，再展示“总结果”页面（显著显示胜利/失败，以及最终状态与各回合摘要），点击下方“继续”后进入下一局准备界面（`POST /api/continue`）。所有人再次准备后开启下一局（第 2 局、第 3 局……）。只有服务端被显式关闭时客户端才退出。
8. Web 客户端界面：玩家列表右侧、出招板块上方有生命值面板（突出显示“你的生命”并以分格方式展示所有玩家生命值）；出招板块下方有“我的资源”独立板块，点击展开后以每行四个展示全部资源；左侧“玩家席位”栏只显示玩家标识、准备/存活状态、生命与复活次数，不再直接列出资源数量，点击任一玩家席位后会在右侧浮出一个详情控件（浮于原界面之上），显示该玩家的完整信息与全部非零资源（数量为 0 的资源不显示），可点击右上角“×”、点击浮层外部或按 `Esc` 关闭，点击其他玩家席位可直接切换查看；战斗中自己死亡会出现“你已死亡”显著提示弹层，可继续观战；若仍持有烤鱼且游戏尚未结束，关闭弹层后仍可在出招区使用“吃鱼”复活。

### 5.3 消息协议（JSON Lines）

客户端 → 服务端：

| type | 字段 | 说明 |
|---|---|---|
| `hello` | `name`（可选，空则自动分配） | 连接后的第一条消息；超时或非法会被拒绝/提示 |
| `ready` | 无 | 发送准备（每局开始前都需要重新发送） |
| `action` | `skill_id`、`targets`（列表）、`amount`（整数）、`params`（可选对象，如 `{"fish": 1, "ice_fish": 1}`）、`use_self_damage`（可选布尔，兼容 `self_damage`） | 提交本回合出招；死亡玩家仅可提交 `usable_when_dead` 为真的技能 |
| `ping` | 无 | 心跳，服务端回复 `pong` |

服务端 → 客户端：

| type | 说明 |
|---|---|
| `welcome` | 连接成功，含 `player_id`、`max_players`、`players`、`phase` |
| `player_joined` / `player_left` | 大厅人员变化 |
| `plugins` | 服务端决定的插件信息：`plugins: [{name, description, skills: [...]}]` |
| `lobby_full` | 人数已满，进入准备阶段；也附带 `plugins` |
| `player_ready` | 准备进度：`ready_players`、`waiting_players` |
| `game_start` | 游戏开始：第 0 回合特殊时间状态，`turn=0`、`state`（`time_state="special"`，含 `skills`、`players`、`plugins` 等） |
| `turn_start` | 第 1 回合开始（首个可出招回合）：`turn=1`、`state`（`time_state="action"`） |
| `action_accepted` | 仅发给提交者：自己的出招已接受，不含其他玩家提交信息 |
| `turn_result` | 本回合结算结果 `result`、下一回合 `state`、`game_over`、`winner` |
| `rematch` | 本局结束后的新一局准备阶段：`phase`、`match_number`、全新 `state`、`plugins`、`ready_players`、`waiting_players` |
| `game_aborted` | 对局中止（如玩家断线），服务端自动重置回大厅 |
| `error` | `code`、`message`、`fatal`（`fatal=true` 后连接会关闭） |
| `pong` / `server_shutdown` | 心跳回复 / 服务端关闭通知 |

在线状态与结果中的扩展字段：`state.players[]` 含 `revive_count`、`resource_items`；`state.skills[]` 含 `usable_when_dead`、`cost.param_costs`（技能参数型消耗的资源映射）；`state.resource_names` 为资源中文名映射；`result.actions` 含 `params`；`result.revives` 列出本回合实际生效的复活事件。客户端提交 `action` 时可在 `params` 中传递技能参数，例如“杀”的 `{"fish": 1, "ice_fish": 1}` 或“烤鱼”的 `{"fish": 1, "ice_fish": 1}`。

### 5.4 异常处理

- **人数不足**：保持等待，不开始游戏；客户端显示当前人数与已准备/未准备名单。
- **人数超员**：满员或已进入准备/游戏阶段后，新连接立即收到 `ROOM_FULL`（或 `ROOM_CLOSED`）错误并被关闭，服务端写警告日志。
- **重复连接**：同一名称的第二次 `hello` 返回 `DUPLICATE_PLAYER` 并被关闭，服务端写日志。
- **非法消息**：非法 JSON（`INVALID_JSON`）、缺少 `type`（`INVALID_MESSAGE`）、未知类型（`UNKNOWN_MESSAGE`）返回非致命错误，连接保持可用；非法出招（`INVALID_ACTION`）、重复出招（`DUPLICATE_ACTION`）、死亡玩家出招（`PLAYER_DEAD`）、非出招阶段出招（`INVALID_STATE`）均有明确错误提示。
- **超时消息**：连接后超过 `--hello-timeout` 未发送 `hello` 返回 `HELLO_TIMEOUT` 并断开；玩家超过 `--idle-timeout` 无任何消息返回 `IDLE_TIMEOUT` 并断开，服务端记录日志。
- **玩家断线**：大厅阶段广播 `player_left` 并允许新玩家补位；准备或游戏阶段广播 `game_aborted`、关闭其余连接并自动回到大厅重新等待 N 人加入。
- **服务端关闭**：向所有客户端广播 `server_shutdown`，随后关闭连接与监听；客户端打印提示并退出。可通过 Ctrl+C 或服务端 Web 控制台的“关闭服务端”按钮触发；游戏结束不会关闭服务端。
- **插件配置**：插件只由服务端启动参数决定；若指定插件无法加载，服务端启动时输出明确错误并退出。客户端不能自行选择插件，只接收 `plugins` 消息和状态中的 `plugins` 信息。

### 5.5 验收测试步骤

**手动验收（默认端口 11451，2 人局 + 示例插件）**

1. 打开终端 1，在项目根目录启动服务端：

   ```bash
   python -m clapgame.online.server --players 2 --knives 1 --plugin example
   ```

   预期日志：`服务端已启动：监听 127.0.0.1:11451，本局人数 N=2，插件=['example']`，并提示服务端 Web 控制台 `http://127.0.0.1:11452/`。浏览器打开控制台可看到“大厅等待”、玩家席位与实时日志。

2. 打开终端 2、终端 3 分别启动两个图形化客户端 Web 界面（或命令行客户端）：

   ```bash
   python -m clapgame.online.client_web --name Alice
   python -m clapgame.online.client_web --web-port 11454 --name Bob
   ```

   浏览器分别打开 `http://127.0.0.1:11453/` 与 `http://127.0.0.1:11454/`，点击“连接服务端”。

   预期：两边显示 `连接成功，你的玩家 ID：Alice/Bob`；第二个连接后两边都显示 `plugins` 信息（`example` 插件、`冥想`/`火球` 技能）并出现“准备”按钮；服务端控制台显示两名玩家与“准备阶段”。

3. （可选）再启动一个客户端（或命令行 `python -m clapgame.online.client`）。预期：立即显示 `ROOM_FULL` 错误；服务端日志记录“拒绝多余连接”。

4. 在两个 Web 客户端分别点击“准备”。预期：只有一个人准备时保持等待；两人都准备后，先显示第 0 回合“特殊时间状态”（不出招），随后进入“游戏进行”的第 1 回合（含 14 个技能）并出现出招表单。

5. 在 Alice 界面选择“杀”，勾选目标 Bob，数量 1，不勾选“使用自伤”，点击“提交出招”；在 Bob 界面选择“充电”并提交。预期：A 提交后自己的界面显示“出招已提交，等待其他玩家”，而 B 的界面**看不到** A 是否已提交；最后一份出招到达后服务端立即结算，两边显示 `turn_result`（`turn=1`，下一回合为第 2 回合）：Bob 受到 1 段 1 点伤害、生命流失 1、死亡、胜者 Alice。

6. 结算后观察：**客户端不退出**，两边自动回到“准备阶段”，显示上一局结果与“准备”按钮；服务端保持运行且控制台显示新的第 2 局。双方再次点击“准备”，即可开始第 2 局（双方满血、初始资源重置）。验证完毕后可在服务端控制台点击“关闭服务端”，或在终端 1 按 `Ctrl+C` 关闭服务端（客户端会显示 `server_shutdown` 并退出）。

7. 异常分支：重复使用同名启动客户端（预期 `DUPLICATE_PLAYER`）；游戏中途关闭一个客户端（预期另一个客户端收到 `game_aborted`，服务端回到大厅可接受新连接）。

**自动验收**

```bash
python -m unittest tests.test_online -v
```

该测试使用本机回环地址与临时端口，覆盖：完整回合流程与广播、结束后 `rematch` 进入下一局、服务端插件信息下发、满员/重复连接/非法消息、握手与空闲超时、非法/重复出招、断线重置大厅、服务端控制台与客户端 Web 界面的完整流程、服务端显式关闭通知。

### 5.6 统一桌面程序与 Windows exe（PyInstaller）

统一桌面程序 `clapgame.online.app`（打包后为 `dist/ClapGame/ClapGame.exe` 及同目录 `_internal` 文件夹）可以根据角色同时作为服务端或客户端：

```bash
# 图形化角色选择窗口：选择“启动服务端”或“启动客户端”
python -m clapgame.online.app

# 直接作为服务端：打开 Tk 图形窗口，原有服务端日志输出在多行文本控件中
python -m clapgame.online.app server --players 2 --knives 1 --plugin example

# 旧版控制台服务端（含 Web 控制台）
python -m clapgame.online.app server --players 2 --headless

# 直接作为客户端：打开 WebView 桌面客户端窗口
python -m clapgame.online.app client --name Alice --server-port 11451
```

服务端图形窗口提供玩家数、监听地址、端口、初始资源、超时等配置，以及“启动服务端 / 停止服务端”按钮；服务端插件改为一个固定高亮样式、文字为“选择插件”的按钮，点击弹出独立窗口，以列表形式展示插件名称、插件描述和右侧的“启用”对钩，勾选并点击确定即可选择插件。所有原有 `clapgame.online` 日志（大厅、准备、插件、回合结算、异常等）都会被收集并滚动显示在窗口下方的多行文本控件中。WebView 页面采用圆角外壳与圆角面板；Windows 下启动时启用 Per-Monitor DPI 感知并调整 Tk 缩放，解决高分辨率下窗口与文字模糊的问题。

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
rem 无参数：打开角色选择窗口（启动服务端 / 启动客户端）
dist\ClapGame\ClapGame.exe

rem 作为服务端（Tk 窗口，日志显示在多行文本控件中）
dist\ClapGame\ClapGame.exe server --players 2 --knives 1 --plugin example

rem 作为客户端（WebView 桌面窗口）
dist\ClapGame\ClapGame.exe client --name Alice --server-port 11451
```

打包脚本直接调用 PyInstaller，不再使用 `build_tools/` 目录与多份 spec；已内嵌 `clapgame/online/static` 页面资源与 `clapgame/plugins`（示例插件），并收集 `clapgame` 全部子模块。客户端模式已打包 `pywebview` 及其 `pythonnet` / `clr_loader` 依赖（Windows 使用 Edge WebView2 Runtime），与源码运行一致优先使用原生 WebView 窗口；pywebview 不可用时仍回退到系统 Edge / Chrome / Chromium 的 `--app` 应用窗口模式，再不可用才回退到默认浏览器。注意：PyInstaller 不支持跨平台交叉编译，Windows exe 必须在 Windows 环境中构建。

---

## 六、开发注意事项

- 修改任何文件前，先阅读 README.md 和 GameRule.md；接口或行为发生变化后同步更新 README.md，游戏规则或机制发生变化后同步更新 GameRule.md。
- 若规则存在歧义，不要静默变更；在 GameRule.md 的“规则说明与边界情况”中记录明确假设，并据此实现和测试。
- 默认使用中文沟通与撰写文档。
- 只使用 Python 标准库，使用 Python 3.11+ 开发和测试。
- 架构与扩展约定以“一、插件扩展指南与技能注册示例”和“二、核心模块说明”为准：核心不硬编码具体技能；技能、插件、事件阶段、插件文件夹结构、技能扩展点和内置监听器均在相应章节说明。
- 现有内置监听器（放电吸收、无条件防御）所在事件阶段和优先级以 1.4 节为准；对应规则见 [GameRule.md](GameRule.md)；修改相关逻辑时不要破坏这些约定。
- 网页端与多人在线服务端只调用核心 API，不复制结算逻辑；页面与接口的资源展示约定见“三、简易前端（单人操控所有玩家）”，在线协议、插件下发与验收步骤见“五、多人在线原型（服务端 + 客户端）”。
- 每次修改后，运行“四、测试运行方式”列出的完整测试。新增或删除初始技能时，同步更新 `tests/test_web.py`、`tests/test_online.py` 中的初始技能数量断言、GameRule.md 的技能表和 README 的测试覆盖。
- 游戏规则与基础流程见 [GameRule.md](GameRule.md)；不要在别处重复定义一套机制。
