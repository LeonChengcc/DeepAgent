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

最接近真实使用的形态。两个 Agent，用 `/` 命令切换。

```powershell
.\.venv\Scripts\python -m harness --order WO-001
```

进去后按顺序输入：

```
把 in/VCUEcuConfiguration.arxml 抽成 EcuC 配置头并做追溯签收，覆盖率 >= 0.9，头文件不许用浮点
```

对话 Agent 会把它整理成工单（`WO-001 v1 已发布`）。然后：

```
/dev
/run
```

开发 Agent 开始推工作流，你会看到 13 个步骤依次出现：

```
◆ dev
  ⚡ seed_workspace  [step seed]
  ↳ ✓ 完成 43ms
▸ 步骤 seed 完成 · 1/13
  ⚡ arxml_validate  [step validate]
  ...
▸ 步骤 signoff 完成 · 13/13
交付完成 WO-001 v1
步骤：13/13
签收：true
覆盖率：1.0
```

**随时可用的命令**

| 命令 | 作用 |
|---|---|
| `/wo` | 看当前工单的完整内容（目标、验收、输入、约束） |
| `/steps` | 看每一步的完成状态和产物 |
| `/events` | 事件文件路径 |
| `/run` | 再推一轮（已完成的步骤不会重做） |
| `/quit` | 退出 |

**值得亲手试的几件事**

1. **只给模糊需求** —— 输入 `把它改成 15ms`，它会先追问，不发布。
2. **中途退出再进** —— `/quit` 后重新执行同一条命令，`/steps` 显示已完成步骤还在，`/run` 从断点继续。
3. **越界调用** —— 看日志里 `✗ 越界：第 xxx 步尚未完成` 的提示，这是代码层拦下的，不是模型自觉。

---

## 路径 2：单发命令 + 看产物（约 3 分钟）

不进入 REPL，一步步来，方便看每一环的产物。

```powershell
# 1) 发布工单（对话 Agent）
.\.venv\Scripts\python -m harness --mode chat --order WO-002 --run-id t1 `
  --message "目标：抽取 in/VCUEcuConfiguration.arxml 的 EcuC 配置并完成追溯签收。验收：签收门禁全部通过，覆盖率 >= 0.9。硬约束：头文件不得使用浮点类型。"

# 2) 看工单
.\.venv\Scripts\python -m harness --mode status --order WO-002 --run-id t1

# 3) 推进工作流（开发 Agent）
.\.venv\Scripts\python -m harness --mode dev --order WO-002 --run-id t1

# 4) 看产物
Get-ChildItem workspaces\t1\out
Get-Content workspaces\t1\out\signoff.json
```

第 4 步应该看到 12 个产物文件，`signoff.json` 里 `"signed_off": true`。

---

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
# 离线全量（153 个，不需要网络）
.\.venv\Scripts\python -m pytest tests -q -m "not model"

# 只跑真实模型（4 个，约 2 分钟）
.\.venv\Scripts\python -m pytest tests -q -m model

# 全部 168 个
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

## 亲手验收硬约束（推荐，2 分钟）

这是这个平台的核心卖点，建议自己验一遍。

**A. 不能跳步**

```powershell
# 在 REPL 里，只发布工单不推进，然后问它
/wo
/steps      # 13 步全是 ·
```

模型是看不到 `signoff_check` 的，因为工具列表里只放了一个。日志里 `forced` 字段能看到步骤参数是代码注入的：

```powershell
Get-Content workspaces\demo1\events.jsonl | Select-String "forced" | Select-Object -First 1
```

**B. 产物缺失不算完成**

改坏一个工具脚本的产物路径，观察步骤不推进：

```powershell
Copy-Item plugins\autosar\workflows\flow_ecuc_baseline.yaml $env:TEMP\wf.bak
# 把 signoff 的 produces: [out/signoff.json] 改成 [out/never.json]
notepad plugins\autosar\workflows\flow_ecuc_baseline.yaml

.\.venv\Scripts\python -m harness --mode dev --order WO-002 --run-id t1
# 会看到反复重试：
#   ↳ ✗ 失败 / 产物缺失: ['out/never.json']（第 N 次尝试）
# 步骤停在 12/13，退出码 2

# 改回来再跑一次，能跑完
Copy-Item $env:TEMP\wf.bak plugins\autosar\workflows\flow_ecuc_baseline.yaml
```

**C. 步骤参数模型改不了**

```powershell
Get-Content workspaces\demo1\events.jsonl |
  ConvertFrom-Json |
  Where-Object { $_.type -eq 'tool_call' -and $_.step -eq 'seed' } |
  Select-Object -ExpandProperty forced
```

输出是 `input_dir, output, scenario` —— 这三个值来自 YAML，模型调工具时传什么都以 YAML 为准。

---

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

日志位置：`workspaces\<run-id>\events.jsonl`（事件）、`workspaces\<run-id>\steps.json`（步骤进度）、`data\harness.db`（工单与 checkpoint）。
