# WorkAgent 骨架架构与插件化扩展设计文档

> 本文件是 `WorkAgent` 的**工程骨架基线**：定义内核、契约（SPI）、基础能力、GUI 宿主与扩展机制。
> 里面不含任何内部平台实现，也不含真实引擎联调——这些都在后续以「新增文件」的方式接入。

| 文档属性 | 说明 |
| :--- | :--- |
| **文档版本** | v1.2（macOS 桌面宿主与应用内通信） |
| **上游文档** | 《个人工作流Agent架构设计文档》v3.1（产品、交互、业务规则基线） |
| **配套基线** | `workagent-ui-prototype.html`（界面唯一视觉与交互基线） |
| **本期范围** | 架子设计 + 基础能力搭建。**不含**内部平台、接口、认证、真实引擎联调 |
| **技术栈** | Python 3.12 / asyncio；macOS 宿主为 AppKit + WKWebView，界面使用 React + TypeScript + Vite |
| **核心约束** | 平台能力通过仓外新增插件目录接入。通用底层能力由上游演进，使用方拉取兼容版本 |
| **交付形态** | 双击启动的 macOS `WorkAgent.app`，配套 Python 核心、示例扩展与诊断 CLI |

---

## 导读：现状盘点、意图与本文的定位

### 现状（盘点于本次评审）

| 资产 | 状态 | 说明 |
| :--- | :--- | :--- |
| `个人工作流Agent架构设计文档.md` v3.1 | 已形成产品设计 | 四层架构、平台接入场景、账号、凭证、记忆与交互 |
| `workagent-ui-prototype.html` | ✅ 2056 行，可交互 | 界面唯一视觉/交互基线（66/34 分栏、日志区、状态栏、AI 面板） |
| `对话内容.txt` | ✅ 483 行 | 需求演进过程（含痛点、限制、方案取舍） |
| **代码** | 已有工程骨架 | Python 运行时、React 工作台与 macOS 桌面宿主 |
| **扩展机制** | 已有首期实现 | 公开契约、插件发现与统一执行入口 |

### 文档分工

产品文档描述日常研发、测试与协同场景，HTML 原型提供布局和交互基线。本文定义首期范围、扩展契约、执行语义和验收用例。内部 API、命令和凭证配置由实施方在私有扩展中维护。

## 0. 架构决策

1. **核心与扩展分仓**。下游新增一个仓外插件目录即可接入。核心独立升级，兼容性由契约测试保障。
2. **业务能力与接入实现分离**。AI 调用查询、发私聊或发提醒等具名操作。插件选择 MCP、平台 CLI 或 HTTP API，并管理对应身份。SSO 属于身份与会话，可供有权访问的平台使用。
3. **统一执行**。AI 工具、快捷命令、界面动作以及未来自动化通过宿主执行入口，由宿主处理审批、取消、结果整理和审计。
4. **声明式 UI 与共享操作**。插件用已有渲染器声明视图。人和 AI 通过同一套动作操作视图、筛选和刷新。
5. **首期只验证骨架**。用 MockEngine、仓外查询插件和模拟写操作插件验证闭环，再接真实引擎、平台和认证。

## 1. 本期目标与验收标准

### 1.1 做什么 / 不做什么

| | 内容 |
| :--- | :--- |
| **本期做** | 插件发现与注册、最小 SPI、工具与命令执行、模拟审批、结构化结果、AI 能力目录、配置与凭证引用、会话及流式状态、声明式工作台、表格与表单、MockEngine、两个仓外示例和契约验收 |
| **后续** | 真实 MCP 服务与平台 CLI、真实 HTTP API、Token 配置和安全存储、SSO 登录与续期、CodeAgent 联调、自定义前端渲染代码、完整自动化与高级记忆 |

> 判断标准：**本期的每一个文件，都应当能回答「它在哪种扩展场景下被插件复用」**。答不上来的，说明它不是骨架，是业务，应推迟。

### 1.2 三条硬约束 → 可验证的验收项

用户提出的三条要求，必须落成**可执行断言**，而不是写在文档里的承诺：

| 编号 | 硬约束 | 验收方式 |
| :--- | :--- | :--- |
| **HC-1** | 下游新增平台时核心与构建配置零改动 | 从干净核心工作区启动，加入仓外插件并验收后，确认整个核心仓的 Git 状态仍干净，含未跟踪文件 |
| **HC-2** | 扩展只能靠新增文件 | `workagent doctor --strict`：校验无「插件需手改 `__init__.py`」「插件需在核心枚举里加值」等违规；扩展目录之外不得出现新增的 Python 文件 |
| **HC-3** | 上游更新与仓外扩展兼容 | 用同一份插件、配置和已有数据依次运行核心 N 与 N+1，验收加载、工具调用和 UI 动作 |

### 1.3 验收标准（AC 清单）

第 10 章是验收项的唯一清单。首期以仓外插件加载、共享 UI 操作、模拟审批和升级兼容的端到端结果为准。

---

## 2. 设计原则

### 2.1 六条原则

| # | 原则 | 具体含义 | 反面案例（禁止） |
| :--- | :--- | :--- | :--- |
| P1 | **内核不识业务** | Kernel 只知道「有工具、有视图、有事件」这类抽象概念，不知道「Bug」「邮件」「MR」是什么 | 内核里出现 `if platform == "jira"` |
| P2 | **单一契约面** | 插件对外只依赖 `workagent.spi`，且 SPI 只做**加法式**演进 | 插件 `import workagent.kernel.registry` |
| P3 | **注册即全能** | 从注册项派生目录、审计字段和设置。AI 暴露范围与执行权限由宿主策略决定 | 每加一个工具要手改 6 个地方 |
| P4 | **声明式优先** | 能用数据描述的（widget 结构、配置 schema、风险等级），不写代码 | 为每种图表写一个 React 组件 |
| P5 | **故障隔离** | 插件是「可失败的部件」，任何插件错误不得升级为核心故障 | 插件异常直接 500 |
| P6 | **单调安全** | 策略只允许**收紧**，不允许插件放宽内核的安全下限 | 插件把 `WRITE` 降级为 `READ` |

### 2.2 开闭原则在本项目的四个落地机制

「对扩展开放、对修改关闭」不是一句口号，它需要**机制**。本项目用四个机制共同保证：

```mermaid
flowchart LR
    A["① 目录约定<br/>放进目录即被发现"] --> E["新能力"]
    B["② 清单声明<br/>manifest 描述元数据"] --> E
    C["③ 贡献点注册<br/>ctx.xxx.register()"] --> E
    D["④ 分层配置<br/>不改码改行为"] --> E
    E --> F["核心零改动"]
```

| 机制 | 解决什么 | 实现要点 |
| :--- | :--- | :--- |
| **① 目录约定** | 「怎么被发现」 | 扫描多个扩展根目录下的 `*/plugin.toml`；也支持 Python entry points（pip 安装形态） |
| **② 清单声明** | 「静态元数据放哪」 | `plugin.toml` 声明 id / 版本 / api_version / 依赖 / 配置 schema / 前端入口 |
| **③ 贡献点注册** | 「动态能力怎么挂」 | `Extension.setup(ctx)` 中调用注册表；内核不 import 任何具体插件模块 |
| **④ 分层配置** | 「行为怎么调」 | 默认值 < 应用配置 < 用户配置 < 环境变量 < 插件实例配置；含 JSON Schema 校验 |

### 2.3 五个反模式（代码评审必查）

1. 在 `workagent/` 内新增 `from .plugins.xxx import ...`。
2. 在内核里新增业务枚举（如 `class Platform(Enum): JIRA, MAIL`）。
3. 在内核设置模型里硬编码某个插件的配置字段。
4. 为了让某个插件能用，修改工具执行管道的分支逻辑（`if tool.name.startswith("bug_")`）。
5. 前端外壳里 `import BugBoard from '../../extensions/hi-bugs/BugBoard'`（应走运行时注册）。

> **两次法则（Rule of Two）**：只有当**第二个**真实用例出现时，才把某能力提升为内核能力并冻结接口。第一个用例先做成扩展。这条规则防止「过度抽象」——本期很容易把没验证过的假设固化成契约。

### 2.4 职责边界

| | 核心维护者 | 插件作者 |
| :--- | :--- | :--- |
| **拥有** | SPI 语义、执行管道、审批策略、协议版本、外壳布局、构建与发布 | 平台客户端、工具实现、widget 数据、视图内容、提示词片段 |
| **禁止** | 在核心写业务分支 | 修改 `workagent/`、`web/shell/`、`AGENTS.md` 静态段 |
| **升级节奏** | 独立发版，向后兼容 | 跟随 `api_version`，一般无需改动 |

