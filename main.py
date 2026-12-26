"""PyInstaller 打包入口：统一桌面程序（服务端 + 客户端）。

源码运行等价于 ``python -m clapgame.online.app``。
"""

from clapgame.online.app import main

if __name__ == "__main__":
    raise SystemExit(main())
