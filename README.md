# Vector Harness

**Python 通用 agent 基座** — 自己调模型、自己用工具把任务做完；模式分开实现，核心可以单独嵌进真实项目。

[English](#english) · [中文](#中文)

---

## 中文

### 项目目标

**Vector Harness** 是 [vector-agent-byte](https://github.com/vector-agent-byte) 组织下的开源项目。它是一套 Python 通用 agent，参照 [nanobot](https://github.com/HKUDS/nanobot) 和 [Pi](https://github.com/earendil-works/pi)：人在终端里对一个工作目录下达目标，agent 调用模型、使用工具，并把会话留下来。

做它有两个同等重要的目标：

1. **把当前常见的 agent 设计模式各自实现一遍**，读一个模块就能看清一种模式。
2. **同一份代码能当底层基座用。** 真实项目可以只引用核心，不必带上全部模式。

### 核心

可导入的运行时，只包含四块：

- **工具循环**：模型提出工具调用，程序执行，结果喂回模型，直到答完或达到步数上限。
- **模型接口**：官方 OpenAI 客户端的 Chat Completions，调用方也可以换成自己的实现。
- **工具执行**：默认提供读文件、改文件、跑命令。读和改的路径限制在工作目录内。命令在工作目录里启动，这一版不限制命令再访问哪里。
- **会话记录**：JSONL 文件。终端用 `--session` 接着写；不写时每次启动新建一份。

默认入口是终端。核心代码不导入任何模式模块。

连接信息写在 `~/.vector/config.toml`：

```toml
api_key = "..."
base_url = "https://example/v1"
model = "..."
workdir = 'D:\CODE_WORKSPACE\my-project'
```

终端和嵌入的优先级不同：

| 调用 | 优先级 |
| --- | --- |
| 终端 | `--model`、`--base-url` 覆盖环境变量。配置文件只补还空着的 `api_key`、`base_url`、`model`。密钥没有命令行参数。 |
| `OpenAICompatibleProvider()` 不传这三项 | 配置文件里有的项优先。文件没写的项再用 `VECTOR_API_KEY`、`VECTOR_BASE_URL`、`VECTOR_MODEL`。 |
| 构造时三项都传入 | 只用传入的值。 |

### 模式

模式各自一个模块，由调用方或终端显式装配。可以单独打开，也可以同时打开。默认全部关闭。文件怎么分工、一次任务怎么走，见 [docs/architecture.md](docs/architecture.md)。

| 模式 | 作用 |
|------|------|
| **上下文压缩** | 会话变长时，把较早的消息折成一段摘要，保留最近若干条 |
| **Skills** | 索引进提示，正文按名字读取 |
| **先计划再执行** | 先要一份步骤列表，再进入工具循环 |
| **反思** | 做完之后评判一次，不通过就只再执行一版 |
| **子 agent** | 把一项任务交给一层子循环，子循环不能再派生子 agent |
| **长期记忆** | 跨会话的 Markdown 文件，用工具追加事实 |

计划和反思包在工具循环外面，不并排。只开计划时是「计划 → 工具循环」。只开反思时是「反思 → 工具循环」。两个都开时，反思在外、计划在内。反思不通过时再跑一轮内层；内层是计划的话，这一轮会重新要计划。

技能文件放在 `--skills` 给出的目录里，递归扫描各层子目录中的 `*.md`。支持 UTF-8 BOM 和 Windows 换行符；文件以 `---` 开头，前言里要有 `name` 和 `description`，否则跳过。索引只含名字和说明，正文由模型调用 `read_skill` 读取。`--memory` 写到全局记忆文件 `~/.vector/memorys/MEMORY.md`（所有工作空间共享）；`--memory-path` 改用指定文件，这时不必再写 `--memory`。`--compact` 在超过 80000 字符时折叠较早的消息，保留最近 8 条。

### 嵌入

终端之外，普通脚本用 `VectorHarness`。`llm` 只要有 `stream(system, messages, tools)`。`run` 自己开事件循环，放在普通脚本里，不要放进已经在跑的异步函数。

```python
from vector_harness import Calculator, OpenAICompatibleProvider, VectorHarness

agent = VectorHarness(
    name="助手",
    llm=OpenAICompatibleProvider(),
    system_prompt="算术必须调用 calculator。",
    tools=[Calculator()],
)
text = agent.run("2 + 3 * 4 等于多少")
```

创建时可以同时传入 `skills_dir`、`plan`、`reflect` 等，参数和终端开关对应。这些开关都关闭时，构造函数不加载模式包。已经建好的实例用 `from vector_harness import attach` 再装。`import vector_harness` 不加载模式。

不连终端的样例：`python tests/invoice_sample.py` 做账单，`python tests/skills_sample.py` 同时打开技能、计划和反思。pytest 不收集这两个文件。

### 本机网页

后端按 `agent`、`deepresearch`、`autoresearch`、`cli`、`web` 分工：研究和自主建模的提示词、配置校验、结果解析、最优实验选择与任务记录由服务端管理；网页只提交结构化输入和展示结果。研究与建模历史保存在会话旁的元数据中，刷新或更换浏览器仍可查询。旧浏览器记录会尝试关联导入，失败记录保留供导出。模块边界、接口及迁移细节见 [架构说明](docs/architecture.md)。

`src/vector_harness/` 只保留 `agent`、`deepresearch`、`autoresearch`、`cli`、`web` 五个模块和公开入口 `__init__.py`。原 `core`、`patterns`、`tools`、`bootstrap`、`types` 等内部路径已迁入 `vector_harness.agent`，不再提供目录别名。`cli` 与 `web` 同级，负责终端参数、执行入口和输出展示；共享构建与配置仍在 `agent.bootstrap`，底层模块不依赖 CLI。顶层嵌入 API 和 `vector-harness`、`vector-harness-web` 命令名不变。研究领域按 `domain` / `application` 分层，存储与运行实现通过接口注入。

升级已有 editable 安装时，先在对应 Python 环境执行 `python -m pip install --no-deps --no-build-isolation -e .`，刷新包发现和 CLI 入口。原有会话无需迁移。前端建模默认值、字段约束和模板均由后端 options 提供，配置加载失败时不使用本地业务默认值提交。

页面在 `web/`，用 React 和 Vite。安装后可以用 `vector-harness-web`，也可以在仓库根目录执行：

```powershell
python -m vector_harness.web --workspace .
```

只监听 `127.0.0.1`，没有 `--host`。默认地址是 `http://127.0.0.1:8787/`。`--port` 改端口，`--open` 启动后打开浏览器。连接信息的优先级和终端相同。

网页工作目录由 `~/.vector/config.toml` 顶层的 `workdir` 指定。未配置时使用 `--workspace`（默认当前目录）；相对路径以配置文件所在目录为基准。页面确认切换工作目录时会立即写回这一项，保留模型连接设置、其他配置和注释，刷新或重启服务后恢复。配置目录不存在或不是文件夹时启动会报错，请修正该项。`--workspace` 仍决定会话、日志及默认记忆的存储位置，切换 `workdir` 不会迁移历史会话。

侧边栏最底部的「配置」打开可视化配置页，可编辑 API Key、接口地址、模型名称、工作目录及模型消息日志开关。API Key 默认隐藏，可按需显示，不写入浏览器存储。点击「保存并生效」后先校验，再原子写回 `config.toml`，保留其他配置和注释；失败时不改变文件与运行时配置。保存后无需重启，当前会话下一次发送及新任务使用新配置，正在执行的任务保持原配置。页面显示实际配置文件路径，并提醒未保存的修改。日志开关会记录完整请求和响应，可能包含敏感内容，请按需开启。重启后仍遵循启动参数和环境变量的原有优先级；保存不会修改环境变量。

页面可以新建、打开和删除会话。会话留在全局的 `~/.vector/sessions/{工作空间路径 md5}/` 里，一份会话一个 JSONL。Harness、Deep Research 和 Auto Research 的不同会话可以同时运行，同模块也不限制并发会话数量；仅同一会话不能重复启动一轮。切换或新建会话不会停止其他会话，停止按钮只取消当前会话及其正在执行的命令。输出、错误、设置保存和运行状态按会话隔离。助手回复按 Markdown 显示。回车发送，Shift+回车换行。

为避免浏览器 HTTP 长连接耗尽，多会话共用最多三个实时观察连接，其他会话立即在后台执行并通过轮询同步状态，不排队等待执行。支持 Web Locks 的浏览器会在同源标签页间协调观察连接；不支持时使用后台执行与轮询。这不是执行数量限制，实际吞吐量仍取决于机器资源及模型服务限流。

运行模式跟随会话：选择 ReAct、PlanAndSolve、Reflection 或 SubAgents 后，服务端立即保存到 `{会话 id}.mode`，刷新、切换会话及重启服务后恢复各自的选择，不依赖浏览器存储。网页新建会话默认使用 ReAct；运行过程中不能修改模式。

技能也跟随会话：点击输入框下方的技能按钮打开大面板，可搜索、逐项多选、一键全选或全不选，点击“保存选择”后生效。新会话默认全选，并自动包含后来新增的技能；取消全部勾选表示不使用技能。选择保存在会话目录下的 `{会话 id}.skills.json`，刷新、切换会话及重启服务后恢复，旧的单技能记录会兼容读取。只有选中技能会进入模型的技能索引并允许通过 `read_skill` 读取；删除会话时关联文件一并删除。

配置中心的全局技能目录以页面显示的服务端路径为准，默认为 `~/.vector/skills/`（可由 `VECTOR_DATA_HOME` 改变数据根目录）。支持手动放入文件后刷新、从 URL 导入 Markdown 或 ZIP、上传 ZIP 批量导入。ZIP 按完整技能包安装，保留技能所在目录及其脚本、许可证、资源和子目录，文件内容原样保存。例如 `ASR/SKILL.md` 和 `ASR/scripts/` 会一起安装到全局目录下的 `ASR/`。若技能文件直接位于 ZIP 根目录，则以技能名生成独立目录，并复制配套资源。单独导入 Markdown 仍保存为根目录下的 `.md` 文件。压缩文件及安装后的文件总大小均不超过 50MB，最多 1000 个条目；拒绝越界路径、符号链接和路径冲突。同名技能或已有目标目录不会被覆盖，批量导入时跳过冲突的技能包。全局技能与工作空间技能合并供会话使用，同名时工作空间优先；`_disabled.json` 中禁用的名字不进入选择器或后续轮次的技能索引，旧会话选择也不能绕过禁用。

删除技能时，其所在的独立子目录（包括脚本、资源文件）一并删除，再向上清理空目录。若同一目录或其子目录还包含其他技能，则只删除当前技能文件。直接位于技能根目录下的 Markdown 也只删除文件，技能根目录始终保留。

SubAgents 模式下，子代理的思考、正文和工具调用会随运行增量保存在同目录的 `{会话 id}.children.jsonl` 中，按委托调用关联展示；刷新页面、停止或完成运行、重启服务后仍可查看。这份展示记录不会进入主代理的模型上下文，删除会话时会一起删除。更新前未保存的子代理过程无法追溯恢复。

同一轮模型回复中连续的多个 `delegate` 调用会并行执行，默认最多 4 个，其余排队；普通工具仍按顺序执行，并作为前后委派组的屏障。主代理等待这组任务结束后继续。请把互相独立的任务一起委派：子代理共享工作目录，不应同时修改同一文件，也不能继续创建子代理。Python 的 `delegate_tool(..., max_concurrency=...)` 可调整并发上限，设为 1 恢复串行。

页面按委托 ID 展示可折叠的独立子代理卡片，包含任务、思考、输出、工具调用及排队/运行/完成/失败/步数上限/停止状态。多个子代理可以同时显示运行状态，交错输出不会混在一起；刷新后仍可从保存记录查看。停止整轮任务会取消正在运行及排队中的子代理。

每一句在页面上选择一种模式，默认是 ReAct：

| 页面 | 行为 |
| --- | --- |
| ReAct | 直接进入工具循环 |
| PlanAndSolve | 先要一份步骤列表，再进入工具循环 |
| Reflection | 做完之后评判一次，不通过就再执行一版 |

页面发出的每一句都带上当时选中的模式。`--plan` 和 `--reflect` 只留给请求里没有写模式的调用。页面上一次只用上面三种里的一种。

`--compact`、`--subagents`、`--memory`、`--memory-path`、`--max-steps` 写在启动命令上，页面上没有对应开关。`--max-steps` 默认 25。

### 同一会话的长任务连续性

重新指定同一个 `--session 文件.jsonl`，或在 Web 打开原会话，就能继续使用原历史。**打开会话不会自动续做**；发送新消息才运行，询问进度不会因为旧待办尚未完成而自动推进。

`--compact` 仍需显式启用，默认阈值为 80000 字符、至少保留最近 8 条消息。压缩仅改变发给模型的上下文投影，完整 JSONL 原文仍保留。相邻的 `.context.json` 保存结构化摘要及覆盖前缀指纹，`.task.json` 保存成功提交的待办快照；计划状态也能从成功工具结果重建。压缩启用后，模型可用 `read_session_history` 按消息序号或字面关键词回查原文，单次返回最多 16000 字符并支持分页。原文包含用户提供的数据，敏感信息仍应按会话文件管理。

中断后缺失工具结果只表示“执行结果未知”，不会自动重放工具。尾部半条记录在下一次运行前先备份再修复；中间损坏会阻止运行，Web 仍显示有效记录与警告。工作目录改变后会提醒模型重新核查旧路径和验证结果。

这是同一会话的连续性机制，现有 `--memory` 行为不变。字符预算不是 token 预算；摘要质量依赖模型，旧版本压缩已删除的原文无法恢复。会话文件按单写者使用，不支持多个进程同时写入，也不保证工具恰好执行一次或断电零数据损失。

技能目录：写了 `--skills` 就用那个目录，目录必须已经存在。没写时，如果当前目录下有 `skills/`，就用它。当前会话可以选一个技能，索引和读取都只包含这一个；选「不使用」则这一份会话不挂技能。

右侧列出工具使用的工作目录，启动时等于 `--workspace`，可以在页面上换成别的目录。会话仍留在启动时的工作目录里。有一轮正在跑时不能换。点开头的名字不列出。

开发页面时另开一个终端，在 `web/` 执行 `npm install` 和 `npm run dev`，然后打开 Vite 给出的地址。Vite 把 `/api` 转到 Python。Python 的端口不是 `8787` 时，设置 `VECTOR_WEB_PORT`。

要让 Python 直接提供页面，先在 `web/` 执行 `npm run build`，再启动上面的 Python 命令。还没构建时，打开根路径会提示先构建。

### 这一版不做

聊天渠道、定时任务、MCP、质量门、Auto Research、命令沙箱和人机确认。

### 安装

需要 Python 3.11 及以上。开发环境是 conda 的 `env-py3117`（Python 3.11.7）。在仓库根目录执行：

```powershell
conda activate env-py3117
python -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple --default-timeout=1000000 -e ".[dev]"
```

这会以可编辑方式安装 `vector_harness`，并装上测试用的 `pytest` 和 `httpx`。同时注册 `vector-harness` 和 `vector-harness-web`。安装指向 `src/vector_harness/`。之后改 `.py` 不用重装，重新运行即可。改了 `pyproject.toml`、增删包目录，或换了 Python 环境，再执行一次上面的命令。模型调用使用官方 `openai` 包。网页前端的依赖在 `web/` 里另装，需要本机的 Node.js。

### 验证

不连模型时，在仓库根目录跑测试：

```powershell
python -m pytest -q
```

全部通过即可。Windows 上若没有创建符号链接的权限，会跳过一条测试。

连模型时，把连接信息写到 `~/.vector/config.toml`（Windows 上是 `%USERPROFILE%\.vector\config.toml`），字段见上文。然后在仓库根目录执行：

```powershell
python -m vector_harness.cli --workspace . 读 README.md，用一句话说明这个项目做什么
```

安装后也可以写成 `vector-harness`。终端打出模型的回复。思考和工具调用各占一行，并带时刻。`NO_COLOR` 或 `VECTOR_COLOR=never` 时不上色。

不写任务则逐行对话，空行跳过，输入 `/exit` 结束。某一轮没有完成就不再读后面的行。没写 `--session` 时，每次启动新建一份 `~/.vector/sessions/{工作空间路径 md5}/{uuid}.jsonl`。`--session` 指向一份 JSONL，就接着那份写。

常用开关：`--compact`、`--skills 目录`、`--plan`、`--reflect`、`--subagents`、`--memory`、`--memory-path 文件`、`--max-steps N`。`--max-steps` 默认 25，是这一轮里模型最多回答几次。默认工具是读文件、改文件和跑命令。

### 仓库状态

目标已按上面写定。核心、六个模式、终端和本机网页已实现。设计说明见 [docs/superpowers/specs/2026-11-06-agent-base-design.md](docs/superpowers/specs/2026-11-06-agent-base-design.md)。

### 相关链接

- 仓库：<https://github.com/vector-agent-byte/vector-harness>

---

## English

### Goals

**Vector Harness** is an open-source Python agent you can embed. It calls a model, uses tools, and keeps a session — in the spirit of [nanobot](https://github.com/HKUDS/nanobot) and [Pi](https://github.com/earendil-works/pi). From the terminal, you give it a goal and a working directory.

Two goals carry equal weight:

1. **Implement current agent design patterns as separate modules**, so each pattern can be read on its own.
2. **Serve as a base for real projects.** Callers can depend on the core alone and leave every pattern out.

### Core

The importable runtime is four pieces:

- **Tool loop** — the model requests tool calls, the program runs them, and results go back to the model until it answers or hits the step limit.
- **Model interface** — the official OpenAI client calling Chat Completions, plus a replaceable provider protocol.
- **Tool execution** — read files, edit files, and run commands. Read and edit stay inside the workspace. Commands start in the workspace; this version does not confine what a command can reach afterward.
- **Session** — a JSONL transcript. `--session` continues a file; omitting it starts a new one.

The default entry point is the terminal. Core code does not import pattern modules.

Put the connection in `~/.vector/config.toml`:

```toml
api_key = "..."
base_url = "https://example/v1"
model = "..."
```

The terminal and the embeddable provider resolve settings differently:

| Call | Precedence |
| --- | --- |
| Terminal | `--model` and `--base-url` override environment variables. The file fills only `api_key`, `base_url`, and `model` that are still empty. There is no command-line flag for the key. |
| `OpenAICompatibleProvider()` with any of the three omitted | Values in the file win. Missing file entries fall back to `VECTOR_API_KEY`, `VECTOR_BASE_URL`, and `VECTOR_MODEL`. |
| All three passed to the constructor | Only the passed values are used. |

### Patterns

Each pattern is its own module, wired explicitly by the caller or the CLI. All are off unless turned on. How the files divide and how one task runs is in [docs/architecture.md](docs/architecture.md).

| Pattern | Role |
|---------|------|
| **Context compaction** | Fold older messages into a summary and keep a recent tail |
| **Skills** | Put the index in the prompt; load a skill body by name |
| **Plan then execute** | Ask for a step list, then run the tool loop |
| **Reflection** | Judge the finished result once, and run one revision when it fails |
| **Sub-agents** | Delegate one task to a child loop that cannot delegate again |
| **Long-term memory** | A Markdown file across sessions, appended by a tool |

Plan and reflection wrap the tool loop. Plan alone is plan, then the loop. Reflection alone is reflection, then the loop. With both on, reflection is outside and plan is inside. A failed reflection runs the inner layer once more; when that layer is plan, the revision asks for a new plan.

Skill files live in the `--skills` directory, with `*.md` scanned recursively at every depth. UTF-8 BOM and Windows line endings are supported. A file must start with `---` and include `name` and `description` in the front matter; otherwise it is skipped. The index carries names and descriptions. The model loads a body with `read_skill`. `--memory` appends to the global `~/.vector/memorys/MEMORY.md`, shared across all workspaces. `--memory-path` selects another file and does not require `--memory`. `--compact` folds older messages after 80000 characters and keeps the last 8.

### Embedding

Outside the terminal, a script uses `VectorHarness`. `llm` only needs `stream(system, messages, tools)`. `run` starts its own event loop, so call it from a normal script, not from a function that is already async.

```python
from vector_harness import Calculator, OpenAICompatibleProvider, VectorHarness

agent = VectorHarness(
    name="助手",
    llm=OpenAICompatibleProvider(),
    system_prompt="算术必须调用 calculator。",
    tools=[Calculator()],
)
text = agent.run("2 + 3 * 4 等于多少")
```

The constructor takes the same pattern switches as the CLI, including `skills_dir`, `plan`, and `reflect`. When every switch is off, constructing the agent does not load the pattern package. An existing instance can be extended with `from vector_harness import attach`. `import vector_harness` does not load patterns.

Samples that skip the terminal: `python tests/invoice_sample.py` for an invoice, and `python tests/skills_sample.py` with skills, plan, and reflection together. pytest does not collect either file.

### Local web

The backend package now contains only `agent`, `deepresearch`, `autoresearch`, `cli`, and `web`, plus its public `__init__.py`. The CLI package is a sibling of `web` and owns terminal arguments, execution entrypoints, and rendering; shared construction and configuration remain in `agent.bootstrap`. Lower layers never import CLI adapters. Research rules live in each domain's `domain/` package; application services depend on injected ports rather than concrete storage. Legacy internal module aliases have been removed, while top-level public exports, HTTP contracts, persisted sessions, and console command names remain unchanged. See [the architecture and import migration guide](docs/architecture.md).

Refresh an existing editable installation with `python -m pip install --no-deps --no-build-isolation -e .`. Direct CLI module execution now uses `python -m vector_harness.cli`. Real modeling defaults, constraints, and templates come from backend options; the UI cannot submit a new task before configuration loads successfully.

The page lives in `web/` and is built with React and Vite. After install, use `vector-harness-web`, or from the repository root:

```powershell
python -m vector_harness.web --workspace .
```

It binds only to `127.0.0.1`. There is no `--host`. The default address is `http://127.0.0.1:8787/`. `--port` changes the port, and `--open` opens a browser after startup. Connection settings follow the same precedence as the terminal.

The page can create, open, and delete sessions. They stay under the global `~/.vector/sessions/{workspace path md5}/`, one JSONL file each. Only one turn runs at a time. Stopping a turn also stops a command that is still running. Assistant replies render as Markdown. Enter sends; Shift+Enter inserts a newline.

Each message uses one mode chosen on the page. The default is ReAct:

| On the page | Behavior |
| --- | --- |
| ReAct | Go straight into the tool loop |
| PlanAndSolve | Ask for a step list, then run the tool loop |
| Reflection | Judge the finished result once, and run one revision when it fails |

Every message from the page includes the selected mode. `--plan` and `--reflect` apply only when a request omits the mode. The page uses one of the three modes above for a message.

`--compact`, `--subagents`, `--memory`, `--memory-path`, and `--max-steps` stay on the startup command. The page has no switches for them. `--max-steps` defaults to 25.

### Long tasks in the same session

Reopen the same `--session file.jsonl`, or select the original Web session, to retain task context. **Opening a session never resumes execution automatically.** A new user message starts a run; a progress question does not advance an old unfinished plan by itself.

Compaction remains opt-in with `--compact`: 80000 characters by default, retaining at least the latest 8 messages. It changes the model's context projection while preserving the complete JSONL history. Adjacent `.context.json` and `.task.json` files store validated summary checkpoints and confirmed todo snapshots. Todos can also be rebuilt from committed successful tool results. With compaction enabled, `read_session_history` retrieves original messages by index or literal search, with pagination and a 16000-character response limit. Raw history retains user-provided data and should be handled accordingly.

Missing tool results after an interruption mean the outcome is unknown; tools are not automatically replayed. An incomplete final record is backed up and repaired only when a new run starts. Corruption in the middle blocks execution; Web displays valid records with a warning. A changed working directory prompts rechecking old paths and verification results.

Existing `--memory` behavior is unchanged. Character counts are not token counts, summary quality depends on the model, and text deleted by older compaction cannot be recovered. Use one writer per session: concurrent processes, exactly-once tool execution, and zero data loss on power failure are not guaranteed.

Skills: `--skills` selects a directory, and that directory must already exist. When the flag is omitted, `skills/` under the current directory is used if it exists. A session can select one skill; the index and `read_skill` then include only that skill. Choosing none leaves skills off for that session.

The right-hand panel lists the directory tools use. It starts as `--workspace` and can be changed on the page. Sessions remain in the startup workspace. The directory cannot be changed while a turn is running. Names that start with a dot are hidden.

To develop the page, open another terminal and, in `web/`, run `npm install` and `npm run dev`, then open the address Vite prints. Vite proxies `/api` to Python. If the Python port is not `8787`, set `VECTOR_WEB_PORT`.

To have Python serve the page, run `npm run build` in `web/`, then start the Python command above. Before that build, the root URL tells you to build first.

### Out of this version

Chat channels, scheduled tasks, MCP, quality gates, auto research, command sandboxing, and human approval prompts.

### Install

Python 3.11 or newer. Development uses the conda env `env-py3117` (Python 3.11.7). From the repository root:

```powershell
conda activate env-py3117
python -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple --default-timeout=1000000 -e ".[dev]"
```

This installs `vector_harness` in editable mode, plus `pytest` and `httpx` for tests. It also registers `vector-harness` and `vector-harness-web`. The install points at `src/vector_harness/`. Later edits to `.py` files are picked up the next time you run a command. Run the install again after changing `pyproject.toml`, adding or removing a package directory, or switching Python environments. Model calls use the official `openai` package. Frontend dependencies live in `web/` and need Node.js on the machine.

### Verify

Without a model, from the repository root:

```powershell
python -m pytest -q
```

The suite should pass. On Windows, one test is skipped when the account cannot create symlinks.

To call a model, write `~/.vector/config.toml` (on Windows, `%USERPROFILE%\.vector\config.toml`) using the fields above, then from the repository root:

```powershell
python -m vector_harness.cli --workspace . 读 README.md，用一句话说明这个项目做什么
```

After install, `vector-harness` is the same command. The terminal prints the model's reply. Thinking and tool calls each take a line, with a timestamp. `NO_COLOR` or `VECTOR_COLOR=never` turns color off.

Omit the task to chat one line at a time. Blank lines are skipped, and `/exit` stops without sending that line. A turn that does not finish stops the input loop. Without `--session`, each start creates `~/.vector/sessions/{workspace path md5}/{uuid}.jsonl`. `--session` points at a JSONL file and continues it.

Common flags: `--compact`, `--skills <dir>`, `--plan`, `--reflect`, `--subagents`, `--memory`, `--memory-path <file>`, and `--max-steps N`. `--max-steps` defaults to 25 and is how many model replies one turn may take. The default tools are read, edit, and shell.

### Status

The goals above are agreed. The core, six patterns, terminal, and local web page are implemented. See [docs/superpowers/specs/2026-11-06-agent-base-design.md](docs/superpowers/specs/2026-11-06-agent-base-design.md).

### Links

- Repository: <https://github.com/vector-agent-byte/vector-harness>

---

## License

License to be added. See repository defaults or open an issue if you need clarification before contributing.