---

## 3. 总体架构

### 3.1 分层视图

```mermaid
flowchart TB
    subgraph EXT["扩展层（可插拔 · 只依赖 SPI）"]
        direction LR
        E1["平台扩展<br/>连接器 + 工具 + 视图 + 提示词"]
        E2["能力扩展<br/>新 widget / 命令 / 通知渠道"]
        E3["引擎扩展<br/>CodeAgent / OpenAI 兼容 / Mock"]
    end

    subgraph HOST["宿主层 Host（Web Shell）"]
        direction LR
        H1["AppKit + WKWebView<br/>应用内消息 + Python 进程管道"]
        H2["React 外壳<br/>布局 / 面板 / 插槽 / 渲染器"]
    end

    subgraph CAP["基础能力层 Capabilities（内核内置）"]
        direction LR
        C1["工具执行管道<br/>校验 / 策略 / 审批 / 超时 / 审计"]
        C2["协议与组件库<br/>widget 解析 / 校验 / 目录生成"]
        C3["会话与流式<br/>Session / Run / SSE"]
        C4["配置 / 事件 / 存储 / 记忆 / 产物"]
    end

    subgraph CORE["内核 Kernel"]
        direction LR
        K1["扩展发现与加载"]
        K2["依赖解析与生命周期"]
        K3["注册表与 DI 上下文"]
        K4["故障隔离与健康报告"]
    end

    subgraph SPI["契约层 SPI（唯一公开面）"]
        direction LR
        S["Protocol 定义<br/>Tool / Connector / Widget / View / Command<br/>Engine / Memory / EventSource / Notifier / Policy / Renderer"]
    end

    EXT -->|"只 import 这里"| SPI
    HOST --> CAP
    CAP --> CORE
    CORE --> SPI

    classDef ext fill:#f4ecf7,stroke:#8e44ad,color:#4a235a
    classDef host fill:#e8f4fd,stroke:#4a90d9,color:#1a365d
    classDef cap fill:#eafaf1,stroke:#27ae60,color:#145a32
    classDef core fill:#fef5e7,stroke:#d68910,color:#5b3a08
    class E1,E2,E3 ext
    class H1,H2 host
    class C1,C2,C3,C4 cap
    class K1,K2,K3,K4 core
```

### 3.2 依赖方向（编译期可检查）

```mermaid
flowchart LR
    spi["workagent.spi"] --> none["（无内部依赖）"]
    kernel["workagent.kernel"] --> spi
    caps["workagent.capabilities"] --> spi
    caps --> kernel
    host["workagent.host"] --> caps
    host --> kernel
    ext["extensions/**"] --> spi
    ext -.->|"禁止"| kernel
    ext -.->|"禁止"| caps
    ext -.->|"禁止"| host
```

依赖检查由 `import-linter`（包内分层）+ AST 扫描测试（扩展目录）双重保证，配置见附录 C。

### 3.3 核心域模型

内核只认识这 9 个概念。凡是不在此列的，都是插件的事。

| 概念 | 说明 | 归属 |
| :--- | :--- | :--- |
| `Session` | 一次持续对话的容器，绑定工作场景 | 核心 |
| `Run` | 一次「用户输入 → 引擎推理 → 产出」的执行单元，可中断 | 核心 |
| `Message` | 会话中的一条消息（用户 / Agent / 系统注入） | 核心 |
| `ToolCall` | 一次工具调用及其状态机（pending → running → done/failed/denied） | 核心 |
| `Approval` | 待人工确认的动作，含可编辑字段与风险等级 | 核心 |
| `Artifact` | 大产物（表格 CSV、日志、截图、diff）的句柄 | 核心 |
| `Widget` | 可渲染的结构化数据单元（表 / 图 / 树 / 表单…） | 核心定义信封，插件定义类型 |
| `Event` | 总线上的一条事实（`tool.started`、`approval.requested`…） | 核心 |
| `Extension` | 一个插件实例及其状态 | 核心 |

---

## 4. 目录结构与冻结区

### 4.1 仓库策略：核心仓 + 扩展仓（物理隔离）

```text
Space/HiProject/App/
├── WorkAgent/                    # 可独立更新的核心仓
│   ├── workagent/                # 🔒 冻结区
│   ├── web/                      # 🔒 冻结区（外壳）
│   ├── extensions/               # 仅示例与模板，非用户扩展位置
│   ├── docs/
│   ├── scripts/
│   └── tests/
│
└── WorkAgent-Ext-Hi/             # 内部扩展仓（独立 Git，自己控制版本）
    ├── hi_auth/
    ├── hi_bug_platform/
    └── ...
```

运行时再把两者拼起来：

```text
~/.workagent/
├── config.yaml                   # 用户级配置
├── extensions -> ../../Space/.../WorkAgent-Ext-Hi   # 或直接软链/复制
├── sessions/                     # 会话 JSON
├── memory/                       # 记忆文件
├── artifacts/                    # 大产物
├── logs/                         # 运行日志
├── automation/                   # 自动化状态（预留）
└── vault/                        # 凭证（预留）
```

仓外扩展与上游工作区独立，平台代码和私有配置有自己的版本控制。核心升级的文件冲突由仓库边界解决，运行兼容由 SPI、配置和持久化数据的契约测试解决。插件发现路径由用户在首次安装时配置，后续向该路径新增插件目录即可启用扩展。

### 4.2 核心仓目录树

```text
WorkAgent/
├── pyproject.toml
├── README.md
├── AGENTS.md                          # 静态段：输出协议与调用纪律（由内核拼接目录后生效）
│
├── workagent/                         # 🔒 冻结区（插件禁止 import 内部）
│   ├── spi/                           # 唯一对外契约，按版本保持兼容
│   │   ├── __init__.py                # 公开导出（__all__）
│   │   ├── extension.py               # Extension / ExtensionContext / PluginMeta
│   │   ├── tool.py                    # Tool / ToolResult / ResultKind / Risk
│   │   ├── connector.py               # Connector / ConnectorHealth
│   │   ├── widget.py                  # WidgetSpec / WidgetInstance
│   │   ├── view.py                    # ViewDescriptor / Slot
│   │   ├── command.py                 # Command / CommandArg
│   │   ├── engine.py                  # EngineAdapter / EngineEvent / EngineCapability
│   │   ├── memory.py                  # MemoryBackend / MemoryRecord
│   │   ├── automation.py              # EventSource / ActionHandler
│   │   ├── notifier.py                # Notifier
│   │   ├── policy.py                  # PolicyRule / RiskVerdict
│   │   └── errors.py                  # 受控异常族
│   │
│   ├── kernel/
│   │   ├── discovery.py               # 多根目录扫描 + entry points
│   │   ├── manifest.py                # plugin.toml 解析 + JSON Schema 校验
│   │   ├── lifecycle.py               # 状态机 / 依赖拓扑排序
│   │   ├── context.py                 # ExtensionContext 实现 + 命名空间
│   │   ├── registries.py              # 各贡献点注册表
│   │   ├── isolate.py                 # 故障隔离与健康报告
│   │   └── version.py                 # API_VERSION / 兼容判定
│   │
│   ├── capabilities/
│   │   ├── pipeline.py                # 工具执行管道（核心中的核心）
│   │   ├── approval.py                # 审批状态机 + 策略求值
│   │   ├── protocol/
│   │   │   ├── scanner.py             # 流式 ```json:widget/v1 扫描器
│   │   │   ├── envelope.py            # 信封解析与版本兼容
│   │   │   └── validate.py            # props JSON Schema 校验
│   │   ├── catalog.py                 # AI 组件目录自动生成
│   │   ├── session.py                 # 会话 / Run / 消息持久化
│   │   ├── streaming.py               # SSE 事件编解码
│   │   ├── memory.py                  # 记忆注入管线 + 默认 Markdown 后端
│   │   ├── artifacts.py               # 产物落盘与句柄
│   │   ├── config.py                  # 分层配置 + schema 校验
│   │   ├── events.py                  # 事件总线
│   │   └── audit.py                   # 审计日志
│   │
│   ├── engines/
│   │   └── mock.py                    # MockEngine（本期必备）
│   │
│   ├── host/
│   │   ├── app.py                     # FastAPI 装配
│   │   ├── api/                       # sessions / chat / tools / ui / config / health
│   │   └── static/                    # 前端构建产物
│   │
│   ├── cli.py                         # serve / doctor / new-plugin / docs
│   └── data/                          # 内置静态资源（字体、schema、默认配置）
│
├── web/                               # 🔒 冻结区（前端外壳）
│   ├── shell/                         # React 外壳：布局、面板、会话、命令面板
│   ├── sdk/                           # @workagent/ui-sdk（插件用前端契约）
│   └── vendor/                        # 内网自托管依赖（react、echarts）
│
├── extensions/                        # 示例与模板（上游维护，允许被覆盖）
│   ├── _template/                     # 脚手架母版
│   ├── example_hello/                 # 最小工具示例
│   └── example_demo_platform/         # 完整平台示例（连接器+工具+widget+视图+命令）
│
├── docs/
└── tests/
    ├── unit/
    ├── contract/                      # SPI 一致性测试
    └── acceptance/                    # AC-1 ~ AC-8 自动化
