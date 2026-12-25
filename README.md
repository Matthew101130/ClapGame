# ClapGame —— 可扩展回合制游戏核心

本项目是一个纯 Python 3.11+ 的回合制游戏核心，项目运行环境使用 Anaconda（专用 conda 环境 `clapgame`，解释器 `C:\ProgramData\Anaconda3\envs\clapgame\python.exe`，Python 3.14.9）。核心模块不依赖 UI、网络或数据库。核心规则引擎与具体技能实现分离：`clapgame.core` 只提供玩家状态、回合引擎、技能注册、事件管线与伤害结算；`clapgame.skills.basic` 通过注册表接入初始技能；插件可以注册新技能、监听结算事件、修改伤害或增加资源，而无需修改核心结算逻辑。另附一个仅用标准库实现的简易前端（`clapgame.web`），由一个人操控所有玩家。

## 项目目录结构

```
ClapGame/
├── README.md
├── GameRule.md
├── AGENT.md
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
│   │   └── basic.py             # 初始技能：买刀、杀、放电、自杀、充电、反转、防御、拜佛、虫洞、黑洞、类星体
│   ├── plugins/
│   │   ├── __init__.py
│   │   └── example/
│   │       └── __init__.py      # 示例插件（一个插件一个文件夹）
│   └── web/
│       ├── __init__.py
│       ├── __main__.py          # python -m clapgame.web 入口
│       ├── server.py            # 纯标准库 HTTP 服务与会话封装
│       └── static/
│           └── index.html       # 简易前端页面（单人操控所有玩家）
└── tests/
    ├── __init__.py
    ├── helpers.py               # 测试辅助与自定义技能
    ├── test_basic_skills.py
    ├── test_damage_resolution.py
    ├── test_reversal_defense.py
    ├── test_turns.py
    ├── test_plugins.py
    └── test_web.py              # 前端会话与 HTTP 接口测试
```

## Python 环境（Anaconda）

项目使用 Anaconda 提供的 Python 环境，已创建专用 conda 环境 `clapgame`：

| 项目 | 值 |
|---|---|
| conda 环境名 | `clapgame` |
| 环境路径 | `C:\ProgramData\Anaconda3\envs\clapgame` |
| Python 解释器 | `C:\ProgramData\Anaconda3\envs\clapgame\python.exe` |
| Python 版本 | 3.14.9 |

如需在新机器上重建环境：

```bash
conda create -n clapgame python=3.14 -y
conda activate clapgame
```

本项目只使用标准库，不需要额外安装依赖。若不激活环境，也可以直接使用该环境的解释器路径执行命令。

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

插件目录结构示例：

