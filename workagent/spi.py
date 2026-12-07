"""Versioned interface for trusted, out-of-tree plugins."""

from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, Protocol

API_VERSION = 1
type Document = dict[str, Any]


class Risk(IntEnum):
    READ = 0
    WRITE = 1
    DESTRUCTIVE = 2


class OperationError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Result:
    data: Any = None
    message: str = ""
    code: str = "ok"

    @property
    def ok(self) -> bool:
        return self.code == "ok"


class Connector(Protocol):
    async def health(self) -> Result: ...
    async def close(self) -> None: ...


class ToolContext(Protocol):
    def connector(self, name: str) -> Connector: ...
    def credential(self, reference: str, *, target: str) -> str: ...


type Handler = Callable[[Document, ToolContext], Awaitable[Result]]
type Policy = Callable[[Document], Risk]


@dataclass(frozen=True)
class Tool:
    id: str
    title: str
    schema: Document
    handler: Handler
    risk: Risk = Risk.READ
    actor: str = ""
    editable_fields: tuple[str, ...] = ()
    policy: Policy | None = None
    timeout: float = 15


@dataclass(frozen=True)
class Command:
    id: str
    title: str
    tool_id: str
    args: Document = field(default_factory=dict)


@dataclass(frozen=True)
class Widget:
    id: str
    renderer: str
    title: str
    columns: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class View:
    id: str
    title: str
    query_tool_id: str
    widget: Widget
    filters: Document
    defaults: Document = field(default_factory=dict)


@dataclass(frozen=True)
class Call:
    tool_id: str
    args: Document = field(default_factory=dict)


@dataclass(frozen=True)
class Scenario:
    prompt: str
    steps: tuple[Call, ...]


class Registration(Protocol):
    @property
    def config(self) -> Mapping[str, Any]: ...
    def tool(self, definition: Tool) -> None: ...
    def command(self, definition: Command) -> None: ...
    def view(self, definition: View) -> None: ...
    def connector(self, name: str, factory: Callable[[], Connector]) -> None: ...
    def scenario(self, definition: Scenario) -> None: ...


class Extension(Protocol):
    def setup(self, ctx: Registration) -> None: ...


@dataclass(frozen=True)
class EngineRequest:
    run_id: str
    session_id: str
    prompt: str
    catalog: Document
    scenarios: tuple[Scenario, ...] = ()


@dataclass(frozen=True)
class Text:
    text: str


@dataclass(frozen=True)
class ToolCall:
    id: str
    call: Call


class EngineAdapter(Protocol):
    def send(self, request: EngineRequest) -> AsyncIterator[Text | ToolCall]: ...
    async def submit_tool_result(self, run_id: str, tool_call_id: str, result: Result) -> None: ...
    async def abort(self, run_id: str) -> None: ...
