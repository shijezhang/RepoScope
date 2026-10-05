# RepoScope Agent 增强 ToDoList

2026-10-07 当前交付与逐项证据入口见 [交付验收](agent-delivery-2026-10-07.md)。以下保留原计划/历史验收映射；工程实现不代替独立人工金标、未见 holdout 或正式 B0–B4，T07 仍未完成。

日期：2026-09-19。状态：T00–T07 实施与验收中。勾选仅表示该代码/工程工作项已有证据，不表示整个阶段或正式效果已达标；逐项范围见 [验收映射](agent-upgrade-audit-2026-09-19.md)。正式人工语义复核与 holdout 等门槛仍未完成。

2026-09-21 进展：已按用户授权完成 30 条 AI 辅助语义评审，并进行证据上下文修复和开发复验，见 [阶段报告](agent-semantic-review-2026-09-21.md)。AI 评审不替代下列正式人工验收条件。

后续阶段已交付改动排序与回答预算改进，见 [新阶段记录](agent-ranking-budget-2026-09-21.md)；六例开发复验不替代 30 条全量回归或正式 holdout。

2026-09-22 已完成原 30 条完整开发回归与 AI 复核，见 [报告](agent-full-regression-2026-09-22.md)。本轮继续暴露语义和预算缺口，未达到正式质量验收。

审计基线：`8630a351c7efb083ce393a980bbf13eeaf7a5589`，RepoScope 0.2.0。本次核对了源码、现有规划、ADR 与交付记录；没有重跑历史实验，也没有把文档中的历史测试数量当成本次验证结果。

## 1. 建议与目标

继续把 RepoScope 做成**有证据约束、可恢复、可评测的代码变更调查 Agent**。保留现有“固定快照 → 代码图 → 影响分析 → 测试选择 → Docker 验证 → 报告”的主线，在其上补齐 Agent 的调查、反馈和结论能力。

优先形成三项可独立深挖的简历亮点：

1. **证据驱动的 Agentic RAG**：围绕变更提出假设，选择检索和图工具，搜索反例，输出可核验的结论。
2. **可靠的 Agent 执行机制**：持久化状态、人机协作、预算、幂等与故障恢复；清楚说明框架能力和业务保证的边界。
3. **可复现的 Agent 评测闭环**：用固定流程、单次回答、动态调查的同条件实验，解释 Agent 在哪些场景值得调用。

完成核心阶段后，再做“覆盖缺口驱动的回归测试生成”；多 Agent 和跨任务记忆放在有实测需求的阶段。组件数量不是验收标准。

## 2. 规划时的能力与缺口（基线 8630a351）

| 方面 | 当前源码/记录 | 本次应补什么 |
| --- | --- | --- |
| 业务基础 | 固定 SHA/snapshot/evidence hash，双侧 diff，图影响，测试选择与 Docker runner | 复用，保持确定性分析可独立运行 |
| 工具调用 | `agent/controller.py` 已有 8 个 Pydantic 参数工具及作用域校验 | 统一工具结果/错误契约，接原生 tool calling，保留 JSON 兼容模式 |
| 模型接口 | `llm/provider.py` 使用 JSON mode，解析 `tool/arguments/summary`；不是原生 function-calling 消息循环 | 能力协商、完整 tool-call/result 消息、有界错误恢复 |
| 决策 | 有界循环、重复查询停止、最多一次已授权双侧验证 | 显式假设、证据缺口、下一步选择、反例检查和重规划 |
| 结论 | 已有 `Claim`、确定性结构影响 claims 和引用校验；`finish` 直接结束循环 | 模型调查结果尚未形成独立结构化最终回答；扩展现有 Claim，避免另造报告体系 |
| 恢复 | SQLite 保存工具轨迹，worker 有 lease/中断回收，测试有 attempt | 工具日志不等于完整 Agent checkpoint；补齐计划、预算、待执行动作、授权和执行对账 |
| 检索 | 默认 BM25/标识符/RRF，可选 Dense/CrossEncoder 和发布索引 | Agent 当前 `Search(snap)` 走基础检索，需接入显式冻结的强检索配置与查询策略 |
| 上下文 | 完整证据单元装箱、最近 3 条工具结果、前 6 个影响候选、保守字节预算 | 面向问题的 repo map、证据工作集、可回读摘要与精确/保守双模式计量 |
| 产品 | React 工作台、SSE、源码/图/测试结果、任务与完整度区分 | 可见的调查过程、结论证据卡、暂停恢复与同快照追问 |
| 效果证据 | ADR007 的两个开发 fixture 闭环成功，但 Agent 更慢；正式收益未证明 | 独立复核任务集、同条件对照、轨迹指标和负面案例 |

