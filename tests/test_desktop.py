"""Verify the same workbench can run over desktop pipes without HTTP."""

import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DesktopTests(unittest.IsolatedAsyncioTestCase):
    async def test_desktop_action_approval_and_orderly_shutdown(self):
        with TemporaryDirectory() as home:
            process = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "workagent", "desktop-backend", "--demo", "--home", home,
                cwd=ROOT, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, limit=1024 * 1024,
            )

            async def until(matches):
                async with asyncio.timeout(5):
                    while line := await process.stdout.readline():
                        item = json.loads(line)
                        if matches(item):
                            return item
                self.fail("Desktop backend closed its pipe")

            sequence = 0

            async def send(kind, **fields):
                nonlocal sequence
                sequence += 1
                request = {"id": sequence, "kind": kind, **fields}
                process.stdin.write(json.dumps(request, ensure_ascii=False).encode() + b"\n")
                await process.stdin.drain()
                reply = await until(lambda item: item.get("id") == sequence)
                self.assertLess(reply["status"], 400, reply)
                return reply["data"]

            try:
                initial = await send("request", path="/api/workspaces", body={})
                workspace = "/api/workspaces/" + initial["id"]
                subscribed = await send("subscribe", path=workspace + "/events", subscription="window")
                self.assertEqual(subscribed["snapshot"]["id"], initial["id"])

                await send("request", path=workspace + "/chat", body={"prompt": "打开演示任务，筛选待处理并刷新"})
                view = await until(lambda item: item["type"] == "snapshot" and item["data"]["status"] == "ready")
                self.assertEqual(view["subscription"], "window")
                self.assertEqual(len(view["data"]["rows"]), 2)
                await send("request", path=workspace + "/chat", body={"prompt": "给同事发送模拟私聊"})
                pending = await until(lambda item: item["type"] == "snapshot" and item["data"]["approvals"])
                approval = pending["data"]["approvals"][0]["id"]
                await send("request", path=workspace + "/approvals/" + approval, body={"approved": True})
                completed = await until(
                    lambda item: item["type"] == "snapshot"
                    and any("已完成模拟私聊" in message["text"] for message in item["data"]["messages"])
                )
                self.assertEqual(completed["data"]["approvals"], [])
                await send("unsubscribe", subscription="window")
                process.stdin.close()
                await process.stdin.wait_closed()
                self.assertEqual(await asyncio.wait_for(process.wait(), timeout=5), 0)
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()
