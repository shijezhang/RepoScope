# RepoScope 语义评审与证据上下文改进

日期：2026-09-21。范围：用户授权的 30 条开发任务语义评审，以及由评审发现推动的开发修复。本轮不把 AI 评审变成独立人工金标，不改变 T00–T07 的正式验收范围。

## 30 条评审完成

逐题读取固定 SHA 的完整 diff、相关源码及测试源码，先写参考草案，再检查模型预测的摘要和 claims。原始 30 条任务、预测与人工模板保持不变；评审身份明确为 AI，同一助手已参与实现，不称独立盲审。

| 分类 | 数量 | 含义 |
| --- | ---: | --- |
| supported | 3 | 核心静态结论有源码支持，不代表所有运行行为已验证 |
| partial | 7 | 关键实现或调用方未查清，保留了实质缺口 |
| incorrect | 2 | 摘要或关键结论有实质错误 |
| no_answer | 18 | Agent 只输出停止占位，确定性报告仍存在 |

原始 12 条 model_finished 并不等于 12 条语义成功。例如：

- `click-agent-history-01` 的真实修复是缓存同一个 HelpOption 对象；回答却声称 Base 不 eager、Head 新增 eager。Base 源码实际上已经设置 `is_eager=True`。
- `click-03` 只有类首注释变更；回答把改动定位到了未变化的 IntRange._clamp。
- `fixture-02/03` 未充分检查删除/重命名后残留的 `from calc import legacy`，没有解释模块导入层面的风险。

另审此前选定失败任务重跑的 11 份：3 supported、3 partial、1 incorrect、4 no_answer。两批不能拼接成“修复后的 30 条成绩”。两批共 74 个引用的 ID/hash/固定 SHA 原文均通过校验，仍然存在错误或不完整解释。

入口：[完整评审包](../benchmarks/agent/ai-review-2026-09-21/README.md)、[30 条裁决表](../benchmarks/results/agent-ai-semantic-review-2026-09-21.md)、[11 条另审表](../benchmarks/results/agent-ai-postrepair-review-2026-09-21.md)。

## 根据评审修复的具体问题

原上下文优先选择较短的影响符号或相关 repo map 条目，在类注释、模块变量、模板字符串和较长函数变更上，可能提供了合法但不包含真正改动的源码。新增 `change_evidence.py` 直接按现有报告的 diff hunk，从固定快照建立 Base/Head 配对源码窗口，仍使用原有 evidence ID/hash 和引用校验。

窗口明确标为片段，完整保留 hunk 与最多三行上下文；零行一侧只作插入/删除锚点。最多装入四组，省略数量显式保留，不能把窗口当完整函数，也不能据未显示的代码推断安全。解析器、代码图、测试执行器没有改变。

第一轮接入后又发现上下文保留缺陷：`click-03` 初始规划看到了真正注释变更，但后续工具 schema 占用达到装箱目标，关键窗口被省略；最终回答再次称不知道具体 diff。该负例和首轮实现独立保存，不能覆盖成修复成功。

修正后，关键窗口优先于旧历史，并在剩余总预算内获得额外空间，避免工具 schema 达到常规装箱目标就把源码全部挤出。最新观察仍必须送达，必要时移除后面的可选窗口。高 schema 开销回归测试修复前失败、修复后通过。

## 同组六条开发复验

固定问题、Base/Head 快照、parser、检索配置、模型接口及选项、预算和功能开关；每版各运行一次。控制组为改动前实现，第一轮仅加入窗口，最终版修复窗口保留。18 次结果完整保存，没有将中间失败覆盖成成功。

| 版本 | supported | partial | incorrect | no_answer | 预算记账 tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| 控制组 | 0 | 2 | 1 | 3 | 91,206 |
| 第一轮窗口 | 1 | 2 | 2 | 1 | 96,957 |
| 最终保留策略 | 3 | 2 | 0 | 1 | 101,558 |

| 任务 | 控制组 | 第一轮 | 最终版 |
| --- | --- | --- | --- |
| click-03：注释变更 | no_answer | partial | supported |
| click-agent-history-01：帮助对象缓存 | incorrect | no_answer | partial |
| click-agent-history-03：空串默认值 | partial | supported | supported |
| click-agent-history-07：Zsh fpath | partial | partial | supported |
| httpx-agent-history-01：extensions | no_answer | incorrect | no_answer |
| httpx-agent-history-06：URL 编码 | no_answer | incorrect | partial |

最终版确实让注释、空串默认值、Zsh 模板三类核心解释获得源码支持，但帮助对象缓存仍没查全，extensions 任务仍预算停止，URL 任务还遗漏已有 %xx 保留机制及 params 区别。多 hunk 的优先选择和长任务预算分配仍需下一阶段改进。

这组结果是按已知失败选择的开发诊断，由同一 AI 助手评审，且存在迭代选型和模型随机性，不是正式准确率、holdout 或因果收益证明。最终版记账 token 更多；完整后端测试曾与模型复验并行，因此不作墙钟速度比较。供应商模型别名一致，也不等于可冻结的模型权重。

结果入口：[条件绑定与汇总 JSON](../benchmarks/results/agent-context-comparison-2026-09-21.json)、[最终逐题评审](../benchmarks/results/agent-ai-retained-review-2026-09-21.md)、[第一轮负例](../benchmarks/results/agent-ai-first-treatment-review-2026-09-21.md)。

## 工程验证

最终全量后端 `uv run --frozen pytest -q` 为 203 passed（1 条依赖弃用警告）；ruff check/format 通过。检查记录见 [验证清单](../benchmarks/results/agent-ai-review-validation-2026-09-21.json)。新增测试覆盖窗口引用、插入/新增文件锚点、最新观察与高 schema 开销下的证据保留，以及评审身份、报告篡改和无 claims 摘要不得自动忽略。前端未修改，本轮没有重跑前端检查。

首轮工程核对中，一个测试错误假设非 Python 文本不在快照内，已按真实快照契约修正；同轮修改源码触发了一次既有 implementation-hash 恢复保护。原始日志保留，冻结代码后的完整回归另行记录。

## 评审与数据治理

新增 `agent_ai_review.py` 仅校验绑定并汇总显式裁决：任务/SHA/report hash 必须匹配，实质回答必须有评审，逐 claim 裁决需覆盖同一答案，评审笔记不能覆盖 AI 身份。正式 `--formal` 入口仍拒绝 AI 参考标签。

来源分组新增提案：click-agent-history-05/06 都关联 issue2558，应保守归为同源，避免拆分泄漏。其余分组仍不是人工 confirmed。已用过的所有任务仍属于开发集，不改名为未见 holdout。

## 尚未完成

独立人工语义与来源复核、冻结新 holdout、原 B0–B4 正式质量比较仍未完成。AI 评审已经提供开发诊断，可以继续修复和复验；无需以“等待人工”为理由停止所有工程推进。真实类型检查、Windows/Zsh/TLS 等上游运行场景本轮没有执行，也没有标为通过。