本次读取入口：[Controller](../src/reposcope/agent/controller.py)、[Provider](../src/reposcope/llm/provider.py)、[Context](../src/reposcope/agent/context.py)、[Claim](../src/reposcope/models.py)、[报告校验](../src/reposcope/reports/render.py)、[Worker](../src/reposcope/jobs/worker.py)、[历史交付状态](delivery-status.md)、[ADR007](decisions/007-short-structured-decisions.md)。

## 3. 技术选型与增量接入

| 技术 | 建议 | 服务的具体问题 |
| --- | --- | --- |
| Python/Pydantic/FastAPI/SQLite | 保留 | 输入、工具、业务报告和任务事实来源 |
| LangGraph | 在新 Agent 编排层增量接入，作为可选依赖；旧 Controller 保留为对照 | 显式状态图、checkpoint、interrupt/resume；不替代 Store、检索或 runner |
| 原生 tool calling + JSON Schema | 在 Provider 适配层新增；不支持的供应商继续 JSON fallback | 工具名/参数/结果的完整协议，降低手写 JSON 契约歧义 |
| BM25 + Dense + RRF + CrossEncoder + NetworkX | 复用现有实现 | 动态检索、图扩展和证据排序；不换图数据库 |
| 本地结构化 trace + 可选 OpenTelemetry/Langfuse 导出 | 先保证本地可用；外部 exporter 默认关闭 | 调用链、成本、失败定位、实验关联 |
| MCP 官方 Python SDK | P1 新增只读服务适配层，锁定实际测试版本 | 让外部 Agent 复用 RepoScope 的证据能力 |
| pytest + coverage + 现有 Docker profile | 保留并扩展测试草案验证 | 生成测试后的执行反馈，执行权限不交给模型 |
| 多 Agent / 长期记忆 | P2 实验项 | 仅解决可独立调查和已验证经验复用，不作为默认必经流程 |

以下是规划时的选型约束；实施后 LangGraph 已作为可选依赖接入，当前状态见验收映射。T02 先验证 Python 3.12、序列化和恢复契约，再锁定版本。若无法满足约束，记录 spike 结果并沿同一 `AgentRuntime` 接口实现显式状态机，不为引入框架重写基础设施。

```mermaid
flowchart LR
    A[现有确定性分析] --> B[冻结问题与运行配置]
    B --> C[计划和证据缺口]
    C --> D[检索与图工具]
    D --> E[更新假设和检查反例]
    E -->|仍需补查且有预算| C
    E -->|需要验证| F[核对已有授权或等待用户]
    F --> G[现有 Docker runner]
    G --> E
    E --> H[结构化回答与证据校验]
    H --> I[现有报告与工作台]
```

此图中的 Planner、Verifier 是节点职责，不默认等于多个 Agent，也不要求每个节点都调用 LLM。

## 4. 优先级、依赖与执行顺序

P0 是简历主线，P1 是业务与接入扩展，P2 是按实测需要选择的实验。工期为熟悉项目的单人有效工作日粗估，不是交付承诺；人工标注、模型额度和环境准备另计。

| ID | 优先级 | 交付任务 | 依赖 | 粗估 |
| --- | --- | --- | --- | --- |
| T00 | P0 | 冻结任务契约、开发样例和原始基线 | 无 | 1–2 天 |
| T01 | P0 | 工具协议与带证据的最终回答 | T00 | 2–3 天 |
| T02 | P0 | 可恢复状态图、人机协作和执行对账 | T01 | 3–5 天 |
| T03 | P0 | 假设驱动的规划、反例检查与重规划 | T01、T02 | 3–4 天 |
| T04 | P0 | 接通自适应检索和代码图证据扩展 | T01、T03 | 2–3 天 |
| T05 | P0 | 预算内上下文管理和同快照追问 | T02、T03 | 2–3 天 |
| T06 | P0 | Trace、回放与 Agent 工作台 | T01–T03；随后覆盖 T04/T05 | 3–4 天 |
| T07 | P0 | 正式对照、消融、失败分析和简历证据 | T00 起同步准备，T01–T06 后验收 | 4–6 天 |
| T08 | P1 | 覆盖缺口驱动的回归测试生成 | T02、T03、T06、T07 | 4–6 天 |
| T09 | P1 | 只读 MCP Server | T01、T06 | 1–2 天 |
| T10 | P2 | 有边界的并行调查与反例审查 Agent | T03、T06、T07 | 3–5 天 |
| T11 | P2 | 仓库调查经验记忆与成本路由 | T05、T07；T10 非必需 | 2–4 天 |