```
clapgame/plugins/example/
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
- 可用 `discover_plugin_folders(directory)` 列出目录下的所有插件文件夹（按名称排序），用 `load_plugin(target)` 单独加载插件。
- 插件可以在 `install(engine)` 中：

- 调用 `engine.register_skill(skill, aliases=...)` 注册新技能；
- 调用 `engine.on(phase, handler, priority=0)` 监听结算事件；
- 直接通过 `engine.players` 修改玩家资源/状态，或在事件中增加资源；
- 在事件处理器中修改 `ctx.attacks`、`ctx.packets`、`ctx.final_damage`、`ctx.defense_pools`、`ctx.reversals` 等回合状态；
- 调用 `engine.register_resource_name(resource, name)` 为自定义资源注册中文显示名（供 `resource_summary` / `resource_overview` 使用）。

同一事件的处理器按 `priority` 从小到大执行，优先级相同时按注册顺序执行。

### 1.2 自定义技能示例

```python
from clapgame import (
    Attack, BaseSkill, CostSpec, DAMAGE_NORMAL, ResolutionPhase,
    SkillMetadata, TargetRule,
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
```

`CostSpec` 支持固定消耗与按 `Action.amount` 计费的数量型消耗：

```python
# 固定消耗 1 把刀
CostSpec(fixed={"knives": 1})

# 每点 amount 消耗 1 格电，且 amount 至少为 0
CostSpec(amount_resource="electricity", amount_minimum=0)

# 固定消耗 1 把刀，同时 amount 再消耗 amount 把刀
CostSpec(fixed={"knives": 1}, amount_resource="knives", amount_minimum=0)
```

### 1.3 扩展“自杀版本”的伤害技能

核心只根据 `Attack.damage_type == DAMAGE_SELF` 识别自伤攻击，不会检查技能 ID。因此任何新技能都可以生成自伤攻击，并自动获得反转目标转移能力：

```python
class BloodRiteSkill(BaseSkill):
    metadata = SkillMetadata(
        skill_id="blood_rite",
        name="血祭",
        description="消耗 1 把刀，对自己造成 2 点自伤；声明目标包含反转玩家时转移。",
        cost=CostSpec(fixed={"knives": 1}),
        target_rule=TargetRule(min_targets=0, max_targets=None, allow_self=True),
        phase=ResolutionPhase.ATTACK,
        damage_type=DAMAGE_SELF,
    )

    def generate_attacks(self, ctx, action):
        return [
            Attack(
                source=action.player_id,
                targets=(action.player_id,),
                segments=(1, 1),          # 2 段自伤，总攻击值 2
                skill_id=self.metadata.skill_id,
                damage_type=DAMAGE_SELF,
                declared_targets=action.targets,
            )
        ]
```

当 `declared_targets` 中包含处于反转状态的玩家时，核心会把这份自伤转移给该玩家；否则由施术者自己承受。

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
| `DEFENSE_APPLIED` | 防御已按总和计算，`ctx.final_damage` 已生成 |
| `FINAL_DAMAGE` | 最终伤害确认前，可修改 `ctx.final_damage` |
| `DAMAGE_APPLIED` | 生命值已按规则扣除；内置监听器在此处理伤害后效果 |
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

- `PlayerState`：玩家状态。包含 `player_id`、`max_hp`、`hp`、`resources`（默认含 `knives` 与 `electricity`）、`alive`。提供 `get_resource`、`add_resource`、`spend_resource`、`knives`、`electricity` 等访问方式，以及 `resource_summary(display_names=None)`：返回当前非零资源的中文显示名与数量（数量为 0 的不显示）。
- 资源常量与中文显示名：`RESOURCE_KNIVES`、`RESOURCE_ELECTRICITY`、`RESOURCE_WORMHOLE`、`RESOURCE_BLACK_HOLE`、`RESOURCE_QUASAR`，以及默认中文映射 `RESOURCE_DISPLAY_NAMES`（刀、电、虫洞、黑洞、类星体）。
- `Action`：一次出招。字段包括 `player_id`、`skill_id`、`targets`、`amount`、`params`。`amount` 对“杀”表示消耗刀数，对“防御”表示消耗电数；其他技能可使用 `params` 扩展。
- `Attack`：技能生成的攻击。字段包括 `source`、`targets`、`segments`（各段攻击值）、`skill_id`、`damage_type`、`declared_targets`。属性 `attack_value`、`segment_count`。
- `DamagePacket`：经过攻击对攻击后的伤害包。字段包括 `source`、`target`、`segments`、`skill_id`、`damage_type`、`origin`、`reversible`、`declared_targets`。属性 `amount`（段值之和）、`segment_count`。
- `CostSpec`、`TargetRule`、`SkillMetadata`：技能元数据。
- `TurnContext`：一回合的可变结算上下文，包含 `players`、`actions`、`attacks`、`packets`、`reversals`、`defense_pools`、`final_damage`、`hp_loss`、`deaths`、`logs`、`metadata`。
- `TurnResult`：不可变的回合结果快照，包含 `turn`、`actions`、`attacks`、`packets`、`final_damage`、`hp_loss`、`deaths`、`logs`、`winner`。

### `clapgame/core/events.py`

- `EventPhase`：事件阶段枚举。
- `EventBus`：`on(phase, handler, priority=0)` 注册处理器，`emit(phase, ctx)` 按优先级触发。

### `clapgame/core/registry.py`

- `Skill` 协议与 `BaseSkill` 基类：技能通过 `metadata`、`validate`、`activate`、`generate_attacks` 接入核心。
- `SkillRegistry`：按规范 ID、中文名称或别名解析技能，并检测重复注册。

### `clapgame/core/plugins.py`

- `Plugin` 协议与 `FunctionPlugin`：`name` + `install(engine)`。
- `plugins_dir`、`is_plugin_folder`、`discover_plugin_folders`：发现插件文件夹。
- `load_plugin`：按内置文件夹名、文件夹路径或模块名加载插件；要求文件夹包含 `__init__.py` 并导出 `plugin` 对象或 `install(engine)` 函数，否则抛出 `PluginLoadError`。

### `clapgame/core/resolver.py`

- `validate_attacks`：校验攻击来源、目标、段数、攻击值。
- `build_packets`：实现攻击对攻击逐段抵消与自伤伤害包生成。
- `validate_packets`：校验并过滤插件修改后的伤害包。
- `apply_reversal`：实现反转规则（普通伤害反转、自伤目标转移、同一技能多人反转只结算一次、不重复反转）。
- `apply_defense`：实现按总和计算的防御与最终伤害。
- `validate_final_damage`：校验最终伤害字典。

### `clapgame/core/engine.py`

`GameEngine` 提供：

- 玩家管理：`add_player`、`players`、`alive_players`、`alive_player_ids`、`winner`、`game_over`；
- 资源显示：`resource_names`、`register_resource_name`、`resource_summary(player_id)`、`resource_overview()`；
- 出招：`submit`、`submit_action`、`cancel_action`、`pending_actions`；
- 结算：`resolve_turn`，返回 `TurnResult`；
- 历史：`history`、`last_result`；
- 扩展：`register_skill`、`register_plugin`（支持插件文件夹名、文件夹路径或插件对象）、`on`；
- 注册表与事件总线：`registry`、`events`。

### `clapgame/skills/basic.py`

- 内置初始技能与事件监听器；完整技能与游戏规则见 [GameRule.md](GameRule.md)。
- `install_builtin_skills(engine)`：显式把初始技能注册到引擎，并注册 `REVERSAL_APPLIED` / `DAMAGE_APPLIED` 监听器；监听器阶段与优先级见 1.4 节。

### `clapgame/plugins/example/`

- `__init__.py`：示例插件文件夹，导出 `plugin = ExamplePlugin()`。

### `clapgame/web/`

- `server.py`：`GameSession`（封装一局游戏并序列化为 JSON）与 `ClapGameRequestHandler` / `ClapGameHTTPServer`（纯标准库 HTTP 服务）。
- `static/index.html`：简易前端页面，无第三方依赖。
- `__main__.py`：命令行入口，支持 `--host`、`--port`、`--players`、`--knives`、`--electricity`。

---

## 三、简易前端（单人操控所有玩家）

前端只依赖 Python 标准库，不需要安装任何第三方包。

启动方式（在项目根目录执行）：

```bash
conda activate clapgame
python -m clapgame.web
```

启动后终端会打印访问地址（默认 `http://127.0.0.1:8000/`），用浏览器打开即可。常用参数：

```bash
python -m clapgame.web --port 8080 --players 4 --knives 2 --electricity 1
```

如果未激活 conda 环境，也可以直接使用环境解释器：

```bash
C:\ProgramData\Anaconda3\envs\clapgame\python.exe -m clapgame.web
```

使用流程：

1. 在“新游戏设置”中指定玩家数量（1–20）与所有玩家的初始刀数、初始电数，可选是否启用示例插件（冥想/火球）；点击“开始新游戏”。
2. 页面会为每个存活玩家显示一张卡片，包含生命值、“查看资源/收起资源”按钮、技能下拉框、目标勾选与数量输入。资源默认收起：点击“查看资源”展开菜单，每行显示一种资源及其数量（资源数为 0 的不显示），再次点击可收起。
3. 由一个人依次为每个存活玩家选择技能并点击“提交出招”；已提交的出招会显示并可“撤回出招”后重新提交。
4. 所有存活玩家都提交后，“结算本回合”按钮可用；点击后按核心规则同时结算，页面刷新玩家状态并在“结算记录”中展示每回合的出招、伤害、死亡、胜者与完整日志。游戏结束时，页面顶部显示胜者并禁用后续出招与结算（胜负条件见 [GameRule.md](GameRule.md)）。

接口（JSON）：

| 方法与路径 | 说明 |
|---|---|
| `GET /` | 返回前端页面 `index.html` |
| `GET /api/state` | 返回当前回合、玩家状态（含每名玩家的 `resource_items`）、可用技能、是否可结算、`winner`、`game_over` 与历史记录 |
| `POST /api/new` | 新建游戏，参数 `player_count`、`starting_knives`、`starting_electricity`、`use_example_plugin` |
| `POST /api/submit` | 提交出招，参数 `player_id`、`skill_id`、`targets`、`amount` |
| `POST /api/cancel` | 撤回某玩家本回合待结算的出招，参数 `player_id` |
| `POST /api/resolve` | 结算当前回合 |

说明：

- 前端一次只维护一局游戏，适合本地单人操作所有玩家；请求校验失败返回 HTTP 400 与 `{"error": "..."}`。
- 玩家 ID 依次为 `A`、`B`、`C`……（超过 26 个后为 `P27` 等）。
- 前端通过 `GameEngine` 的 `submit`、`cancel_action`、`resolve_turn` 驱动核心，不复制任何结算逻辑。
- `resource_items` 由核心 `GameEngine.resource_summary` 生成，只包含非零资源并使用中文显示名（如“刀”“电”“虫洞”“黑洞”“类星体”）；前端据此渲染展开后的资源菜单。
- 游戏结束后 `game_over` 为 `true`、`can_resolve` 为 `false`，页面显示胜者（`winner`，无存活玩家时为 `null`）并停止出招；每条历史记录也包含该回合的 `winner`。

---

## 四、测试运行方式

项目只使用 Python 标准库（`unittest`），不需要安装第三方依赖。

在项目根目录执行（使用 Anaconda 环境）：

```bash
conda activate clapgame
python -m unittest discover -s tests -t . -v
```

也可以直接使用环境解释器：

```bash
C:\ProgramData\Anaconda3\envs\clapgame\python.exe -m unittest discover -s tests -t . -v
```

也可以执行：

```bash
python -m unittest discover -v
```

测试覆盖（游戏规则与示例见 [GameRule.md](GameRule.md)）：

- 核心回合流程、同时结算、死亡与胜利判定；
- 攻击对攻击、反转、防御、放电、无条件防御等规则；
- 初始技能、资源链与资源中文摘要；
- 插件文件夹加载、技能注册、事件监听与伤害修改；
- 游戏会话、HTTP 接口与前端页面（含资源查看/收起）。

---

## 五、开发注意事项

- 修改任何文件前，先阅读 README.md 和 GameRule.md；接口或行为发生变化后同步更新 README.md，游戏规则或机制发生变化后同步更新 GameRule.md。
- 若规则存在歧义，不要静默变更；在 GameRule.md 的“规则说明与边界情况”中记录明确假设，并据此实现和测试。
- 默认使用中文沟通与撰写文档。
- 只使用 Python 标准库，并使用 Anaconda 的 `clapgame` 环境开发和测试。
- 架构与扩展约定以“一、插件扩展指南与技能注册示例”和“二、核心模块说明”为准：核心不硬编码具体技能；技能、插件、事件阶段、插件文件夹结构、技能扩展点和内置监听器均在相应章节说明。
- 现有内置监听器（放电吸收、无条件防御）所在事件阶段和优先级以 1.4 节为准；对应规则见 [GameRule.md](GameRule.md)；修改相关逻辑时不要破坏这些约定。
- 网页端只调用核心 API，不复制结算逻辑；页面与接口的资源展示约定见“三、简易前端（单人操控所有玩家）”。
- 每次修改后，运行“四、测试运行方式”列出的完整测试。新增或删除初始技能时，同步更新 `tests/test_web.py` 中 `len(state["skills"])` 断言、GameRule.md 的技能表和 README 的测试覆盖。
- 游戏规则与基础流程见 [GameRule.md](GameRule.md)；不要在别处重复定义一套机制。
