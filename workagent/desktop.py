"""Desktop transport over private subprocess pipes."""

import asyncio
from collections.abc import Callable
from contextlib import aclosing, redirect_stdout
import sys

from .spi import Document, OperationError
from .web import MAX_BODY, Web, decode, encode, error_response
from .workbench import Workbench


class DesktopBridge:
    def __init__(self, router: Web, emit: Callable[[Document], None]):
        self.router = router
        self.emit = emit
        self.subscriptions: dict[str, asyncio.Task] = {}

    async def watch(self, subscription: str, updates) -> None:
        async with aclosing(updates):
            async for snapshot in updates:
                if snapshot is not None:
                    self.emit({"type": "snapshot", "subscription": subscription, "data": snapshot})

    async def handle(self, message: Document) -> None:
        request_id = message["id"]
        status, data = 200, {"code": "ok"}
        try:
            mode = message.get("kind")
            if mode == "request":
                body = message.get("body")
                if not isinstance(body, dict):
                    raise OperationError("invalid_arguments", "请求必须是对象")
                status, data = await self.router.request("POST", message["path"], body)
            elif mode == "subscribe":
                subscription = message["subscription"]
                if subscription in self.subscriptions:
                    raise OperationError("invalid_arguments", "重复订阅")
                workspace = self.router.event_workspace(message["path"])
                updates = workspace.updates()
                initial = await anext(updates)
                self.subscriptions[subscription] = asyncio.create_task(self.watch(subscription, updates))
                data = {"snapshot": initial}
            elif mode == "unsubscribe":
                task = self.subscriptions.pop(message["subscription"], None)
                if task is not None:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
            else:
                raise OperationError("invalid_arguments", "未知的桌面请求")
        except OperationError as error:
            status, data = error_response(error)
        except (KeyError, TypeError, AttributeError):
            status, data = 400, {"code": "invalid_arguments", "message": "桌面请求无效"}
        except Exception:
            status, data = 500, {"code": "failed", "message": "桌面请求处理失败"}
        self.emit({"type": "reply", "id": request_id, "status": status, "data": data})

    async def close(self) -> None:
        for task in self.subscriptions.values():
            task.cancel()
        await asyncio.gather(*self.subscriptions.values(), return_exceptions=True)


async def interact(router: Web, emit: Callable[[Document], None]) -> None:
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader(limit=MAX_BODY)
    transport, _ = await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin.buffer)
    bridge = DesktopBridge(router, emit)
    active: set[asyncio.Task] = set()
    try:
        while line := await reader.readline():
            message = decode(line)
            if type(message.get("id")) is not int:
                continue
            task = asyncio.create_task(bridge.handle(message))
            active.add(task)
            task.add_done_callback(active.discard)
    finally:
        transport.close()
        for task in active:
            task.cancel()
        await asyncio.gather(*active, return_exceptions=True)
        await bridge.close()


def run(roots, home, static) -> int:
    channel = sys.stdout.buffer

    def emit(message: Document) -> None:
        channel.write(encode(message) + b"\n")
        channel.flush()

    async def session():
        app = Workbench(roots, home)
        try:
            await interact(Web(app, static), emit)
        finally:
            await app.close()

    with redirect_stdout(sys.stderr):
        asyncio.run(session())
    return 0