建议先完成 T00–T07，约 20–30 个有效工作日。可以把 T06 的最小事件记录提前，T07 的样例复核贯穿开发。**不必把 P2 全部完成才投递简历。**

## 5. 可执行 ToDoList

### T00｜冻结契约、场景和基线

要解决：防止一边改 Agent，一边改变测试题、预算和成功定义，最后无法解释提升来自哪里。

- [x] 新建 Agent 增强 ADR，说明本计划与原 M4/M7 的关系；保留 [实施边界](decisions/001-implementation-boundaries.md) 和 [原升级计划](reposcope-upgrade-plan.md) 的主线。后续测试生成、多 Agent 属于明确的新阶段，不追溯改写 V1 范围。
- [x] 冻结运行 manifest：源码 SHA、两侧快照、parser/index/profile 版本、模型/供应商、prompt/schema 版本、预算、执行授权、数据 split。
- [x] 从已有 fixture 与真实历史变更建立 12–20 条开发任务：简单定位、多跳影响、删除/改名、动态关系未知、覆盖缺口、环境不匹配、无影响、工具错误/中断。
- [x] 每条任务写清业务成功条件、允许的数据、禁止偷看的标签、可接受的 `unknown/inconclusive`；不要求固定工具序列。
- [x] 保存当前 fixed 与旧 Controller 的独立运行结果；历史 ADR 结果引用为历史证据，不覆盖、不混算新基线。
- [x] T00 起即记录最小 step event、时延和 token 用量，为后续 T06 复用。

改动入口：`benchmarks/runners/agent_validation.py`、`benchmarks/runners/metrics.py`、`benchmarks/review/`；拟新增 `benchmarks/agent/` 及增强 ADR。

验收：同一 manifest 可重放；未复核样例不能进入正式指标；失败样例不消失；基线与新方案的数据和执行权限一致。

面试可讲：Agent 的业务成功与进程成功有什么区别？为什么现有两条成功 fixture 不能证明收益？

### T01｜统一工具协议，交付真正的调查回答

要解决：当前 Agent 能选择工具，但最终 `finish` 没有交付对应用户问题的结构化答案。

- [x] 抽出 `ToolRegistry`：schema、参数/结果校验、作用域、只读/副作用属性、超时、结果大小限制；复用现有 8 个工具实现。
- [x] 定义统一 `ToolResult`：`call_id/status/data/evidence_ids/truncated/error_code/retryable`；保留业务校验，注册表不能代替权限检查。
- [x] Provider 支持原生 tool-call/result 消息和 JSON fallback，显式保存调用模式；不宣称 JSON mode 本身保证完整 JSON Schema。
- [x] 定义 `AgentAnswer`，复用/扩展现有 `Claim`：问题答案、支持证据、反证、未知项、建议下一步、对应 execution 引用。`finish` 接收并持久化该结果。
- [x] 区分静态结构事实、行为推断、测试观察和未决问题。`verified` 必须有明确可程序核对的含义；模型不能自行把推测或 passed 状态升级为事实。
- [x] 对引用做 ID/快照/行号/hash 校验；执行证据引用通过独立类型与 runner 记录核验。引用有效不等于语义正确，后者由 T07 复核。
- [x] Schema 错误和只读工具可恢复错误最多一次预算内修正；重复调用返回已知结果/无新增证据提示，再次无进展则停止。不可恢复越界直接终止该动作。
- [x] 统一更新 JSON、Markdown、HTML 与前端类型；答案校验失败保留确定性报告与失败原因。

改动入口：`agent/controller.py`、`llm/provider.py`、`llm/messages.py`、`models.py`、`reports/render.py`；拟新增 `agent/tools.py`、`agent/contracts.py`。以上源码路径均相对 `src/reposcope/`。

验收：源码片段中的诱导指令、跨快照 ID、伪造 execution、非法参数、缺字段、截断输出均有确定行为；正常任务能导出带引用的答案，历史报告仍可读取。

面试可讲：原生 tool calling 和 JSON mode 的区别；schema 能保证什么；如何避免“引用是真的，结论却是假的”。

### T02｜可恢复状态图与人机协作

要解决：持久轨迹不能自动提供断点续跑；恢复时必须核对测试副作用是否已发生。

