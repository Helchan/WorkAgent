"""FastAPI transport for the local workspace."""

from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path

from .spi import OperationError
from .web import HEADERS, MAX_BODY, Web, authority, decode, error_response
from .workbench import Workbench


def create_app(factory: Callable[[], Workbench], static: Path):
    from fastapi import FastAPI, Request
    from fastapi.responses import JSONResponse, Response, StreamingResponse

    @asynccontextmanager
    async def lifespan(app):
        app.state.web = Web(factory(), static)
        try:
            yield
        finally:
            await app.state.web.app.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.api_route("/{rest:path}", methods=["GET", "POST"])
    async def route(request: Request, rest: str):
        if not authority(request.headers.get("host", ""), request.headers.get("origin", "")):
            return JSONResponse({"message": "仅允许从本地工作台访问"}, status_code=403, headers=HEADERS)
        web = request.app.state.web
        path = "/" + rest
        try:
            if request.method == "GET" and path.startswith("/api/") and path.endswith("/events"):
                return StreamingResponse(web.events(web.event_workspace(path)), media_type="text/event-stream",
                                         headers=HEADERS)
            if request.method == "GET" and not path.startswith("/api/"):
                status, content_type, data = web.asset(path)
                return Response(data, status_code=status, media_type=content_type, headers=HEADERS)
            payload = {}
            if request.method == "POST":
                if request.headers.get("content-type", "").split(";")[0] != "application/json":
                    raise OperationError("invalid_arguments", "需要 JSON 请求")
                body = bytearray()
                async for chunk in request.stream():
                    body.extend(chunk)
                    if len(body) > MAX_BODY:
                        return JSONResponse({"message": "请求过大"}, status_code=413, headers=HEADERS)
                payload = decode(body)
            status, data = await web.request(request.method, path, payload)
        except OperationError as exc:
            status, data = error_response(exc)
        return JSONResponse(data, status_code=status, headers=HEADERS)

    return app
