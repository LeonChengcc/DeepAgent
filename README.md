# AutoSAR CP Agent Harness

把 AutoSAR CP 的开发活动交给 Agent 推动，但确定性由**代码层的约束体系**保证，不依赖模型自觉。

设计文档见 [DESIGN.md](docs/DESIGN.md)，上手体验见 [TRY_IT.md](docs/TRY_IT.md)，实测记录见 [ACCEPTANCE.md](docs/ACCEPTANCE.md)。

## 确定性从哪来

| 手段 | 落点 |
|---|---|
| 上下文隔离 | Intake 按工单保留对话，Dev 按工单版本保存执行历史 |
| 输入绑定 | 发布时校验场景所需输入，运行时由 YAML 引用工单中的文件 |
| 阶段验收 | ECUC 场景开放一组工具，由代码复核配置、生成清单、头文件与静态检查 |
| 人工澄清 | Dev 提交问题和依据，Intake 获取答复后恢复执行或发布修订版 |
| 溯源 | 工单只追加版本，执行进度和产物按版本存放 |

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
# 交互式：工单通过校验后自动交给 Dev
.\.venv\Scripts\python -m harness --profile autosar --order WO-001 --workspace .\workspaces\demo

# 单发
.\.venv\Scripts\python -m harness --mode chat --order WO-001 --message "从 D:/inputs/candidate.arxml 抽取 ECUC 配置并生成配置头，验收要求静态检查通过"
.\.venv\Scripts\python -m harness --mode dev  --order WO-001
.\.venv\Scripts\python -m harness --mode status --order WO-001

# 列出注册表
.\.venv\Scripts\python -m harness --list
```

当前交互式场景是 ECUC 配置生成。用工单工作区内的相对路径或输入文件的绝对路径提交 ARXML。
验收通过后终端会打印产物目录，其中有配置清单、生成的头文件和 `acceptance.json`。
五条逐步执行的样例流程可通过 `tools.platform_check` 运行。

## 目录

```
harness/            平台代码（不含业务）
  contracts.py        五个契约的模型与校验
  registry.py         插件扫描、插件:资源解析、引用校验
  process.py          工具执行（Python 脚本或原生 exe）、编码回退、进程树清理
  tools.py            工具构造、步骤守卫、产物校验、run_python 沙箱
  events.py  render.py 流式事件与终端渲染
  streaming.py        LangGraph 事件流 -> harness 事件
  assembly.py         唯一 import deepagents 的地方
  app.py  __main__.py REPL、路由、入口
  agents/             states / workorder / intake / dev / pair
plugins/autosar/    业务插件：ECUC 阶段执行场景、五条样例工作流、技能和 Python 工具
  scripts/            工具实现（YAML 里的 exe 直接指向这里）
  data/real/          100 个真实 ARXML 测试数据
profiles/           Agent 装配方案
tests/              代码测试、功能测试、异常用例、真实模型测试
tools/              验收脚本（五条业务全跑）
```

## 测试

```powershell
.\.venv\Scripts\python -m pytest tests -q                       # 全部测试
.\.venv\Scripts\python -m pytest tests -q -m "not model"       # 离线测试
.\.venv\Scripts\python -m pytest tests -q -m model              # 真实模型 4 个
.\.venv\Scripts\python -m tools.platform_check                 # 五条业务全跑
```

`tests/test_tool_chain.py` 用 100 个真实 ARXML（`plugins/autosar/data/real/`）跑完整链路，
含 13 步全流程与 9 个异常用例。

## 扩展

| 操作 | 做法 | 平台改动 |
|---|---|---|
| 加工具 | YAML 进 `plugins/<p>/tools/` + 脚本进 `scripts/` | 0 |
| 加工作流 | YAML 进 `plugins/<p>/workflows/` | 0 |
| 加技能 | `plugins/<p>/skills/<name>/SKILL.md` | 0 |
| 加 Agent | 改 profile YAML | 0 |
| 加业务平台 | 新插件目录 + 新 profile | 0 |

工单校验规则在 profile 的 `review:` 段，插件可自行收紧，平台代码不动。

## 稳定性

| 场景 | 处理 |
|---|---|
| 端点丢包 | `assembly.RetryingTransport` 10 次指数退避 |
| 运行中断连 | `app` 从 checkpoint 重试整轮（`agent.turn_retries`） |
| 模型多传参数 | 参数校验错误以 `{ok:false}` 返回，模型下一轮自行修正 |
| 中断退出 | 步骤进度落 `steps.json`，下次启动从断点继续 |

## 已知环境要求

- Windows 上必须让 `PYTHONUTF8=1`（`__main__.py` 已设置），否则中文输出变 `cp936` 乱码
- 出网需要代理时，设 `HARNESS_HTTP_PROXY`，未设则回落系统代理