```

### 4.3 冻结区的三道门

| 门 | 手段 | 触发时机 |
| :--- | :--- | :--- |
| **静态门** | `scripts/assert_core_untouched.py` + CI | 每次提交 / 每个 AC 测试 |
| **编译门** | `import-linter` 分层契约 | `pytest`、CI |
| **运行门** | `workagent doctor` 校验插件 manifest、api_version、重名、循环依赖 | 启动时 + 手动 |

---

## 5. 扩展内核（Extension Kernel）

### 5.1 发现机制与冲突处理

内核按以下顺序扫描，**重复 ID 的插件报告诊断并停用冲突项**。用户插件不能占用核心保留 ID：

| 优先级 | 根目录 | 来源 | 典型用途 |
| :--- | :--- | :--- | :--- |
| 1（最低） | `<package>/data/builtin_extensions/` | 随核心发布 | 内核自带的最小能力（几乎为空） |
| 2 | `<project>/extensions/` | 核心仓 | 示例与模板，`git pull` 时可被更新 |
| 3 | `~/.workagent/extensions/` | 用户环境 | **内部平台扩展的主要位置** |
| 4 | `WORKAGENT_EXTENSIONS`（PATH 风格，`:` 分隔） | 环境变量 | 多仓并存 / CI |
| 5 | Python entry points（组 `workagent.extensions`） | pip 安装包 | 分发包形态 |

判定规则：

- 一个目录只要含 `plugin.toml`，即视为插件根；**不再递归向下**（避免误扫 `node_modules`）。
- 目录名不参与身份判定，**身份只由 `plugin.toml` 的 `id` 决定**（可随意改名、移动）。
- 扫描是**惰性**的：只读 manifest，不 import 模块；仅在依赖满足且启用时才 import（启动速度可控）。

### 5.2 插件清单 `plugin.toml`

```toml
[plugin]
id          = "hi.bug_platform"          # 反向域名，全局唯一
name        = "内部缺陷平台"
version     = "0.3.0"
api_version = 1                          # 依赖的 SPI 主版本
description = "缺陷查询、看板与批量状态流转"
author      = "helchan"

requires       = ["hi.auth"]             # 依赖的其他插件 id（拓扑排序）
enabled        = true                    # 默认启用；可被用户配置覆盖
isolation      = "inprocess"             # inprocess | subprocess（预留）
min_core       = ">=1.0,<2.0"            # 核心版本约束（语义化）

[entry]
python = "hi_bug_platform.extension:BugPlatformExtension"
ui     = "ui/index.js"                   # 可选：前端 ESM 入口（相对插件目录）

[engine]
requires_capabilities = ["tools", "streaming"]   # 引擎能力门槛，不满足则降级/禁用

[config]
schema = "config.schema.json"            # JSON Schema，驱动设置面板自动生成
defaults = { poll_interval = 60 }

[permissions]
network = ["*.hi.internal"]              # 声明式网络范围（审计与文档用）
filesystem = "workspace"                 # none | workspace | any
```

### 5.3 生命周期与状态机

```mermaid
stateDiagram-v2
    [*] --> Discovered: 扫描到 plugin.toml
    Discovered --> Invalid: manifest/ schema 校验失败
    Discovered --> Disabled: enabled=false 或 用户禁用
    Discovered --> Pending: 依赖未满足
    Pending --> Resolved: 依赖就绪
    Discovered --> Loaded: import 成功
    Resolved --> Loaded: import 成功
    Loaded --> Ready: setup(ctx) 成功
    Loaded --> Failed: import/setup 抛异常
    Ready --> Stopped: 显式停用 / 关闭
    Stopped --> [*]
    Failed --> [*]
    Invalid --> [*]
    Disabled --> [*]
```

启动流程（严格顺序）：

1. **扫描**：收集所有 manifest，构建 `id → manifest` 映射。
2. **校验**：JSON Schema 校验；`api_version` 兼容判定；`id` 唯一性；`min_core` 约束。
3. **拓扑排序**：按 `requires` 解析依赖；缺失依赖或循环依赖只停用受影响的插件及其依赖者。
4. **import**：逐个导入 `entry.python`；异常 → `Failed`，继续下一个（隔离）。
5. **setup**：调用 `Extension.setup(ctx)`，暂存该插件的全部贡献。校验成功后一次性发布，失败时撤销暂存项并释放资源。
6. **freeze**：注册表进入**只读模式**（`registry.freeze()`），此后禁止注册——防止运行期动态注入导致不可预测行为。
7. **ready**：生成 AI 目录、健康报告、事件 `extension.ready`。

> **注册窗口期**的设计很重要：它让「启动后」的注册表是稳定的，UI 与提示词目录可以安全缓存。

### 5.4 `ExtensionContext` API

插件能拿到的启动时可用的注册能力如下：

| 成员 | 类型 | 说明 |
| :--- | :--- | :--- |
| `ctx.tools` | `ToolRegistry` | 注册工具定义。已注册工具由宿主执行入口调用 |
| `ctx.connectors` | `ConnectorRegistry` | 注册与获取平台连接（跨插件复用） |
| `ctx.widgets` | `WidgetRegistry` | 注册 widget 类型（含 props schema 与示例） |
| `ctx.views` | `ViewRegistry` | 注册整屏视图（左侧画布导航项） |
| `ctx.commands` | `CommandRegistry` | 注册命令（输入框 `/` 面板、图表交互动作） |
| `ctx.engines` | `EngineRegistry` | 注册引擎适配器 |
| `ctx.memory` | `MemoryRegistry` | 注册记忆后端 |
| `ctx.automation` | `AutomationRegistry` | 注册事件源与动作（本期仅接口） |
| `ctx.notifiers` | `NotifierRegistry` | 注册通知渠道（本期仅接口） |
| `ctx.policies` | `PolicyRegistry` | 注册策略规则（**只能收紧**） |
| `ctx.config` | `PluginConfig` | 本插件配置的 typed 访问，含 schema 校验 |
| `ctx.storage` | `NamespacedStorage` | KV + SQLite 表 + 产物，命名空间自动加 `plugin_id` 前缀 |
| `ctx.log` | `logging.Logger` | 已带 `[plugin_id]` 前缀 |
| `ctx.events` | `EventBus` | `emit` / `subscribe`（跨插件解耦用） |
| `ctx.artifacts` | `ArtifactStore` | 大产物落盘，返回句柄 |
| `ctx.api_version` | `int` | 供插件自行做兼容分支 |
| `ctx.meta` | `PluginMeta` | id / 版本 / 根目录 |

连接器运行上下文提供凭证引用解析接口。首期返回模拟结果或未配置状态，真实提供方及存储后续接入。注册阶段只声明凭证引用，不解析或读取凭证。

**命名空间规则**（防止跨插件冲突）：

- 工具名：`<namespace>.<name>`，正则 `^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$`；`namespace` 默认由插件 `id` 的最后一段推导，可显式声明。
- widget 类型、视图 id、命令 id 同理带命名空间。
- 存储 key、SQLite 表名、日志 logger 名，由 `ctx.storage` / `ctx.log` 自动加前缀，插件**无法**越界访问。

### 5.5 故障隔离矩阵

| 故障点 | 表现 | 处理 | 用户可见性 |
| :--- | :--- | :--- | :--- |
| manifest 非法 | 插件不可加载 | 记 `Invalid`，其余继续 | 状态栏橙点 + `doctor` |
| import 异常 | 插件功能缺失 | 记 `Failed`，捕获 traceback | 状态栏橙点 + `doctor` |
| `setup` 异常 | 上述 | 同上 | 同上 |
| 工具运行异常 | 单次调用失败 | 转成结构化 `ToolResult.error` 返回引擎（**不抛给上层**） | 对话内红色步骤条，模型可重试 |
| 工具超时 | 调用被取消 | `asyncio.wait_for` + 取消传播 | 步骤条标记「超时」 |
| widget schema 校验失败 | 该块降级 | 渲染为「原始数据卡」 | 前端提示「该组件格式不合法」 |
| 前端插件加载失败 | 该视图缺失 | 捕获 `import()` 异常，视图标记不可用 | 视图切换器显示禁用态 |
| 内存/结果过大 | 截断 | 超过阈值转 Artifact | 对话内显示「已存为产物」 |

### 5.6 API 版本与兼容策略

| 项 | 规则 |
| :--- | :--- |
| `API_VERSION` | 整数，初始 `1`；**仅在破坏性变更**时 +1 |
| 兼容窗口 | 核心同时支持 `N` 与 `N-1`，至少 2 个 minor 版本后移除 `N-1` |
| 兼容扩展 | 新增可选能力或字段可沿现有主版本演进。给现有 Protocol 增加必实现方法属于破坏性变更 |
| 破坏性变更 | 改方法签名、改语义、删字段 → 升版本 + 提供迁移说明 |
| 弃用机制 | `@spi.deprecated(since="1.2", remove_in="2.0")`，运行期 warning |
| 前端 | `window.WorkAgentUI.register({ apiVersion: 1 })`，不匹配则拒绝挂载并提示 |

---

## 6. 契约层 SPI

> 这是整份设计的**核心资产**。SPI 一旦冻结，后续所有平台接入都是「实现某个 Protocol + 注册」。设计 SPI 时只问一句：**它描述的是「能力」，还是「某个平台」？** 只允许前者。

### 6.1 扩展点总览

首期稳定插件入口、工具与命令、连接器生命周期、凭证引用、视图与组件声明和引擎适配。记忆、自动化、通知与自定义渲染列为后续演进方向，由真实用例验证接口。

| # | 扩展点 | 解决的问题 | 接入平台的典型用法 |
| :--- | :--- | :--- | :--- |
| 1 | `ToolProvider` | AI 能调用什么 | 查询 Bug、发邮件、跑回归 |
| 2 | `Connector` | 怎么连、连上了吗 | 平台客户端 + 健康检查 + 鉴权句柄 |
| 3 | `WidgetProvider` | 数据怎么显示 | 自定义图表 / 看板 / diff |
| 4 | `ViewProvider` | 整屏页面 | 「缺陷看板」视图 |
| 5 | `CommandProvider` | 一键动作 | `/daily-sync`、图表下钻 |
| 6 | `EngineAdapter` | 谁在思考 | CodeAgent / OpenAI 兼容 / Mock |
| 7 | `MemoryBackend` | 记忆存哪 | Markdown / 向量库 |
| 8 | `EventSource` | 事件从哪来 | webhook / 轮询 |
| 9 | `ActionHandler` | 事件触发什么 | 通知 / 打分 |
| 10 | `Notifier` | 通知发到哪 | IM / 邮件 |
| 11 | `PolicyRule` | 风险怎么判 | 内部平台写入前加严 |
| 12 | `Renderer`（前端） | 组件怎么画 | 自定义 widget 的 React 实现 |

### 6.2 ToolProvider

```python
# workagent/spi/tool.py
from dataclasses import dataclass
from enum import Enum
from typing import Any, Protocol, runtime_checkable