- [x] 引入 `AgentRuntime` 接口及可选 LangGraph backend，包裹现有工具和 Provider；固定流程和旧 Controller 保留用于兼容和对照。
- [x] 建模 `plan → investigate → assess → await_input/validate → synthesize`，以及 `partial/cancelled/interrupted` 出口；计划、已知证据、待决问题、累计预算进入 checkpoint。
- [x] 明确权威数据：Store 管 jobs/executions/report revision/授权/预算账本；checkpointer 保存 Agent 控制状态和这些记录的 ID。恢复先与 Store 对账，不能用旧 checkpoint 覆盖新执行事实。
- [x] 模型调用前预留预算，完成后按实际 usage 结算；usage 缺失或请求结果不明时保守记账。重启不能清零已消耗 token 或恢复已失效授权。
- [x] 测试动作先写 execution intent 与幂等键，再提交 executor；键至少绑定 run、plan、两侧 SHA、环境、测试资产及 attempt。依靠已有 execution ID 对账，不能只依靠内存 `test_submitted`。
- [x] 处理“动作已执行、结果尚未记账”的崩溃窗口；状态不明确则等待核对或标需处理，不盲目重跑。不宣称外部执行天然 exactly-once。
- [x] 扩展现有 `allow_tests`：已授权且范围不变可直接执行；新增/改变执行范围才进入持久化审批。审批绑定 plan hash、profile、预算和 attempt，拒绝后输出部分报告。
- [x] 暂停不占 worker lease；记录等待时间与实际执行时间，设置明确的授权有效期。继续、重复继续、取消与过期请求都校验状态版本。
- [x] 增加只读可解释的 resume 状态接口及工作台按钮；不把重新创建分析任务伪装成从原步骤恢复。

改动入口：`agent/controller.py`、`jobs/worker.py`、`jobs/submission.py`、`graph/store.py`、`api/app.py`；拟新增 `agent/runtime.py`、`agent/state.py`、`agent/budget.py`。

验收：在模型调用前后、工具提交前后、结果入库前后注入崩溃；恢复后不重复提交已确认测试、不重置预算、不丢授权。并发 resume 只有一个生效；取消能回收容器。保留结果不明确的诚实状态。

面试可讲：为什么框架 checkpoint 不能替你保证副作用幂等？日志、checkpoint、业务执行记录分别负责什么？

### T03｜假设驱动的规划、反例检查与重规划

要解决：让 Agent 围绕业务问题选择动作，而不只是轮流调用工具。

- [x] 定义 `InvestigationPlan/Hypothesis/EvidenceGap`：待回答问题、已有支持/反证、缺什么证据、可采取动作、终止条件。只保存简短决策理由，不保存内部思维链。
- [x] 从确定性报告提取有限个调查目标，例如“删除符号是否仍被 Base 调用方依赖”“行为变化是否只有候选动态路径”。
- [x] 根据证据缺口选择 `search_code/get_neighbors/find_paths/read_evidence` 等；工具结果驱动计划更新，环境错误不能当成业务反证。
- [ ] 增加反例检查节点：关键结论发布前，核对反方向证据、版本混淆、未覆盖分支；先程序校验，仅对确有歧义的问题使用预算内模型审查。
- [x] 增加无进展检测：相同证据集合、同类无效查询或无法满足的缺口触发停止；新改写 query 不自动算新增证据。
- [x] 只读证据足够即可结束；行为问题在已授权范围内使用现有测试计划验证。模型不能无依据删除原始影响候选、缩小保守回退测试池或补造静态图边。
- [x] 保持当前每分析一次双侧验证上限，直到 T08 通过单独 ADR 引入新的预算/attempt 契约；不能靠无限试错制造闭环。

改动入口：拟新增 `agent/planner.py`、`agent/verifier.py`，接入 T01/T02；复用 `analysis/impact.py`、`analysis/selection.py`。

验收：三种任务出现可解释的不同轨迹——简单定位直接回答、多跳影响主动扩展、证据不足保留未知；预设失败反馈能触发计划改变；无收益任务能及早退出。轨迹差异只证明功能，收益由 T07 判定。

面试可讲：Workflow 与 Agent 的边界；ReAct 与显式计划如何结合；反思为什么可能浪费 token；怎样定义停止。

### T04｜自适应检索与图证据扩展

要解决：把已有强检索、图结构和版本一致性真正接到 Agent 决策上。

- [x] 工具接受服务端批准的 retrieval profile；运行开始冻结基础/强检索模式、发布版本、模型 revision，查询过程中不追随会变化的发布指针。
- [x] 优先符号/路径精确查询，失败后按问题选择 BM25/混合检索；跨函数影响再进行有界图扩展，避免每个问题都启动最重链路。
- [x] 增加预算内问题拆分/查询改写，把业务问法映射到代码概念；保留原问题、子查询及返回证据来源。
- [x] Base 和 Head 检索结果分别标记，删除符号从 Base 继续追踪；候选与 unknown 动态关系不升级为确定边。
- [x] 合并去重、重排结果，保留检索分数来源及截断信息；新增证据仍绑定正确快照，向量复用不复用过期 evidence ID。
- [x] 模型权重缺失、发布语料 partial 或无法满足预算时显式降级；不静默下载模型，不把缺失当空结果。

