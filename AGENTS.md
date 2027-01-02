# AGENTS.md

默认对局的完整规则见 [GameRule.md](GameRule.md)，开发接口与注意事项见 [README.md](README.md)。

## 项目信息

* **项目**：ClapGame，可扩展的回合制游戏核心。
* **技术栈**：Python 3.11+，仅使用标准库。
* **玩家文档** `GameRule.md` 说明基础规则和初始技能。**开发文档** `README.md` 说明核心接口、通用扩展方式和开发注意事项。
* **环境**：Anaconda 环境 `clapgame`；解释器 `C:\\ProgramData\\Anaconda3\\envs\\clapgame\\python.exe`。
* **主要目录**：

  * `clapgame/core/`：规则引擎、数据模型、事件、技能注册表与结算逻辑
  * `clapgame/skills/basic.py`：初始技能与内置事件监听器
  * `clapgame/plugins/` 下每个插件单独存放，专属规则与接口见各自目录的 `README.md`。
  * `clapgame/web/`：标准库 HTTP 服务与前端页面
  * `clapgame/online/`：多人在线原型（TCP + JSON Lines 服务端与客户端，默认端口 11451）
  * `tests/`：`unittest` 测试

运行全部测试：

```bash
C:\\ProgramData\\Anaconda3\\envs\\clapgame\\python.exe -m unittest discover -s tests -t . -v
```

开发内容以 `README.md` 为准。过程中有争议的随时问我。