class Risk(str, Enum):
    READ = "read"              # 只读，自动放行
    WRITE = "write"            # 外部状态变更，必须审批
    DESTRUCTIVE = "destructive"# 不可逆，审批 + 强确认

class ResultKind(str, Enum):
    TEXT = "text"; TABLE = "table"; CHART = "chart"; TREE = "tree"
    DIFF = "diff"; FORM = "form"; FILES = "files"; STEPS = "steps"; JSON = "json"

@dataclass
class ToolResult:
    kind: ResultKind
    payload: Any
    summary: str = ""            # 给模型的一句话结论（省 token）
    widget: str | None = None    # 可选：指定渲染类型，缺省按 kind 映射
    artifact: str | None = None  # 超限内容落盘后的句柄
    error: str | None = None     # 非 None 表示失败（不抛异常）
    retryable: bool = False

@runtime_checkable
class Tool(Protocol):
    name: str                    # "bug_platform.query"
    description: str             # 给模型看的用途说明（一句话）
    input_schema: dict           # JSON Schema
    risk: Risk
    idempotent: bool
    timeout_s: float | None      # 覆盖默认超时

    async def run(self, args: dict, ctx: "ToolContext") -> ToolResult: ...
    def preview(self, args: dict) -> dict | None:
        """可选：为审批卡提供可编辑预览（字段 → 当前值）。默认返回 None。"""
```

`ToolContext` 提供 `connectors`（取平台客户端）、`config`、`logger`、`artifacts`、`dry_run`。

**关键点**：`ToolResult` 是**形状化**的，不是裸 dict。这带来两个好处：① 内核能自动把它渲染成表格/图表，插件无需懂前端；② 模型看到的是精简摘要而非原始 JSON，省 token 且降低幻觉。

### 6.3 Connector 与平台接入

```python
@runtime_checkable
class Connector(Protocol):
    name: str                    # "hi.bug_platform"
    async def health(self) -> "ConnectorHealth": ...
    async def close(self) -> None: ...

class ConnectorHealth(NamedTuple):
    ok: bool
    checked_at: datetime
    detail: str = ""
```

连接器管理平台会话、客户端生命周期和健康状态。工具定义业务参数、结果与副作用。平台 SDK、MCP 工具名、CLI 子命令、HTTP 端点和认证细节由插件负责。核心统一处理具名操作及其结果。

| 维度 | 由谁提供 | 设计约束 |
| :--- | :--- | :--- |
| 平台能力走 MCP | 插件调用平台提供的 MCP 服务，将已选工具映射为本地具名操作 | 工具暴露范围、输入、结果和风险由本地注册定义。服务端元数据用于适配，实际执行受宿主策略约束 |
| 平台能力走 CLI | 插件封装平台提供的命令，例如聊天 CLI 的私聊操作 | 插件固定可执行程序和子命令，通过结构化参数调用。输出、超时、退出码和认证状态由插件归一化 |
| 平台能力走 HTTP API | 插件封装有明确权限的接口，例如机器人 X 的提醒接口 | 平台适配器持有方法、路由和请求响应映射。调用时按配置解析凭证引用，由适配器将凭证注入该接口请求 |
| 登录态使用 SSO | 认证提供方取得并维护会话，获准的插件按需使用 | SSO 是认证方式，可与平台 API、MCP 服务或网页会话组合，前提是对应服务支持。有效范围由应用、域、账号及平台权限决定 |
| 本机既有账号或服务账号 | 由平台 CLI 或认证提供方管理对应身份 | 插件声明使用的身份及授权范围。CLI 自管登录态、个人 Token、机器人 Token 和 SSO 会话分别管理 |

同一平台可以有多条接入路径。聊天插件可注册「发私聊」并使用已登录的官方 CLI，再注册「发送提醒」并使用机器人 API。前者以 CLI 登录账号的身份发送，后者以机器人 X 的身份给本人或获准的其他收件人发送。两条能力分别声明权限、配置、审批预览和审计身份，执行期间不得自动切换通道或发送身份。

一个插件可声明多个连接实例，每个能力绑定一个实例。下例只是插件私有配置的形状，入口字段由该插件的配置 Schema 声明。

```toml
[connections.chat_account]
adapter = "chat_cli"
account_alias = "work_account"

[connections.reminder_bot]
adapter = "robot_http"
credential_ref = "robot_x"

[bindings]
send_private_message = "chat_account"
send_reminder = "reminder_bot"
```

同一能力若允许用户选择发送身份，在操作开始前明确选定，并纳入审批与审计。配置项只引用凭证槽位，凭证由声明的提供方保管。

首期固定连接器生命周期、凭证引用和执行结果的最小契约。等真实插件提炼出复用需求，上游再提供 MCP、CLI 或 HTTP 共用客户端。私有插件可以先自带适配器，并在测试中注入本地替身。AI 工具目录只暴露有明确业务语义的已注册操作。

### 6.4 WidgetProvider

```python
@runtime_checkable
class WidgetProvider(Protocol):
    type: str                    # "hi.bug_kanban"
    title: str
    props_schema: dict           # JSON Schema：约束 props，校验入口
    example: dict                # 给模型看的示例（自动进提示词目录）
    fallback: str = "json"       # props 校验失败时的降级类型
    result_kinds: tuple[ResultKind, ...] = ()   # 可承接哪些 ToolResult
    renderer_id: str                           # 已存在的宿主渲染器
