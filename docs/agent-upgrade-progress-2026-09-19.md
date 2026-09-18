# RepoScope Agent 增强阶段记录

2026-09-19，持续实施中。目标仍是 `reposcope-agent-roadmap.md` 的 T00–T07；本文件不是全部完成声明。

## 已形成的实现

- 保留旧 Controller 决策循环与固定流程，新增 `durable`、可选 `langgraph` 调查运行时。LangGraph 使用 plan/investigate/act/assess/synthesize/await_input 节点及 SQLite checkpointer；业务状态、预算和执行意图由独立事务账本负责。
- 共用原 8 个工具，加入严格的输入/输出契约、结构化答案、执行引用、计划更新与结果回读。模型 claim 不能标成 verified；源码和执行引用分别校验。
- 新 Provider 支持 JSON 动作、独立 JSON 最终答案和原生 function calling。原生响应必须恰好一个动作；没有静默降级请求。模型内部 reasoning 不持久化。
- 请求前预留预算；缺失用量或崩溃导致结果未知时保守记账。测试意图先保存，已确认的执行可回读对账；授权绑定计划、快照、环境与预算，等待时释放 worker。
- 动态工具集合、证据缺口计划、无进展停止、反例检查；支持通过实验 feature flags 分别关闭规划、图工具、动态查询和上下文装箱。
- Agent 检索接入固定的已发布强索引，精确符号优先，按 Base/Head 区分。强检索在可终止子进程中执行，模型缺失等情况显式回退。
- Repo map、完整源码单元装箱、结构化观察摘要、持久结果指针；已知本地 tokenizer 可通过模型/revision/文件 hash 绑定启用，未知模型使用 UTF-8 保守计量。
- 关联追问保留父报告，同版本复用源码索引，切换版本重新建立作用域，测试授权和通过状态不继承。
- Web 调查面板、授权继续、引用跳转、时间线、离线回放；CLI 增加 agent-status/resume/replay/export-trace。OTLP 导出默认只写本地，显式传 endpoint 才发送元数据。

## 当前验证证据

| 证据 | 观察 | 范围 |
| --- | --- | --- |
| `artifacts/agent-upgrade/backend-tests-current.log` | 170 项后端测试通过 | 当前阶段工程检查，后续修改仍需相称复验 |
| `artifacts/agent-upgrade/frontend-tests-current.log` | 8 项 Playwright 契约通过；Vite/TypeScript build 通过 | 契约 mock 不代表语义精度 |
| `benchmarks/results/agent-baseline-2026-09-19.json` | 旧 fixed/Agent 各两例真实 Docker/模型对照，Agent 更慢 | 独立留存的旧实现基线 |
| `artifacts/agent-upgrade/probe-a2b9dbad37074555a29ff524be4ddbe4/result.json` | 两例完成测试、读取反馈并产出引用有效回答 | 12k 累计预算下的开发闭环；不是正式质量指标 |
| `artifacts/agent-upgrade/native-e47e388137ac4e629fb650865b5dd7c0/result.json` | 两次真实 native 请求，中间执行了实际源码读取工具，最终引用校验通过 | 原生协议链路；不是通用模型能力证明 |
| `artifacts/agent-upgrade/retrieval-5663da7984c343e787d1abe92422e756/result.json` | 两侧强索引发布、指针变化后 Head 绑定、精确优先、子进程 deadline 均通过 | 本地 MiniLM/CrossEncoder 工程验证，无检索金标 |
| `artifacts/agent-upgrade/ui-c98855b60f8c4be7aa8bc88839c4e673/ui-verification.json` | 真实 API/模型/Docker：等待授权→恢复→一次验证→带引用回答；追问不改父报告、不继承授权；页面错误 0 | 非 mock UI 验证；服务已停止 |
| `artifacts/agent-upgrade/experiment-index.json` | 保存开发过程中失败与成功实验的入口 | 不能选择性只保留成功结果 |

UI 截图位于上述 UI 目录：`awaiting-approval.png`、`investigation-answer.png`、`source-evidence.png`。第一轮 UI 输出上限不足的记录保留在 `ui-f2d1dd22c0c7421dbb35ac31f60a792d`，不覆盖成成功。

## 尚待完成与继续审计

