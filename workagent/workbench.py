"""Workspaces own UI state; humans and engines use the same operations."""

import asyncio
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from . import __version__
from .execution import Executor, ResolveCredential, evaluate, missing_credential
from .mock import MockEngine
from .plugins import load_plugins
from .schema import EMPTY_SCHEMA, validate
from .spi import API_VERSION, Document, EngineAdapter, EngineRequest, OperationError, Result, Risk, Text, Tool
from .store import Store

CURRENT: ContextVar["Workspace"] = ContextVar("workspace")


def arg_schema(key: str) -> Document:
    return {
        "type": "object", "required": [key],
        "properties": {key: {"type": "string", "minLength": 1}},
    }


# These two schemas are host-private: set_filters validates against the active view schema.
FILTER_ACTION = {"type": "object", "properties": {"filters": {"type": "object"}}, "required": ["filters"]}


async def get_state(args, context):
    return Result(CURRENT.get().view_state(summary=True))


async def open_view(args, context):
    return CURRENT.get().open_view(args["view_id"])


async def set_filters(args, context):
    return CURRENT.get().set_filters(args["filters"])


async def refresh(args, context):
    return await CURRENT.get().refresh()


BUILTINS = (
    Tool("ui.get_state", "读取工作台", EMPTY_SCHEMA, get_state),
    Tool("ui.open_view", "打开视图", arg_schema("view_id"), open_view),
    Tool("ui.set_filters", "设置筛选", FILTER_ACTION, set_filters),
    Tool("ui.refresh", "刷新表格", EMPTY_SCHEMA, refresh),
)


@dataclass
class Pending:
    tool: Tool
    args: Document
    risk: Risk
    reply: asyncio.Future