改动入口：`agent/tools.py`、`retrieval/search.py`、`retrieval/index_bundle.py`、`indexing/publication.py`；保持现有算法实现。

验收：加入符号精确、自然语言、跨文件、删除符号和未知动态调用样例；记录 Evidence Recall@k、最终答案支持率、调用成本；与固定检索比较。强检索可被显式关闭。

面试可讲：为什么向量召回不够；何时该用代码图；检索分数为什么不等于结论置信度。

### T05｜上下文工程与同快照追问

要解决：简单截取最近结果容易丢失早先的重要证据，完整上下文又可能提前耗尽预算。

- [x] 用现有符号图生成面向问题的 repo map：路径、签名、重要关系、证据定位；按相关性和预算选择，不增加另一套解析器。
- [x] 分离任务工作集、证据全文和历史摘要：prompt 保留活跃假设、关键证据 ID、最近失败和未决问题，大结果落 Store 并按 ID 回读。
- [ ] 摘要保留出处、遗漏列表和来源 hash；最终行为结论必须回到原始证据，不能把摘要作为新的事实来源。
- [x] 已有 tokenizer 可确认时精确计量；未知模型保留保守上界，误差可观察。预留下一步结果和最终回答的空间，而非只预算输入。
- [x] 同快照追问复用证据索引并创建 child run，原报告/预算/授权不被覆盖；会话上下文按父子运行显式关联。
- [x] 切换 commit 创建新作用域，只继承问题背景；旧证据与测试通过状态必须失效或重新绑定后验证。

改动入口：`agent/context.py`、`llm/messages.py`、`graph/store.py`、`api/app.py`；拟新增 `agent/repo_map.py`，保持现有不可变报告契约。

验收：长轨迹下关键证据可回读，摘要前后引用保持有效；测量 token/成本与答案质量变化；跨 SHA 追问不能沿用旧执行结论。

面试可讲：上下文工程和 RAG 的区别；为什么不能只保留最后几轮；摘要失真和缓存失效如何处理。

### T06｜可观察、可回放的 Agent 工作台

要解决：用户和面试官能看见 Agent 在查什么、证据如何改变结论、失败在哪里。

- [x] 定义 run → step → model/tool/execution 的关联事件；记录 prompt/template 版本、输入摘要/hash、脱敏后的结构化决策、结果引用、时延、token、错误和预算余额。
- [x] 补齐请求失败、工具失败、被拒动作和 finish 事件；没有 usage 的调用显示未知，费用按显式价格配置版本估算，不展示伪精确值。
- [x] 在现有 SSE 和报告页上增加“调查计划、证据时间线、结论/反证、未决问题、成本”面板；复用当前源码和执行结果查看器。
- [x] 集成 T02 暂停/继续与 T05 同快照追问；页面刷新能从持久状态重建，事件可按 cursor 补读。
- [x] 区分离线回放与重新执行：回放已记录的输入输出，不发新模型请求、不重跑测试；缺少模型输出时明确只能回放元数据。
- [x] 本地记录为默认，可选 OpenTelemetry/Langfuse exporter；凭据不入 trace，源码上传遵循显式配置，exporter 失败不影响报告交付。

改动入口：`api/app.py`、`graph/store.py`、`reports/render.py`、`apps/web/src/main.tsx`、`apps/web/src/types.ts`；拟新增 `agent/events.py`、`apps/web/src/AgentPanel.tsx`。

验收：真实模型、真实 runner 至少各一条端到端轨迹；SSE 断连/刷新/恢复不丢最终状态；能离线解释一次“先猜错、后因证据修正”的过程。UI 契约 mock 与真实验证分别标记。

面试可讲：从错误答案反查检索、工具、上下文和模型；可观察性与可恢复性的区别。

### T07｜正式评测、消融与简历证据

要解决：回答“为什么需要 Agent，它比固定流程好在哪里”，而不是只展示一次成功演示。