```

声明式组件需显式指定宿主已有的渲染器。组件类型、Schema 和示例用于验证数据及生成 AI 目录。后续 UI SDK 可新增渲染器。

### 6.5 ViewProvider / Slot

```python
@runtime_checkable
class ViewProvider(Protocol):
    id: str                      # "hi.bugs.board"
    title: str                   # 顶部视图菜单显示
    icon: str = "grid"
    order: int = 100
    filter_schema: dict          # 查询参数与筛选控件的描述
    query_tool_id: str           # 由宿主调用的已注册只读工具
    widgets: tuple[str, ...]     # 使用已有渲染器的组件声明 ID
```

视图声明筛选 Schema、组件与取数工具，宿主负责权限、加载、刷新和失败状态。运行时自定义前端代码留到后续。

### 6.6 CommandProvider

```python
@runtime_checkable
class Command(Protocol):
    id: str                      # "daily_sync"
    title: str                   # "每日汇总"
    description: str
    args_schema: dict | None     # 有参数时弹表单（由 schema 生成，不写 UI）
    async def run(self, args: dict, ctx) -> ToolResult: ...
```

命令可以从界面、快捷面板或 AI 能力目录触发。命令声明目标、参数、结果和可用来源，由宿主执行入口统一校验与记录。审批响应由用户通过审批接口提交，通用 AI 动作权限与审批权限分别管理。

### 6.7 EngineAdapter

```python
class EngineCapability(str, Enum):
    STREAMING = "streaming"; TOOLS = "tools"
    ABORT = "abort"; MODEL_SELECT = "model_select"; SESSION_RESUME = "session_resume"

@runtime_checkable
class EngineAdapter(Protocol):
    name: str                    # "mock" / "codeagent.serve" / "codeagent.pty"
    capabilities: frozenset[EngineCapability]

    async def create_session(self, seed: "SessionSeed") -> str: ...
    def send(self, session_id: str, run_id: str, message: str) -> AsyncIterator["EngineEvent"]: ...
    async def submit_tool_result(self, run_id: str, tool_call_id: str, result: "ToolResult") -> None: ...
    async def abort(self, session_id: str) -> None: ...
```

支持结构化工具调用的适配器发出携带 `run_id`、`tool_call_id`、工具 ID 和参数的事件。宿主处理调用并按同一 ID 回传结果、拒绝或失败，引擎继续当前 Run。审批由宿主负责。只有文本流的引擎降级为对话与展示。首期由 MockEngine 验收这条回路。

### 6.8 其余扩展点（简要）

| 扩展点 | 关键方法 | 设计要点 |
| :--- | :--- | :--- |
| `MemoryBackend` | `load(scope) -> str`、`append(record)`、`search(q, k)` | 默认 Markdown 后端；向量库作为替换实现，不是内核依赖 |
| `EventSource` | `async def poll() -> AsyncIterator[Event]`、`subscribe_webhook()` | 归一化事件在适配器内完成，内核只见标准 `Event` |
| `ActionHandler` | `id`、`risk`、`async run(event)` | 走同一条审批管道，不另开通道 |
| `Notifier` | `channel`、`async send(msg)` | 去重/冷却在核心实现，渠道只负责投递 |
| `PolicyRule` | `evaluate(call) -> RiskVerdict` | **只能上调风险**：按 `READ < WRITE < DESTRUCTIVE` 取较高等级 |
| `Renderer`（前端） | `{ type, propsSchema, component }` | 通过 slot 注册，见 §8.4 |

### 6.9 Extension 入口

```python
# hi_bug_platform/extension.py
from workagent.spi import Extension, ExtensionContext

class BugPlatformExtension(Extension):
    def setup(self, ctx: ExtensionContext) -> None:
        client = BugClient(ctx.config)                  # 平台客户端
        ctx.connectors.register(BugConnector(client))
        ctx.tools.register(QueryBugs(client))
        ctx.tools.register(UpdateBugStatus(client))     # risk=WRITE，自动获得审批
        ctx.widgets.register(BugKanbanWidget())
        ctx.views.register(BugBoardView(client))
        ctx.commands.register(OpenBugCommand(client))
        ctx.policies.register(BugWritePolicy())         # 只能收紧
```

**这 10 行就是一个完整平台扩展的全部「接线」**。没有继承框架、没有元类魔法、没有装饰器扫描——显式、可读、可断点调试。

---

## 7. 基础能力（内核内置）

### 7.1 工具执行管道

所有注册到 WorkAgent 的业务工具和命令通过宿主执行入口。视图刷新调用已登记的只读工具。工具在校验、策略和审批之后才访问连接器。CodeAgent 原生工具由引擎自身的权限机制管理。

```mermaid
sequenceDiagram
    autonumber
    participant E as Engine / 调用方
    participant K as ToolPipeline
    participant P as Policy
    participant H as Approval Gate
    participant T as Plugin Tool
    participant A as Audit / Events

    E->>K: call(name, args)
    K->>K: 解析工具 + JSON Schema 校验 args
    K->>P: effective_risk(declared, rules)
    P-->>K: risk
    alt risk ≥ WRITE
        K->>H: 创建 Approval（含 preview）
        H-->>K: approve / modify / deny
    end
    K->>T: run(args, ctx) [timeout, cancel]
    T-->>K: ToolResult
    K->>K: normalize（截断 / 转 artifact / 脱敏）
    K->>A: 审计记录 + tool.finished 事件
    K-->>E: 结构化结果（永不抛异常）
```

管道统一处理 6 件事，插件完全不必操心：

1. **参数校验**：JSON Schema，失败即返回可读错误给模型（模型可自纠）。
2. **风险判定**：在声明风险与策略风险中取显式等级最高的一项。
3. **审批**：`WRITE` 及以上挂起；支持 payload 编辑后放行；审批界面不可用时拒绝执行受审批的外部写操作。
4. **超时与取消**：`asyncio.wait_for`；用户点 Stop 时取消传播到插件协程。
5. **结果规整**：先脱敏，再按体积限制生成摘要或产物引用。
6. **审计与事件**：记录调用来源、动作、连接实例、脱敏身份、执行状态和耗时。

### 7.2 风险分级与审批

| 等级 | 判定 | 行为 |
| :--- | :--- | :--- |
| `READ` | 只读查询 | 自动放行，记审计 |
| `WRITE` | 外部状态变更 | 挂起 → 审批卡（可编辑 payload）→ 放行/拒绝 |
| `DESTRUCTIVE` | 不可逆 | 同上 + 二次确认（输入确认词） |

**风险只升不降**。按显式等级顺序 `READ < WRITE < DESTRUCTIVE` 取最高级，枚举的字符串值用于序列化。插件策略可以加严宿主要求。

审批由宿主根据实际工具调用创建。审批卡绑定操作 ID、执行身份、目标、参数和调用 ID。用户更改参数后重新校验和评估风险。发私聊或发提醒属于 `WRITE`，给本人和他人发送均按同一策略。预览展示发送身份、收件人和待发送内容。模型输出的文本和代码块只用于呈现。

插件将底层失败归一为 `auth_required`（需登录或配置凭证）、`permission_denied`（当前身份无权限）、`unavailable`、`timeout` 或 `outcome_unknown`（请求可能已提交但未确认结果）。写操作出现 `outcome_unknown` 时，先查询执行结果或交由人确认。仅在平台支持幂等且沿用原幂等键时才可自动重试。

### 7.3 结构化输出协议 v1

引擎在文本流中输出带类型信封的代码块，内核流式扫描、校验、转为前端事件：

````markdown
```json:widget/v1
{
  "widget": "bar_chart",
  "title": "本周各模块提测 Bug 分布",
  "props": {
    "x": "模块",
    "series": ["严重", "一般"],
    "rows": [
      {"模块": "订单中心", "严重": 2, "一般": 8},
      {"模块": "支付网关", "严重": 0, "一般": 3}
    ]
  },
  "actions": [
    {"type": "prompt", "label": "只看严重", "text": "只列严重 Bug 明细"},
    {"type": "command", "label": "导出", "id": "export_csv"}
  ]
}
```
````

设计要点：

| 要点 | 说明 |
| :--- | :--- |
| **类型在信息串里** | `json:widget/v1` 让解析器一眼判定版本，无需先解析 JSON |
| **`props` 与 `widget` 分离** | `widget` 是类型（决定渲染器），`props` 是数据（受 schema 约束） |
| **`actions` 通用化** | `prompt` 回灌给 Agent，`command` 调命令；同一机制支撑「图表下钻」 |
| **未知类型降级** | 渲染为「原始数据卡 + 类型名」，支持历史内容展示 |
| **解析失败降级** | JSON 非法 → 按 Markdown 代码块原样展示，记 warning |
| **向下兼容** | v3.1 的 `json:ui-widget` 由 `envelope.py` 归一化为 v1，旧提示词不失效 |

### 7.4 AI 组件库与目录自动生成

AI 能力目录从已启用的注册项派生，按当前会话作用域列出业务工具、可渲染组件与可操作的界面动作。

| 层 | 内容 | 生成方式 |
| :--- | :--- | :--- |
| **L1 结果形状** | `text/table/chart/tree/diff/form/files/steps/json` | 内核常量，工具返回 `ResultKind` 即被正确渲染 |
| **L2 Widget 目录** | 每个 widget 的 `type / title / props_schema / example` | 启动时由 `WidgetRegistry` 遍历生成 |
| **L3 工具与动作目录** | 具名业务工具、可见视图、筛选字段与界面动作 | 宿主根据当前会话与工作台范围派生，适配器提供给引擎 |

生成的目录形如（自动产出，不要手改）：

```markdown
### bug_platform.query   [read]
查询内部缺陷平台的 Bug 列表
参数: {"project?": "string", "status?": "enum[open,closed]"}
返回: table