class Workspace:
    def __init__(self, app: "Workbench", session: str):
        self.app = app
        self.id = uuid4().hex
        self.session = session
        self.view_id: str | None = None
        self.pinned = False
        self.filters: Document = {}
        self.rows: list[Document] = []
        self.status = "idle"
        self.view_revision = 0
        self.view_visit = 0
        self.seq = 0
        self.event = asyncio.Event()
        self.logs: list[Document] = []
        self.log_sequence = 0
        self.pending: dict[str, Pending] = {}
        self.job: asyncio.Task | None = None
        self.run_id: str | None = None
        self.draft = ""
        self.clients = 0

    def notify(self) -> None:
        self.seq += 1
        self.event.set()
        self.event = asyncio.Event()

    async def updates(self, heartbeat: float | None = None):
        self.clients += 1
        try:
            while True:
                change = self.event
                yield self.snapshot()
                try:
                    async with asyncio.timeout(heartbeat):
                        await change.wait()
                except TimeoutError:
                    yield None
        finally:
            self.clients -= 1

    def log(self, text: str, level: str = "info") -> None:
        self.log_sequence += 1
        self.logs.append({
            "id": self.log_sequence, "text": text,
            "time": datetime.now(timezone.utc).isoformat(), "level": level,
        })
        del self.logs[:-500]
        self.notify()

    def view_state(self, *, summary: bool = False) -> Document:
        view = self.app.registry.views.get(self.view_id)
        return {
            "view": self.view_id,
            "widget": asdict(view.widget) if view else None,
            "filters": self.filters,
            **({"row_count": len(self.rows)} if summary else {"rows": self.rows}),
            "status": self.status,
            "revision": self.view_revision,
            "view_visit": self.view_visit,
        }

    def snapshot(self) -> Document:
        return {
            "id": self.id, "session_id": self.session, "sequence": self.seq,
            "session": self.app.store.sessions(only=self.session)[0], "pinned": self.pinned,
            **self.view_state(), "catalog": self.app.catalog,
            "messages": self.app.store.history(self.session),
            "draft": self.draft, "run_id": self.run_id, "logs": [item["text"] for item in self.logs],
            "log_entries": self.logs[:],
            "approvals": [{
                "id": ident, "tool": pending.tool.title, "actor": pending.tool.actor,
                "risk": pending.risk.name.lower(), "args": pending.args,
                "fields": {name: spec for name, spec in pending.tool.schema.get("properties", {}).items()
                           if name in pending.tool.editable_fields},
            } for ident, pending in self.pending.items() if not pending.reply.done()],
        }

    def _view_changed(self, status: str) -> None:
        self.view_revision += 1
        self.rows = []
        self.status = status
        self.notify()

    def open_view(self, view_id: str) -> Result:
        view = self.app.registry.views.get(view_id)
        if view is None:
            return Result(code="unavailable", message="该视图不可用")
        self.view_visit += 1
        if self.view_id != view_id:
            self.pinned = False
            self.view_id = view_id
            self.filters = view.defaults.copy()
            self._view_changed("idle")
        else:
            self.notify()
        return Result(self.view_state(summary=True), f"已打开「{view.title}」")

    def set_filters(self, filters: Document) -> Result:
        view = self.app.registry.views.get(self.view_id)
        if view is None:
            return Result(code="unavailable", message="请先打开视图")
        validate(view.filters, filters)
        if filters != self.filters:
            self.filters = filters.copy()
            self._view_changed("idle")
        return Result(self.view_state(summary=True), "筛选已更新")

    async def refresh(self) -> Result:
        view = self.app.registry.views.get(self.view_id)
        if view is None:
            return Result(code="unavailable", message="请先打开视图")
        self.view_revision += 1
        revision = self.view_revision
        self.status = "loading"
        self.notify()
        try:
            result = await self.app.executor.execute(view.query_tool_id, self.filters.copy(), "view")
        except asyncio.CancelledError:
            if revision == self.view_revision:
                self.status = "idle"
                self.notify()
            raise
        if revision != self.view_revision:
            return Result(code="stale", message="筛选或视图已变更，本次刷新已略过")
        if result.ok and (not isinstance(result.data, list) or not all(isinstance(row, dict) for row in result.data)):
            result = Result(code="invalid_result", message="插件未返回表格行")
        self.rows = result.data if result.ok else []
        self.status = "ready" if result.ok else "error"
        self.notify()
        if not result.ok:
            return result
        return Result({"view": view.id, "rows": len(self.rows)}, f"已刷新「{view.title}」，共 {len(self.rows)} 条。")

    async def _approval(self, tool: Tool, args: Document, risk: Risk) -> Document | None:
        if self.clients == 0:
            return None
        ident = uuid4().hex
        reply = asyncio.get_running_loop().create_future()
        self.pending[ident] = Pending(tool, args.copy(), risk, reply)
        self.log(f"{tool.id} 等待审批", "warn")
        try:
            async with asyncio.timeout(300):
                return await reply
        except TimeoutError:
            return None
        finally:
            self.pending.pop(ident, None)
            self.notify()

    def decide(self, ident: str, approved: bool, changes: Document, confirmed: bool) -> None:
        pending = self.pending.get(ident)
        if pending is None or pending.reply.done():
            raise OperationError("unavailable", "审批已处理或已过期")
        if not approved:
            pending.reply.set_result(None)
            self.notify()
            return
        if pending.risk is Risk.DESTRUCTIVE and not confirmed:
            raise OperationError("confirmation_required", "此操作需要再次确认")
        if not isinstance(changes, dict) or set(changes) - set(pending.tool.editable_fields):
            raise OperationError("invalid_arguments", "只能修改审批卡允许的字段")
        args = pending.args | changes
        validate(pending.tool.schema, args)
        if evaluate(pending.tool, args) > pending.risk:
            raise OperationError("invalid_arguments", "修改提高了风险，请重新发起操作")
        pending.reply.set_result(args)
        self.notify()

    async def invoke(self, tool: str, args: Document, source: str) -> Result:
        if tool.startswith("ui.") and source == "engine" and self.clients == 0:
            return Result(code="ui_unavailable", message="工作台未连接")
        if (source == "engine" and self.pinned and tool == "ui.open_view"
                and isinstance(args, dict) and args.get("view_id") != self.view_id):
            return Result(code="view_pinned", message="当前视图已钉住")
        token = CURRENT.set(self)
        try:
            result = await self.app.executor.execute(tool, args, source, self._approval)
        finally:
            CURRENT.reset(token)
        self.log(f"{tool} · {result.code}", "ok" if result.ok else "warn")
        return result

    def start(self, prompt: str) -> None:
        if self.job is not None:
            raise OperationError("busy", "当前会话正在运行")
        self.run_id = uuid4().hex
        self.app.store.append(self.session, "user", prompt)
        self.job = asyncio.create_task(self._run(prompt, self.run_id))
        self.job.add_done_callback(self._settle)
        self.notify()

    async def _run(self, prompt: str, run_id: str) -> None:
        request = EngineRequest(run_id, self.session, prompt, self.app.catalog,
                                tuple(self.app.registry.scenarios.values()))
        stream = self.app.engine.send(request)
        try:
            async for event in stream:
                if isinstance(event, Text):
                    self.draft += event.text
                    self.notify()
                else:
                    result = await self.invoke(event.call.tool_id, event.call.args, "engine")
                    await self.app.engine.submit_tool_result(run_id, event.id, result)
        except asyncio.CancelledError:
            await self.app.engine.abort(run_id)
            self.log("运行已停止", "warn")
            raise
        except Exception:
            self.draft = "引擎运行失败。"
        finally:
            try:
                if hasattr(stream, "aclose"):
                    await stream.aclose()
            finally:
                if self.draft:
                    self.app.store.append(self.session, "agent", self.draft)
                self.draft = ""
                self.job = None
                self.run_id = None
                self.notify()

    def _settle(self, task: asyncio.Task) -> None:
        if self.job is task:
            self.job = None
            self.run_id = None
            self.notify()

    def stop(self) -> None:
        if self.job and not self.job.done():
            self.job.cancel()


