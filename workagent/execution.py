"""Run registered operations through validation, approval and audit."""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
import json

from .plugins import Registry
from .schema import validate
from .spi import Connector, Document, OperationError, Result, Risk, Tool

type Approval = Callable[[Tool, Document, Risk], Awaitable[Document | None]]
type Audit = Callable[[str, str, str, str], None]
type ResolveCredential = Callable[[str, str, str], str]


def missing_credential(plugin: str, reference: str, target: str) -> str:
    raise OperationError("auth_required", "该连接尚未配置模拟凭证")


def evaluate(tool: Tool, args: Document) -> Risk:
    if tool.policy is None:
        return tool.risk
    verdict = tool.policy(args)
    if not isinstance(verdict, Risk):
        raise OperationError("invalid_policy", "风险策略返回无效")
    return max(tool.risk, verdict)


class InvocationContext:
    def __init__(self, owner: str, connections: dict[str, Connector],
                 factories: Mapping[str, Callable[[], Connector]], credential: ResolveCredential):
        self.owner = owner
        self.connections = connections
        self.factories = factories
        self.resolve = credential

    def connector(self, name: str) -> Connector:
        if name not in self.factories:
            raise OperationError("unavailable", "未注册该连接器")
        if name not in self.connections:
            self.connections[name] = self.factories[name]()
        return self.connections[name]

    def credential(self, reference: str, *, target: str) -> str:
        return self.resolve(self.owner, reference, target)


class Executor:
    def __init__(self, registry: Registry, audit: Audit, credential: ResolveCredential = missing_credential):
        self.registry = registry
        self.audit = audit
        self.resolve = credential
        self.connections: dict[str, dict[str, Connector]] = {}

    def _context(self, tool_id: str) -> InvocationContext:
        owner = self.registry.owners.get(tool_id)
        if owner is None:
            return InvocationContext("workagent", {}, {}, self.resolve)
        connections = self.connections.setdefault(owner.id, {})
        return InvocationContext(owner.id, connections, owner.connectors, self.resolve)

    async def execute(self, tool_id: str, args: Document, source: str, approve: Approval | None = None) -> Result:
        tool = self.registry.tools.get(tool_id)
        risk = Risk.READ
        actor = tool.actor if tool else ""
        outcome = "cancelled"
        try:
            if tool is None:
                raise OperationError("unavailable", "该工具不可用")
            validate(tool.schema, args)
            risk = evaluate(tool, args)
            if risk > Risk.READ:
                if not actor:
                    raise OperationError("invalid_policy", "需声明执行身份才能请求审批")
                edited = await approve(tool, args, risk) if approve else None
                if edited is None:
                    raise OperationError("denied", "操作未获批准")
                validate(tool.schema, edited)
                if evaluate(tool, edited) > risk:
                    raise OperationError("denied", "修改提高了风险，请重新发起操作")
                args = edited
            async with asyncio.timeout(tool.timeout):
                result = await tool.handler(args, self._context(tool_id))
            if not isinstance(result, Result) or not isinstance(result.code, str) or not isinstance(result.message, str):
                raise OperationError("invalid_result", "插件返回了无效结果")
            try:
                size = len(json.dumps(result.data, allow_nan=False).encode("utf-8"))
            except (ValueError, TypeError, RecursionError):
                raise OperationError("invalid_result", "工具结果无法转换为 JSON") from None
            if size > 256 * 1024:
                raise OperationError("result_too_large", "工具结果超过 256 KB")
            outcome = result.code
            return result
        except OperationError as exc:
            outcome = exc.code
            return Result(code=exc.code, message=str(exc))
        except TimeoutError:
            outcome = "outcome_unknown" if risk > Risk.READ else "timeout"
            return Result(code=outcome, message="操作超时，发送结果可能未知" if risk > Risk.READ else "操作超时")
        except Exception:
            outcome = "failed"
            return Result(code=outcome, message="插件执行失败")
        finally:
            self.audit(tool_id, source, actor, outcome)

    async def close(self) -> None:
        connectors = [conn for group in self.connections.values() for conn in group.values()]
        await asyncio.gather(*(conn.close() for conn in connectors), return_exceptions=True)