### widget: hi.bug_kanban
缺陷看板（按状态分列的卡片墙）
props: {"columns": "string[]", "items": "BugItem[]"}
示例: {"columns": ["待处理","处理中"], "items": [...]}
```

注入策略（按引擎能力降级）：

1. 引擎支持「额外指令文件」→ 指向 `~/.workagent/runtime/catalog.md`；
2. 否则在会话首轮以**隐藏系统消息**注入（与记忆注入共用管线）；
3. MockEngine 直接读该文件。

### 7.5 配置系统

**优先级**（后者覆盖前者）：

```text
内核默认值 < <repo>/config/app.yaml < ~/.workagent/config.yaml
        < 环境变量 WORKAGENT_* < 插件实例配置 < 运行时 GUI 设置
```

平台连接配置由插件的 Schema 定义，可包含连接实例、能力绑定、账号别名和 `credential_ref`。引用只表示凭证槽位。私有配置保留凭证引用。模型可见参数只包含业务输入，界面事件和审计只记录必要的连接标识及脱敏身份。连接器按自身、目标和用途解析凭证。CLI 自管登录态时使用其已配置账号。

两类配置：

| 类型 | 位置 | 是否入版本库 |
| :--- | :--- | :--- |
| **工程配置** | `config/app.yaml` | 是（团队共享） |
| **个人偏好** | `~/.workagent/config.yaml` | 否 |

**Schema 驱动的设置面板**：插件在 `plugin.toml` 里声明 `config.schema = "config.schema.json"`，前端读 `/api/config/schema?plugin=hi.bug_platform` **自动渲染分节与控件**。

```json
{
  "type": "object",
  "properties": {
    "base_url": { "type": "string", "title": "平台地址", "format": "uri" },
    "poll_interval": { "type": "integer", "title": "轮询间隔(秒)", "minimum": 10, "default": 60 },
    "default_project": { "type": "string", "title": "默认项目" }
  },
  "required": ["base_url"]
}
```

→ 插件设置由自己的 Schema 驱动（AC-1）。新插件自带 Schema，已有插件可在仓外更新自己的 Schema。

### 7.6 事件总线与审计

- 事件命名：`<域>.<动作>`，如 `tool.started`、`tool.finished`、`approval.requested`、`extension.ready`。
- 事件**只增不改**：载荷加字段允许，删字段禁止。
- 审计与事件分离：事件给 UI 与插件订阅（可丢），审计落盘给排障（不可丢）。
- 日志来源前缀必须带 `[plugin_id]`，与 v3.1 §3.4 的日志区配色规则一致。

### 7.7 存储与产物

| 能力 | 接口 | 隔离方式 |
| :--- | :--- | :--- |
| KV | `ctx.storage.get/set` | key 前缀 `plugin_id:` |
| 结构化 | `ctx.storage.table(name)` | 表名自动 `plugin_id__name` |
| 大产物 | `ctx.artifacts.put(bytes, meta)` | `~/.workagent/artifacts/<plugin_id>/` |
| 会话 | 内核实现在 `sessions/`，插件只读 | 插件不得直接写 |

迁移由插件负责（`ctx.storage.schema_version` + 自身迁移函数），内核不代管插件表结构。

### 7.8 会话与流式

```mermaid
flowchart LR
    U["用户输入"] --> R["Run 创建"]
    R --> I["注入：记忆 + 组件目录 + 纪律"]
    I --> E["EngineAdapter.send()"]
    E --> S["EngineEvent 流"]
    S --> PS["协议扫描器"]
    PS -->|"text delta"| SSE1["chat.delta"]
    PS -->|"tool call"| P["工具管道"]
    P --> SSE2["tool.started/finished"]
    PS -->|"widget 块"| SSE3["widget.ready"]
    SSE1 --> FE["前端"]
    SSE2 --> FE
    SSE3 --> FE
