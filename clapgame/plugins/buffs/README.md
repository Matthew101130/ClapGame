# 角色技能插件（buffs）

## 玩家指南

启用后，你会在第 1 回合前选择一名角色。你仍然可以使用全部初始技能，还能获得所选角色的专属技能。

想先看有哪些角色，可以打开[基础角色包的玩家指南](packs/base/introduction.md)。出招、伤害和胜负判定见[游戏规则](../../../GameRule.md)。

### 如何开启角色技能

- **单机网页**　在“新游戏设置”中勾选“启用角色技能（buff）”，再点击“开始新游戏”。
- **联机开房**　在服务端窗口点击“选择插件”，勾选“buffs”右侧的“启用”，点击“确定”后再启动服务端。
- **加入联机对局**　由开房者决定是否启用。你只需连接并点击“准备”。全员准备后，已开启角色技能的对局会进入选角界面。

### 如何选角

1. 查看本局随机排出的选择顺序。单机时，依次为标有“选择中”的玩家选角。联机时，轮到你再选。
2. 按角色包、阵营或技能标签筛选角色。点击“重置”可以清除筛选条件。联机网页还支持关键词搜索，可用 ↑↓ 和 Enter 选中角色。
3. 查看称号、属性和技能效果，选定后点击“确认选择”。每个角色每局只能被一名玩家选中。
4. 如果角色已被选完，后续玩家会自动跳过选角，仍可用初始技能参战。选角结束后，角色的开局效果生效，随后进入第 1 回合。

### 什么时候发动技能

| 技能类型 | 你需要做什么 | 占用本回合的出招机会 |
|---|---|---|
| 被动技能 | 满足条件时自动生效 | 否 |
| 主动出招 | 在技能列表中选择并提交 | 是 |
| 回合外技能 | 结算中在牌桌下方的小字提示旁选择目标，点击“确认发动”或“放弃” | 否 |

回答询问的默认时限为 **15 秒**。超时或退出视为放弃。其他玩家只会看到“等待玩家名进行操作……”和倒计时。发动后，结算动画会在目标席位上显示技能名。

---

## 开发指南

### 启动联机服务

在项目根目录执行以下命令，创建带角色技能的两人联机对局。

```bash
python -m clapgame.online.server --players 2 --plugin buffs
```

### 接入引擎

[插件入口](__init__.py) 导出 `plugin = BuffPlugin()`。安装时加载角色包，注册事件监听器，并将管理器挂到 `engine.buff_manager`。单机网页和联机服务会启动选择流程。直接使用引擎时，需在开始第 1 回合前调用 `start_selection`。

```python
from clapgame import GameEngine
from clapgame.skills.basic import install_builtin_skills

engine = GameEngine(players=["A", "B"])
install_builtin_skills(engine)
engine.register_plugin("buffs")
manager = engine.buff_manager
manager.start_selection(list(engine.players))
while manager.selection_active:
    manager.choose(manager.current_player, manager.available_buff_ids()[0])
```

示例让每名玩家选第一个可用角色。自定义客户端可从 `manager.view()` 读取选择进度和候选项，并将处理结算询问的回调 `provider(question, timeout)` 赋给 `manager.question_provider`。返回 `{"use": True, "target": "B"}` 表示发动并指定 B，返回 `{"use": False}` 表示放弃，返回 `None` 表示超时。

### 角色包结构

```
clapgame/plugins/buffs/
├── __init__.py          # plugin = BuffPlugin()
├── api.py               # BuffDefinition / BuffSkillDefinition / BuffPackAPI / NumberModifier
├── manager.py           # 包加载、选择流程、数值修改、结算钩子、主动/触发技能注册
└── packs/
    └── <包名>/
        ├── <包名>.json       # 包清单
        ├── introduction.md  # 面向玩家的角色与技能介绍
        └── <角色文件名>.py   # 每个角色一个模块
```

每个角色包的 `packs/<包名>/introduction.md` 只面向玩家。请用游戏中的名称说明角色、技能效果、发动条件和结算示例。代码、接口和事件优先级等开发细节留在对应模块中。加载器只读取清单列出的角色模块，`introduction.md` 无需加入清单。

管理器按目录名顺序扫描 `packs/`，跳过没有同名清单的子目录。每个包的 `<包名>.json` 必须是非空的 JSON 字符串数组，按加载顺序列出不相重复的角色模块名，不含 `.py` 后缀。模块名须匹配 `[A-Za-z_][A-Za-z0-9_]*`。

每个角色模块导出 `buff`（`BuffDefinition` 实例）与 `register(api)` 函数。管理器先校验整个包，再按清单顺序注册每个角色并调用其 `register(api)`。清单错误、所列文件缺失或接口不合法会抛出 `ValueError`。

一个 buff 包含角色名（`character`）、称号（`title`）、自定义属性（`attributes`）和技能列表（`skills`）。`BuffSkillDefinition` 的字段包括 `skill_id`、`name`、`tag`（可选的显示标签，默认为空）、`description`、`kind`（`passive` / `active` / `triggered`）、`action_usable`、`trigger`。文本中的可变数值通过 `{键名}` 占位符引用 `numbers`，显示时会替换为经过所有修改器后的有效值。

