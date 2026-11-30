# 测试与体验指南

从零开始的四条路径，由快到慢。全部命令在仓库根目录执行。

## 0. 准备（只做一次）

```powershell
.\.venv\Scripts\python -m pip install -r requirements.txt   # 已装可跳过
Copy-Item .env.example .env                                  # 已存在则跳过
```

`.env` 里至少要有这三行：

```bash
HARNESS_MODEL_BASE_URL=https://api.mooko.ai/v1
HARNESS_API_KEY=sk-...
HARNESS_MODEL_NAME=deepseek-v4.1-flash-1017-cyber
```

---

## 路径 1：交互式体验（约 5 分钟）

先准备真实 ARXML，也可以用仓库自带的数据复现。

```powershell
New-Item -ItemType Directory -Force workspaces\ecuc-demo
Copy-Item plugins\autosar\data\real\autosar-configurator\Example__instance__VCUEcuConfiguration.arxml workspaces\ecuc-demo\candidate.arxml
.\.venv\Scripts\python -m harness --order WO-001 --workspace workspaces\ecuc-demo
```

输入 `请从 candidate.arxml 抽取 ECUC 配置并生成配置头，验收要求配置和生成的头文件通过静态检查。`

Intake 发布工单后，Dev 自行安排当前阶段的分析、抽取与生成。验收工具会根据工单输入复核阶段产物。验收通过后，终端会打印当前版本的产物目录。输入缺失时，终端会显示澄清问题。补回原路径后，在交互窗口告诉 Intake 文件已就绪。

| 命令 | 作用 |
|---|---|
| `/wo` | 查看当前工单 |
| `/steps` | 查看阶段进度 |
| `/events` | 查看事件日志路径 |
| `/run` | 推进或恢复执行 |
| `/quit` | 退出 |

用 `--no-autostart` 启动 REPL 时，发布后用 `/run` 手动开始。

## 路径 2：单发命令和产物检查

复用上一节准备的工作区。

```powershell
.\.venv\Scripts\python -m harness --mode chat --order WO-002 --workspace workspaces\ecuc-demo `
  --message "从 candidate.arxml 抽取 ECUC 配置并生成配置头，验收要求静态检查通过。"
.\.venv\Scripts\python -m harness --mode dev --order WO-002 --workspace workspaces\ecuc-demo
.\.venv\Scripts\python -m harness --mode status --order WO-002 --workspace workspaces\ecuc-demo
```

在 `dev/<工单目录>/v1/artifacts/out` 查看 `acceptance.json`、`config.json`、`codegen.json` 和 `gen` 下的头文件。已有工单发布修订版后，产物会写到对应的新版本目录。

## 路径 3：五条业务全跑（约 5 分钟）

一次验证 5 条业务流程（13/12/14/14/14 步），全部真实模型。

```powershell
.\.venv\Scripts\python -m tools.platform_check
```

输出：

```
[1/5] flow_ecuc_baseline code=0 41s RESULT done=13/13 ...
[2/5] flow_com_defs      code=0 157s RESULT done=13/13 ...
[3/5] flow_receiver_swc  code=0 8s  RESULT done=13/13 ...
[4/5] flow_sender_swc    code=0 110s RESULT done=13/13 ...
[5/5] flow_dcm_os        code=0 22s RESULT done=13/13 ...
PASSED 5/5
```

结果也写到 `logs\acceptance.json`。

---

## 路径 4：测试套件（约 4 分钟）

```powershell
# 离线测试
.\.venv\Scripts\python -m pytest tests -q -m "not model"

# 只跑真实模型（4 个，约 2 分钟）
.\.venv\Scripts\python -m pytest tests -q -m model

# 全部测试
.\.venv\Scripts\python -m pytest tests -q
```

想看某个能力怎么被守住，直接跑对应的文件：

| 想知道 | 跑这个 |
|---|---|
| 硬约束（跳步/回退/假完成） | `pytest tests/test_tools.py -q` |
| 真实 ARXML 全链路 + 异常 | `pytest tests/test_tool_chain.py -q` |
| 工具是 Python 脚本 | `pytest tests/test_script_tools.py -q` |
| 加插件不需要改平台 | `pytest tests/test_extensibility.py -q` |
| 边界与并发 | `pytest tests/test_robustness.py -q` |

---

## 验证阶段约束

```powershell
.\.venv\Scripts\python -m pytest tests/test_app.py -k "ecuc_scenario or missing_input"
```

用例覆盖跳过可选查询、验收拒绝被修改的配置头、工单版本隔离和缺输入后的澄清恢复。

## 换个业务试（体验扩展性）

**只换工作流**（同一个插件里 5 条任选）：

```powershell
.\.venv\Scripts\python -m tools.acceptance flow_dcm_os WO-TRY
```

**加一个新工具**：

1. 写 `plugins\autosar\scripts\my_tool.py`，接受 `--input` / `--output`
2. 写 `plugins\autosar\tools\my_tool.yaml`：

```yaml
id: my_tool
desc: 我自己的工具
exe: scripts/my_tool.py
args: ["--input", "{input}", "--output", "{output}"]
inputs:
  input:  {type: path, required: true, desc: 输入}
  output: {type: path, required: true, desc: 输出}
```

3. `.\.venv\Scripts\python -m harness --list` 里应该出现它

平台代码一行没改。

---

## 排错

| 现象 | 原因 | 处理 |
|---|---|---|
| `Connection error` | 端点需要代理 | `.env` 加 `HARNESS_HTTP_PROXY=http://127.0.0.1:65532` |
| 中文变乱码 | 没继承 `PYTHONUTF8` | 用 `-m harness` 启动（入口已设置），别直接 `python __main__.py` |
| `unknown profile` | profile id 写错 | `--profile autosar`，可用 `--list` 看 |
| 工单不存在 | 还没发布 | 先 `--mode chat` 发一次 |
| 步骤卡住不动 | 产物路径对不上 | 看 `workspaces\<run>\events.jsonl` 里最近一条 `tool_result` 的 `log` |

日志位置：`workspaces\<run-id>\events.jsonl`（事件）、`dev/<工单目录>/v<版本>/steps.json`（执行进度）、`data\harness.db`（工单与 checkpoint）。
