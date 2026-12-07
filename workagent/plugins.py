"""Discover manifests and publish only fully validated plugin contributions."""

from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import MappingProxyType, ModuleType
from typing import Any
import json
import re
import sys
import tomllib

from .schema import EMPTY_SCHEMA, check_schema, validate
from .spi import API_VERSION, Command, Connector, Document, Risk, Scenario, Tool, View

ID = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+")


@dataclass(frozen=True)
class Diagnostic:
    id: str
    status: str
    detail: str = ""


class Contributions:
    def __init__(self, plugin_id: str, config: Document):
        self.id = plugin_id
        self._config = MappingProxyType(config)
        self.tools: dict[str, Tool] = {}
        self.commands: dict[str, Command] = {}
        self.views: dict[str, View] = {}
        self.connectors: dict[str, Callable[[], Connector]] = {}
        self.scenarios: dict[str, Scenario] = {}
        self.published = False

    @property
    def config(self) -> Mapping[str, Any]:
        return self._config

    def _add(self, registry: dict, key: str, definition: object) -> None:
        if self.published:
            raise ValueError("Registration is closed")
        if key in registry:
            raise ValueError(f"Duplicate contribution {key}")
        registry[key] = definition

    def _own(self, name: str) -> None:
        if not ID.fullmatch(name) or not name.startswith(self.id + "."):
            raise ValueError(f"Contribution ID must start with {self.id}.")

    def tool(self, definition: Tool) -> None:
        self._own(definition.id)
        check_schema(definition.schema)
        if not isinstance(definition.risk, Risk) or not 0 < definition.timeout <= 300:
            raise ValueError("Invalid tool risk or timeout")
        if set(definition.editable_fields) - definition.schema.get("properties", {}).keys():
            raise ValueError("Approval edit fields must be declared in the tool schema")
        if definition.risk > Risk.READ and not definition.actor:
            raise ValueError("Write tools must declare their execution identity")
        self._add(self.tools, definition.id, definition)

    def command(self, definition: Command) -> None:
        self._own(definition.id)
        self._add(self.commands, definition.id, definition)

    def view(self, definition: View) -> None:
        self._own(definition.id)
        self._own(definition.widget.id)
        check_schema(definition.filters)
        validate(definition.filters, definition.defaults)
        if definition.widget.renderer != "table" or not definition.widget.columns:
            raise ValueError("A view requires the built-in table renderer and columns")
        self._add(self.views, definition.id, definition)

    def connector(self, name: str, factory: Callable[[], Connector]) -> None:
        self._own(name)
        self._add(self.connectors, name, factory)

    def scenario(self, definition: Scenario) -> None:
        if not definition.prompt.strip() or not definition.steps:
            raise ValueError("The scenario needs a prompt and steps")
        self._add(self.scenarios, definition.prompt, definition)

    def validate_references(self, tools: Mapping[str, Tool]) -> None:
        for view in self.views.values():
            query = tools[view.query_tool_id]
            if query.risk is not Risk.READ or query.policy is not None or query.schema != view.filters:
                raise ValueError("View query requires the same read-only argument schema")
        for command in self.commands.values():
            validate(tools[command.tool_id].schema, command.args)
        for scenario in self.scenarios.values():
            for step in scenario.steps:
                validate(tools[step.tool_id].schema, step.args)


class Registry:
    def __init__(self, builtins: tuple[Tool, ...] = ()):
        self.tools = {tool.id: tool for tool in builtins}
        self.views: dict[str, View] = {}
        self.commands: dict[str, Command] = {}
        self.scenarios: dict[str, Scenario] = {}
        self.owners: dict[str, Contributions] = {}
        self.settings: dict[str, Document] = {}
        self.diagnostics: list[Diagnostic] = []

    def publish(self, staged: Contributions, settings: Document) -> None:
        for name in ("tools", "views", "commands", "scenarios"):
            if getattr(self, name).keys() & getattr(staged, name).keys():
                raise ValueError(f"Duplicate {name}")
        staged.validate_references(self.tools | staged.tools)
        for name in ("tools", "views", "commands", "scenarios"):
            getattr(self, name).update(getattr(staged, name))
        self.owners.update(dict.fromkeys(staged.tools, staged))
        self.settings[staged.id] = settings
        staged.published = True


def _config(path: Path) -> Document:
    return tomllib.loads(path.read_text("utf-8")) if path.is_file() else {}


