---
name: autosar-flow
description: 指导 AutoSAR CP ARXML 配置抽取、代码生成、追溯与签收的执行顺序和判断标准
---

# AutoSAR CP 流程技能

## 何时用

当工单要求从 ARXML 抽取配置、生成 C 配置头、产出追溯矩阵或做签收门禁时使用。

## 硬约束（代码已强制，理解即可）

1. **一次只暴露一个工作流工具**。你看不到后续步骤的工具，别尝试跳过。
2. **产物由代码校验**。工具返回 `ok:true` 但 `produces` 声明的路径不存在时，你会收到"产物缺失"，必须重试。
3. **步骤参数由工单固定**。`args` 里的路径不需要你猜，直接调用工具即可。
4. **不能回退**。完成的步骤不再暴露。

## 执行顺序

```
seed → validate → index → 分类查询 → ecuc → codegen → check → trace → diff → report → signoff
```

- `validate` 先跑，结构不对时早失败。
- `index` 是后续所有分析的唯一数据源，产物 `out/index.json`。
- `codegen` 依赖 `ecuc` 产出的 `out/config.json`，不要传错。
- `report` 需要 `validate/check/trace/diff` 四份产物同时在盘上。
- `signoff` 是最后一道门禁，覆盖率不足会失败。

## 失败处置

| 现象 | 处置 |
|---|---|
| `arxml not found` | 检查输入路径是否相对工作区，应该是 `in/xxx.arxml` |
| `产物缺失` | 读出工具 log，确认输出参数与 `produces` 一致后重试 |
| `traceability gaps` | 需求引用的元素名在 ARXML 里不存在，需在思考中说明并按现状回报 |
| `static_check` 报 CFG-001 | 生成头里出现了 float/double，说明参数抽取混入了非数值定义 |

## 交付话术

完成后汇报三件事：步数完成情况、`signoff.json` 的 `signed_off`、`report.json` 的 `summary`。
