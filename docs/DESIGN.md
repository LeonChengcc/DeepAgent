# AutoSAR CP Agent Harness 设计文档

> 版本 v1.0 · 2026-11-30
> 基础依赖：`deepagents 0.7.43` / `langchain 1.5.2` / `langgraph 1.2.24` / Python 3.13

---

## 目录

1. [定位与核心命题](#1-定位与核心命题)
2. [总体架构](#2-总体架构)
3. [目录结构](#3-目录结构)
4. [契约设计](#4-契约设计)
5. [多 Agent 设计](#5-多-agent-设计)
6. [工作流与硬约束](#6-工作流与硬约束)
7. [工具系统](#7-工具系统)
8. [事件与终端呈现](#8-事件与终端呈现)
9. [配置系统](#9-配置系统)
10. [上下文与记忆](#10-上下文与记忆)
11. [Windows 工程要点](#11-windows-工程要点)
12. [模块清单与依赖](#12-模块清单与依赖)
13. [扩展方式](#13-扩展方式)
14. [落地计划](#14-落地计划)
15. [已验证的技术事实](#15-已验证的技术事实)

---

## 1. 定位与核心命题

### 1.1 一句话定位

> 把 AutoSAR CP 的开发活动从工程师手中转移到平台，由 Agent 推动，但**确定性由代码层的约束体系保证，不依赖模型自觉**。

### 1.2 核心矛盾

模型是不确定的，AutoSAR 要求确定性。因此：

```
确定性 = 外部约束 + 确定性工具 + 可追溯产物
          ↑            ↑             ↑
       不来自模型   不来自模型    不来自模型
```

模型的角色是**规划与决策**，不是**保证正确**。

### 1.3 四条设计原则

| 原则 | 含义 | 落点 |
|---|---|---|
| **平台与业务分离** | 加插件不改平台代码 | 目录约定 + 注册表扫描 |
| **约束下沉** | 硬约束在代码层，不在提示词 | 工具可见性 + 产物校验 |
| **上下文定制** | 不同 Agent 的上下文结构不同 | `state_schema` 差异 |
| **契约即数据** | 插件只写 YAML/Markdown | 无 Python 基类继承 |

### 1.4 本期范围

**实现**：CLI 终端交互、双 Agent（对话 + 开发）、工作流驱动、exe 工具注册与执行、事件流与终端渲染、步骤硬约束、配置系统。

**预留接口不实现**：Web 前端、记忆沉淀、预检器、MCP 知识库、影响分析与增量变更。

---

## 2. 总体架构

### 2.1 分层

```
┌──────────────────────────────────────────────────────────────┐
│  接入层    CLI REPL（Tab 切换 Agent）                          │
├──────────────────────────────────────────────────────────────┤
│  用例层    对话澄清 / 工单发布 / 工作流推进 / 结果查看          │
├──────────────────────────────────────────────────────────────┤
│  编排层    双 Agent 路由 / 工单存储 / 步骤状态机                │
├──────────────────────────────────────────────────────────────┤
│  装配层    profile + registry → create_deep_agent             │
│            ↑ 唯一 import deepagents 的地方                     │
├──────────────────────────────────────────────────────────────┤
│  执行层    exe 进程管理 / 工具构造 / 产物校验                   │
├──────────────────────────────────────────────────────────────┤
│  注册表    Plugin 扫描 → Tool / Workflow / Skill / Prompt      │
└──────────────────────────────────────────────────────────────┘
```

### 2.2 数据流

```
工程师输入
    │
    ▼
┌─────────────┐   工单     ┌─────────────┐
│ intake      │──────────▶│ dev         │
│ 对话上下文   │   (版本化) │ 工单上下文   │
└─────────────┘           └──────┬──────┘
                                 │
                          工作流步骤执行
                                 │
                    ┌────────────┼────────────┐
                    ▼            ▼            ▼
                 step1        step2        step3
                  exe          exe          exe
                                 │
                                 ▼
                            产物 + 事件
```

### 2.3 唯一接缝

`assembly.py` 是**唯一** `import deepagents` 的文件。

理由：deepagents 仍在 0.x（`BASE_AGENT_PROMPT` 已废弃一轮，1.0 移除），API 会变。升级只改这一处，其余层不感知。

---

## 3. 目录结构

```
DeepAgent/
├── .env                        部署配置（模型 endpoint/key），gitignored
├── .env.example                模板，可提交
├── .gitignore
├── config.yaml                 平台结构（路径、渲染、默认参数）
│
├── harness/                    平台代码
│   ├── __main__.py             入口：参数解析、编码设定、启动
│   ├── config.py               合并 .env + config.yaml → RuntimeConfig
│   ├── contracts.py            五个契约的模型与加载校验
│   ├── registry.py             插件扫描 → 注册表；"插件:资源" 解析
│   ├── process.py              exe 执行（Windows 进程管理）
│   ├── tools.py                ToolSpec → StructuredTool；工作流守卫
│   ├── events.py               事件构造、发号、落盘
│   ├── render.py               事件 → 终端渲染
│   ├── app.py                  REPL 主循环、双 Agent 路由
│   │
│   └── agents/
│       ├── states.py           IntakeState / DevState
│       ├── workorder.py        工单模型、存储、版本
│       ├── intake.py           对话 Agent 装配
│       ├── dev.py              开发 Agent 装配
│       └── pair.py             双 Agent 组合
│
├── plugins/                    插件（业务，平台不知道内容）
│   └── autosar/
│       ├── plugin.yaml         id + version
│       ├── tools/
│       │   ├── preprocess.yaml
│       │   ├── etas_extract.yaml
│       │   └── verify.yaml
│       ├── workflows/
│       │   └── etas.yaml
│       ├── skills/
│       │   └── etas-flow/SKILL.md
│       ├── prompts/
│       │   ├── intake.md
│       │   └── dev.md
│       └── bin/                exe 及依赖 DLL
│
├── profiles/                   Agent 装配方案
│   └── autosar.yaml
│
├── workspaces/                 运行期：每次 run 一个目录，gitignored
├── data/                       运行期：state.db / workorders，gitignored
├── logs/                       运行期，gitignored
│
└── docs/
    └── DESIGN.md               本文档
```

### 3.1 目录划分理由

**`plugins/` 与 `profiles/` 分开**：

- 插件 = 能力提供方，版本化发布，可被多个 profile 引用
- profile = 装配方案，决定哪个 Agent 用哪些能力

两者生命周期不同。同一套插件可以装配出多个 Agent 组合。

**`plugins/<name>/` 内部按类型分目录**：

平台扫描时按目录归位，**不需要任何清单声明**。新增一个工具 = 放一个 YAML 进 `tools/`，零登记。

---

## 4. 契约设计

设计目标：**简洁、无继承、纯数据**。插件作者只写 YAML / Markdown，不写 Python。

### 4.1 工具契约 `plugins/<plugin>/tools/<name>.yaml`

```yaml
id: etas_extract
desc: 用 ETAS 从 ARXML 抽取配置到输出目录
exe: bin/etas.exe
args: ["extract", "-i", "{input}", "-o", "{output}"]
inputs:
  input:  {type: path, required: true, desc: 输入 ARXML 路径}
  output: {type: path, required: true, desc: 输出目录}
timeout: 600
```

**字段说明**：

| 字段 | 必需 | 说明 |
|---|---|---|
| `id` | ✓ | 工具标识，与文件名一致 |
| `desc` | ✓ | 工具描述，**直接作为模型看到的 description** |
| `exe` | ✓ | 可执行文件路径，相对 `plugins/<plugin>/` |
| `args` | ✓ | 参数模板，`{name}` 从 `inputs` 填充 |
| `inputs` | ✓ | 参数声明，生成 JSON Schema |
| `timeout` | | 超时秒数，默认 120 |
| `encoding` | | 输出编码，默认 `utf-8`（Windows 老工具常需 `gbk`） |
| `stdin` | | 设为 `true` 时，输入以 JSON 从 stdin 传入，`args` 不再做模板替换 |

**三处设计取舍**：

1. **`desc` 直接作为工具描述** —— 不设 `description` 与 `summary` 两层，模型看到的即作者写的那一句。
2. **`inputs` 直接生成 JSON Schema** —— 支持四种 `type`：`string` / `path` / `int` / `bool`，够用。
3. **无 `output_schema`** —— 统一返回 `{ok: bool, log: str}`，细节在 log 中。需要结构化输出的场景在二期引入。

### 4.2 工作流契约 `plugins/<plugin>/workflows/<name>.yaml`

```yaml
id: etas
name: ETAS 抽取流程
steps:
  - id: preprocess
    tool: preprocess
    produces: [out/prepared.arxml]
  - id: extract
    tool: etas_extract
    produces: [out/extracted]
  - id: verify
    tool: verify
    produces: [out/report.json]
```

**设计**：

- **步骤按声明顺序执行**，默认线性，不写 `needs`
- 出现分支时才加 `needs: [step_id]`（本期不实现分支，预留字段）
- `produces` 是**硬约束的落点**：步骤执行后，代码检查这些路径真实存在

### 4.3 Profile 契约 `profiles/<name>.yaml`

```yaml
id: autosar
agents:
  intake:
    prompt: autosar:intake
    state: conversation
    skills: [autosar:requirement]
    tools: [autosar:publish_work_order]

  dev:
    prompt: autosar:dev
    state: workorder
    workflow: autosar:etas
    skills: [autosar:etas-flow]
    tools: [autosar:run_python]
```

**引用语法**：`插件名:资源名`，全平台统一。

| 字段 | 说明 |
|---|---|
| `prompt` | 引用 `prompts/<name>.md` |
| `state` | `conversation` 或 `workorder`，决定用哪个 state 类 |
| `workflow` | 引用的工作流；步骤工具自动带入，无需在 `tools` 重复声明 |
| `skills` | 引用的技能目录 |
| `tools` | **工作流之外**的通用工具 |

### 4.4 插件清单 `plugins/<plugin>/plugin.yaml`

```yaml
id: autosar
version: 1.0.0
```

两行。仅用于版本记录与冲突检测，**其余靠目录扫描**。

### 4.5 事件契约

JSONL 格式，一份流向终端渲染，一份写 `workspaces/<run>/events.jsonl`。

```json
{"seq":1,"ts":"2026-11-30T16:00:00.123+08:00","type":"reasoning","agent":"dev","text":"先看输入文件"}
{"seq":2,"ts":"...","type":"tool_call","agent":"dev","tool":"preprocess","args":{"input":"in/a.arxml"}}
{"seq":3,"ts":"...","type":"tool_result","agent":"dev","tool":"preprocess","ok":true,"ms":820}
{"seq":4,"ts":"...","type":"step_done","agent":"dev","step":"preprocess"}
```

**六种类型**：

| type | 必需字段 |
|---|---|
| `token` | `text` |
| `reasoning` | `text` |
| `tool_call` | `tool`, `args` |
| `tool_result` | `tool`, `ok`, `ms`, `log` |
| `step_done` | `step` |
| `error` | `message` |

`seq` 单调递增，支持回放与断线续接。

---

## 5. 多 Agent 设计

### 5.1 两个 Agent

```
工程师 ──▶ 对话 Agent (intake)
              │ 上下文 = 聊天记录
              │ 职责：澄清目标、产出工单
              ▼
           工单 (WorkOrder)
              │ 结构化、版本化
              ▼
          开发 Agent (dev)
              │ 上下文 = 工单（看不到聊天）
              │ 职责：按工作流推进开发
              ▼
           产物 + 交付
```

### 5.2 上下文隔离靠数据结构

```python
# harness/agents/states.py

class IntakeState(AgentState):
    """对话 Agent：只有聊天记录。"""
    messages: list[AnyMessage]

class DevState(AgentState):
    """开发 Agent：只有工单与步骤状态，没有 messages。"""
    work_order: dict
    steps_done: list[str]
    files: dict[str, str]
```

**关键**：`DevState` 里没有 `messages` 键，所以"dev 不需要知道用户聊了什么"在**类型系统层面**成立，不是靠提示词约束。

通过 `create_deep_agent(state_schema=DevState)` 注入（签名已验证支持）。

### 5.3 工单模型

```python
# harness/agents/workorder.py

@dataclass
class WorkOrder:
    id: str                    # WO-001
    version: int               # 只增不改
    goal: str                  # 目标
    acceptance: list[str]      # 验收条件
    inputs: dict[str, str]     # 输入文件路径
    constraints: list[str]     # 硬性约束
    created_at: str
    source: str                # 来自哪次对话
```

**`version` 只增不改**：任何变更产生新版本，保证"这次交付用的是哪版"永远可答。

### 5.4 两 Agent 的交互规则

| 方向 | 机制 |
|---|---|
| intake → dev | `publish_work_order` 工具写盘 |
| dev → intake | 产物 + 事件流 |
| dev 遇阻 | 抛出 `ask_intake` 事件，前端/终端提示切回 intake |
| 工程师 | 可随时与 intake 对话，dev 在检查点感知变更 |

**不直接调用**：两个 Agent 通过工单存储通信，保持松耦合。

### 5.5 线程隔离

两个 Agent 各自持有独立的 LangGraph `thread_id`：

```
intake: thread_id = "intake/<session>"
dev:    thread_id = "dev/<workorder_id>"
```

checkpointer 共用同一个 SQLite 库，但 namespace 分离。

---

## 6. 工作流与硬约束

### 6.1 硬约束的核心：工具可见性

不靠提示词说"必须先做上一步"，而是**上一步没完成，下一步的工具根本不在列表里**。

```python
# harness/tools.py（示意）

def visible_tools(workflow, steps_done, general_tools):
    """只给出当前可用的工具。"""
    tools = list(general_tools)
    for step in workflow.steps:
        if step.id in steps_done:
            continue                 # 已完成，不再暴露
        tools.append(step.tool)      # 只暴露下一个未完成步骤
        break                        # 一次只放一个工作流工具
    return tools
```

由此产生三条不可绕过的性质：

| 性质 | 原因 |
|---|---|
| 不能跳步 | 后续步骤的工具不在列表 |
| 不能回退 | 已完成的步骤工具已移除 |
| 全部完成 | 工作流工具全部消失 |

### 6.2 产物校验：说完成不算，文件在才算

步骤执行后，代码检查 `produces`：

```python
def verify_step(step, workspace) -> list[str]:
    """返回缺失的产物路径。"""
    return [p for p in step.produces if not (workspace / p).exists()]
```

- 全部存在 → `steps_done.append(step.id)`
- 有缺失 → 报错，步骤不推进，Agent 需要重试

**这条堵死了"假完成"**。

### 6.3 变更状态流

```
步骤未开始
    │ 工具调用
    ▼
步骤执行中
    │ 产物校验
    ├─ 缺失 → 回到执行中（Agent 重试）
    └─ 通过 → steps_done，暴露下一步工具
```

### 6.4 越界升级

Agent 调用不存在的工具 / 写受限路径时，**不静默失败**，而是转成提示：

```
⏸ 约束提示
  Agent 尝试调用 verify（第 3 步），但第 2 步 extract 尚未完成
  › 继续（按规则拦住） / 人工介入
```

---

## 7. 工具系统

### 7.1 工具构造

`ToolSpec` → LangChain `StructuredTool`：

```python
def build_tool(spec, workflow_step, workspace):
    def run(**kwargs):
        result = execute(spec, kwargs, workspace)   # 跑 exe
        if workflow_step and result["ok"]:
            missing = verify_step(workflow_step, workspace)
            if missing:
                return {"ok": False, "log": f"产物缺失: {missing}"}
        return result

    return StructuredTool.from_function(
        func=run,
        name=spec.id,
        description=spec.desc,
        args_schema=spec.json_schema(),
    )
```

### 7.2 exe 执行（Windows）

```python
def execute(spec, args, workspace):
    argv = [str(plugin_dir / spec.exe)] + [a.format(**args) for a in spec.args]
    proc = subprocess.Popen(
        argv,
        cwd=workspace,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding=spec.encoding,
        errors="replace",
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    try:
        out, _ = proc.communicate(timeout=spec.timeout)
    except subprocess.TimeoutExpired:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                       capture_output=True)
        proc.kill()
        return {"ok": False, "log": f"超时 {spec.timeout}s"}
    return {"ok": proc.returncode == 0, "log": trim(out)}
```

三个 Windows 要点：

| 要点 | 原因 |
|---|---|
| `encoding` 显式指定，不猜 | 默认 `cp936` 会乱码（已实测） |
| `taskkill /T /F` | 杀整个进程树，编译器常 fork 子进程 |
| `CREATE_NO_WINDOW` | 避免每个 exe 弹黑窗 |

### 7.3 补位工具 `run_python`

Agent 现场补能力的落点。**用固定元工具执行脚本，不用动态注册工具**。

> 实测依据：通过 `request.override(tools=[...])` 动态加工具时，模型能看到，但执行端报 `not a valid tool`。因为 `tools` 节点在编译期固定。所以灵活性应放在**数据**（脚本参数）里，而非**接口**（工具列表）里。

```yaml
id: run_python
desc: 在受控环境执行 Python 片段处理数据，结果赋给变量 result
sandbox:
  builtins: [len, range, sum, min, max, sorted, float, int, str, list, dict, set, enumerate, zip]
  no_import: true
  timeout: 30
```

四个可控性限制：禁 `import`、白名单 builtins、只读文件系统、资源限额。

---

## 8. 事件与终端呈现

### 8.1 渲染形态

```
◆ intake                              [思考]
  需要确认输入文件和验收标准…

⚡ publish_work_order
   {"goal": "周期改为 15ms", ...}
↳ ✓ 工单 WO-001 v1 已发布

▸ 开发 Agent 启动 · 工作流 etas · 3 步

◆ dev                                 [阶段 1/3] preprocess
  ⚡ preprocess
     {"input": "in/a.arxml", "output": "out/prepared.arxml"}
  ↳ ✓ 完成 0.8s

◆ dev                                 [阶段 2/3] extract
  ⚡ etas_extract
  ↳ ✓ 完成 142.3s

▸ 步骤 2/3 完成 · 产物校验通过

─────────────────────────────────────────────────
  WO-001 v1 · tokens 3.1k/820 · 2m31s · 2/3 步
─────────────────────────────────────────────────
```

### 8.2 渲染规则

| 事件 | 前缀 | 样式 | 展开 |
|---|---|---|---|
| `reasoning` | `◆` | 灰色 | **默认展开**，超 8 行折叠 |
| `token` | — | 白色 | 逐 token 追加 |
| `tool_call` | `⚡` | 黄色 | 参数超长截断 |
| `tool_result` | `↳` | 绿 / 红 | 长输出只显首行 |
| `step_done` | `▸` | 蓝色 | — |
| `error` | `✗` | 红色 | 展开 |
| Agent 切换 | `▸` | 青色 | — |

### 8.3 技术要点

| 点 | 做法 |
|---|---|
| 流式追加 | `rich.live.Live`，10 fps |
| 非 TTY 降级 | 重定向时自动去 ANSI |
| 中文宽度 | 交给 rich，不手算 |
| 状态栏 | `Layout` 分区，独立刷新 |
| Ctrl+C | 中断并保存状态，可续 |

### 8.4 事件双写

```python
for event in stream:
    writer.write(event)     # → events.jsonl
    renderer.emit(event)    # → 终端
```

渲染层是事件流的**消费者**，不是生产者。渲染出问题不影响审计。

---

## 9. 配置系统

### 9.1 两层配置

| 层 | 文件 | 内容 |
|---|---|---|
| 部署 | `.env` | 模型 endpoint、key、超时 |
| 结构 | `config.yaml` | 路径、渲染参数、默认值 |

分层的理由：`.env` 是平铺 KV，适合密码学材料与部署差异；`config.yaml` 有嵌套结构，适合平台参数。

### 9.2 `.env.example`

```bash
HARNESS_MODEL_BASE_URL=http://127.0.0.1:8000/v1
HARNESS_API_KEY=sk-replace-me
HARNESS_MODEL_NAME=qwen2.5-72b-instruct
HARNESS_TEMPERATURE=0.1
HARNESS_MAX_TOKENS=8192
HARNESS_TIMEOUT=120
HARNESS_CONTEXT_WINDOW=32768
```

### 9.3 `config.yaml`

```yaml
paths:
  plugins: plugins
  profiles: profiles
  workspaces: workspaces
  data: data

render:
  reasoning_lines: 8        # 思考折叠阈值
  show_args: true           # 是否显示工具参数
  color: true

agent:
  max_iterations: 50        # 单次 run 最大循环
```

### 9.4 合并

`harness/config.py` 是**唯一**读取配置的地方：

```python
@dataclass
class RuntimeConfig:
    model: ModelConfig
    paths: PathsConfig
    render: RenderConfig
    agent: AgentConfig

def load() -> RuntimeConfig:
    """读 .env + config.yaml，合并校验。"""
```

其余模块只认 `RuntimeConfig`，不直接读文件。

---

## 10. 上下文与记忆

### 10.1 上下文策略

| Agent | 状态类 | 策略 |
|---|---|---|
| intake | `IntakeState` | 聊天记录，长对话时摘要压缩 |
| dev | `DevState` | 工单 + 步骤状态，**不压缩** |

dev 不需要压缩的原因：工单是结构化的，天然紧凑；不包含几十轮对话。

### 10.2 记忆隔离（二期）

`StoreBackend` 的 namespace 是工厂函数：

```python
StoreBackend(namespace=lambda rt: (
    "mem", platform, baseline, agent_role, scope
))
```

三层隔离：平台 → 基线 → 角色。同一任务在不同基线各自沉淀，互不污染。

**本期不实现**，但状态类已预留字段位。

---

## 11. Windows 工程要点

### 11.1 编码（已实测）

```
default encoding: cp936     ← 乱码根源
stdout encoding:  gbk
fs encoding:      utf-8
```

| 配置 | 中文测试 |
|---|---|
| 默认 | `'����������� OK'` ❌ |
| `PYTHONUTF8=1` | `'中文输出测试 OK'` ✅ |

**三层统一**：

1. 进程级：`__main__.py` 顶部设 `PYTHONUTF8=1`
2. 工具级：声明 `encoding`，不猜
3. 回退链：声明值 → utf-8 → gbk → latin-1（兜底不失败）

### 11.2 路径

| 问题 | 对策 |
|---|---|
| 260 字符限制 | 开 `LongPathsEnabled` + `\\?\` 前缀 |
| 大小写不敏感 | 权限规则归一化比较 |
| 保留名 `CON/PRN/AUX` | 文件名校验 |

### 11.3 存储

SQLite + WAL（否则并发锁）：

```sql
PRAGMA journal_mode=WAL;
PRAGMA busy_timeout=5000;
PRAGMA synchronous=NORMAL;
```

---

## 12. 模块清单与依赖

| 模块 | 职责 | 预估行数 |
|---|---|---|
| `__main__.py` | 参数、编码、启动 | 60 |
| `config.py` | 配置合并 | 110 |
| `contracts.py` | 五契约模型与校验 | 200 |
| `registry.py` | 插件扫描、引用解析 | 160 |
| `process.py` | exe 执行 | 130 |
| `tools.py` | 工具构造 + 步骤守卫 | 230 |
| `events.py` | 事件构造与落盘 | 90 |
| `render.py` | 终端渲染 | 250 |
| `app.py` | REPL 与路由 | 190 |
| `agents/states.py` | 两个 state 类 | 40 |
| `agents/workorder.py` | 工单模型与存储 | 130 |
| `agents/intake.py` | 对话 Agent 装配 | 100 |
| `agents/dev.py` | 开发 Agent 装配 | 120 |
| `agents/pair.py` | 双 Agent 组合 | 110 |

合计约 1920 行。

### 12.1 依赖方向

```
app ──┬── pair ──┬── intake ──┐
      │          └── dev ─────┤
      │                       ├── assembly/agents
      ├── render ── events    │
      ├── tools ──┬── process │
      │           └── registry│
      └── config ─────────────┘
                    ↑
              contracts（无依赖）
```

单向，无循环。`contracts.py` 是最底层，不 import 任何平台模块。

---

## 13. 扩展方式

| 操作 | 做法 | 平台代码改动 |
|---|---|---|
| 加工具 | 放 YAML 进 `plugins/<p>/tools/` + exe 进 `bin/` | 0 |
| 加工作流 | 放 YAML 进 `plugins/<p>/workflows/` | 0 |
| 加技能 | 建 `plugins/<p>/skills/<name>/SKILL.md` | 0 |
| 加提示词 | 放 MD 进 `plugins/<p>/prompts/` | 0 |
| 加 Agent | 改 profile YAML | 0 |
| 加平台 | 新插件目录 + 新 profile | 0 |
| 加基线 | 新 profile，复用插件 | 0 |

**加一个新业务平台 = 一个目录 + 一份 profile，平台代码零改动。**

---

## 14. 落地计划

| 阶段 | 内容 | 验收 |
|---|---|---|
| **M1** | `config` + `contracts` + `registry` + `process` | 能加载插件，能跑通一个 exe |
| **M2** | `tools` + 工作流守卫 | 跳步被拦住，产物缺失不算完成 |
| **M3** | `agents/*` + `assembly` | 双 Agent 能跑通完整工作流 |
| **M4** | `events` + `render` + `app` | 终端可交互、可观测 |
| **M5** | 真实 exe / skill 替换 | 完整演示 |

每个 M 结束后可独立验证。

---

## 15. 已验证的技术事实

以下均在 `deepagents 0.7.43` / Python 3.13 / Windows 环境实测通过。

| # | 事实 | 影响 |
|---|---|---|
| 1 | `create_deep_agent` 支持 `state_schema` 参数 | 上下文定制可行 |
| 2 | 默认工具集 `ls/read_file/write_file/edit_file/delete/glob/grep/task` | 工具基线明确 |
| 3 | `astream(stream_mode=["messages","updates"], subgraphs=True)` 返回 `(ns, mode, payload)` | 事件流可行 |
| 4 | `len(ns)` = 子 Agent 嵌套深度 | 层级渲染可行 |
| 5 | `additional_kwargs.reasoning_content` → `{'type':'reasoning'}` 内容块 | 思考过程可见 |
| 6 | `chunk.usage_metadata` 提供 token 统计 | 成本可观测 |
| 7 | `interrupt_on` + `Command(resume=...)` 闭环 | 审批可行 |
| 8 | `skills` 扫描 `/skills/<name>/SKILL.md`，name 须等于目录名 | 技能机制明确 |
| 9 | Windows 默认 `cp936`，`PYTHONUTF8=1` 可修复 | 编码策略必要 |
| 10 | `request.override(tools=...)` 只影响模型请求，不影响执行端 | 动态加工具不成立，改用元工具 |
| 11 | rich 在 Windows 终端中文与 Unicode 正常 | 渲染方案可行 |
| 12 | deepagents 自带 `_windows_process.py` 轮询式管道读取 | Windows 子进程可用 |

---

## 附录 A：待确认项

| # | 问题 | 影响 |
|---|---|---|
| 1 | 插件名与工作流真实命名 | 声明文件内容 |
| 2 | 工作流真实步骤列表 | 工作流 YAML |
| 3 | exe 调用参数形状 | 工具 YAML 的 `args` |
| 4 | dev Agent 是自动启动还是人工确认后启动 | app.py 路由逻辑 |
| 5 | 是否支持分支工作流 | contracts 与 tools 的复杂度 |

## 附录 B：术语

| 术语 | 含义 |
|---|---|
| **工单 (WorkOrder)** | 结构化开发任务，intake 产出，dev 消费 |
| **步骤 (Step)** | 工作流的最小单元，一次工具调用 |
| **产物 (Produces)** | 步骤声明的输出路径，用于硬校验 |
| **插件 (Plugin)** | 一组业务能力的集合，即插即用 |
| **Profile** | Agent 装配方案，引用插件资源 |
| **契约 (Contract)** | 插件与平台之间的数据格式约定 |