- [ ] 沿用原 120 条任务建设目标，先完成独立复核的 30 条开发集、再冻结按来源隔离的 holdout；未达到正式规模时明确报告实际 n，不用自动变异凑数。
- [ ] 覆盖真实历史变更、无影响、动态未知、环境不可用、覆盖缺口等类别。标签包含最小必要证据、允许的未知结论、关键错误和可接受答案，不要求措辞一致。
- [ ] 按 origin group/同源 issue/变更系列划分，防止修复前后、近似变体泄漏；holdout 不参与 prompt 调整。真实漏洞修复可能被模型预训练见过，应注明这个无法完全排除的限制。
- [ ] 保留原 B0–B4 定义，尤其 B4 对 B3 的 Agent 边际贡献；另外命名“当前产品固定流程”“相同证据单次 LLM 回答”“旧 Controller”“新 Agent”的工程对照，不能冒称缺少组件的模式是完整 B3。
- [x] 在开发集做去规划、去图扩展、去自适应检索、去上下文压缩等单变量消融，再冻结候选方案；不在 holdout 上试遍组合选赢家。
- [x] 相同问题、模型、快照、候选池、环境、权限和预算上限；所有方案均报告实际 token、测试时长、总成本。缓存冷热条件一致，固定流程不能偷看 Head 失败标签。
- [ ] 指标至少包括业务任务成功率、证据支持率、无依据结论率、正确保留未知率、工具有效率、重复调用率、恢复成功率、P50/P95 时延与每成功任务成本。基于评测集的零违规只能说明该集通过，不能宣称系统绝对安全。
- [x] 为业务成功定义硬条件：回答关键问题、有有效且支持结论的证据、不出现关键错误；要求验证的任务必须实际完成可比验证。区分完整、部分、不可判断，均保留在分母说明中。
- [ ] 正式语义标签由独立人工复核；LLM judge 仅辅助预审，并报告抽样一致性，不能直接当金标。复用已有 metrics 对未复核样例与跨 split 同源样例的拒绝逻辑。
- [ ] 对模型随机性做预先约定的重复运行，按来源组做配对置信区间；样本/独立组太少则标探索性观察。失败、超时和缺失按预先规则计入，不能只报成功请求。
- [ ] 写证据包：任务清单、manifest、原始轨迹、机器指标、语义复核、至少一个无收益/更慢案例、最小复现命令。

改动入口：`benchmarks/runners/agent_validation.py`、`benchmarks/runners/metrics.py`、`benchmarks/review/`；拟新增 `benchmarks/runners/agent_evaluation.py` 和报告文档。

验收分两层：工程能力通过即可声称实现；只有质量/成本对照支持时，才能声称收益。启用 Agent 的条件沿用原计划：复杂任务有可解释的质量改善，或相当质量下更低成本；没达标就保持可选调查模式。

面试可讲：怎样做公平 baseline；为什么“引用合法率 100%”不代表答案正确；负面实验如何影响产品默认策略。

### T08｜覆盖缺口驱动的回归测试生成

要解决：已有测试没有覆盖关键行为时，Agent 能产出一个可审查、可执行的回归测试草案。此项最能体现代码 Agent 的执行反馈，但需要 T07 的独立评测基础。

- [ ] 单独 ADR 扩展原 V1 范围：只生成测试草案 artifact/patch，不自动修改业务源码、不自动提交 PR；生成和执行是两个独立能力。
- [ ] 输入由用户问题、行为契约、当前快照代码、已有测试风格和覆盖缺口组成；记录 Agent 实际看到的信息，隐藏评测补丁/答案不能进入 prompt。
- [ ] 先生成 `TestIntent`（验证哪个行为、预期与来源），再生成测试；没有可靠行为预期时请求澄清或产出待确认草案，不能把模型直觉当 oracle。
- [ ] 测试只应用到独立派生快照/执行目录；用 base/head SHA、相同测试 patch hash、环境 digest 和 seed 绑定每次执行。业务源码与原始报告保持可追溯。
- [ ] 按预先定义的任务方向比较：新引入回归通常 Base pass/Head fail；历史修复通常修复前 fail/修复后 pass。检查两侧 API 和测试资产兼容性，不强行套用单一方向。
- [ ] 校验 AST/收集/运行；compile 或 collection 失败与行为断言失败分别记录。空断言、直接抄输出、无意义 mock、仅检查版本标签的测试不算有效。
- [ ] 引入最多一次修订、固定总 token/时间/测试批次预算；每次 patch 与 attempt 单独保存。当前一次验证契约不直接放宽，新增测试实验必须使用独立执行计划。
- [ ] 使用重复运行、变异检测或覆盖证据评估测试价值；断言语义仍需独立复核。重复通过不是已证明无 flaky，测试草案也不是正式金标。

改动入口：拟新增 `agent/test_author.py`、`execution/test_draft.py`，复用 `execution/runner.py`、pytest 插件和既有 Docker profiles。

验收：有效测试生成率、收集成功率、可比执行率、真实缺陷检出率、无效测试比例和成本分开报告；模型不能通过删除断言/修改业务源码获得“修复成功”。

面试可讲：测试生成的 oracle problem；为何覆盖率高不代表测试有效；执行反馈能修语法，却未必能修业务理解。