def _register(manifest: Path, metadata: Document, home: Path, registry: Registry) -> None:
    plugin_id = metadata["plugin"]["id"]
    options = metadata.get("config", {})
    schema_file = options.get("schema")
    if schema_file:
        path = (manifest.parent / schema_file).resolve()
        if not path.is_relative_to(manifest.parent):
            raise ValueError("Configuration schema must be inside the plugin")
        schema = json.loads(path.read_text("utf-8"))
    else:
        schema = EMPTY_SCHEMA
    check_schema(schema)

    config = {n: spec["default"] for n, spec in schema.get("properties", {}).items() if "default" in spec}
    config.update(options.get("defaults", {}))
    config.update(_config(home / "config.toml").get("plugins", {}).get(plugin_id, {}))
    validate(schema, config)

    visible = options.get("visible", [])
    if not isinstance(visible, list) or set(visible) - schema.get("properties", {}).keys():
        raise ValueError("Visible settings must be declared in the schema")
    settings = {
        "title": metadata["plugin"].get("name", plugin_id),
        "fields": {key: schema["properties"][key] for key in visible},
        "values": {key: config[key] for key in visible if key in config},
    }
    module_name, symbol = metadata["entry"]["python"].split(":", 1)
    if not all(part.isidentifier() for part in module_name.split(".")) or not symbol.isidentifier():
        raise ValueError("Invalid Python entry point")
    alias = "_workagent_plugin_" + sha256(str(manifest).encode()).hexdigest()[:16]
    package = ModuleType(alias)
    package.__path__ = [str(manifest.parent)]
    sys.modules[alias] = package
    try:
        module = import_module(f"{alias}.{module_name}")
        if not Path(module.__file__).resolve().is_relative_to(manifest.parent):
            raise ValueError("Python entry point must be inside the plugin")
        staged = Contributions(plugin_id, config)
        entry = getattr(module, symbol)
        if isinstance(entry, type):
            entry = entry().setup
        entry(staged)
        registry.publish(staged, settings)
    except Exception:
        for name in tuple(sys.modules):
            if name == alias or name.startswith(f"{alias}."):
                sys.modules.pop(name, None)
        raise


def load_plugins(roots: list[Path], home: Path, builtins: tuple[Tool, ...] = ()) -> Registry:
    registry = Registry(builtins)
    manifests = sorted({path.resolve() for root in roots for path in root.glob("*/plugin.toml")})
    entries: list[tuple[str, Path, Document]] = []
    for path in manifests:
        try:
            metadata = _config(path)
            plugin_id = metadata["plugin"]["id"]
            if not ID.fullmatch(plugin_id) or plugin_id.startswith(("ui.", "workagent.")):
                raise ValueError("Invalid or reserved plugin ID")
            entries.append((plugin_id, path, metadata))
        except (OSError, KeyError, TypeError, ValueError) as exc:
            registry.diagnostics.append(Diagnostic(path.parent.name, "invalid", type(exc).__name__))

    counts = Counter(plugin_id for plugin_id, _, _ in entries)
    by_id = {plugin_id: (path, data) for plugin_id, path, data in entries}
    status: dict[str, str] = {}

    def load(plugin_id: str, trail: frozenset[str] = frozenset()) -> bool:
        if plugin_id not in by_id or plugin_id in trail:
            return False
        if plugin_id in status:
            return status[plugin_id] == "ready"
        path, data = by_id[plugin_id]
        plugin = data["plugin"]
        detail = ""
        try:
            requires = plugin.get("requires", [])
            if counts[plugin_id] > 1:
                state, detail = "conflict", "Duplicate plugin ID"
            elif type(plugin.get("api_version")) is not int or plugin["api_version"] != API_VERSION:
                state, detail = "incompatible", f"Expected SPI {API_VERSION}"
            elif not plugin.get("enabled", True):
                state = "disabled"
            elif not isinstance(requires, list) or not all(isinstance(item, str) for item in requires):
                state, detail = "invalid", "requires must list plugin IDs"
            elif not all(load(item, trail | {plugin_id}) for item in requires):
                state, detail = "blocked", "Missing, unavailable or cyclic dependency"
            else:
                _register(path, data, home, registry)
                state = "ready"
        except Exception as exc:
            state, detail = "failed", type(exc).__name__
        status[plugin_id] = state
        registry.diagnostics.append(Diagnostic(plugin_id, state, detail))
        return state == "ready"

    for plugin_id in by_id:
        load(plugin_id)
    return registry
