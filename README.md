# ClapGame —— 可扩展回合制游戏核心

本项目是一个纯 Python 3.11+ 的回合制游戏核心，项目运行环境使用 Anaconda（专用 conda 环境 `clapgame`，解释器 `C:\ProgramData\Anaconda3\envs\clapgame\python.exe`，Python 3.14.9）。核心模块不依赖 UI、网络或数据库。核心规则引擎与具体技能实现分离：`clapgame.core` 只提供玩家状态、回合引擎、技能注册、事件管线与伤害结算；`clapgame.skills.basic` 通过注册表接入初始技能；插件可以注册新技能、监听结算事件、修改伤害或增加资源，而无需修改核心结算逻辑。另附一个仅用标准库实现的简易前端（`clapgame.web`），由一个人操控所有玩家。

## 项目目录结构

```
ClapGame/
├── README.md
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

---

## 一、游戏规则总览

1. 游戏为回合制，玩家数量无上限。
2. 游戏从第 0 回合开始。`GameEngine.turn` 初始为 0；成功结算后递增 1。
3. 每回合所有存活玩家同时出招，然后同时结算技能。
4. **每人每回合最多使用 1 个技能**；只有存活玩家可以出招；结算前所有存活玩家都必须已提交出招。
5. 初始生命值上限为 1。每回合若玩家受到伤害，则生命值 -1；生命值降至 0 时玩家死亡。
6. 伤害不是攻击：攻击有“攻击值”和“攻击段数”，经过攻击对攻击、反转、防御后才得到最终伤害。
7. 所有伤害类技能都可以生成普通攻击或自伤攻击；核心不会把技能 ID 写死为“杀”或“自杀”。
8. 死亡在回合结算末尾统一判定。本回合已经提交的出招仍然生效，即使该玩家在本回合死亡。
9. **仅剩 1 名存活玩家时，该玩家获胜，游戏结束**；之后不能再出招或继续结算。若剩余 0 名存活玩家，则本局无胜者，游戏同样结束。
10. **防御分为数值防御与无条件防御**：1 点防御系数可防御 1 点伤害；无条件防御可按技能 ID 完全防御指定技能（黑洞/类星体）的伤害。

### 规则假设与歧义处理

以下为对原始规则中未完全明确之处的显式假设，核心实现与测试均遵循这些假设：

1. **每回合每人一次出招**：只有存活玩家可以出招；结算前所有存活玩家都必须已提交出招。死亡玩家下一回合不能出招。
2. **生命值扣除**：按字面实现“每回合若玩家受到伤害，则生命值 -1”。即一名玩家在同一回合内无论最终伤害数值多大、受到几个来源的伤害，只要最终伤害大于 0，就只扣 1 点生命值。当前生命上限为 1，因此任何有效最终伤害都会导致死亡；若未来提高上限，此规则仍成立。
3. **反转持续时间**：反转是主动技能，效果持续到使用它的当前回合结束，不跨回合保留；同一回合内可反转多次来袭伤害，不会在第一次触发后消耗。
4. **防御持续时间**：防御提供的防御值只在本回合有效，未用完不保留。
5. **攻击段**：一次攻击由若干段组成，每段有独立的攻击值。**内置“杀”无论消耗多少把刀，都只生成 1 段，该段攻击值等于消耗的刀数 n**；自定义技能可以生成多段攻击。
6. **多目标攻击的段数**：一次多目标攻击（如“杀”选择多个目标）的段数只计算一次，不会因为目标数量而复制；但对每个目标分别进行攻击对攻击结算。
7. **默认目标**：“杀”未指定目标时，默认选择当前所有其他存活玩家（群攻）。目标必须存在且存活，不允许重复。
8. **“杀”的最小消耗**：n 必须至少为 1，且不能超过玩家当前刀数。“防御”的 n 可以为 0，但不能超过当前电数。
9. **“自杀”的目标**：可以为空，也可以包含自己或其他存活玩家；目标列表只用于反转的“目标包含你”判定。若目标中包含多名处于反转状态的玩家，按声明目标顺序只由第一个反转玩家承受该自伤伤害，施术者本回合不承受该伤害；被这样转移的自伤不会再次被反转。
10. **反转的再反转**：已经被反转转移过的伤害不会再次反转（避免无限循环）；若攻击者自己也有反转，他仍会承受这次被反转回来的伤害。
11. **反转与防御的先后**：反转先于防御。被反转的伤害不再由原目标承受，因此原目标的防御不抵消它；伤害转移给攻击者后，再由攻击者的防御抵消。
12. **反转只改变技能指向你的部分**：多目标攻击中，只有原本指向反转玩家的那一份伤害会被反转；其他目标仍然正常承受伤害。
13. **攻击对攻击只沿攻击目标造成伤害**：防守方 Y 的攻击即使目标不是 X，也可以用来抵消 X 对 Y 的攻击；但 Y 的攻击超额部分不会在这个方向上伤害 X。只有当 Y 的攻击目标包含 X 时，才会在 Y→X 的方向上对 X 造成伤害。
14. **多段攻击逐段比较**：对每名攻击者 X 和防守者 Y，X 的每个来袭段都会与 Y 的每个可用攻击段分别比较；若来袭段大于对方段，差值成为 Y 受到的伤害。一个来袭段可能对多个较弱的防守段分别产生溢出。
15. **多人反转同一技能只结算一次**：同一名玩家的一次技能被多名玩家同时反转时，反射回来源玩家的伤害只结算一次，数值等于单个目标原本承受的那一份。例如 A 用 1 把刀对 B、C 使用“杀”，B、C 都使用“反转”，则 A 只受到 1 点伤害（而不是 2 点），B、C 均不受伤。自伤目标转移同理：按声明目标顺序只由第一个反转玩家承受。
16. **胜利条件**：每回合死亡判定后检查存活玩家数。仅剩 1 名存活玩家时，该玩家获胜（`GameEngine.winner` 与 `TurnResult.winner` 记录其 ID），游戏结束（`GameEngine.game_over` 为 `True`），之后不能再出招或继续结算。若剩余 0 名存活玩家，则 `winner` 为 `None`，游戏同样结束。若开局只有 1 名玩家，该玩家直接获胜。
17. **“放电”命中充电目标**：放电命中本回合使用了“充电”的目标时，放电不会对其造成伤害；该目标额外获得的电量等于被吸收的放电伤害包数值之和（经过攻击对攻击与伤害修正后计算）。吸收发生在反转之后（`REVERSAL_APPLIED`，优先级 1000）：对应放电伤害包会被移除，因此不参与防御计算，也不会扣除生命；随后在 `DAMAGE_APPLIED` 阶段为该目标发放等量电量（死亡判定前）。目标受到的其他技能伤害照常结算。若放电被反转或未命中该目标，则不触发。因为本回合使用“充电”的玩家不能同时使用“防御”，所以通常不存在放电伤害被防御抵消的情况；若插件额外赋予防御值，电量和吸收仍按放电伤害包数值处理。
18. **防御系数与无条件防御**：1 点防御系数 = 可防御 1 点伤害；`拜佛` 提供 1 点防御系数，`虫洞` 提供 2 点。无条件防御按攻击技能 ID 识别：`拜佛` 无条件防御 1 个黑洞；`虫洞` 无条件防御所有黑洞和 1 个类星体；`黑洞` 无条件防御所有黑洞和所有类星体；`类星体` 无条件防御所有类星体。无条件防御在攻击对攻击、伤害修正与反转之后、数值防御之前结算：被无条件防御的伤害包会被移除，不参与防御系数抵扣，也不造成生命损失；每个“1 个”按该玩家受到的一个对应技能的伤害包计数。该效果只在本回合有效。攻击仍先参与攻击对攻击，其攻击段可用于抵消其他攻击，与无条件防御无关。
19. **新技能的目标选择与资源**：按用户补充约定，“若直接说造成伤害，默认与‘杀’的目标选择一样”，因此 `黑洞` 与 `类星体` 都使用与“杀”相同的目标规则：1 个或更多除自己外的存活玩家；未指定时默认所有其他存活玩家。`黑洞` 对每个目标造成 2 点伤害（1 段），`类星体` 对每个目标造成 4 点伤害（1 段）。新技能获得的资源在技能准备阶段发放；由于每人每回合只能使用 1 个技能，获得的资源通常从下一回合开始使用。

---

## 二、初始技能说明

初始技能位于 `clapgame/skills/basic.py`，由 `install_builtin_skills(engine)` 显式注册，核心模块不自动导入它们。

| 规范 ID | 名称 | 消耗 | 目标规则 | 主要结算阶段 | 伤害类型 | 效果 |
|---|---|---|---|---|---|---|
| `buy_knife` | 买刀 | 无 | 无目标 | PREPARE | none | 获得 1 把刀。 |
| `kill` | 杀 | n 把刀，n >= 1 | 1 个或更多除自己外的存活玩家；未指定时默认所有其他存活玩家 | ATTACK | normal | 生成 **1 段**、攻击值 n 的攻击，对每个目标分别结算；目标受到的攻击值为 n。 |
| `discharge` | 放电 | n 格电，n >= 1 | 1 个或更多除自己外的存活玩家；未指定时默认所有其他存活玩家 | ATTACK | normal | 生成 **1 段**、攻击值 n 的攻击，对每个目标分别结算；命中本回合使用“充电”的目标时，放电不对其造成伤害，且该目标额外获得等同于放电伤害值的电。 |
| `suicide` | 自杀 | 1 把刀 | 0 个或更多存活玩家，可包含自己 | ATTACK | self | 产生 1 段、攻击值 1 的自伤攻击，默认伤害自己；若声明目标包含反转玩家，则改为该反转玩家承受。 |
| `charge` | 充电 | 无 | 无目标 | PREPARE | none | 获得 1 格电。 |
| `reverse` | 反转 | 无 | 无目标 | PREPARE | none | 本回合进入反转状态；只反转指向你的那部分伤害；多人反转同一技能只结算一次。 |
| `defend` | 防御 | n 格电，n >= 0 | 无目标 | PREPARE | none | 本回合获得 n+2 点防御值；防御对每个目标按总和计算。 |
| `worship` | 拜佛 | 无 | 无目标 | PREPARE | none | 获得 1 点防御系数（可防御 1 点伤害），无条件防御 1 个黑洞，获得 1 个虫洞。 |
| `wormhole` | 虫洞 | 1 个虫洞 | 无目标 | PREPARE | none | 获得 2 点防御系数，无条件防御所有黑洞和 1 个类星体，获得 1 个黑洞。 |
| `black_hole` | 黑洞 | 1 个黑洞 | 1 个或更多除自己外的存活玩家；未指定时默认所有其他存活玩家 | ATTACK | normal | 对每个目标生成 **1 段**、攻击值 2 的攻击；无条件防御所有黑洞和类星体，获得 1 个类星体。 |
| `quasar` | 类星体 | 1 个类星体 | 1 个或更多除自己外的存活玩家；未指定时默认所有其他存活玩家 | ATTACK | normal | 对每个目标生成 **1 段**、攻击值 4 的攻击；无条件防御所有类星体。 |

说明：

- `buy_knife`、`charge` 获得的资源在本回合技能准备阶段生效；因为每回合只能出一个技能，新获得的刀/电通常从下一回合开始使用。
- `拜佛`、`虫洞`、`黑洞` 组成进阶资源链：`拜佛` 获得虫洞 → `虫洞` 消耗虫洞并获得黑洞 → `黑洞` 消耗黑洞并获得类星体 → `类星体` 消耗类星体造成伤害。新获得的资源在技能准备阶段生效，通常从下一回合开始使用。
- `拜佛`、`虫洞`、`黑洞`、`类星体` 的防御系数与无条件防御见 4.5；“黑洞”与“类星体”的目标选择默认与“杀”相同。
- 除 `kill`、`discharge` 与 `defend` 外，内置技能要求 `Action.amount == 0`；传入非零 `amount` 会报错。
- “放电”与“杀”类似，但消耗的是电而不是刀；它命中本回合使用“充电”的目标时不会对其造成伤害，而是由内置监听器吸收该伤害包并为其补充等量电量。例如 A 消耗 3 格电对 B、C 使用“放电”，B、C 本回合都使用“充电”，且某插件使 A 的伤害 +1：B、C 各获得 `1（充电）+ 4（放电）= 5` 格电，且不承受放电伤害。
- 技能的 `phase` 是元数据中的主要结算阶段标签；引擎在准备阶段调用所有技能的 `activate`，在攻击阶段调用所有技能的 `generate_attacks`（没有攻击的技能返回空列表）。
- 伤害类型 `normal` 参与攻击对攻击；`self` 表示自伤攻击，不参与攻击对攻击，只按自伤与反转规则处理。

---

## 三、回合流程与同时结算顺序

每回合的完整流程如下：

1. **回合开始**：首次提交出招（或直接调用 `resolve_turn`）时触发 `TURN_START` 事件。插件可在此增加资源、状态或记录日志。
2. **提交出招**：玩家调用 `submit` / `submit_action`。核心解析技能 ID/名称、补全默认目标、校验目标规则、数量与资源是否足够。此时不执行技能效果。
3. **收集完成**：`resolve_turn` 确认所有存活玩家均已出招，触发 `TARGETS_RESOLVED`。
4. **资源消耗**：按玩家加入顺序统一支付所有出招的固定消耗与数量型消耗（例如 `knives`、`electricity`、`wormhole`、`black_hole`、`quasar`）。资源校验基于支付前状态。触发 `COSTS_PAID`。
5. **技能准备（activate）**：按玩家顺序执行各技能的准备效果，例如买刀、充电、拜佛、虫洞、黑洞、反转、防御，以及插件技能增加资源等。
6. **攻击生成（generate_attacks）**：按玩家顺序收集技能生成的 `Attack`。每个 `Attack` 包含来源、目标集合、各段攻击值、技能 ID、伤害类型。触发 `ATTACKS_GENERATED`。
7. **攻击修正**：触发 `ATTACKS_MODIFIED`，插件可替换/增删 `ctx.attacks` 中的攻击。
8. **攻击对攻击**：按“四、伤害与防御计算公式”逐段抵消，生成初始 `DamagePacket`；自伤攻击直接生成自伤伤害包。触发 `ATTACK_VS_ATTACK_RESOLVED`。
9. **伤害修正**：触发 `DAMAGE_MODIFIED`，插件可替换/增删 `ctx.packets` 中的伤害包（修改数值、目标、类型等）。
10. **反转**：处理自伤目标的“目标包含反转玩家”规则，以及普通伤害包指向反转玩家时的反转。触发 `REVERSAL_APPLIED`；内置监听器在此阶段移除被无条件防御的黑洞/类星体伤害包，以及命中本回合“充电”目标的放电伤害包，并记录应补充的电量。
11. **防御**：对每个最终目标汇总所有伤害包，减去其本回合防御系数（数值防御值），得到最终伤害。触发 `DEFENSE_APPLIED`。
12. **最终伤害确认**：触发 `FINAL_DAMAGE`，插件可修改 `ctx.final_damage`。
13. **扣除生命与放电充能**：对最终伤害大于 0 且存活的玩家，生命值 -1（按上述假设）；随后内置监听器为已记录的放电命中充电目标发放额外电量（放电伤害包已在反转阶段被移除，不造成伤害）。触发 `DAMAGE_APPLIED`。
14. **死亡与胜利判定**：统一把所有生命值降至 0 的玩家标记为死亡，记录死亡列表；随后检查存活玩家数，仅剩 1 人时记录胜者（`winner`）。触发 `DEATHS_RESOLVED`。
15. **回合结束**：触发 `TURN_END`，生成本回合 `TurnResult`，回合数加 1，清空待结算出招。

所有玩家使用同一份回合开始时的状态进行出招校验和资源支付；技能准备、攻击生成按玩家加入顺序确定性执行，但玩家之间不能在同一回合内“看到”对方的出招结果再改变自己的出招。

---

## 四、伤害与防御计算公式

### 4.1 攻击值、攻击段数与最终伤害

- 一个 `Attack` 有若干段：`segments = (s1, s2, ...)`，每段攻击值为正整数。
- **攻击值** = 所有段攻击值之和：`attack_value = sum(segments)`。
- **攻击段数** = `len(segments)`。
- **最终伤害** 是经过攻击对攻击抵消、反转、防御之后，实际作用于玩家的数值；最终伤害大于 0 才会触发生命值 -1。

示例：“杀”消耗 2 把刀攻击 C，生成 `segments=(2,)`：攻击值 2，段数 1。自定义技能“重击”可以生成 `segments=(3,)`：攻击值 3，段数 1；自定义技能“连击”可以生成 `segments=(1, 1)`：攻击值 2，段数 2。

### 4.2 攻击对攻击：逐段计算

对每个**有序对** `(X, Y)`（X 攻击 Y，X != Y）：

1. 取 X 对 Y 的来袭攻击段：所有 `source=X`、`damage_type != self` 且目标包含 Y 的攻击，把它们的 `segments` 展开为列表 `I(X→Y)`。
2. 取 Y 的可用攻击段：所有 `source=Y`、`damage_type != self` 的普通攻击的段，**不管 Y 原本攻击的是谁**，每个攻击的段只展开一次，得到 `O(Y)`。
3. 如果 `O(Y)` 为空：`I(X→Y)` 中每一段 `a` 都让 Y 受到 `a` 点伤害。
4. 如果 `O(Y)` 非空：对每个 `a in I(X→Y)`，每个 `b in O(Y)`：
   - 若 `a > b`：Y 受到 `a - b` 点伤害（来源为 X 的那次攻击）。
   - 若 `a <= b`：这一对比较不产生对 Y 的伤害；`b` 的超额部分不会在这个方向上伤害 X。
5. 把同一来源攻击产生的溢出段合并成一个 `DamagePacket`。

说明：

- **伤害只流向攻击的声明目标**：上述规则只让 Y 受伤；如果 Y 的攻击也声明了 X，那么方向 `Y→X` 会单独计算 Y 对 X 的伤害。
- **不会重复计算**：互相攻击时，两个方向都会计算，但只有“来袭段大于防守段”的方向会产生伤害。
- **自伤攻击不参与攻击对攻击**，也不作为任何玩家的可用攻击段。
- **多目标攻击的段数只计算一次**：例如一个 2 段攻击同时指向 B 和 C，`O(A)` 只包含这 2 段，不会变成 4 段。
- **一个来袭段可能对多个较弱防守段分别溢出**：这是“每段单独比较”的直接结果。

### 4.3 攻击对防御：以总和计算

经过攻击对攻击与反转后，对每个最终目标 T：

```
总攻击值(T) = 所有最终指向 T 的伤害包数值之和
最终伤害(T) = max(0, 总攻击值(T) - 防御值(T))
```

防御值只在本回合有效，且无论有多少个攻击来源、多少个攻击段，都先把它们加总后再减去防御值。防御值不会被消耗到单个攻击段上。

### 4.4 反转与防御的交互

结算顺序固定为：**攻击对攻击 → 伤害修正 → 反转 → 防御 → 最终伤害**。

- 如果 T 处于反转状态，指向 T 的普通伤害包会在反转阶段改指向其来源，T 不再承受这部分伤害，因此 T 自己的防御值不会抵消已反转的伤害。
- 伤害转移给来源玩家后，在防御阶段由来源玩家自己的防御值抵消。
- 如果自伤被“目标包含反转玩家”规则转移给反转玩家，则该反转玩家在防御阶段仍可用自己的防御值抵消这部分自伤（它已经改为由该玩家承受，且不会再次反转）。

### 4.5 防御系数与无条件防御

- **防御系数**：1 点防御系数 = 可防御 1 点伤害。数值防御集中记录在 `ctx.defense_pools`，结算时对每个目标先汇总所有指向它的伤害包，再减去其防御系数（见 4.3）。`拜佛` 提供 1 点、`虫洞` 提供 2 点；原有 `防御` 技能提供的 n+2 点防御值同样按此规则计算。
- **无条件防御**：按攻击技能 ID 识别，直接完全防御对应技能的攻击伤害。`拜佛` 无条件防御 1 个黑洞；`虫洞` 无条件防御所有黑洞和 1 个类星体；`黑洞` 无条件防御所有黑洞和所有类星体；`类星体` 无条件防御所有类星体。
- **结算位置**：在攻击对攻击、伤害修正与反转之后、防御系数扣除之前，内置监听器会移除被无条件防御的对应伤害包（见 `REVERSAL_APPLIED`）。被移除的伤害包不参与防御系数计算，也不造成生命损失。
- **“1 个”的计数**：按该玩家受到的一个对应技能的伤害包计数；不同来源、不同玩家的攻击分别产生伤害包。`拜佛` 的 1 个黑洞防御与 `虫洞` 的 1 个类星体防御各消耗一次对应计数。
- **攻击仍参与攻击对攻击**：即使某个黑洞/类星体伤害最终会被无条件防御，该攻击仍会先参与逐段攻击对攻击；防御阶段只移除留下的伤害包。
- **持续时间**：`拜佛`、`虫洞`、`黑洞`、`类星体` 提供的防御系数和无条件防御都只在当前回合生效。

---

## 五、反转技能的精确语义

“反转”是一个本回合生效的状态。设处于反转状态的玩家为 R，伤害来源为 X：

1. **普通伤害反转**：若某个可反转的普通伤害包原本指向 R，且 `source=X != R`，则把该伤害包改为 `source=R, target=X`，数值不变；来源玩家 X 承受同数值伤害。只有指向 R 的那部分伤害被反转，技能对其他目标的伤害不受影响。
2. **自伤目标转移**：若 X 使用自伤类技能（`damage_type == self`），其声明目标中包含 R，且 R 不是 X 自己，则原本对 X 的自伤改为对 R 的伤害。若声明目标中包含多个反转玩家，按声明目标顺序只由第一个反转玩家承受；X 不承受这份自伤。
3. **多人反转同一技能只结算一次**：若 X 的一次技能同时被多个目标反转，反射回 X 的伤害只结算一次，数值等于单个目标原本承受的那一份。例如 A 用 1 把刀对 B、C 使用“杀”，B、C 都使用“反转”，则 A 只受到 1 点伤害，B、C 均不受伤。
4. **不重复反转**：被反转产生的伤害包（`origin=reflected`）和被自伤目标转移产生的伤害包（`origin=suicide_redirect`）都标记为不可再次反转。即使来源玩家 X 自己也有反转，也不会把伤害再弹回 R。
5. **自伤不参与攻击对攻击**：自伤攻击不进入攻击段抵消池，也不会被其他玩家的普通攻击段抵消；它只按上述规则转移或在防御阶段被防御抵消。
6. **反转不消耗**：同一回合内，R 的反转可以对多个来袭伤害包分别生效，直到回合结束；但同一来源的同一次技能被多人反转时仍只结算一次。
7. **反转不跨回合保留**：使用反转的回合结束后，反转状态失效。

“反转”技能本身不产生攻击，也不产生防御值。

---

## 六、攻击对攻击、攻击对防御示例

### 示例 1：三人互杀，但所有人都不会死

初始资源：A、B、C 各有 2 把刀。

- A 消耗 2 把刀对 C 使用“杀”：`Attack(source=A, targets=(C,), segments=(2,))`
- B 消耗 2 把刀对 C 使用“杀”：`Attack(source=B, targets=(C,), segments=(2,))`
- C 消耗 2 把刀对 A 使用“杀”：`Attack(source=C, targets=(A,), segments=(2,))`

逐对计算：

- **A→C**：A 的来袭段 `[2]`，C 的可用段 `[2]`；`2 <= 2`，C 不受伤。
- **B→C**：B 的来袭段 `[2]`，C 的可用段 `[2]`；`2 <= 2`，C 不受伤。C 的“杀”虽然目标是 A，仍然作为 C 的可用段参与 B→C 的抵消。
- **C→A**：C 的来袭段 `[2]`，A 的可用段 `[2]`；`2 <= 2`，A 不受伤。
- **A→B、B→A**：没有指向对方的攻击，不产生伤害。

结果：A、B、C 全部存活。

### 示例 2：C 改为防御

初始资源：A、B 各有 2 把刀，C 有 1 格电。

- A 消耗 2 把刀对 C 使用“杀”：`segments=(2,)`，攻击值 2。
- B 消耗 2 把刀对 C 使用“杀”：`segments=(2,)`，攻击值 2。
- C 消耗 1 格电使用“防御”：防御值 `1 + 2 = 3`。

计算：

- C 没有可用攻击段，A→C 的 2 点、B→C 的 2 点都没有被攻击对攻击抵消。
- 防御阶段按总和计算：`总攻击值 = 2 + 2 = 4`，`最终伤害 = max(0, 4 - 3) = 1`。
- C 最终伤害大于 0，生命值 1 -> 0，C 死亡。

### 示例 3：多段攻击逐段计算

- 玩家 A 使用自定义技能，对 B 生成 `2段×1点` 攻击：`segments=(1, 1)`。
- 玩家 B 使用自定义技能，对 A 生成 `1段×2点` 攻击：`segments=(2,)`。

逐对计算：

- **A→B**：A 的来袭段 `[1, 1]`，B 的可用段 `[2]`。每个 `1 <= 2`，B 不受伤。
- **B→A**：B 的来袭段 `[2]`，A 的可用段 `[1, 1]`。`2 > 1` 两次，溢出 `1` 两次，所以 A 受到 `2段×1点` 伤害，总计 2 点。

结果：A 最终伤害 2，死亡；B 最终伤害 0，存活。

### 示例 4：攻击对防御按总和计算

- A 的 `[2]` 攻击 + B 的 `[2]` 攻击都指向 C。
- C 防御值 3。
- 逐段攻击对攻击后 C 没有可用攻击段，所以总攻击值为 4；`4 - 3 = 1`，C 死亡。
- 若错误地按段分别减防御（每段 `2 - 3 <= 0`），会得到 C 不受伤，这是不符合规则的。

### 示例 5：反转只改变指向你的那部分

初始资源：A 有 2 把刀；B、C 无资源。

- A 消耗 2 把刀对 B、C 使用“杀”：`Attack(source=A, targets=(B, C), segments=(2,))`。
- B 未防御。
- C 使用“反转”。

计算：

- A→B 的伤害包：`source=A, target=B, amount=2`，B 没有反转，B 受到 2 点伤害。
- A→C 的伤害包：`source=A, target=C, amount=2`；C 处于反转状态，改为 `source=C, target=A, amount=2`。
- 结果：A 受到 2 点伤害，B 受到 2 点伤害，C 不受伤；A、B 死亡，C 存活。

### 示例 6：攻击对攻击不考虑受到攻击者的目标

初始资源：B、C 各有 2 把刀；A 无资源。

- B 消耗 2 把刀对 C 使用“杀”：`segments=(2,)`。
- C 消耗 2 把刀对 A 使用“杀”：`segments=(2,)`。

计算：

- **B→C**：B 的来袭段 `[2]`，C 的可用段 `[2]`（虽然 C 的目标是 A）；`2 <= 2`，C 不受伤。
- **C→A**：C 的来袭段 `[2]`，A 没有可用攻击段；A 受到 2 点伤害，死亡。

结果：A 死亡，B、C 存活。

### 示例 7：多人反转同一技能只结算一次

初始资源：A 有 1 把刀；B、C 无资源。

- A 消耗 1 把刀对 B、C 使用“杀”：`Attack(source=A, targets=(B, C), segments=(1,))`。
- B、C 均使用“反转”。

计算：

- A→B 的伤害包（1 点）被 B 反转，改为 `source=B, target=A`，A 受到 1 点伤害。
- A→C 的伤害包（1 点）被 C 反转；但来源 A 的同一次“杀”已经结算过一次反转，因此不再对 A 重复结算，也不伤害 C。
- 结果：A 受到 1 点伤害，死亡；B、C 存活。

### 示例 8：拜佛的无条件防御与防御系数

初始资源：A 有 1 个黑洞；C 有 2 把刀；B 无资源。

- A 消耗 1 个黑洞对 B、C 使用“黑洞”：对每个目标生成 1 段、攻击值 2 的黑洞攻击。
- B 使用“拜佛”：获得 1 点防御系数，无条件防御 1 个黑洞，获得 1 个虫洞。
- C 消耗 2 把刀对 B 使用“杀”：`segments=(2,)`。

计算：

- **A→B**：B 的“无条件防御 1 个黑洞”移除了这 2 点黑洞伤害，B 不受伤。
- **A→C**：C 的可用攻击段来自“杀”的 `[2]`；A 的黑洞来袭段 `[2]` 不大于 `[2]`，C 不受伤。
- **C→B**：B 没有可用攻击段，受到的“杀”伤害包为 2 点；B 的 1 点防御系数使最终伤害为 `2 - 1 = 1`。B 生命值 1 -> 0，死亡。
- 结果：A、C 存活，B 死亡；B 获得 1 个虫洞，A 获得 1 个类星体。

### 示例 9：虫洞防御 1 个类星体

初始资源：A、C 各有 1 个类星体；B 有 1 个虫洞。

- A、C 分别对 B 使用“类星体”：每次生成 1 段、攻击值 4 的类星体攻击。
- B 使用“虫洞”：消耗 1 个虫洞，获得 2 点防御系数，无条件防御所有黑洞和 1 个类星体，获得 1 个黑洞。

计算：

- B 的“无条件防御 1 个类星体”移除了其中一个 4 点类星体伤害包。
- 剩余的类星体伤害包为 4 点，B 有 2 点防御系数，最终伤害为 `4 - 2 = 2`。B 生命值 1 -> 0，死亡。
- 结果：A、C 存活，B 死亡；B 获得 1 个黑洞。
- 若 B 受到多个黑洞攻击，则“虫洞”的无条件防御会移除所有这些黑洞伤害包。

### 示例 10：黑洞无条件防御所有类星体与黑洞

初始资源：A 有 1 个黑洞；B、C 各有 1 个类星体。

- A 消耗 1 个黑洞对 B、C 使用“黑洞”（默认所有其他存活玩家）。
- B、C 分别对 A 使用“类星体”。

计算：

- **A→B、A→C**：B、C 的类星体攻击段 `[4]` 先抵消了 A 的黑洞来袭段 `[2]`，因此 B、C 不受伤。
- **B→A、C→A**：B、C 的类星体各有 `4 - 2 = 2` 点溢出伤害包，指向 A。
- A 的“黑洞”提供“无条件防御所有类星体”（以及“无条件防御所有黑洞”），移除了这两个类星体伤害包。
- 结果：A、B、C 均不受伤；A 获得 1 个类星体。
- 此外，A 的“黑洞”还会无条件防御所有黑洞伤害包；若插件提高来袭黑洞伤害、在攻击对攻击后仍有黑洞伤害包留下，也会在此阶段被移除。

---

## 七、插件扩展指南与技能注册示例

### 7.1 插件接口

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

### 7.2 自定义技能示例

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

### 7.3 扩展“自杀版本”的伤害技能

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

### 7.4 事件监听与伤害修改示例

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
| `REVERSAL_APPLIED` | 反转处理完成；内置监听器在此移除被无条件防御的黑洞/类星体伤害包，以及命中本回合充电目标的放电伤害包 |
| `DEFENSE_APPLIED` | 防御已按总和计算，`ctx.final_damage` 已生成 |
| `FINAL_DAMAGE` | 最终伤害确认前，可修改 `ctx.final_damage` |
| `DAMAGE_APPLIED` | 生命值已按每回合 -1 规则扣除；内置放电监听器在此为被吸收的充电目标补充电量 |
| `DEATHS_RESOLVED` | 死亡标记与死亡列表已生成 |
| `TURN_END` | 回合结束，结果生成前 |

### 7.5 示例插件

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

## 八、核心模块说明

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

- 十一个初始技能类（买刀、杀、放电、自杀、充电、反转、防御、拜佛、虫洞、黑洞、类星体）；
- `install_builtin_skills(engine)`：显式把初始技能注册到引擎，并注册 `REVERSAL_APPLIED` / `DAMAGE_APPLIED` 监听器：反转后移除被无条件防御的黑洞/类星体伤害包，以及命中充电目标的放电伤害包；伤害结算后发放放电额外电量。

### `clapgame/plugins/example/`

- `__init__.py`：示例插件文件夹，导出 `plugin = ExamplePlugin()`。

### `clapgame/web/`

- `server.py`：`GameSession`（封装一局游戏并序列化为 JSON）与 `ClapGameRequestHandler` / `ClapGameHTTPServer`（纯标准库 HTTP 服务）。
- `static/index.html`：简易前端页面，无第三方依赖。
- `__main__.py`：命令行入口，支持 `--host`、`--port`、`--players`、`--knives`、`--electricity`。

---

## 九、简易前端（单人操控所有玩家）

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
4. 所有存活玩家都提交后，“结算本回合”按钮可用；点击后按核心规则同时结算，页面刷新玩家状态并在“结算记录”中展示每回合的出招、伤害、死亡、胜者与完整日志。若仅剩 1 名存活玩家，页面顶部显示“玩家 X 获胜！游戏已结束。”并禁用后续出招与结算。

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

## 十、测试运行方式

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

测试覆盖：

- 示例 1 与示例 2（攻击对攻击逐段、攻击对防御总和）；
- 多段攻击逐段计算示例（A 2段×1点 对 B 1段×2点，A 受到 2段×1点伤害）；
- 反转只改变指向你的那部分（A 对 B、C 使用 2 刀杀，C 反转）；
- 多人反转同一技能只结算一次（A 对 B、C 使用 1 刀杀，B、C 都反转，A 只受 1 点伤害）；
- 买刀、杀、放电、自杀、充电、反转、防御、拜佛、虫洞、黑洞、类星体；放电命中充电目标不造成伤害并补充等量电量、插件增伤后的示例、其他伤害照常结算；
- 防御系数与无条件防御：拜佛/虫洞的防御系数、拜佛 1 个黑洞、虫洞所有黑洞与 1 个类星体、黑洞所有黑洞与类星体、类星体所有类星体；
- 资源中文显示：`resource_summary` / `resource_overview` 使用中文名并隐藏 0，插件可注册自定义资源显示名；网页端资源查看/收起菜单；
- 反转与防御的交互、自伤目标转移、反转不重复触发；
- 死亡、同时结算、回合推进、默认目标、每人每回合一个技能、生命值每回合 -1；
- 胜利判定：仅剩 1 名存活玩家时该玩家获胜并结束游戏，无存活玩家时无胜者，前端同步显示胜者；
- 技能注册、插件文件夹注册（文件夹名/路径、`plugin` 对象或 `install(engine)` 函数、缺少 `__init__.py` 与入口校验、重复插件拒绝）、事件监听、伤害修改、资源扩展。
