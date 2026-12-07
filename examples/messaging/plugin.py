"""Two simulated identities. The handlers perform no external writes."""

from workagent.spi import Call, Result, Risk, Scenario, Tool

PLUGIN = "demo.messaging"
INPUT = {
    "type": "object", "required": ["recipient", "message"],
    "properties": {
        "recipient": {"type": "string", "title": "收件人", "minLength": 1, "maxLength": 60},
        "message": {"type": "string", "title": "消息内容", "minLength": 1, "maxLength": 400},
    },
}


class SimulatedConnection:
    def __init__(self, channel):
        self.channel = channel
        self.delivered = []

    async def health(self):
        return Result(message="本地模拟连接")

    async def close(self):
        self.delivered.clear()

    def send(self, args):
        self.delivered.append(args.copy())
        return Result(message=f"已完成模拟{self.channel}。")


def setup(ctx):
    for name, channel, actor, recipient in (
        ("private", "私聊", "演示账号 · 平台 CLI", "同事"),
        ("reminder", "提醒", "机器人 X · HTTP API", "本人"),
    ):
        connector_id = f"{PLUGIN}.{name}_connection"
        tool_id = f"{PLUGIN}.{name}"

        def connect(channel=channel):
            return SimulatedConnection(channel)

        async def send(args, context, connector_id=connector_id):
            return context.connector(connector_id).send(args)

        ctx.connector(connector_id, connect)
        ctx.tool(Tool(tool_id, f"模拟发送{channel}", INPUT, send, Risk.WRITE, actor, ("recipient", "message")))
        ctx.scenario(Scenario(f"给{recipient}发送模拟{channel}", (
            Call(tool_id, {"recipient": recipient, "message": "这是一条 WorkAgent 演示消息。"}),
        )))