class Workbench:
    def __init__(self, roots: list[Path], home: Path, engine: EngineAdapter | None = None,
                 credential: ResolveCredential = missing_credential):
        self.registry = load_plugins(roots, home, BUILTINS)
        self.store = Store(home)
        self.executor = Executor(self.registry, self.store.audit, credential)
        self.engine = engine if engine is not None else MockEngine()
        self.workspaces: dict[str, Workspace] = {}
        self.catalog = {
            "api_version": API_VERSION,
            "version": __version__,
            "engine": "模拟引擎" if isinstance(self.engine, MockEngine) else type(self.engine).__name__,
            "views": [{"id": view.id, "title": view.title, "filters": view.filters}
                      for view in self.registry.views.values()],
            "tools": [{"id": tool.id, "title": tool.title, "schema": tool.schema, "risk": tool.risk.name.lower()}
                      for tool in self.registry.tools.values()],
            "commands": [asdict(command) for command in self.registry.commands.values()],
            "settings": self.registry.settings,
            "widgets": [asdict(view.widget) for view in self.registry.views.values()],
            "scenarios": list(self.registry.scenarios),
            "plugins": [asdict(item) for item in self.registry.diagnostics],
        }

    def create(self, session: str | None = None) -> Workspace:
        workspace = Workspace(self, self.store.session(session))
        self.workspaces[workspace.id] = workspace
        return workspace

    def get(self, ident: str) -> Workspace:
        if ident not in self.workspaces:
            raise OperationError("ui_unavailable", "工作台未连接，请重新打开页面")
        return self.workspaces[ident]

    def switch_session(self, workspace: Workspace, session: str | None) -> None:
        if workspace.job is not None:
            raise OperationError("busy", "请先结束当前会话的运行")
        if session is not None and not self.store.sessions(only=session):
            raise OperationError("unavailable", "该会话已删除")
        workspace.session = self.store.session(session)
        workspace.notify()

    def edit_sessions(self, operation: str, session: str | None, title: str = "") -> None:
        if session is not None and not self.store.sessions(only=session):
            raise OperationError("unavailable", "该会话已删除")
        affected = [workspace for workspace in self.workspaces.values()
                    if session is None or workspace.session == session]
        if operation != "rename" and any(workspace.job is not None for workspace in affected):
            raise OperationError("busy", "请先结束相关会话的运行")
        if operation == "rename":
            self.store.rename(session, title)
        else:
            self.store.clear(session, delete=operation in {"delete", "delete_all"})
        replacement = None
        for workspace in affected:
            if operation in {"delete", "delete_all"}:
                if replacement is None:
                    remaining = self.store.sessions()
                    replacement = remaining[0]["id"] if remaining else self.store.session()
                workspace.session = replacement
            workspace.notify()

    async def close(self) -> None:
        jobs = [workspace.job for workspace in self.workspaces.values() if workspace.job]
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        await self.executor.close()
        self.store.close()
