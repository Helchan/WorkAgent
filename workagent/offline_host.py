"""Dependency-free loopback transport for environments without FastAPI wheels."""

import asyncio
import concurrent.futures
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

from .spi import OperationError
from .web import HEADERS, MAX_BODY, authority, decode, encode, error_response


def serve(web, loop: asyncio.AbstractEventLoop, port: int) -> None:
    def wait(coro):
        return asyncio.run_coroutine_threadsafe(coro, loop).result()

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, content_type, data):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            for key, value in HEADERS.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)

        def _stream(self, workspace):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            for key, value in HEADERS.items():
                self.send_header(key, value)
            self.end_headers()
            stream = web.events(workspace)
            try:
                while True:
                    self.wfile.write(wait(anext(stream)))
                    self.wfile.flush()
            except (OSError, StopAsyncIteration, concurrent.futures.CancelledError):
                pass
            finally:
                if loop.is_running():
                    wait(stream.aclose())

        async def _event_workspace(self, path):
            return web.event_workspace(path)

        def _dispatch(self):
            path = unquote(urlsplit(self.path).path)
            if not authority(self.headers.get("Host", ""), self.headers.get("Origin", "")):
                self._send(403, "application/json", encode({"message": "仅允许从本地工作台访问"}))
                return
            if self.command == "GET" and not path.startswith("/api/"):
                self._send(*web.asset(path))
                return
            try:
                if self.command == "GET" and path.endswith("/events"):
                    self._stream(wait(self._event_workspace(path)))
                    return
                payload = {}
                if self.command == "POST":
                    length = self.headers.get("Content-Length", "")
                    if not length.isascii() or not length.isdecimal() or len(length) > 8:
                        raise OperationError("invalid_arguments", "请求长度无效")
                    if int(length) > MAX_BODY:
                        self._send(413, "application/json", encode({"message": "请求过大"}))
                        return
                    if self.headers.get_content_type() != "application/json":
                        raise OperationError("invalid_arguments", "需要 JSON 请求")
                    payload = decode(self.rfile.read(int(length)))
                status, data = wait(web.request(self.command, path, payload))
            except OperationError as exc:
                status, data = error_response(exc)
            self._send(status, "application/json", encode(data))

        def do_GET(self):
            self._dispatch()

        def do_POST(self):
            self._dispatch()

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        print(f"WorkAgent http://127.0.0.1:{server.server_port} (offline)", flush=True)
        server.serve_forever()
