"""Local HTTP interface shared by the FastAPI and offline hosts."""

from contextlib import aclosing
from dataclasses import asdict
import json
from mimetypes import guess_type
from pathlib import Path
from typing import Any

from .spi import Document, OperationError
from .workbench import Workbench, Workspace

MAX_BODY = 64 * 1024
HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-cache",
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'",
}


def encode(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")


def authority(host: str, origin: str = "") -> bool:
    return host.split(":")[0] in {"127.0.0.1", "localhost"} and (
        not origin or origin == f"http://{host}"
    )


def decode(body: bytes) -> Document:
    try:
        payload = json.loads(body)
    except (UnicodeError, ValueError):
        raise OperationError("invalid_arguments", "请求必须是 JSON") from None
    if not isinstance(payload, dict):
        raise OperationError("invalid_arguments", "请求必须是 JSON 对象")
    return payload


class Web:
    def __init__(self, app: Workbench, static: Path):
        self.app = app
        self.static = static.resolve()

    def asset(self, path: str) -> tuple[int, str, bytes]:
        candidate = (self.static / ("index.html" if path == "/" else path.lstrip("/"))).resolve()
        if candidate.is_relative_to(self.static) and candidate.is_file():
            content_type, _ = guess_type(candidate.name)
            return 200, content_type or "application/octet-stream", candidate.read_bytes()
        if path == "/":
            return 503, "text/plain; charset=utf-8", "前端尚未构建，请参阅 README。".encode()
        return 404, "text/plain; charset=utf-8", b"Not found"

    async def request(self, method: str, path: str, body: Document) -> tuple[int, Document]:
        if method == "GET" and path == "/api/health":
            return 200, {"status": "ok", "plugins": self.app.catalog["plugins"]}
        if method == "POST" and path == "/api/workspaces":
            session = body.get("session_id")
            if session is not None and not isinstance(session, str):
                raise OperationError("invalid_arguments", "会话 ID 无效")
            return 201, self.app.create(session).snapshot()

        parts = path.strip("/").split("/")
        if len(parts) < 3 or parts[:2] != ["api", "workspaces"]:
            return 404, {"code": "unavailable", "message": "接口不存在"}
        workspace = self.app.get(parts[2])
        suffix = parts[3:]
        if method == "GET" and not suffix:
            return 200, workspace.snapshot()
        if method == "POST":
            if suffix == ["sessions"]:
                return 200, {"sessions": self.app.store.sessions()}
            if suffix == ["session"]:
                session = body.get("id")
                if session is not None and not isinstance(session, str):
                    raise OperationError("invalid_arguments", "会话 ID 无效")
                self.app.switch_session(workspace, session)
                return 200, workspace.snapshot()
            if suffix == ["session", "edit"]:
                operation, session, title = body.get("operation"), body.get("id"), body.get("title", "")
                if not isinstance(operation, str) or operation not in {"rename", "clear", "delete", "delete_all"}:
                    raise OperationError("invalid_arguments", "会话操作无效")
                if operation == "delete_all":
                    session = None
                elif not isinstance(session, str):
                    raise OperationError("invalid_arguments", "会话 ID 无效")
                if operation == "rename" and (not isinstance(title, str) or not 0 < len(title.strip()) <= 80):
                    raise OperationError("invalid_arguments", "请输入 1–80 字符的标题")
                if operation != "rename" and body.get("confirmed") is not True:
                    raise OperationError("confirmation_required", "请确认会话操作")
                self.app.edit_sessions(operation, session, title.strip() if operation == "rename" else "")
                return 200, workspace.snapshot()
            if suffix == ["pin"]:
                if workspace.view_id is None or type(body.get("pinned")) is not bool:
                    raise OperationError("invalid_arguments", "请先打开视图")
                workspace.pinned = body["pinned"]
                workspace.notify()
                return 200, {"code": "ok"}
            if suffix == ["logs", "clear"]:
                workspace.logs.clear()
                workspace.notify()
                return 200, {"code": "ok"}
            if suffix == ["actions"]:
                action = body.get("id")
                if not isinstance(action, str) or not action.startswith("ui."):
                    raise OperationError("invalid_arguments", "界面动作无效")
                return 200, asdict(await workspace.invoke(action, body.get("args", {}), "user"))
            if suffix == ["commands"]:
                key = body.get("id")
                command = self.app.registry.commands.get(key) if isinstance(key, str) else None
                if not command:
                    raise OperationError("unavailable", "命令不可用")
                return 200, asdict(await workspace.invoke(command.tool_id, command.args, "command"))
            if suffix == ["chat"]:
                prompt = body.get("prompt")
                if not isinstance(prompt, str) or not 0 < len(prompt.strip()) <= 4000:
                    raise OperationError("invalid_arguments", "请输入 1–4000 字符")
                workspace.start(prompt.strip())
                return 202, {"run_id": workspace.run_id}
            if suffix == ["stop"]:
                workspace.stop()
                return 200, {"code": "ok"}
            if len(suffix) == 2 and suffix[0] == "approvals":
                approved = body.get("approved")
                if type(approved) is not bool or type(body.get("confirmed", False)) is not bool:
                    raise OperationError("invalid_arguments", "审批状态无效")
                workspace.decide(suffix[1], approved, body.get("changes", {}), body.get("confirmed", False))
                return 200, {"code": "ok"}
        return 404, {"code": "unavailable", "message": "接口不存在"}

    def event_workspace(self, path: str) -> Workspace:
        parts = path.strip("/").split("/")
        if len(parts) != 4 or parts[:2] != ["api", "workspaces"] or parts[3] != "events":
            raise OperationError("unavailable", "事件流不存在")
        return self.app.get(parts[2])

    async def events(self, workspace: Workspace):
        async with aclosing(workspace.updates(heartbeat=8)) as updates:
            async for snapshot in updates:
                if snapshot is None:
                    yield b": keepalive\n\n"
                else:
                    yield b"id: %d\ndata: " % snapshot["sequence"] + encode(snapshot) + b"\n\n"


def error_response(error: OperationError) -> tuple[int, Document]:
    status = {
        "unavailable": 404, "ui_unavailable": 404, "invalid_arguments": 400,
        "confirmation_required": 400, "busy": 409,
    }
    return status.get(error.code, 400), {"code": error.code, "message": str(error)}
