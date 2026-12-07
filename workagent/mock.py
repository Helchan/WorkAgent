"""Scripted local engine exercising the same run/tool response loop."""

from collections.abc import AsyncIterator
from uuid import uuid4

from .spi import EngineRequest, Result, Text, ToolCall


class MockEngine:
    def __init__(self):
        self.results: dict[tuple[str, str], Result] = {}

    async def send(self, request: EngineRequest) -> AsyncIterator[Text | ToolCall]:
        scenario = next((item for item in request.scenarios if item.prompt == request.prompt.strip()), None)
        if scenario is None:
            yield Text("请选择已安装插件提供的演示指令，或在左侧工作台直接操作。")
            return

        for step in scenario.steps:
            key = request.run_id, uuid4().hex
            try:
                yield ToolCall(key[1], step)
                result = self.results.pop(key)
            finally:
                self.results.pop(key, None)
            if not result.ok:
                yield Text(result.message or result.code)
                return
        yield Text(result.message or "操作已完成。")

    async def submit_tool_result(self, run_id: str, tool_call_id: str, result: Result) -> None:
        self.results[run_id, tool_call_id] = result

    async def abort(self, run_id: str) -> None:
        for key in tuple(self.results):
            if key[0] == run_id:
                self.results.pop(key)
