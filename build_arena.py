"""使用与正式版相同的打包依赖，在独立目录生成水墨牌桌预览版。"""

import subprocess

from build_exe import APP_CONFIG_CONTENT, PROJECT_ROOT, build_command


def main() -> None:
    name = "ClapGameArena"
    destination = PROJECT_ROOT / "dist" / name
    command = build_command()
    command[command.index("--name") + 1] = name
    command[-1] = str(PROJECT_ROOT / "clapgame" / "online" / "arena.py")
    subprocess.run(command, cwd=PROJECT_ROOT, check=True)
    (destination / f"{name}.exe.config").write_text(APP_CONFIG_CONTENT, encoding="utf-8")
    (destination / "本地试玩.cmd").write_text(
        f'@echo off\nstart "" "%~dp0{name}.exe" --practice\n', encoding="ascii"
    )
    print(destination / f"{name}.exe")


if __name__ == "__main__":
    main()