### T09｜只读 MCP Server

要解决：把 RepoScope 的快照证据能力提供给外部 Agent，形成实际可演示的协议接入。

- [ ] 使用官方 Python SDK 建立单独可选入口，先支持本地 stdio；核对并锁定开发时实际稳定版本，不复制过期 API 示例。
- [ ] 提供查已登记分析、代码检索、图路径、证据读取、已有测试结果等只读工具；复用 T01 注册表与服务端范围校验。
- [ ] Resources 提供不可变报告/证据引用；明确 MCP 暴露工具不等于 RepoScope 自己拥有规划能力。
- [ ] 首版不接任意远程 MCP 工具、不暴露 shell、不开放测试执行；模型可见工具由会话 repo/snapshot scope 决定。
- [ ] 用协议测试客户端与一个真实 MCP host 各验证一次；输出、截断、无权限、跨作用域调用可审计。

改动入口：拟新增 `src/reposcope/integrations/mcp_server.py`，增加 optional dependency 与 CLI 入口。

验收：外部 Agent 可从相同 snapshot 获取与原工具一致的证据；版本、schema 与 trace 可追踪；只安装基础依赖时原功能照常可用。

面试可讲：MCP 和 function calling 分别处在哪一层；为什么协议本身不能代替授权和数据隔离。

### T10｜有边界的多 Agent 协作实验

进入条件：T07 发现复杂跨模块任务存在可独立调查的分支，且单 Agent 在现有预算下存在瓶颈。原计划 V1 不引入多 Agent，本项是后续独立 ADR/实验开关。

- [ ] 最多两个只读 Investigator 分别调查独立模块/假设，返回类型化子结论、证据、未知项与花费；使用独立上下文。
- [ ] 主控做证据去重与冲突合并，Verifier 搜索反例。多模型投票或多个角色意见一致不算事实验证。
- [ ] 全局预算统一分配，子 Agent 不自行扩额、不独立启动测试；只有协调者能提交已授权执行计划。
- [ ] 每个分支保存 parent/child trace，支持超时、部分失败、取消传播及确定性的结果合并顺序。
- [ ] 在相同总 token/工具/执行预算下，与单 Agent 顺序调查比较；同时报告通信开销和延迟，保留没有收益的结果。

改动入口：拟新增 `agent/delegation.py`，复用 T02 子图、T01 契约与 T06 事件。

验收：确有独立分支、共享证据不串版本、总预算不超额、单分支失败仍可交付部分结果。无收益则不启用默认模式。

面试可讲：为什么拆角色不等于有效 Multi-Agent；共享状态竞争、错误相关性和并行成本如何处理。

### T11｜仓库调查经验记忆与成本路由

进入条件：存在重复仓库调查和足够的 T07 数据；避免把 RepoScope 扩成与 MemoAgent 重复的通用长期记忆系统。

- [ ] 保存经过确认的仓库测试入口、环境约束、常见失败模式和有效调查策略；附来源 run、有效范围、版本与过期条件。
- [ ] 将“策略经验”与“代码事实”分开：新 SHA 可复用查找方法，不能复用旧证据 ID、旧行为结论或旧测试通过状态。
- [ ] 先用 SQLite 元数据与关键词匹配实现检索，只有规模/效果需要时才添加语义记忆检索。
- [ ] 将简单任务路由到确定性流程，复杂任务进入 Agent；模型升级依据显式错误/证据缺口及固定规则，不能用未经校准的自评分触发无限升级。
- [ ] 记忆池只来自允许的历史数据，按 split/来源隔离；测试开/关记忆以及固定模型/路由策略的单变量效果。

改动入口：拟新增 `agent/memory.py`、`agent/routing.py`，复用 Store、预算与评测基础。

验收：过期知识被拒绝，跨仓库不误复用，holdout 不泄漏；只有质量不退化且成本/重复工作减少才启用。

面试可讲：短期状态与长期记忆的区别；经验复用为什么不等于缓存答案；路由阈值如何确定。

## 6. 开源参考：借鉴机制，不照搬整个系统

以下来自本次查阅的官方仓库/文档或作者论文。能力会随版本变化，落地时应固定依赖版本和对应参考 commit；本规划不使用 stars/榜单成绩作为选型依据。

