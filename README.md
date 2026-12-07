# WorkAgent

WorkAgent 是可扩展的本地工作流工作台。当前版本用模拟引擎和两个示例插件验证核心、工作台与平台适配器之间的契约。

## 启动桌面应用

在 Finder 双击 `dist/WorkAgent.app`。桌面版需要 macOS 13+ 及 Python 3.12，于应用窗口内启动并管理 Python 后台。关掉主窗口或按 `Command+Q` 会退出应用并停止后台。也可从 IDE 运行项目根目录的 `__main__.py`，或双击 `WorkAgent.command` 打开同一应用。

在右侧选择「打开演示任务，筛选待处理并刷新」，左侧会更新同一张表格。「给同事发送模拟私聊」和「给本人发送模拟提醒」会显示可编辑的审批卡片，执行结果保存在本地模拟连接中。

桌面版与 [界面原型](docs/workagent-ui-prototype.html) 共用 [界面样式](docs/workagent-ui.css)。左栏显示已加载扩展的视图，右栏提供会话和审批。拖动分界线可以调整面板尺寸，点击分界线上的箭头可以折叠日志或 AI 面板。

## 从源码构建

首次构建需要 Node.js、npm 和 Xcode 命令行工具。应用现场运行使用本机 Python 3.12，应用包包含界面资源、Python 代码和示例插件。AppKit、WKWebView 与 Python 子进程通过应用内消息及管道通信，桌面入口无需监听 HTTP 端口。

```sh
npm --prefix web ci
npm --prefix web run build
desktop/build.sh
```

网页入口保留用于开发调试。需要调试时可执行 `python3.12 -m workagent serve --demo`，或在安装 `.[web]` 可选依赖后使用 FastAPI 宿主。

## 新增插件

桌面版默认加载 `~/.workagent/extensions`。调试命令可通过 `--extensions /path/to/private/extensions` 或 `WORKAGENT_EXTENSIONS` 添加仓外扩展根目录。每个插件为一个目录，自带 `plugin.toml`、Python 入口及可选配置 Schema。加入扩展目录后重启生效。示例在 [examples](examples/) 下，也可以单独复制到仓外运行。

- 插件依赖 `workagent.spi`。可注册工具、命令、连接器、视图、表格组件和供模拟引擎使用的示例指令。
- 工具和视图 ID 以插件 ID 加句点开头。视图通过相同 Schema 的只读工具取数。首期声明式配置和表单使用扁平的标量 Schema。
- 平台 CLI、MCP、HTTP API 及 SSO 由后续私有插件选择。凭证引用留在配置中，工具只接收业务参数。首版解析器默认报告凭证不可用。
- 配置位于 `~/.workagent/config.toml` 的 `[plugins."<插件 ID>"]`。插件明确声明的可见字段在设置页显示。修改配置后重启加载。
- 会话与工具调用状态存放于 `~/.workagent/workagent.sqlite3`。调试时可使用 `--home` 或 `WORKAGENT_HOME` 指定独立数据目录。

```sh
python3.12 -m workagent doctor --demo --strict
python3.12 -m unittest discover -s tests -v
```

[骨架设计](docs/WorkAgent骨架架构与扩展设计文档.md) · [产品架构](docs/个人工作流Agent架构设计文档.md) · [界面原型](docs/workagent-ui-prototype.html)