```

- 传输：桌面版使用进程管道推送状态快照。HTTP 调试宿主可用 SSE 传递同一份快照。
- 事件类型收敛为 6 种：`chat.delta` / `tool.*` / `widget.ready` / `approval.requested` / `run.finished` / `log.line`。
- 中断：`POST /api/runs/{id}/abort` → 取消 asyncio 任务 → 调用引擎 `abort()`。

### 7.9 记忆注入管线

本期只做**管线**，不做高级检索：

1. 会话创建 → 读取记忆后端 `load(scope)`。
2. 与组件目录、静态纪律拼装为注入块。
3. 作为隐藏消息插入首轮（或写入引擎支持的指令文件）。
4. 后续记忆写入通过已注册工具完成，由宿主执行策略判定。

后端默认 `MarkdownFiles`（`profile_and_env.md` / `lessons_learned.md` / `work_log.jsonl`），向量库后续作为替换实现（`MemoryBackend`）。**内核不依赖任何向量库**。

---

## 8. GUI 技术栈选型（结论与论证）

### 8.1 约束条件（选型必须同时满足）

1. **UI 也必须可插件化**：新增一个平台视图/图表，不能改外壳代码。
2. **高信息密度**：左 66% 工作区（多 Tab 画布 + 可折叠日志 + 状态栏）/ 右 34% AI 面板，四条可拖拽分界线（v3.1 §3.4）。
3. **强交互**：流式渲染、审批卡内联编辑、图表下钻、命令面板、日志搜索。
4. **内网可交付**：依赖可自托管，不依赖 CDN；`npm` 需走内部镜像。
5. **单人维护成本低**：一个人要能长期迭代。

### 8.2 候选方案

| 候选 | 对本项目的适用性 |
| :--- | :--- |
| FastAPI + React / Vue | 均可持有同一套共享 UI 状态并渲染声明式插件视图，适合高密度工作台与独立构建 |
| Streamlit / Chainlit / NiceGUI | 适合快速搭建页面或聊天体验。是否用于终态，需要验证分栏交互、流式渲染和共享动作的状态模型 |
| PySide6 | 适用于 GUI 也必须由 Python 实现的场景，可复用同一套操作和状态契约 |

### 8.3 推荐技术栈

macOS 桌面版通过 AppKit 管理窗口与应用生命周期。WKWebView 从应用包载入 React + TypeScript + Vite 构建产物，经应用内消息桥与 Python 子进程通信。关掉主窗口或退出应用时，后台清理会话运行和连接后退出。FastAPI 保留为开发调试宿主，复用同一组工作台动作与状态。首期通过声明式视图、表格和表单验证扩展契约。

### 8.4 前端扩展模型

首期实现声明式插槽与渲染器。下列 ESM、React 共享依赖和自定义插槽属于后续 UI SDK 的备选设计。

**Slot 注册表**（外壳中固定存在，永不删除，只增不减）：

| Slot | 位置 | 用途 |
| :--- | :--- | :--- |
| `shell.header.actions` | 菜单栏右侧（铃铛左侧） | 新增图标按钮 |
| `shell.statusbar.left` | 状态栏左端（预留区） | 新增状态项 |
| `shell.statusbar.right` | 状态栏右端 | 追加状态项（`v3.1 §3.4` 已预留规则） |
| `view.nav` | 视图菜单 | 新增整屏视图 |
| `view.primary` | 内容画布 | 视图渲染 |
| `session.actions` | 会话标题栏 | 图标按钮 |
| `chat.message.toolbar` | 消息操作区 | 「记住这条」等 |
| `approval.card` | 审批卡 | 自定义预览渲染 |
| `settings.section` | 设置面板 | 配置分节 |
| `widget.renderer` | 画布 | 自定义 widget 类型 |
| `command.palette` | `/` 命令面板 | 命令项 |
| `notification.item.actions` | 通知条目 | 快捷动作 |

**运行时加载**：

```ts
// web/shell/src/plugins/loader.ts（核心，一次性）
const mods = await fetch('/api/ui/plugins').then(r => r.json());
for (const m of mods) {
  try {
    const mod = await import(/* @vite-ignore */ m.entry);   // 插件自带 ESM 包
    if (mod.apiVersion !== UI_API_VERSION) throw new Error('api mismatch');
    mod.register(window.WorkAgentUI);                        // 插件自行注册 slot
  } catch (e) {
    markUnavailable(m.id, e);                                // 隔离，不白屏
  }
}
```

**React 单例问题**（必须处理，否则 hooks 报错）：通过 **import map** 让插件包共享同一份 React：

```html
<script type="importmap">
{ "imports": {
    "react": "/vendor/react.js",
    "react-dom": "/vendor/react-dom.js",
    "@workagent/ui-sdk": "/vendor/ui-sdk.js"
} }
</script>
```

插件用 `vite build --format esm`，并把上述三项设为 `external`。`web/vendor/` 自托管，不依赖 CDN（满足内网约束）。

### 8.5 两级 UI 扩展（大部分插件止步于第一级）

| 级别 | 形式 | 谁能用 | 覆盖场景 | 需要前端能力 |
| :--- | :--- | :--- | :--- | :--- |
| **L1 声明式** | 输出 `widget/v1` 结构块；或注册 `WidgetProvider`（6 个字段） | 任何 Python 插件 | 表格、柱/折/饼图、树、Kanban、Diff、表单、文件列表、步骤条 | **不需要** |
| **L2 代码级（后续）** | 提供 `ui/index.js`，注册自定义 Renderer / View | 复杂面板（如可视化编排器、时序对比） | 内置渲染器无法表达的特殊交互 | 需要 |

**渲染器演进清单**。首期实现表格、表单和失败降级，其余由后续真实用例驱动。

| widget | 用途 | 典型来源 |
| :--- | :--- | :--- |
| `data_table` | 可排序/筛选/导出 CSV 的表格 | `ResultKind.TABLE` |
| `bar_chart` / `line_chart` / `pie_chart` | 统计图（ECharts） | `ResultKind.CHART` |
| `kanban` | 分列卡片墙 | Bug/任务看板 |
| `tree` | 用例树、目录树 | `ResultKind.TREE` |
| `diff` | 代码/Schema 对比（Monaco） | 变更评审 |
| `form` | 审批卡与参数表单（由 schema 生成） | 审批、命令参数 |
| `files` | 产物/截图/附件列表 | `ResultKind.FILES` |
| `steps` | 执行步骤条 | 工具调用序列 |
| `fallback` | 未知类型或插件移除时兜底 | AC-5 |

### 8.6 工作台布局与共享操作

首期按原型提供左侧工作区、右侧 AI 面板及日志区，实现视图导航、表格、筛选、加载反馈、会话流和审批表单。真实平台状态、登录及专项视图在对应插件接入后出现。

| 动作 | 状态与结果 |
| :--- | :--- |
| `ui.get_state` | 返回当前视图、可操作组件、已生效筛选和加载状态 |
| `ui.open_view` | 按视图 ID 切换当前工作台 |
| `ui.set_filters` | 按视图的筛选 Schema 校验后更新控件与查询状态 |
| `ui.refresh` | 以当前筛选调用只读查询工具，更新原表格并返回成功、失败或取消 |

用户按钮和 AI 使用同一动作处理器，宿主负责保存筛选和查询状态。Run 绑定发起它的工作台实例。刷新结果携带状态版本，丢弃已过时的响应。连接断开时返回 `ui_unavailable`，重连后先取当前状态快照。

### 8.7 降级与演进路径

| 场景 | 方案 |
| :--- | :--- |
| 时间极紧，先要一个能演示的东西 | 用 `--mock` + 内置渲染器跑通；**不要**为此改用 Streamlit，否则前端要重写两遍 |
| 团队无前端人手 | 插件全走 L1 声明式；外壳找一次外部/兼职做完，后续几乎不再改 |
| 桌面应用交付 | 构建 macOS `WorkAgent.app`。启动与退出由桌面宿主管理，无需打开浏览器或监听本地端口 |
| 内网 npm 受限 | 一次性 `vendor` 依赖到 `web/vendor/`，锁定版本，不走 CDN |

---

## 9. 扩展开发指南（DX）

### 9.1 最小工具扩展：3 个文件

```text
~/.workagent/extensions/hello/
├── plugin.toml
├── config.schema.json      # 可选，无配置可省
└── hello/__init__.py
```

`plugin.toml`：

```toml
[plugin]
id = "hello.demo"
name = "Hello 示例"
version = "0.1.0"
api_version = 1
[entry]
python = "hello:HelloExtension"
```

`hello/__init__.py`：

```python
from workagent.spi import Extension, ExtensionContext, Tool, ToolResult, ResultKind, Risk

class Echo(Tool):
    name = "hello.echo"
    description = "回显输入文本"
    input_schema = {
        "type": "object",
        "properties": {"text": {"type": "string"}},
        "required": ["text"],
    }
    risk = Risk.READ
    idempotent = True
    timeout_s = 5

    async def run(self, args, ctx):
        return ToolResult(kind=ResultKind.TEXT, payload=args["text"], summary="已回显")

class HelloExtension(Extension):
    def setup(self, ctx: ExtensionContext) -> None:
        ctx.tools.register(Echo())
```

**没有第 4 个文件，没有改任何核心代码**，重启后：
- AI 目录里出现 `hello.echo`；
- 模型可以调用它；
- 审计日志有记录；
- `workagent doctor` 显示插件 `ready`。

这就是 AC-1 的最小闭环。

### 9.2 平台扩展：一个目录搞定的完整形态

```text
hi_bug_platform/
├── plugin.toml
├── config.schema.json
├── prompt.md                 # 本平台专属提示词片段（自动并入目录）
├── ui/index.js               # 可选，仅复杂看板需要
└── hi_bug_platform/
    ├── extension.py          # setup：注册 6 个贡献点
    ├── connector.py          # 连接 + 健康检查
    ├── client.py             # 平台客户端（运行时按引用解析凭证）
    ├── tools.py              # query / update
    ├── widgets.py            # BugKanbanWidget
    ├── views.py              # BugBoardView
    ├── commands.py           # OpenBug / ExportCsv
    └── policy.py             # 批量更新 → 上调为 DESTRUCTIVE
```

**这个目录之外的任何文件都不需要动。** 若某天这个平台下线，移出该目录并重启，相关视图降级，其余功能继续运行（AC-5）。

### 9.3 脚手架与诊断 CLI

```bash
workagent new-plugin bug_platform --namespace hi --template platform
# 生成上述目录骨架 + 填好 manifest + 示例实现

workagent doctor
# ✔ 12 个插件：10 ready / 1 failed / 1 disabled
# ✖ hi.mr_platform: setup() raised TimeoutError at tools.py:42
# ⚠ 工具名冲突: bug_platform.query (hi.bug_platform, hi.bug_legacy) → 后者被跳过
# ⚠ api_version 不匹配: legacy.old (api_version=0, 需要 ≥1)

workagent doctor --strict      # CI 用，任何 warning 即失败

workagent docs --export docs/extensions.md   # 自动生成扩展文档
```

`doctor` 检查项：manifest 合法性、`api_version` 兼容、`min_core` 约束、重复 `id`、重复工具名、依赖环、配置 schema 有效性、插件 import 可达性、前端 `ui` 入口存在性、SPI 边界违规。

### 9.4 一致性测试包（给插件作者用）

核心发布 `workagent.testing`，插件只需一行即可接入契约测试：

```python
from workagent.testing import assert_tool_contract, assert_manifest

