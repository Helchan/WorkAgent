"""WorkAgent command line for the loopback workbench and plugin diagnostics."""

import argparse
import asyncio
from contextlib import closing
import errno
from http.client import HTTPConnection, HTTPException
import os
from pathlib import Path
import sys
from threading import Thread
import time
import webbrowser

from . import __version__
from .plugins import load_plugins
from .web import Web
from .workbench import BUILTINS, Workbench

PROJECT = Path(__file__).resolve().parent.parent
DEFAULT_STATIC = Path(__file__).resolve().parent / "static"


def options(argv=None):
    parser = argparse.ArgumentParser(description="WorkAgent 本地工作台")
    parser.add_argument("--version", action="version", version=__version__)
    modes = parser.add_subparsers(dest="mode", required=True)
    for mode in ("serve", "doctor", "desktop-backend"):
        command = modes.add_parser(mode)
        command.add_argument("--home", type=Path, default=Path(os.environ.get("WORKAGENT_HOME", "~/.workagent")).expanduser())
        command.add_argument("--extensions", action="append", type=Path, default=[])
        command.add_argument("--demo", action="store_true")
        if mode == "serve":
            command.add_argument("--port", default=8765, type=int)
            command.add_argument("--static", default=DEFAULT_STATIC, type=Path)
            command.add_argument("--offline", action="store_true")
            command.add_argument("--open-browser", action="store_true", help="服务就绪后打开工作台")
        elif mode == "doctor":
            command.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)
    if args.mode == "serve" and args.open_browser and not 1 <= args.port <= 65535:
        parser.error("--open-browser 需要 1–65535 范围内的固定端口")
    return args


def roots_for(args):
    roots = [args.home / "extensions", *args.extensions]
    roots.extend(Path(path).expanduser() for path in os.environ.get("WORKAGENT_EXTENSIONS", "").split(os.pathsep) if path)
    if args.demo:
        roots.append(PROJECT / "examples")
    return roots


def workbench_ready(port: int) -> bool:
    try:
        with closing(HTTPConnection("127.0.0.1", port, timeout=0.3)) as connection:
            connection.request("GET", "/")
            with connection.getresponse() as response:
                return response.status == 200 and b"<title>WorkAgent</title>" in response.read(8192)
    except (OSError, HTTPException):
        return False


def open_workbench(url: str) -> None:
    try:
        if webbrowser.open(url):
            return
    except (OSError, webbrowser.Error):
        pass
    print(f"请在浏览器打开 {url}", file=sys.stderr)


def open_when_ready(port: int, url: str) -> None:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if workbench_ready(port):
            open_workbench(url)
            return
        time.sleep(0.15)
    print(f"工作台尚未就绪。服务启动后可打开 {url}", file=sys.stderr)


def main(argv=None) -> int:
    args = options(argv)
    roots = roots_for(args)
    if args.mode == "desktop-backend":
        from .desktop import run

        return run(roots, args.home, DEFAULT_STATIC)
    if args.mode == "doctor":
        diagnostics = load_plugins(roots, args.home, BUILTINS).diagnostics
        for item in diagnostics:
            print(f"{item.id}\t{item.status}\t{item.detail}")
        if not diagnostics:
            print("未发现插件")
        return int(args.strict and any(item.status not in {"ready", "disabled"} for item in diagnostics))

    if args.open_browser:
        url = f"http://127.0.0.1:{args.port}/"
        if workbench_ready(args.port):
            open_workbench(url)
            return 0
        if not (args.static / "index.html").is_file():
            print("缺少前端构建产物，请按 README 中的说明构建前端。", file=sys.stderr)
            return 1
        Thread(target=open_when_ready, args=(args.port, url), daemon=True).start()

    if not args.offline:
        try:
            import fastapi
            import uvicorn
        except ImportError:
            print("FastAPI 依赖当前不可用，启动本地离线宿主。", flush=True)
        else:
            from .fastapi_host import create_app

            app = create_app(lambda: Workbench(roots, args.home), args.static)
            uvicorn.run(app, host="127.0.0.1", port=args.port)
            return 0

    from .offline_host import serve

    loop = asyncio.new_event_loop()
    worker = Thread(target=loop.run_forever, daemon=True)
    worker.start()

    async def create():
        return Web(Workbench(roots, args.home), args.static)

    web = None
    try:
        web = asyncio.run_coroutine_threadsafe(create(), loop).result()
        serve(web, loop, args.port)
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE:
            raise
        print(f"端口 {args.port} 已被占用，可用 --port 指定其他端口。", file=sys.stderr)
        return 1
    finally:
        if web is not None:
            asyncio.run_coroutine_threadsafe(web.app.close(), loop).result()
        loop.call_soon_threadsafe(loop.stop)
        worker.join()
        loop.close()
    return 0
