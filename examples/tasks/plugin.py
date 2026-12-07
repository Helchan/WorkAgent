from workagent.spi import Call, Command, Result, Scenario, Tool, View, Widget

PLUGIN = "demo.tasks"
FILTERS = {
    "type": "object",
    "properties": {
        "status": {
            "type": "string", "title": "状态", "enum": ["全部", "待处理", "进行中", "已完成"],
        },
    },
    "required": ["status"],
}
ROWS = (
    {"id": "WA-104", "title": "验证新插件注册", "status": "待处理", "owner": "林舟"},
    {"id": "WA-103", "title": "整理工作台交互", "status": "进行中", "owner": "陈雨"},
    {"id": "WA-102", "title": "核对接口变更记录", "status": "待处理", "owner": "林舟"},
    {"id": "WA-101", "title": "补齐运行说明", "status": "已完成", "owner": "陈雨"},
)


def setup(ctx):
    source = ctx.config["source_name"]

    async def query(args, context):
        return Result([row.copy() for row in ROWS if args["status"] in ("全部", row["status"])], source)

    view_id = f"{PLUGIN}.board"
    tool_id = f"{PLUGIN}.query"
    ctx.tool(Tool(tool_id, "查询演示任务", FILTERS, query))
    ctx.view(View(
        view_id, "演示任务", tool_id,
        Widget(f"{PLUGIN}.table", "table", "任务列表", (
            ("id", "编号"), ("title", "任务"), ("status", "状态"), ("owner", "负责人"),
        )),
        FILTERS, {"status": "全部"},
    ))
    ctx.command(Command(f"{PLUGIN}.open", "打开演示任务", "ui.open_view", {"view_id": view_id}))
    ctx.scenario(Scenario("打开演示任务，筛选待处理并刷新", (
        Call("ui.open_view", {"view_id": view_id}),
        Call("ui.set_filters", {"filters": {"status": "待处理"}}),
        Call("ui.refresh"),
    )))
