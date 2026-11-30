# 验收记录

平台按 [DESIGN.md](DESIGN.md) 落地后的实测结果。

## 环境

| 项 | 值 |
|---|---|
| 平台 | Windows，Python 3.13.0 |
| 框架 | deepagents 0.7.43 / langchain 1.5.2 / langgraph 1.2.24 |
| 模型 | `deepseek-v4.1-flash-1017-cyber` @ `https://api.mooko.ai/v1` |
| 工具 | 11 个 Python 脚本工具，由 harness 解释器直接启动，无编译步骤 |

## 测试

```
206 个用例，全部通过
  离线 202：contracts 15 / registry 13 / process 14 / script_tools 13 / tools 23
            workorder 12 / streaming 13 / events_config 17 / app 23
            robustness 12 / tool_chain 15 / extensibility 5 / encoding 154
            review 17 / review_gate 7
  真实模型 4：intake 追问、intake 发布、dev 全流程、断点续跑
```

## 真实 ARXML

`plugins/autosar/data/real/` 共 100 个 ARXML，来源：

| 仓库 | 文件数 | 特征 |
|---|---|---|
| `DD-Silence/Autosar-Configurator` | 62 | ArcCore 工程，含 `VCUEcuConfiguration.arxml`（7 模块 / 173 容器 / 592 参数）、Com/Dcm/Os BSWMD |
| `cogu/autosar` | 38 | SWC 示例，含 ReceiverComponent / SenderComponent 与端口定义 |

## 五条业务流程

每条都用**真实模型**跑到底，工作流步数、工具种类、产物传递如下：

| 工作流 | 步数 | 不同工具 | 产物作为下一步输入 |
|---|---|---|---|
| `flow_ecuc_baseline` | 13 | 11 | 32 |
| `flow_com_defs` | 12 | 11 | 30 |
| `flow_receiver_swc` | 14 | 11 | 33 |
| `flow_sender_swc` | 14 | 11 | 33 |
| `flow_dcm_os` | 14 | 10 | 36 |

验收脚本：`.venv\Scripts\python -m tools.platform_check`

```
[1/5] flow_ecuc_baseline code=0 167s done=13/13
[2/5] flow_com_defs      code=0  14s done=13/13
[3/5] flow_receiver_swc  code=0  99s done=13/13
[4/5] flow_sender_swc    code=0  61s done=13/13
[5/5] flow_dcm_os        code=0  45s done=13/13
PASSED 5/5
```

单工作流的模型调用量：775k 输入 / 17k 输出 token。

## 硬约束实测

| 约束 | 验证方式 |
|---|---|
| 只暴露下一步 | `test_visible_tools_exposes_single_step`、`test_workflow_with_ten_steps_still_exposes_one_tool` |
| 不能跳步 | `test_cannot_skip_step`（返回 `blocked` 与越界提示） |
| 不能回退 | `test_cannot_go_back_after_completion` |
| 产物缺失不推进 | `test_missing_product_blocks_progress` |
| 步骤参数由代码固定 | `test_step_args_override_model_values`（模型改路径无效） |
| 同名脚本出现两次 | `test_same_exe_twice_gets_distinct_step_tools`（index / baseline_index） |
| 断点续跑 | `test_tracker_persists_and_resumes` 与真实模型 `test_resumed_run_keeps_completed_steps` |
| 模型多传参数不崩溃 | `test_unknown_argument_becomes_tool_failure` |
| 缺陷工单不发布 | `test_rejected_draft_does_not_publish`、`test_wrong_suffix_blocks_publish` |
| 校验后自动交接 | `test_converse_hands_off_after_publish`、`test_converse_skips_handoff_without_publish` |

## 异常用例

`test_tool_chain.py`、`test_robustness.py` 与 `test_script_tools.py` 覆盖：坏 XML、
缺失输入、模块过滤无命中、空配置、头文件浮点、缺 include guard、缺失产物、
损坏 JSON、缺失脚本、超时、非法 import、并发发布、Unicode 与超长参数、
带空格路径、产物越界、模型多传参数、参数类型错误。

## 稳定性

| 场景 | 处理 |
|---|---|
| 端点丢包 | `assembly.RetryingTransport` 10 次指数退避（上限 8s） |
| 运行中断连 | `app._aturn` 从 checkpoint 重试整轮（`agent.turn_retries`，默认 3） |
| 模型多传参数 | 参数校验错误以 `{ok:false, log}` 返回，模型下一轮自行修正 |
| 中断退出 | 步骤进度落 `steps.json`，下次启动从断点继续 |

## 已知环境事项

- Windows 必须 `PYTHONUTF8=1`；`__main__.py` 已设置，否则中文变 `cp936` 乱码
- 工具脚本按 `PYTHONUTF8=1` + `-X utf8` 启动，插件作者不用自己处理编码
- 出网需要代理时设 `HARNESS_HTTP_PROXY`，未设则读系统代理
- 工具是 Python 脚本，跟随运行 harness 的解释器；需要独立解释器时设 `HARNESS_PYTHON`
