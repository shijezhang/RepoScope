# P1：结构化静态调用引用

2026-10-04，基线 `a609613`。本轮加入声明式关系引用与服务端核对，**268 项后端测试、Ruff 通过**。两条真实 fixture 答案主动提交引用并完成来源验证；普通文本及行为影响仍可能错误，不能将结构校验视为语义成功。

## 实现与契约

新增 `kind=relation` 和 `relation_refs`，每项仅填写原查询的 `artifact_id`、原始 `edge_index`。该 kind 必须至少有一项引用；其他 kind 若提供关系引用，同样校验。模型不能填写或覆盖解析状态、端点和版本。

服务端确认 artifact 属于本次 run、存在成功或 cached 的 `get_neighbors` 记录、正文 hash 与历史记录一致、原查询参数与快照相符、索引指向该快照已有 CALLS 边，并核对 incoming/outgoing 的锚点。非调用边、越界、跨 run 引用、缺少成功记录、篡改 artifact 或查询方向均拒绝，不猜替代索引。

核对通过后，在报告 `agent_answer.relation_observations` 中生成 caller/callee 的符号和名称、snapshot、Base/Head、查询方向、原始引用及真实 resolution。candidate 保持 candidate。`relation_validation=passed_for_declared_references` 仅表示已声明引用有效；未声明时为 `not_requested`。`semantic_validation` 仍是 `not_independently_reviewed`。

投影中的展示索引可能与原始索引不同，因此命名邻居新增可直接复制的 `relation_ref`，始终指向原 artifact 的边。紧凑和完整投影均遵守；模型侧使用 A 类型短引用，落库仍为 canonical ID。只有已观察到 CALLS 后，finish schema 才提供新增字段，避免对不使用图的默认任务增加 schema 开销。

原文 claims 的兼容路径保留：模型可以提交普通源码推断，它们不会自动获得关系核对标记。当前只支持已观察的静态 CALLS，**不支持用边引用证明“没有调用方”，也不校验引用是否蕴含整段自然语言或运行时结果**。审查补丁保留原关系引用，并在应用时重新核对；允许修改的文字仍可能与关系不一致。API/JSON 报告已有这些字段，前端本轮未新增专门的关系面板。

调查提示版本为 `investigation-v14-relation-references`。原 parser v5、图、固定流程、测试授权、总预算及审查默认关闭策略不变。

## 验证

新增五项测试覆盖合法绑定及审查保留、非调用边/越界/跨 run/缺少记录、artifact 篡改/方向错配、投影索引与真实运行时短引用往返、candidate 不升级。定向最终 **7 passed**；首次测试桩漏填既有必填 summary，修正测试输入后通过，失败日志保留。

最终全量 **268 passed**，1 条既有依赖弃用警告；Ruff check/format 通过（132 个文件）。前端未改，本轮未重跑前端；未执行目标仓库测试。

## 三条真实复验

每条 24k tokens、8 次决策、1,200 输出 tokens，总预留上限 72k。原任务输入和参考答案隔离规则不变，所有新结果单独保留，不替换旧 30 条。

| 任务 | 关系引用 | 观察与限制 |
| --- | --- | --- |
| click-02 | 未声明，not_requested | 搜索并读到了 Parameter.value_from_envvar 的调用源码；仍未补全另一调用方、Head 与 multiple 分支证据 |
| fixture-06 | C3 的 Base old_order → legacy，原索引 2 | 模型采用新 kind 与引用，服务端和审查后再次核对通过；行为影响和负数边界仍未充分检查 |
| fixture-02 | C2 的 Base old_order → legacy，原索引 2 | 同样采用并核对；摘要却将字面目标 total 外推为 plugin 不受影响，忽略 api.py 仍导入已删除 legacy 的模块加载风险 |

两条有效引用证明的是静态调用边及来源。关系类 claim 同时附带的“返回值受影响/执行会失败”并不因此得到验证。固定源码中 api.py 的 `from calc import Base, legacy, total` 仍存在；删除 legacy 可先导致模块导入失败，不能只按单个函数的调用目标判断不受影响。这是 AI 辅助源码分析，未执行目标代码，也不是独立人工金标。

三条总记账 **49,088 tokens**，审查部分 **4,960**，未知用量 0。Click 因正文覆盖不足跳过审查；两个 fixture 审查接受但未改答案。没有整体质量或因果成本收益结论。

只读审计核对 **2 条声明关系**、**26 个阶段源码引用**、**8 次邻居绑定**和 **20 次未解析原文行**，并重新应用原审查补丁。实际请求中的 A handle 与原始边索引也经过核对。计数包含部分重复出现的记录，不是独立样本数。

## 纠错机会：本轮仅完成预算测算

使用上一轮两份运行库的复制件，重建收尾输入，测算一个只开放 find_symbol、输出 256 tokens 的精简请求；保留当前回答的保守预留，不发模型请求、不改原库。尚未计入新增查询观察对后续回答的开销，因此不能据此承诺完整恢复。

| 历史任务 | 剩余 tokens | 当前回答上界 | 精简查找请求上界 | 合计 |
| --- | ---: | ---: | ---: | ---: |
| click-02 | 12,894 | 11,015 | 4,500 | 15,515 |
| fixture-06 | 12,469 | 11,262 | 4,445 | 15,707 |

两条均不能在现有预留下容纳额外请求。本轮**没有实现新增纠错请求路径**，没有删除回答预留、扩大预算或重试未知响应。后续需要进一步压缩或调整实际装箱后再验证，不能把测算当作纠错成功。

## 下一阶段

结构化引用已完成小范围工程与真实链路验证。下一步冻结本版本，运行原 30 条完整开发回归，分别统计未采用引用、引用被拒、引用有效但语义仍错的情况，同时报告开销和全部失败；避免继续只在三条任务上调试。模块导入与行为边界仍列为语义反例，不能用调用边替代其证据。

本轮未重跑完整 30 条。P1 语义可靠性未达标，P2 独立人工、未见 holdout、正式 B0–B4 仍未完成，T00–T07 不整体标完成。

## 证据与复现

- [冻结协议](../benchmarks/agent/relation-refs-2026-10-04/protocol.json)
- [运行、声明关系与源码观察](../benchmarks/results/agent-relation-refs-2026-10-04.json)
- [验证与证据索引](../benchmarks/results/agent-relation-refs-validation-2026-10-04.json)

`.venv/bin/python artifacts/agent-relation-refs-2026-10-04/audit.py` 只读重验三份真实结果；`recovery-budget.py` 在历史库复制件上重建预算测算，均不请求模型。真实返回的两条 `relation_observations` 可从结果索引和各运行 `agent_answer` 直接查看。完整日志、失败测试、复制件和模型请求均保留在本轮 artifacts 目录及索引指定的运行目录。
