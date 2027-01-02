"""在 Windows 的当前 Python 环境（如 Conda 环境）中安装 PyInstaller 并打包 exe。

用法（在项目根目录、已激活目标环境后执行）::

    python build_exe.py
    python build_exe.py --skip-install

产物：``dist/ClapGame/ClapGame.exe``、同目录下的 ``ClapGame.exe.config`` 与
``_internal`` 文件夹（必须放在一起整体分发）。采用 PyInstaller 的 onedir（文件夹）模式，
启动时不再需要向系统临时目录解压，可避免 onefile 模式在部分机器上报
“Could not create temporary directory” 的问题。

同一个程序既是服务端也是客户端：无参数启动显示角色选择窗口，也支持
``ClapGame.exe server ...`` / ``ClapGame.exe client ...``。

PyInstaller 不支持跨平台交叉编译，生成 Windows exe 必须在 Windows 上运行本脚本。
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
APP_NAME = "ClapGame"
DIST_APP_DIR = PROJECT_ROOT / "dist" / APP_NAME

# pythonnet 通过 .NET Framework 的 Assembly.LoadFrom 加载 Python.Runtime.dll。
# 打包后的 exe 没有宿主配置，CLR 会以 0x80131515 拒绝加载该程序集
# （Failed to resolve Python.Runtime.Loader.Initialize），导致 WebView 窗口无法创建。
# CLR 只读取与 exe 同名的 .config，因此打包后需要在 exe 旁写入此文件。
APP_CONFIG_CONTENT = """<?xml version="1.0" encoding="utf-8"?>
<configuration>
  <runtime>
    <loadFromRemoteSources enabled="true" />
  </runtime>
</configuration>
"""


def write_app_config() -> Path:
    path = DIST_APP_DIR / f"{APP_NAME}.exe.config"
    path.write_text(APP_CONFIG_CONTENT, encoding="utf-8")
    return path


def run(command: list[str]) -> None:
    print("+", " ".join(str(part) for part in command), flush=True)
    env = os.environ.copy()
    # 直接调用 Conda 解释器时环境可能未激活。让 PyInstaller 找到该环境的 Tk 及其依赖。
    dll_dir = Path(sys.prefix) / "Library" / "bin"
    if dll_dir.is_dir():
        env["PATH"] = str(dll_dir) + os.pathsep + env.get("PATH", "")
    subprocess.check_call(command, cwd=str(PROJECT_ROOT), env=env)


def ensure_pyinstaller() -> None:
    try:
        import PyInstaller  # noqa: F401

        print(f"PyInstaller 已安装：{getattr(PyInstaller, '__version__', '未知版本')}")
    except ImportError:
        print("未检测到 PyInstaller，正在为当前 Python 环境安装……", flush=True)
        run([sys.executable, "-m", "pip", "install", "--upgrade", "pyinstaller"])
        import PyInstaller  # noqa: F401

        print(f"PyInstaller 安装完成：{getattr(PyInstaller, '__version__', '未知版本')}")


def build_command() -> list[str]:
    separator = os.pathsep
    static_source = PROJECT_ROOT / "clapgame" / "online" / "static"
    plugins_source = PROJECT_ROOT / "clapgame" / "plugins"
    build_dir = PROJECT_ROOT / "build"
    build_dir.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name",
        APP_NAME,
        "--paths",
        str(PROJECT_ROOT),
        "--specpath",
        str(build_dir),
        "--add-data",
        f"{static_source}{separator}clapgame/online/static",
        "--add-data",
        f"{plugins_source}{separator}clapgame/plugins",
        "--collect-submodules",
        "clapgame",
        "--collect-all",
        "webview",
        "--collect-all",
        "pythonnet",
        "--collect-all",
        "clr_loader",
        "--hidden-import",
        "clr",
        "--hidden-import",
        "webview.platforms.winforms",
        "--hidden-import",
        "tkinter",
        "--hidden-import",
        "tkinter.ttk",
        "--hidden-import",
        "tkinter.scrolledtext",
        "--hidden-import",
        "tkinter.messagebox",
        "--hidden-import",
        "tkinter.filedialog",
        "--hidden-import",
        "tkinter.simpledialog",
        str(PROJECT_ROOT / "clapgame" / "online" / "app.py"),
    ]
    return command


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="打包 ClapGame 统一服务端/客户端 exe")
    parser.add_argument("--skip-install", action="store_true", help="跳过 PyInstaller 安装检查")
    args = parser.parse_args(argv)

    if platform.system() != "Windows":
        print(
            "[错误] PyInstaller 不支持跨平台生成 Windows exe，请在 Windows 环境中运行本脚本。",
            file=sys.stderr,
        )
        return 1
    print(f"当前 Python：{sys.executable}（{platform.python_version()}）")

    if not args.skip_install:
        ensure_pyinstaller()
    else:
        try:
            import PyInstaller  # noqa: F401
        except ImportError:
            print("[错误] 未安装 PyInstaller，无法使用 --skip-install。", file=sys.stderr)
            return 1

    # 清理旧的 onefile 单文件产物，避免与新的 onedir 文件夹模式混淆。
    old_onefile = PROJECT_ROOT / "dist" / f"{APP_NAME}.exe"
    if old_onefile.is_file():
        try:
            old_onefile.unlink()
        except OSError:
            pass
    if DIST_APP_DIR.exists():
        shutil.rmtree(DIST_APP_DIR, ignore_errors=True)

    run(build_command())
    if (DIST_APP_DIR / f"{APP_NAME}.exe").is_file():
        write_app_config()

    exe_path = DIST_APP_DIR / f"{APP_NAME}.exe"
    config_path = DIST_APP_DIR / f"{APP_NAME}.exe.config"
    print("\n打包完成：")
    status = "存在" if exe_path.is_file() else "未生成"
    print(f"  {exe_path}（{status}）")
    print(f"  {config_path}（{'存在' if config_path.is_file() else '未生成'}）")
    print("请整体分发 dist\\ClapGame 文件夹（包含 ClapGame.exe、ClapGame.exe.config 与 _internal 目录）。")
    print("运行示例：")
    print(r"  dist\ClapGame\ClapGame.exe")
    print(r"  dist\ClapGame\ClapGame.exe server --players 2 --knives 1 --plugin example")
    print(r"  dist\ClapGame\ClapGame.exe client --name Alice --server-port 11451")
    return 0 if exe_path.is_file() else 1


if __name__ == "__main__":
    raise SystemExit(main())
