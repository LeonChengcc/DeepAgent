# AutoSAR CP Agent Harness

把 AutoSAR CP 的开发活动交给 Agent 推动，但确定性由**代码层的约束体系**保证，不依赖模型自觉。

设计文档见 [DESIGN.md](docs/DESIGN.md)，上手体验见 [TRY_IT.md](docs/TRY_IT.md)。

## 确定性从哪来

| 手段 | 落点 |
|---|---|
| 上下文隔离 | `DevState` 里没有 `messages`，dev 只读工单 |
| 不能跳步 | 只暴露下一个未完成步骤的工具 |
| 不能回退 | 已完成的步骤工具被移除 |
| 不能假完成 | 步骤产物由代码检查，文件不在就不推进 |
| 参数不可篡改 | 步骤的固定参数写在 workflow YAML，代码层覆盖模型给的参数 |
| 溯源 | 工单只增不改，事件双写 JSONL |

## 安装

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env    # 填入 endpoint / key / 模型名
```

工具不需要编译。`tools/*.yaml` 里的 `exe` 可以直接写 Python 脚本（`scripts/xxx.py`），
平台用运行 harness 的解释器启动它，也可以写 `.exe` 原生程序，两种混用没有区别。
需要指定别的解释器时设 `HARNESS_PYTHON`。

## 使用

```powershell
# 交互式：默认对话 Agent，/dev 切换后 /run 推进工作流
.\.venv\Scripts\python -m harness --profile autosar --order WO-001

# 单发
.\.venv\Scripts\python -m harness --mode chat --order WO-001 --message "把 in/a.arxml 抽成配置头并签收"
.\.venv\Scripts\python -m harness --mode dev  --order WO-001
.\.venv\Scripts\python -m harness --mode status --order WO-001

# 列出注册表
.\.venv\Scripts\python -m harness --list
```

## 目录

```
harness/            平台代码（不含业务）
  contracts.py        五个契约的模型与校验
  registry.py         插件扫描、插件:资源解析、引用校验
  process.py          工具执行（Python 脚本或原生 exe）、编码回退、进程树清理
  tools.py            工具构造、步骤守卫、产物校验、run_python 沙箱
  events.py  render.py 流式事件与终端渲染
  streaming.py        LangGraph 事件流 → harness 事件
  assembly.py         唯一 import deepagents 的地方
  app.py  __main__.py REPL、路由、入口
  agents/             states / workorder / intake / dev / pair
plugins/autosar/    业务插件：11 个 Python 工具、5 条工作流、2 个技能、2 个提示词
  scripts/            工具实现（YAML 里的 exe 直接指向这里）
profiles/           Agent 装配方案
tests/              代码测试、功能测试、异常用例、真实模型测试
```

## 测试

```powershell
.\.venv\Scripts\python -m pytest tests -q                       # 全部 170 个
.\.venv\Scripts\python -m pytest tests -q -m "not model"       # 离线 166 个
.\.venv\Scripts\python -m pytest tests -q -m model             # 真实模型 4 个
.\.venv\Scripts\python -m tools.platform_check                 # 五条业务全跑
```

`tests/test_tool_chain.py` 用 100 个真实 ARXML（`plugins/autosar/data/real/`）跑完整链路，
含 13 步全流程与 9 个异常用例。

## 扩展

| 操作 | 做法 | 平台改动 |
|---|---|---|
| 加工具 | YAML 进 `plugins/<p>/tools/` + exe 进 `bin/` | 0 |
| 加工作流 | YAML 进 `plugins/<p>/workflows/` | 0 |
| 加技能 | `plugins/<p>/skills/<name>/SKILL.md` | 0 |
| 加 Agent | 改 profile YAML | 0 |
| 加业务平台 | 新插件目录 + 新 profile | 0 |

## 已知环境要求

- Windows 上必须让 `PYTHONUTF8=1`（`__main__.py` 已设置），否则中文输出变 `cp936` 乱码
- 出网需要代理时，设 `HARNESS_HTTP_PROXY`，未设则回落系统代理
- 端点有丢包时 `assembly.RetryingTransport` 会重试，`HARNESS_MAX_RETRIES` 控制应用层重试
