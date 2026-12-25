"""插件协议与插件文件夹加载。

每个插件是一个文件夹：文件夹内必须有 ``__init__.py``，并在其中导出
``plugin`` 对象（实现 Plugin 协议）或 ``install(engine)`` 函数。
"""

from __future__ import annotations

import importlib
import importlib.util
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Callable, Protocol

from .errors import PluginLoadError

if TYPE_CHECKING:
    from .engine import GameEngine


class Plugin(Protocol):
    """插件协议：提供 name 与 install(engine)。"""

    name: str

    def install(self, engine: "GameEngine") -> None:
        ...


@dataclass(frozen=True)
class FunctionPlugin:
    """把插件文件夹导出的 install(engine) 函数包装成插件对象。"""

    name: str
    installer: Callable[["GameEngine"], None]

    def install(self, engine: "GameEngine") -> None:
        self.installer(engine)


def plugins_dir() -> Path:
    """内置插件目录：clapgame/plugins。"""

    return Path(__file__).resolve().parent.parent / "plugins"


def is_plugin_folder(folder: str | Path) -> bool:
    """判断文件夹是否是插件文件夹（包含 __init__.py）。"""

    path = Path(folder)
    return path.is_dir() and (path / "__init__.py").is_file()


def discover_plugin_folders(directory: str | Path) -> list[Path]:
    """列出目录下所有插件文件夹，按文件夹名排序。"""

    root = Path(directory)
    if not root.is_dir():
        raise PluginLoadError(f"插件目录不存在: {root}")
    return sorted(
        (child for child in root.iterdir() if is_plugin_folder(child)),
        key=lambda path: path.name,
    )


def _plugin_from_module(module: ModuleType, name: str) -> Plugin:
    plugin = getattr(module, "plugin", None)
    if plugin is not None:
        if not callable(getattr(plugin, "install", None)):
            raise PluginLoadError(
                f"插件 {name} 的 plugin 对象必须提供 install(engine) 方法"
            )
        if not isinstance(getattr(plugin, "name", None), str) or not plugin.name:
            raise PluginLoadError(f"插件 {name} 的 plugin 对象必须提供非空的 name")
        return plugin
    installer = getattr(module, "install", None)
    if callable(installer):
        return FunctionPlugin(name=name, installer=installer)
    raise PluginLoadError(
        f"插件 {name} 的 __init__.py 必须导出 plugin 对象或 install(engine) 函数"
    )


def _load_builtin_package(folder: Path, name: str) -> ModuleType:
    module_name = f"clapgame.plugins.{folder.name}"
    try:
        return importlib.import_module(module_name)
    except Exception as exc:
        raise PluginLoadError(f"加载插件 {name} 失败: {exc}") from exc


def _load_folder_by_path(folder: Path, name: str) -> ModuleType:
    module_name = f"_clapgame_plugin_{name}"
    spec = importlib.util.spec_from_file_location(
        module_name,
        folder / "__init__.py",
        submodule_search_locations=[str(folder)],
    )
    if spec is None or spec.loader is None:
        raise PluginLoadError(f"无法加载插件文件夹: {folder}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        sys.modules.pop(module_name, None)
        raise PluginLoadError(f"加载插件 {name} 失败: {exc}") from exc
    return module


def load_plugin(target: str | Path) -> Plugin:
    """加载插件并返回插件对象。

    ``target`` 支持：
    - ``clapgame/plugins`` 下的插件文件夹名（如 ``"example"``）；
    - 插件文件夹路径（``str`` 或 ``Path``）；
    - 点分模块名。
    """

    if isinstance(target, Path):
        folder = target
    else:
        candidate = Path(target)
        if candidate.exists():
            folder = candidate
        elif (plugins_dir() / target).is_dir():
            folder = plugins_dir() / target
        else:
            try:
                module = importlib.import_module(target)
            except ImportError as exc:
                raise PluginLoadError(f"找不到插件: {target}") from exc
            return _plugin_from_module(module, target.rsplit(".", 1)[-1])

    if not folder.is_dir():
        raise PluginLoadError(f"插件路径不是文件夹: {folder}")
    if not (folder / "__init__.py").is_file():
        raise PluginLoadError(f"插件文件夹缺少 __init__.py: {folder}")

    resolved = folder.resolve()
    try:
        resolved.relative_to(plugins_dir().resolve())
    except ValueError:
        module = _load_folder_by_path(resolved, folder.name)
    else:
        module = _load_builtin_package(resolved, folder.name)
    return _plugin_from_module(module, folder.name)