def test_manifest():
    assert_manifest("plugin.toml")

def test_query_bugs():
    assert_tool_contract(QueryBugs(), sample_args={"project": "X"})
```

它自动校验：schema 可编译、必填项齐全、`run` 返回 `ToolResult`、`risk` 合法、`name` 符合命名规范、超时设置有效。**插件作者不需要理解内核内部**。

---

## 10. 契约与端到端验收

| ID | 验收场景 | 通过条件 |
| :--- | :--- | :--- |
| AC-1 | 新增仓外只读插件 | 工具、视图和设置自动注册，构建配置与核心 Git 工作区保持干净 |
| AC-2 | 人与 AI 操作同一工作台 | 两种入口可打开视图、筛选并刷新原表格，过期刷新结果不会覆盖新状态 |
| AC-3 | 同一模拟插件绑定多种接入实现 | 用本地替身验证 MCP、CLI 和 HTTP 的业务能力绑定与统一结果，验证 SSO 会话引用的授权范围，无需真实平台 |
| AC-4 | 外部写模拟审批 | 分别以模拟账号和机器人发消息，给本人或他人均先审批。拒绝不调用适配器，编辑后重新校验，发送结果未知时不自动换渠道重发 |
| AC-5 | 插件失败或移除 | 注册失败无残留贡献，无关插件继续运行。移除插件重启后旧视图降级 |
| AC-6 | 核心升级 | 相同仓外插件和既有数据在兼容版本 N、N+1 均可加载与运行 |
| AC-7 | 风险等级 | 按明确的等级顺序计算，拒绝任何降低风险等级的策略结果 |
| AC-8 | 引擎继续运行 | MockEngine 依据同一调用 ID 接到成功结果、拒绝或失败后继续当前 Run |

---

## 11. 分期路线图

| 阶段 | 工作内容 |
| :--- | :--- |
| 首期 1 · 核心与契约 | 装载仓外插件，注册工具、命令和视图，验证统一执行、凭证引用与可归一的错误 |
| 首期 2 · 工作台与模拟闭环 | 使用 MockEngine 和两个仓外示例，验收共享界面动作、模拟审批、运行诊断与核心升级 |
| 后续 1 · 实际接入 | 探测真实引擎，再通过新增私有插件接平台 MCP、平台 CLI、HTTP API、Token 及 SSO |
| 后续 2 · 底层能力演进 | 验证复用需求后，上游增加认证提供方、通用客户端、通知或 UI SDK。实施方升级核心版本 |

---

## 12. 风险与待决事项

### 12.1 主要风险与缓解

| 风险 | 影响 | 缓解 |
| :--- | :--- | :--- |
| 引擎能力未知（`serve` / PTY） | 网关设计可能返工 | `EngineAdapter` + `EngineCapability` 门控；MockEngine 先行 |
| 过度抽象 | 接口冗余、难维护 | 用首期示例验证最小 SPI。新的公开扩展点由真实复用需求驱动 |
| 前端插件生态失控（版本漂移） | 白屏 | `apiVersion` 强校验 + 加载失败隔离 + slot 只增不删 |
| 进程内插件可执行任意代码 | 安全边界弱 | 本期为可信本地代码；manifest 声明 `permissions` 供审计；预留 `isolation=subprocess` |
| 内网 npm 依赖 | 构建受阻 | 依赖 vendor 化 + 锁定版本；不引 CDN |
| 声明式 widget 表达力不足 | 被迫大量写前端 | 从表格、表单与降级呈现开始，按真实需求扩展 |

### 12.2 待决事项

1. **首批平台与身份**。由接入方选定平台能力、接入渠道、账号或机器人身份及授权范围。
2. **引擎形态**：待探测 `CodeAgent` 是否支持 `serve`；不影响本期骨架。
3. **是否需要 subprocess 隔离**：本期不做，接口留好。
4. **桌面发布**。首版先验证 macOS 应用包，后续再评估独立 Python 运行时与其他平台。
5. **`AGENTS.md` 注入方式**：取决于引擎是否支持「额外指令文件」；不支持则走会话首轮隐藏消息。

---

## 附录 A：`plugin.toml` 字段全表

| 字段 | 必填 | 类型 | 说明 |
| :--- | :--- | :--- | :--- |
| `plugin.id` | ✓ | string | 反向域名，全局唯一 |
| `plugin.name` | ✓ | string | 显示名 |
| `plugin.version` | ✓ | semver | 插件版本 |
| `plugin.api_version` | ✓ | int | 依赖的 SPI 主版本 |
| `plugin.description` | | string | 一句话说明 |
| `plugin.author` | | string | 作者 |
| `plugin.requires` | | string[] | 依赖插件 id 列表 |
| `plugin.enabled` | | bool | 默认 `true` |
| `plugin.isolation` | | enum | `inprocess`（默认）/ `subprocess`（预留） |
| `plugin.min_core` | | string | 核心版本约束 |
| `entry.python` | ✓ | string | `module:ClassName` |
| `entry.ui` | | string | 前端 ESM 入口（相对路径） |
| `engine.requires_capabilities` | | string[] | 引擎能力门槛 |
| `config.schema` | | string | 配置 JSON Schema 路径 |
| `config.defaults` | | table | 默认值（与 schema default 合并） |
| `permissions.network` | | string[] | 声明式网络范围 |
| `permissions.filesystem` | | enum | `none` / `workspace` / `any` |

---

## 附录 B：widget/v1 信封 Schema

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://workagent.local/schema/widget-v1.json",
  "type": "object",
  "required": ["widget", "props"],
  "additionalProperties": false,
  "properties": {
    "widget": { "type": "string", "pattern": "^[a-z][a-z0-9_]*(\\.[a-z][a-z0-9_]*)*$" },
    "title":  { "type": "string", "maxLength": 200 },
    "props":  { "type": "object" },
    "actions": {
      "type": "array",
      "maxItems": 6,
      "items": {
        "type": "object",
        "required": ["type", "label"],
        "properties": {
          "type":  { "enum": ["prompt", "command", "link"] },
          "label": { "type": "string", "maxLength": 24 },
          "text":  { "type": "string" },
          "id":    { "type": "string" }
        }
      }
    },
    "artifact": { "type": "string" }
  }
}
```

校验策略：信封 → 全局 schema；`props` → 该 widget 的 `props_schema`。任一层失败 → `fallback` 渲染 + warning 事件，**不抛异常**。

---

## 附录 C：边界检查配置

`pyproject.toml`：

```toml
[tool.importlinter]
root_packages = ["workagent"]

[[tool.importlinter.contracts]]
name = "SPI 不得依赖任何实现"
type = "forbidden"
source_modules = ["workagent.spi"]
forbidden_modules = ["workagent.kernel", "workagent.capabilities", "workagent.host"]

[[tool.importlinter.contracts]]
name = "分层依赖单向"
type = "layers"
layers = [
    "workagent.host",
    "workagent.capabilities",
    "workagent.kernel",
    "workagent.spi",
]
```

扩展目录的边界检查（`tests/contract/test_extension_boundary.py`）：AST 扫描 `extensions/**/*.py` 的 `import`，凡出现 `workagent.kernel` / `workagent.capabilities` / `workagent.host` 即失败。这条测试是 HC-2 的技术兜底——人可能不小心写错，AST 不会。

---

## 附录 D：术语表

| 术语 | 含义 |
| :--- | :--- |
| **Kernel 内核** | 负责发现、加载、注册、生命周期的极小核心，不认识任何业务 |
| **SPI** | Service Provider Interface，插件唯一的对外契约面（`workagent.spi`） |
| **Contribution Point 贡献点** | 插件可以注册能力的「插座」，如 `ctx.tools.register()` |
| **Slot 插槽** | 前端外壳中预留的渲染位置，如 `view.primary` |
| **Extension 扩展** | 一个可插拔的插件实例 |
| **Widget** | 结构化可渲染数据单元（表/图/树/表单…） |
| **Envelope 信封** | `json:widget/v1` 代码块的规范化外层结构 |
| **Risk 风险等级** | `READ` / `WRITE` / `DESTRUCTIVE`，决定是否走审批 |
| **EngineAdapter** | 对底层推理引擎的抽象，屏蔽 `serve`/PTY 差异 |
| **Artifact 产物** | 超出上下文预算的大结果，落盘后以句柄传递 |
| **冻结区** | `workagent/` 与 `web/shell/`，插件禁止修改 |
| **两次法则** | 第二个真实用例出现时才把能力冻结进内核 |