| 来源 | 可借鉴能力 | 对应任务 | 本项目的取舍 |
| --- | --- | --- | --- |
| [LangGraph Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)、[Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) | checkpoint、会话作用域、暂停/恢复；恢复会重入节点，副作用需单独设计 | T02、T05 | 仅引入 Agent 编排，业务执行事实仍在 Store |
| [SWE-agent 作者论文](https://arxiv.org/abs/2405.15793)、[源码](https://github.com/SWE-agent/SWE-agent) | 面向模型设计代码导航/执行接口，研究接口设计对行为的影响 | T01、T08 | 保留受控工具，不扩成任意 shell Agent |
| [OpenHands Software Agent SDK](https://github.com/OpenHands/software-agent-sdk) | Agent、工具、会话、事件、workspace 的模块边界和隔离执行 | T02、T06、T08 | 复用已有 Docker runner，参考边界，不整体替换 |
| [Aider repository map](https://aider.chat/docs/repomap.html) | 相关符号地图、依赖图排序和 token 预算内选择 | T04、T05 | 复用现有 Python AST/NetworkX，不平行引入第二套解析 |
| [Deep Agents](https://github.com/langchain-ai/deepagents) | 子 Agent 独立上下文、上下文摘要/落盘、持久状态 | T05、T10、T11 | 借鉴上下文与委派方式，不叠加另一套完整 harness |
| [Langfuse](https://langfuse.com/docs/observability/overview) | LLM/tool/retrieval trace、时延/token/成本观测与质量关联 | T06、T07 | 本地事实和复现优先，平台接入可选 |
| [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) | tools/resources 与标准传输的服务接入 | T09 | 首版只读 stdio，核心权限来自 RepoScope 服务端 |

## 7. 阶段验收与演示

### 阶段 A：先形成真正可展示的 Agent

完成 T00–T03，加上 T06 最小时间线。选择一个真实变更，演示“问题 → 假设 → 工具补查 → 发现反证 → 修正结论 → 带引用回答”。另演示进程中断后恢复，且不重复执行已确认测试。

### 阶段 B：形成可投递的核心项目证据

完成 T04–T07。交付三类独立 demo：简单任务无需 Agent；复杂任务因补查得到有效证据；证据不足诚实结束。提供 Agent 与固定流程对照及负面结果。**此阶段已足以作为完整项目经历，不要求先做多 Agent。**

### 阶段 C：增强业务亮点与接入

完成 T08、T09。展示“现有测试未覆盖 → 生成测试草案 → 沙箱验证 → 人工复核”和外部 MCP host 查询证据。生成测试能力必须单独标出评测输入与 oracle 来源。

### 阶段 D：按证据投入进阶实验

择需完成 T10/T11。不能为补齐关键词而默认开启额外 Agent、记忆数据库或多模型路由。

每项完成时更新 delivery-status 与对应 ADR，记录“实现/开发验证/正式效果证明”三个状态。功能开发按项目要求运行 `uv run --frozen pytest`、相称的 `ruff check/format --check`；涉及前端时执行 `npm --prefix apps/web ci`、`npm --prefix apps/web run build` 及相称的契约/真实 UI 测试。解析规则若改变，必须升级 parser version 并重跑全量/增量一致性。本计划本身仅新增文档，不触发这些运行测试。

## 8. 简历与面试材料如何落地

以下是完成对应任务后的表达模板，不代表当前已具备；指标只能在 T07/T08 有证据后填写。

- **Agent 决策**：“在既有代码图与混合检索上实现证据驱动的变更调查 Agent，通过规划、工具调用、反例检查及执行反馈回答跨文件影响问题，结论绑定不可变快照与源码证据。”
- **运行可靠性**：“基于 LangGraph/Pydantic 实现可恢复调查状态图、结构化工具协议与人机协作，结合执行账本与幂等对账处理崩溃恢复，保持累计预算与授权范围一致。”若最终未采用 LangGraph，删除该技术名。
- **效果验证**：“构建按变更来源隔离的 N 条复核任务集，比较固定流程与 Agent，报告复杂任务成功率 X→Y、平均成本 Z 及失败边界。”没有可靠增益则改写为“完成对照与消融，明确适用场景”，不填预期数字。
- **业务扩展**：“针对覆盖缺口生成可审查回归测试，在固定环境与相同测试资产下验证两侧行为，并区分收集失败、不可比和真实断言失败。”仅 T08 验收后使用。

必须能回答的追问：为什么固定流程不够？哪些节点必须确定性？checkpoint 如何与副作用对账？结构正确为什么不代表语义正确？摘要会不会污染结论？为什么需要代码图？如何防止标签泄漏？为什么没有默认使用多 Agent？一次成功演示能证明什么、不能证明什么？

## 9. 下一次直接执行的起点

从 **T00 → T01 → T02 → T03** 开始，每个任务提交独立可审查的改动与验证记录；T06 的最小事件记录随 T00 开始。先交付一条可恢复、能给出证据答案的调查链，再接更复杂的检索与生成能力。原有未跟踪文件、运行报告和基准证据不作为清理对象。