1. T02：已补充编排耗时持久化、未知只读动作最多一次保守记账重放、预留竞争不得重复发请求，以及已完成 executor 记录重建报告。新增真实 Docker 故障注入验证：四份 executor 记录已保存但报告未保存，恢复后没有收集或执行新测试，原执行记录 hash 不变。结果见 `benchmarks/results/agent-recovery-2026-09-19.json`；此阶段 175 项后端测试、8 项前端契约及 build 通过。仍需最终逐项审计，不能推广成所有故障下的绝对保证。
2. T03：补充真实的多跳调查、反例修正和计划变化场景；当前测试反馈闭环不等于所有复杂任务都有收益。
3. T04/T05：继续补齐索引/大结果/跨版本上下文的边界测试；验证最终版本的检索分块证据与缓存绑定。
4. T06：当前真实 UI 主流程通过，仍需最终代码版本复验与完整交付文档。费用没有配置价格时保持未知，不填猜测价格。
5. T07：受控矩阵脚本已准备，需跑统一条件的 fixed、single-shot、legacy-normalized、investigation 及消融，保存重复运行与负面观察。
6. T07：`benchmarks/agent/review-2026-09-19-v3/` 已有 30 条待复核任务（18 条真实历史变更），**全为 unreviewed**。正式语义标签、来源分组裁决、未见 holdout 与正式 B0–B4 效果仍未完成；已向用户询问人工评审安排。模型不能替代该人工金标门槛。

### v2 调查协议

已加入模型初始规划和按预算触发的计划修订，源码/图事实分别检测新进展，测试计划缓存绑定报告 revision；模型侧短引用还原为 canonical ID 后才执行。最新观察必须送达下一次模型请求，查询被截断不再被误当成整个结果已移出上下文。正式协议版本为 investigation-v2。

`probe-d5eed01cbd2045cd9ed34863ef7f5cbc` 使用显式 24k/8 决策配置，实际经过模型规划、符号纠错、图补查、计划修订与回答，计划修订次数 1。它是开发证据，不与默认 12k 条件混算。`probe-c768be72b2004f2eb9d32fe457b1867d` 的两条默认预算测试反馈任务均产出引用有效答案。当前 v2 后端回归为 182 passed，日志 `artifacts/agent-upgrade/backend-investigation-v2.log`。

仍保留一个重要负例：`probe-69e2b13ec5b3414da635cc148d4c085a` 的回答引用有效，却错误猜测未读取的 Base 行为。这说明 ID/hash 校验不能替代语义评测；后续增加了两侧源码优先保留和最终回答空间预留，也不据此宣称语义错误已经完全消除。

### 冻结工程矩阵已完成

代码 `d1ac90f` 下，4 个方案×2 个 fixture×3 次重复，共 24 次对照，以及 5 个配置×2 个 fixture×2 次重复，共 20 次消融均已运行。实际核对了源码 hash、预算、SHA 对、profile 与测试池一致。汇总见 [工程评测记录](agent-engineering-evaluation-2026-09-19.md) 和 `benchmarks/results/agent-engineering-matrices-2026-09-19.json`。

新调查链路完成 6/6 次验证及引用有效回答，平均 13.35 秒、6558 tokens；单次回答为 8.22 秒、2679 tokens，固定流程为 3.12 秒、0 tokens。不能宣称新 Agent 更快或有正式语义收益。去规划在简单任务上仍完成验证，去上下文整理则因预算守卫全部提前停止；去图/动态查询的部分运行有合法引用却没有完成要求的验证。

### 当前持续运行的工作

30 条公开开发任务的只读预测已启动，结果根目录：`artifacts/agent-upgrade/dataset-52bff7fa63a14a1085fa6076527f2925/`。工具执行 session 为 `41362`，必须通过该 live handle 或实际进程确认状态，不能仅凭文件判断运行结束。最新观察已处理前五条任务；其中一例 invalid_tool，其余产出模型回答。所有预测保持 unreviewed，不自动执行目标测试，不给正式语义分数。

代码已提交至 `d1ac90f`，随后新增的数据集 runner、工程矩阵汇总和评测文档尚待阶段提交。原本的 `docs/interview-handbook-2026-09-10/` 不动。两个矩阵的进程均已正常结束（旧 sessions `36372`、`52369`），不要重跑。

后续优先完成：数据集运行结果审计；当前冻结版本的真实 UI/检索复验；逐项验收映射与交付状态/README/面试材料更新。正式人工评审与 holdout 门槛依然未满足，目标不能标 complete。

## 连续执行信息

- 当前分支：`zhangshijie/agent-investigation`；原始基线 `8630a351c7efb083ce393a980bbf13eeaf7a5589`。
- 既有 `docs/interview-handbook-2026-09-10/` 是任务开始前的未跟踪目录，保持不动。
- 模型配置使用已有 `artifacts/runtime.env` 指向的本地文件；不复制凭据。真实外发开发探针目前限公开自建 fixture。
- 已创建当前任务的一次性早间回报 automation，ID `reposcope`，计划北京时间 2026-09-19 08:00；不等于目标已完成。
- 继续运行前核对实际进程句柄；不要仅凭状态文件或观察超时重启实验。当前这份记录写入时，本地测试服务已停止。
- 目标保持 active；只有逐项完成并验证 T00–T07 才能标 complete。人工复核未满足时不能改写正式完成条件。
