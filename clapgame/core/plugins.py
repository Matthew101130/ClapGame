"""插件协议与插件文件夹加载。

插件结构：``clapgame/plugins`` 下的**每个文件夹就是一个独立插件**，
插件根目录本身不需要（也不使用）``__init__.py``；每个插件文件夹内必须有
``__init__.py``，并在其中导出 ``plugin`` 对象（实现 Plugin 协议）或
``install(engine)`` 函数。选择窗口只读取插件说明，服务端按配置加载插件。
"""

from __future__ import annotations

import ast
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
    """内置插件目录：clapgame/plugins（只存放各个插件文件夹）。"""

    return Path(__file__).resolve().parent.parent / "plugins"


def is_plugin_folder(folder: str | Path) -> bool:
    """判断文件夹是否是插件文件夹（包含 __init__.py）。"""

    path = Path(folder)
    return path.is_dir() and (path / "__init__.py").is_file()


def discover_plugin_folders(directory: str | Path) -> list[Path]:
    """遍历目录，列出所有可启用的插件文件夹（按文件夹名排序）。

    只把包含 ``__init__.py`` 的子文件夹视为插件；插件根目录中的其他文件
    不会被当作插件使用。
    """

    root = Path(directory)
    if not root.is_dir():
        raise PluginLoadError(f"插件目录不存在: {root}")
    return sorted(
        (child for child in root.iterdir() if is_plugin_folder(child)),
        key=lambda path: path.name,
    )


def _plugin_description(plugin: Plugin, fallback: str = "（无描述）") -> str:
    description = str(getattr(plugin, "description", "") or "").strip()
    if description:
        return description
    installer = getattr(plugin, "installer", None)
    doc = str(getattr(installer, "__doc__", "") or "").strip()
    if doc:
        return doc.splitlines()[0]
    return fallback


def _preview_plugin(folder: Path) -> tuple[str, str]:
    """静态读取 plugin = Class() 的字符串属性或 install 的文档说明。"""

    tree = ast.parse((folder / "__init__.py").read_bytes())
    description = ast.get_docstring(tree) or "（无描述）"
    plugin_class = None
    for node in tree.body:
        match node:
            case ast.FunctionDef(name="install"):
                description = ast.get_docstring(node) or description
            case ast.Assign(
                targets=[ast.Name(id="plugin")], value=ast.Call(func=ast.Name(id=name))
            ):
                plugin_class = name

    fields = {}
    for node in tree.body:
        if not isinstance(node, ast.ClassDef) or node.name != plugin_class:
            continue
        for field in node.body:
            match field:
                case ast.Assign(targets=[ast.Name(id=key)], value=ast.Constant(value=str(value))):
                    fields[key] = value.strip()
    return (
        fields.get("name") or folder.name,
        fields.get("description") or description.splitlines()[0],
    )


def discover_plugins(
    directory: str | Path | None = None, *, load: bool = True
) -> list[dict[str, str]]:
    """遍历插件目录，返回所有可启用的插件信息列表。

    每个条目包含：``id``（插件文件夹名）、``name``（插件名称）、
    ``description``（插件描述）、``path``（文件夹路径）、``error``（加载错误，
    可加载时为空字符串）。该函数只扫描插件目录下的子文件夹，不读取插件
    根目录中的任何 ``__init__.py``。选择窗口传入 ``load=False``，仅解析源码。
    """

    root = Path(directory) if directory is not None else plugins_dir()
    result: list[dict[str, str]] = []
    for folder in discover_plugin_folders(root):
        plugin_id = folder.name
        try:
            if load:
                plugin = load_plugin(folder)
                name = plugin.name
                description = _plugin_description(plugin)
            else:
                name, description = _preview_plugin(folder)
            result.append(
                {
                    "id": plugin_id,
                    "name": name,
                    "description": description,
                    "path": str(folder),
                    "error": "",
                }
            )
        except Exception as exc:  # noqa: BLE001 - 单个插件失败不影响其他插件
            result.append(
                {
                    "id": plugin_id,
                    "name": plugin_id,
                    "description": f"（加载失败：{exc}）",
                    "path": str(folder),
                    "error": str(exc),
                }
            )
    return result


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


def _load_folder_by_path(folder: Path, name: str) -> ModuleType:
    """通过文件路径直接加载插件文件夹的 ``__init__.py``（不导入插件根包）。"""

    # 内置插件保留 ``clapgame.plugins.<folder>`` 的模块名，以支持相对导入；
    # 外部插件使用独立的合成模块名。
    resolved = folder.resolve()
    try:
        resolved.relative_to(plugins_dir().resolve())
        module_name = f"clapgame.plugins.{folder.name}"
    except ValueError:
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
    previous_dont_write = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        sys.modules.pop(module_name, None)
        raise PluginLoadError(f"加载插件 {name} 失败: {exc}") from exc
    finally:
        sys.dont_write_bytecode = previous_dont_write
    return module


def load_plugin(target: str | Path) -> Plugin:
    """加载插件并返回插件对象。

    ``target`` 支持：
    - 插件目录下的插件文件夹名（如 ``"example"``）；
    - 插件文件夹路径（``str`` 或 ``Path``）；
    - 点分模块名（兼容旧用法）。
    """

    if isinstance(target, Path):
        folder = target
    else:
        candidate = Path(target)
        if candidate.exists():
            folder = candidate
        elif (plugins_dir() / str(target)).is_dir():
            folder = plugins_dir() / str(target)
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

    module = _load_folder_by_path(folder, folder.name)
    return _plugin_from_module(module, folder.name)
