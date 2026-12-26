# AGENT.md

本文件只保留项目基本信息。完整游戏规则见 [GameRule.md](GameRule.md)；开发接口与注意事项见 [README.md](README.md)。

## 项目信息

- **项目**：ClapGame，可扩展的回合制游戏核心。
- **技术栈**：Python 3.11+，仅使用标准库。
- **文档**：`GameRule.md` 为面向玩家的完整游戏规则；`README.md` 为开发接口与开发注意事项。
- **环境**：Anaconda 环境 `clapgame`；解释器 `C:\ProgramData\Anaconda3\envs\clapgame\python.exe`。
- **主要目录**：
  - `clapgame/core/`：规则引擎、数据模型、事件、技能注册表与结算逻辑
  - `clapgame/skills/basic.py`：初始技能与内置事件监听器
  - `clapgame/plugins/example/`：示例插件（文件夹插件）
  - `clapgame/web/`：标准库 HTTP 服务与前端页面
  - `clapgame/online/`：多人在线原型（TCP + JSON Lines 服务端与客户端，默认端口 11451）
  - `tests/`：`unittest` 测试

运行全部测试：

```bash
C:\ProgramData\Anaconda3\envs\clapgame\python.exe -m unittest discover -s tests -t . -v
```

开发内容以 `README.md` 为准。
