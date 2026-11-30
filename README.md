# AUTOSAR CP Agent Harness MVP

## 安装和离线验证

在仓库根目录用 PowerShell 执行。已有虚拟环境可直接从安装依赖开始。

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m pip check
$env:PYTHONUTF8 = '1'
.\.venv\Scripts\python -m tools.smoke
```

离线验证使用脚本模型和真实 DeepAgents 图、SQLite、Windows 子进程。在临时工作区完成对话澄清、人工审批后建 v1、开发模型运行期间经 intake 审批发布 v2、拦截旧版写入和代码红线、门禁失败回流并最终交付 v2。示例 `cross_compile_demo` 和 `static_check_demo` 使用 Python 执行确定性的样例检查，接入真实项目时把 `executable`、`args`、`cwd`、`timeout` 改成厂商工具配置。

## 目录

```text
harness.yaml                     # 基线与双 Agent 声明
config/<baseline>/               # policy.yaml、executables.yaml
examples/<baseline>/             # 独立工作区、AGENTS.md、skills/*/SKILL.md
harness/
  __main__.py                    # CLI、线程、审批、门禁回流、签发
  agents.py                      # 工厂、工单热更、工具授权、写入拦截
  state.py                       # 工单版本、BaseStore 命名空间
  policy.py                      # 路径和内容规则、快照审计
  execution.py                   # 子进程、日志、独立交付门禁
tools/                           # 样例检查与离线集成验证
```

## 使用真实模型

在两个 PowerShell 窗口各自设置 `OPENAI_API_KEY`，或修改 `harness.yaml` 的 `model` 与对应认证环境。两个角色使用相同的工单 ID 和基线。两条 LangGraph 线程各自从 SQLite checkpoint 续跑。

```powershell
# 窗口 A，先提交初始需求，等待澄清
.\.venv\Scripts\python -m harness intake --baseline s32k-r1 --order WO-101 --message '把 Demo_GetPeriodMs 的周期改为 15 ms'
# 确认输入和验收，以实际对话为准
.\.venv\Scripts\python -m harness intake --baseline s32k-r1 --order WO-101 --message '确认输入是 src/Demo.c，保留函数签名，验收为返回 15U，请发布'
.\.venv\Scripts\python -m harness intake --baseline s32k-r1 --order WO-101 --decision approve

# 窗口 B，启动开发
.\.venv\Scripts\python -m harness dev --baseline s32k-r1 --order WO-101

# 窗口 A，在开发运行期间发布 v2（样例交付检查期望 20U）
.\.venv\Scripts\python -m harness intake --baseline s32k-r1 --order WO-101 --message '确认修订：周期改 20 ms，输入与接口沿用，验收为返回 20U，请发布新版'
.\.venv\Scripts\python -m harness intake --baseline s32k-r1 --order WO-101 --decision approve
```

开发线程如返回审批请求，查看 `interrupts` 中的工具及参数，用同一条 dev 命令加 `--decision approve` 或 `--decision reject` 续跑。同一批审批使用相同决策。若示例项目先跑完或返回 `development_pending`，再次运行 dev 命令即可从 checkpoint 接续并读取最新版。门禁每次运行最多回流三轮，超出后返回 `gate_failed` 和非零退出码。交付成功返回经校验的工单版本、工作区 SHA-256 摘要、检查结果与日志路径。

## 隔离与门禁

- `orders.db` 追加保存工单版本，用期望版本号防止并发覆盖。每个模型边界同步工单，旧版本提出的写入在执行前被拒绝。签发前再次检查工单版本和工作区快照。
- `memory.db` 通过 LangGraph `SqliteStore` 保存 `("baseline", repo_id, platform, baseline_id)`、`("workorder", work_order_id)` 和 `("session", session_id)` 数据。只有外部门禁通过后才写入基线经验。工单 ID 在状态目录中全局唯一。
- Agent 可读取基线文件和按需加载技能。内建写入被禁用，统一通过 `write_source` 校验目录、后缀和完整内容。独立门禁复查所有受管源文件及工单开始时的只读路径快照。样例红线是正则规则，生产上的 C 语义、MISRA 和 AUTOSAR 检查由真实静态检查器执行。样例文件使用 UTF-8。
- 本版按工作区串行化开发运行，intake 可并行改单。使用同一受信状态目录和独立基线工作区。配置、外部工具和工作区外的日志由工程师管理。子进程以启动 CLI 的用户账户运行并使用固定参数。接入具备构建脚本或插件执行能力的实际工具链时，应在低权限构建环境运行，并将输出配置到单独的产物目录，避免改动被审计的工作树。门禁凭证绑定检查时的工作树摘要，MVP 到签发凭证为止。
- 已核对 `deepagents 0.7.43`、`langgraph 1.2.24`、`langchain 1.5.2` 的安装版签名。此版本推荐显式给出 `model`，依赖默认模型的写法已标记弃用。
