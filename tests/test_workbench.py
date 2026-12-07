import asyncio
from dataclasses import replace
from pathlib import Path
import shutil
import sqlite3
from subprocess import run
import sys
from tempfile import TemporaryDirectory
import unittest

from workagent.execution import evaluate
from workagent.schema import EMPTY_SCHEMA
from workagent.spi import OperationError, Result, Risk, Tool
from workagent.web import Web, authority
from workagent.workbench import Workbench

ROOT = Path(__file__).resolve().parent.parent
TASKS = ROOT / "examples" / "tasks"
MESSAGING = ROOT / "examples" / "messaging"
TASK_VIEW = "demo.tasks.board"


class WorkbenchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.home = root / "data"
        self.extensions = root / "private" / "extensions"
        self.extensions.mkdir(parents=True)
        shutil.copytree(TASKS, self.extensions / "tasks", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(MESSAGING, self.extensions / "messaging", ignore=shutil.ignore_patterns("__pycache__"))
        self.app = Workbench([self.extensions], self.home)
        self.addAsyncCleanup(self.app.close)
        self.web = Web(self.app, ROOT / "workagent" / "static")
        self.workspace = self.app.create()

    async def test_external_plugins_publish_settings_and_actions(self):
        self.assertEqual({d.status for d in self.app.registry.diagnostics}, {"ready"})
        self.assertIn("source_name", self.app.catalog["settings"]["demo.tasks"]["fields"])
        root = Path(self.temp.name) / "core"
        root.mkdir()
        shutil.copytree(ROOT / "workagent", root / "workagent",
                        ignore=shutil.ignore_patterns("__pycache__", "static"))
        shutil.copyfile(ROOT / ".gitignore", root / ".gitignore")
        run(["git", "init", "-q", str(root)], check=True)
        run(["git", "-C", str(root), "add", "."], check=True)
        run(["git", "-C", str(root), "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
             "commit", "-qm", "Core baseline"], check=True)
        run([sys.executable, "-m", "workagent", "doctor", "--strict",
             "--home", str(self.home), "--extensions", str(self.extensions)], cwd=root, check=True,
            capture_output=True)
        app = Workbench([self.extensions], self.home)
        try:
            work = app.create()
            await work.invoke("ui.open_view", {"view_id": TASK_VIEW}, "user")
            await work.invoke("ui.refresh", {}, "user")
            self.assertEqual(len(work.rows), 4)
            status = run(["git", "-C", str(root), "status", "--porcelain"], check=True, capture_output=True, text=True)
            self.assertEqual(status.stdout, "")
        finally:
            await app.close()

    async def test_human_and_engine_share_the_view_and_engine_receives_result(self):
        other = self.app.create()
        work = self.workspace
        stream = self.web.events(work)
        await anext(stream)
        self.addAsyncCleanup(stream.aclose)
        async def action(name, args):
            _, response = await self.web.request("POST", f"/api/workspaces/{work.id}/actions", {"id": name, "args": args})
            self.assertEqual(response["code"], "ok")

        await action("ui.open_view", {"view_id": TASK_VIEW})
        await action("ui.set_filters", {"filters": {"status": "已完成"}})
        await action("ui.refresh", {})
        self.assertEqual([row["status"] for row in work.rows], ["已完成"])
        work.start("打开演示任务，筛选待处理并刷新")
        await work.job
        self.assertEqual([row["status"] for row in work.rows], ["待处理", "待处理"])
        self.assertEqual(work.filters, {"status": "待处理"})
        self.assertIn("共 2 条", work.snapshot()["messages"][-1]["text"])
        self.assertIsNone(other.view_id)
        self.assertIn(b"id: ", await anext(stream))

    async def test_outdated_refresh_cannot_replace_current_state(self):
        work = self.workspace
        original = self.app.registry.tools["demo.tasks.query"]
        started, finish = asyncio.Event(), asyncio.Event()

        async def delayed(args, ctx):
            started.set()
            await finish.wait()
            return await original.handler(args, ctx)

        self.app.registry.tools[original.id] = replace(original, handler=delayed)
        work.open_view(TASK_VIEW)
        task = asyncio.create_task(work.invoke("ui.refresh", {}, "user"))
        await started.wait()
        work.set_filters({"status": "待处理"})
        finish.set()
        self.assertEqual((await task).code, "stale")
        self.assertEqual(work.rows, [])
        self.assertTrue((await work.invoke("ui.refresh", {}, "user")).ok)
        self.assertEqual(len(work.rows), 2)

    async def test_approval_is_scoped_validated_and_applied_once(self):
        work = self.workspace
        events = self.web.events(work)
        await anext(events)
        self.addAsyncCleanup(events.aclose)
        work.start("给同事发送模拟私聊")
        while not work.pending:
            await anext(events)
        ident = next(iter(work.pending))
        self.assertEqual(self.app.executor.connections, {})
        other = self.app.create()
        with self.assertRaises(OperationError):
            other.decide(ident, True, {}, False)
        with self.assertRaises(OperationError):
            work.decide(ident, True, {"recipient": ""}, False)
        work.decide(ident, True, {"recipient": "演示收件人"}, False)
        with self.assertRaises(OperationError):
            work.decide(ident, True, {}, False)
        await work.job
        self.assertIn("已完成模拟私聊", work.snapshot()["messages"][-1]["text"])
        connection = self.app.executor.connections["demo.messaging"]["demo.messaging.private_connection"]
        self.assertEqual([item["recipient"] for item in connection.delivered], ["演示收件人"])

        work.start("给本人发送模拟提醒")
        while not work.pending:
            await anext(events)
        work.decide(next(iter(work.pending)), False, {}, False)
        await work.job
        self.assertIn("未获批准", work.snapshot()["messages"][-1]["text"])
        self.assertNotIn("demo.messaging.reminder_connection", self.app.executor.connections["demo.messaging"])

    async def test_write_with_no_window_is_denied_and_history_survives_restart(self):
        work = self.workspace
        work.start("给本人发送模拟提醒")
        await work.job
        self.assertEqual(self.app.executor.connections, {})
        self.assertIn("未获批准", work.snapshot()["messages"][-1]["text"])
        migrated = Workbench([self.extensions], self.home)
        try:
            restored = migrated.create(work.session)
            self.assertEqual(restored.snapshot()["messages"], work.snapshot()["messages"])
            self.assertEqual(migrated.catalog["api_version"], 1)
        finally:
            await migrated.close()

    async def test_session_management_preserves_the_current_view(self):
        work = self.workspace
        previous = work.session
        self.app.store.append(previous, "user", "原会话")
        work.open_view(TASK_VIEW)
        await work.refresh()
        rows = work.rows.copy()
        path = f"/api/workspaces/{work.id}/"
        _, snapshot = await self.web.request("POST", path + "session", {"id": None})
        current = snapshot["session_id"]
        self.assertNotEqual(current, previous)
        self.assertEqual(snapshot["rows"], rows)
        self.assertEqual(snapshot["messages"], [])

        edit = path + "session/edit"
        await self.web.request("POST", edit, {"operation": "rename", "id": previous, "title": "重新命名"})
        _, snapshot = await self.web.request("POST", path + "session", {"id": previous})
        self.assertEqual(snapshot["session"]["title"], "重新命名")
        self.assertEqual(snapshot["session"]["count"], 1)
        self.assertTrue(snapshot["messages"][0]["created"].endswith("Z"))
        with self.assertRaises(OperationError):
            await self.web.request("POST", edit, {"operation": "delete", "id": previous})
        _, snapshot = await self.web.request("POST", edit, {"operation": "delete", "id": previous, "confirmed": True})
        self.assertEqual(snapshot["session_id"], current)
        self.assertEqual(snapshot["rows"], rows)

    async def test_migration_preserves_messages_without_inventing_timestamps(self):
        legacy = Path(self.temp.name) / "legacy"
        legacy.mkdir()
        with sqlite3.connect(legacy / "workagent.sqlite3") as db:
            db.executescript("""
                CREATE TABLE sessions(id TEXT PRIMARY KEY, created TEXT DEFAULT CURRENT_TIMESTAMP);
                CREATE TABLE messages(seq INTEGER PRIMARY KEY, session_id TEXT, role TEXT, text TEXT);
                INSERT INTO sessions VALUES ('legacy', '2026-12-05 12:00:00');
                INSERT INTO messages(session_id, role, text) VALUES ('legacy', 'user', '保留历史');
                PRAGMA user_version = 1;
            """)
        reopened = Workbench([self.extensions], legacy)
        try:
            snapshot = reopened.create("legacy").snapshot()
            self.assertEqual(snapshot["session"]["title"], "保留历史")
            self.assertEqual(snapshot["session"]["updated"], "2026-12-05T12:00:00Z")
            self.assertEqual(snapshot["messages"], [{"role": "user", "text": "保留历史", "created": None}])
        finally:
            await reopened.close()

    async def test_plugin_setup_failure_rolls_back_and_removed_view_disappears(self):
        broken = self.extensions / "broken"
        broken.mkdir()
        (broken / "plugin.toml").write_text(
            '[plugin]\nid="demo.broken"\napi_version=1\n[entry]\npython="plugin:setup"\n', "utf-8"
        )
        (broken / "plugin.py").write_text(
            'from workagent.spi import Tool\n'
            'def setup(ctx):\n'
            '    ctx.tool(Tool("demo.broken.half", "Half", {"type": "object"}, None))\n'
            '    raise RuntimeError("setup failed")\n', "utf-8"
        )
        shutil.move(self.extensions / "tasks", self.extensions.parent / "tasks")
        reopened = Workbench([self.extensions], self.home)
        try:
            self.assertNotIn("demo.broken.half", reopened.registry.tools)
            self.assertIn("demo.messaging.private", reopened.registry.tools)
            self.assertEqual(reopened.create().open_view(TASK_VIEW).code, "unavailable")
            self.assertIn("failed", [item.status for item in reopened.registry.diagnostics])
        finally:
            await reopened.close()

    async def test_credential_resolution_scopes_identity_and_target(self):
        plug = self.extensions / "bridge"
        plug.mkdir()
        (plug / "plugin.toml").write_text(
            '[plugin]\nid="demo.bridge"\napi_version=1\n[entry]\npython="plugin:setup"\n', "utf-8"
        )
        (plug / "plugin.py").write_text(
            'from workagent.spi import Result, Tool\n'
            'def setup(ctx):\n'
            '    for channel in ("mcp", "cli", "http"):\n'
            '        async def invoke(args, context, channel=channel):\n'
            '            context.credential("demo-session", target=args["target"])\n'
            '            return Result({"adapter": channel})\n'
            '        schema = {"type":"object","properties":{"target":{"type":"string"}},"required":["target"]}\n'
            '        ctx.tool(Tool("demo.bridge."+channel, channel, schema, invoke))\n', "utf-8"
        )
        def resolve(owner, name, target):
            if (owner, name, target) == ("demo.bridge", "demo-session", "fixture"):
                return "local-placeholder"
            raise OperationError("permission_denied", "凭证范围不匹配")

        app = Workbench([self.extensions], self.home, credential=resolve)
        try:
            for channel in ("mcp", "cli", "http"):
                good = await app.executor.execute(f"demo.bridge.{channel}", {"target": "fixture"}, "test")
                bad = await app.executor.execute(f"demo.bridge.{channel}", {"target": "other"}, "test")
                self.assertEqual(good.data, {"adapter": channel})
                self.assertEqual(bad.code, "permission_denied")
        finally:
            await app.close()

    def test_high_risk_cannot_be_lowered(self):
        tool = Tool("test.high", "test", EMPTY_SCHEMA, None, Risk.DESTRUCTIVE, "actor",
                    policy=lambda _: Risk.WRITE)
        self.assertEqual(evaluate(tool, {}), Risk.DESTRUCTIVE)
        self.assertTrue(authority("127.0.0.1:8765", "http://127.0.0.1:8765"))
        self.assertFalse(authority("127.0.0.1:8765", "https://third-party.example"))
