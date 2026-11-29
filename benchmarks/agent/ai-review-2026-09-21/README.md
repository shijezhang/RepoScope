# 30 条开发任务语义评审（AI 辅助）

用户于 2026-09-21 授权 Codex 完成语义评审并继续推进开发。本目录明确使用 `reviewer_kind=ai` 和 `annotation_status=ai_reviewed`；原始人工模板、任务及预测未改写，正式评分入口仍不接受这些材料作为人工金标。

## 评审顺序与范围

1. 固定 `review-2026-09-19-v3/tasks.json` 的 30 对 SHA，逐题读取 Git diff、必要的完整源码/调用方及随提交修改的测试源码。
2. 在本轮读取预测正文前写入 `reference-notes.json`，再绑定源码副本和 hash 形成 `reference-review.json`。同一助手曾参与开发并知晓部分失败案例，这不是盲审或独立评审。
3. 对照原始 30 份预测填写 `prediction-notes.json`；有实质回答的 12 份均含逐 claim 裁决，并单独检查摘要，不能只看 claims。
4. 18 份没有实质回答的停止占位保留为 `no_answer`，没有删出分母。已有确定性报告仍保留，不能把整个产品称作“没有报告”。
5. 另行复核之前选择性重跑的 11 份，结果单独保存，不能拼接成更好看的 30 条结果。

没有执行目标仓库测试；新增测试源码仅用于理解预期，不作为已通过的证据。所有题目允许带明确边界的静态调查，故 `requires_validation=false`；若宣称实际运行成功仍必须有真实执行记录。

## 裁决标准

- `supported`：核心变更与主要影响有源码支持，未捏造运行结果；仍可有非关键未知，不代表覆盖所有场景。
- `partial`：核心调查缺少关键实现/调用方，或证据只覆盖局部，但没有将核心错误明确说成事实。
- `incorrect`：摘要或核心 claim 对真正改动的定位、原因或行为方向有实质错误。
- `no_answer`：Agent 仅生成停止占位，未提供语义结论。工程终止原因单独记录。

保守未知不直接算错误，但不能用“未知”替代任务要求的所有关键调查。引用合法不是语义支持；摘要也需承担证据约束。

## 结果与复现

原始 30 条：[评审表](../../results/agent-ai-semantic-review-2026-09-21.md) / [机器可读结果](../../results/agent-ai-semantic-review-2026-09-21.json)。

此前选择性重跑 11 条：[评审表](../../results/agent-ai-postrepair-review-2026-09-21.md)。两批共 74 个引用按固定 SHA 的 Git 原文逐项校验，记录在 `artifacts/agent-review-2026-09-21/citation-integrity.json`，不能据此得出语义正确率。

```bash
uv run --frozen python -m benchmarks.runners.agent_ai_review \
  artifacts/agent-upgrade/dataset-52bff7fa63a14a1085fa6076527f2925/result.json \
  benchmarks/agent/ai-review-2026-09-21/reference-review.json \
  benchmarks/agent/ai-review-2026-09-21/prediction-notes.json \
  --output artifacts/agent-review-2026-09-21/review-reproduced.json
```

脚本只验证任务/SHA/report hash/claim ID 绑定并汇总已写下的裁决，不自动产生语义标签。脚本拒绝缺失实质回答的评审、篡改报告和不匹配版本；正式评分器拒绝 AI 标签的测试仍有效。

## 来源分组与后续门槛

click-agent-history-05/06 的 CHANGES 都关联 issue2558，建议合并为 `click:issue2558-typing-fixes`，不能因不同 commit/PR 标识拆入开发与 holdout。其他分组保留为 AI 提案而非人工 confirmed。所有已分析的 30 条及 11 条选择性重跑都属于开发数据，不能再称未见样本。

后续先用失败类别做有界修复和开发复验；正式质量结论仍需要独立复核、冻结方案后的未见 holdout 及原 B0–B4 对照。本轮 AI 评审让开发继续推进，没有解除正式金标门槛。