### 角色包 API 与结算

[BuffPackAPI](api.py) 为 `register(api)` 提供下列接口。

- `add_buff` / `add_buffs` 注册额外的 `BuffDefinition`（每个 buff 文件导出的 `buff` 已由管理器自动注册）。
- `modify_number(target_buff_id, key, delta=0, *, source_buff_id=None, description="")` 调整指定角色的数值。`delta` 可为整数或回调 `(manager, buff_id, key) -> int`。指定 `source_buff_id` 后，仅在有人选中该来源角色时生效。结果下限为 0。
- `on_buff_selected(buff_id, handler)` 所有玩家选择完毕、应用初始效果时调用。
- `on_buff_event(buff_id, phase, handler, priority=0)` / `on_event(phase, handler, priority=0)` 监听结算事件。
- `on_active_skill(buff_id, skill_id, handler)` 普通出招阶段可提交的主动技能回调。
- `on_before_damage(buff_id, handler)` 自动“即将受到伤害”效果，在 `FINAL_DAMAGE` 阶段（防御抵扣后的最终伤害已确定、尚未扣除）对最终伤害大于 0 的角色自动调用。
- `on_triggered_skill(buff_id, skill_id, handler, *, available=None)` 注册回合外主动技能。`available` 可限制发动条件，玩家同意后才会调用 `handler`。

所有玩家选完后，管理器依次为每名玩家注册所选角色的 `kind="active"` 技能并应用开局效果。技能 ID 采用 `buff:<buff_id>:<skill_id>`。`action_usable=False` 的技能不能在普通出招阶段提交。

在 `BEFORE_ATTACK_VS_ATTACK` 阶段，`BuffManager` 以优先级 **200** 在无条件防御与放电吸收之后调用 `clapgame.skills.basic.preview_damaging_attacks(ctx, player_id)`。预演复用合并、抵消、反转、弹反和防御逻辑，包含自伤、穿盾和反弹伤害。预演时独立记录日志与弹反判定，不重复分发插件事件。

当预演结果仍有伤害、存在可选目标且满足发动条件时，`BuffManager.ask` 询问玩家，默认限时 15 秒。超时或放弃时跳过技能。发动时，处理器可从 `ctx.metadata["buffs"]["damaging_attacks"][player_id]` 读取会造成伤害的 `DamagePart` 集合。

### 单机网页接口

`POST /api/new` 的布尔参数 `use_buffs_plugin` 默认为 `false`。启用后，`GET /api/state` 返回 `players[].buff` 和顶层 `buff`。选择期间 `buff.active` 为真，`can_resolve` 为假，提交出招和结算都会被拒绝。

| 方法与路径 | 说明 |
|---|---|
| `POST /api/buff_choose` | 选择 buff，参数 `player_id`、`buff_id`（仅 buff 选择阶段、轮到的玩家可调用） |
| `POST /api/buff_answer` | 回答回合外 buff 询问，参数 `question_id`、`use`（布尔值）、`target`（需要目标时为目标玩家 ID） |

结算等待回答时，页面继续轮询状态，从 `buff.question.remaining` 读取剩余秒数。使用另一请求提交回答即可继续结算。换局会中止旧局的询问，旧结算请求返回 HTTP 409。

### 联机消息

第 0 回合的 `game_start` 带有 `state.buff`。选择期间服务端广播 `buff_update`，全部选完才广播 `turn_start`。`state.players[].buff` 是玩家的角色视图。`state.buff` 提供 `active`、`order`、`current_player`、`options`、`assignments`、`players`、`packs` 和 `timeout` 等字段。

客户端向服务端发送以下消息。

| type | 字段 | 说明 |
|---|---|---|
| `buff_choose` | `buff_id` | buff 选择阶段由当前轮到的玩家选择 buff |
| `buff_answer` | `question_id`、`use`（布尔值）、`target`（可选玩家 ID） | 回答属于自己的 buff 询问。`use=true` 且需要目标时必须提供合法目标 |

服务端向所有客户端广播以下消息。询问期间只有被询问的玩家能回答，其他玩家等待结果。

| type | 说明 |
|---|---|
| `buff_update` | buff 选择更新，`state`（含 `buff.order`、`current_player`、`options`、`assignments` 等）、`selection_active`、`message` |
| `buff_question` | 回合外 buff 询问，`question`（含 `id`、`player_id`、`skill_name`、`description`、`targets`、`requires_target`）、`timeout`、`expires_at` |
| `buff_question_result` | 询问结束，`question_id`、`player_id`、`use`、`target` |

选择阶段出招返回 `INVALID_STATE`，重复选择、未知角色或顺序不符返回 `INVALID_ACTION`。当前没有询问时返回 `NO_BUFF_QUESTION`，回答别人的询问时返回 `INVALID_BUFF_ANSWER`。这些错误均不会断开连接。

### 验证

在项目根目录运行 `python -m unittest tests.test_buffs -v`，覆盖角色包加载、选择顺序、角色去重、人数超过角色数、数值修改、技能结算、超时，以及单机网页和联机的选择与询问流程。
