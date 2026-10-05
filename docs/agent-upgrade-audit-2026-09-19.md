# T00–T07 逐项验收映射

2026-10-07 当前交付与逐项证据入口见 [交付验收](agent-delivery-2026-10-07.md)。以下保留原计划/历史验收映射；工程实现不代替独立人工金标、未见 holdout 或正式 B0–B4，T07 仍未完成。

后续进展（2026-09-21）：用户授权的 30 条 AI 辅助语义评审及证据保留修复已交付，见 [本轮阶段报告](agent-semantic-review-2026-09-21.md)。下文保留 09-19 阶段记录，正式人工验收门槛不变。

2026-09-19。此表区分实现、工程验证和正式效果证明。**完整目标尚未达成：正式人工语义复核、未见 holdout 与质量比较仍未完成。**

编号对应 [ToDoList](reposcope-agent-roadmap.md) 各任务中的勾选项，顺序不变。标为“实现/工程验证”的项目不意味着语义正确率或泛化收益已被证明。

## T00：任务、边界和基线

| 项 | 状态 | 权威入口 |
| --- | --- | --- |
| 1 增强 ADR 与原主线兼容 | 实现 | ADR015；原 ADR001 保留，固定流程和 legacy 仍可运行 |
| 2 冻结运行 manifest | 实现/工程验证 | `agent/runtime.py` 的 manifest、实现 hash、模型配置、scope；实验 runner 记录 SHA、预算、配置和源码 hash；矩阵绑定审计 |
| 3 12–20 条初始开发场景 | 完成开发合同 | `benchmarks/agent/acceptance-scenarios-v2.json` 共 16 条，包含真实历史、删除/改名、动态未知及故障边界；不是语义金标 |
| 4 成功条件、输入与未知结果 | 完成开发合同 | 上述场景、development-tasks、30 条待审 tasks 的 success_contract / allowed_inputs / forbidden_inputs / acceptable_outcomes |
| 5 独立 fixed/旧 Agent 基线 | 已运行 | `agent-baseline-2026-09-19.json`；后续归一化对照单独记录，不覆盖旧基线 |
| 6 最小事件与成本 | 实现/工程验证 | `agent/state.py`、模型/tool/execution 事件、实际 usage、失败/未知预留；真实 UI 和矩阵原始记录 |

## T01：工具与回答

| 项 | 状态 | 权威入口 |
| --- | --- | --- |
| 1 工具注册、边界、超时和大小 | 实现/工程验证 | `agent/tools.py`、`tool_results.py`；输入和输出校验；副作用在 runtime 单独处理；强检索可终止进程 |
| 2 统一 ToolResult | 实现 | `agent/contracts.py`；查询截断与 payload_offloaded 分开；artifact ID 指向完整结果 |
| 3 原生调用与 JSON 模式 | 实现/真实探针 | `llm/investigation.py`；`native-e47e388137ac4e629fb650865b5dd7c0` 两次真实请求；不静默切换模式 |
| 4 AgentAnswer 与 Claim | 实现/工程验证 | contracts、verifier、render；实际 UI 回答与源码/执行引用 |
| 5 事实、推断、观察、未知分离 | 实现 | 模型 claim 只允许 inferred/unknown；execution_observations 从 runner 复制；partial 与 completed 独立 |
| 6 引用与执行归属校验 | 实现/工程验证 | verifier 的快照/行号/hash 校验和 execution_refs 校验；测试覆盖伪造和跨范围引用 |
| 7 有界修正与去重 | 实现/工程验证 | 一次修正、无进展终止、报告 revision 缓存键、未知只读重放上限；拒绝动作不会执行 |
| 8 多种导出与降级 | 实现/工程验证 | JSON/Markdown/HTML、AgentPanel；模型或校验失败保留确定性报告 |

注入类测试模拟了模型在有效仓库文本影响下请求越权动作，证明服务端约束拒绝执行；不宣称模型对任意提示注入免疫。引用合法也不等于文本含义正确，已有反例保留。

## T02：持久执行和授权

| 项 | 状态 | 权威入口 |
| --- | --- | --- |
| 1 运行时接口与可选 LangGraph | 实现/工程验证 | `agent/runtime.py`；durable/langgraph 参数化测试，原 fixed/legacy 路径保留 |
| 2 阶段、计划和预算 checkpoint | 实现 | journal 状态、LangGraph ControlPointer、各阶段及终止原因 |
| 3 明确事实来源并对账 | 实现/真实故障注入 | Store 的执行/报告/预算为权威；checkpointer 只保存控制指针；`agent/recovery.py` |
| 4 预留、结算和未知用量 | 实现/工程验证 | `reserve/settle`，配置未发送时计已知零，用量不明保留预留；重启和等待不重置 |
| 5 先写验证意图并绑定范围 | 实现 | intent request 包含 run/plan、两侧快照、profile hash、预算、attempt；runner 另绑定资产和环境 |
| 6 执行结束、报告未落库窗口 | 已真实验证 | `agent-recovery-2026-09-19.json`：真实 Docker，原四份 executor 记录 hash 不变，恢复不调用 collect/run |
| 7 已有授权、变更与拒绝 | 实现/工程验证 | auth scope hash、profile 冻结；范围改变要求新批准；拒绝和过期测试 |
| 8 lease、等待、版本和取消 | 实现/工程验证 | Worker release、等待计时、CAS；真实并发 resume 测试；继承原 runner 的取消/回收检查 |
| 9 状态、继续接口和 UI | 实现/真实 UI | `/agent`、`/agent/resume`、CLI status/resume；当前任务续跑而非创建替代任务 |

时间预算计入编排开销和未知动作预留。恢复前确认执行结果，不把 checkpoint 当作天然 exactly-once。清理和模型网络边界也不等于一个绝对墙钟 SLA。

## T03：调查和反例

| 项 | 状态 | 权威入口 |
| --- | --- | --- |
| 1 计划/假设/缺口 | 实现 | contracts；模型初始计划和按预算的计划修订，只有简短理由 |
| 2 有限调查目标 | 实现/开发轨迹 | deterministic seed + 模型问题计划；原 impacts 不被模型删除 |
| 3 按反馈选择工具与更新 | 实现/真实轨迹 | 初始计划、find_symbol、get_neighbors、read_evidence、update_plan、finish 的真实记录 |
| 4 反例、版本与缺口检查 | 实现，语义效果待复核 | deterministic reference checks + 模型计划复核；不能把计划自评当成事实证明 |
| 5 无进展停止 | 实现/工程验证 | 分开跟踪源内容、图事实和引用；重复查询不因 query 文本变化自动算进展 |
| 6 只读结束、受控验证和候选保护 | 实现/工程验证 | runtime 不写原始 impact/图；执行器使用服务端计划；只读配置不提供测试动作 |
| 7 一次双侧验证 | 实现/真实验证 | SQL 意图限制，授权/恢复 UI 与无重复执行故障注入 |

验收边界：已有简单验证、证据不足、符号纠错与计划修订轨迹。**复杂多跳任务的稳定业务完成度尚未证明**；部分开发任务虽生成回答，仍未完成全部调查要求。该缺口不能由“有工具调用”或“模型结束”替代。

## T04：检索

| 项 | 状态 | 权威入口 |
| --- | --- | --- |
| 1 服务端 profile 与版本冻结 | 实现/真实探针 | `agent/retrieval.py`；固定 publication_id 查询 |
| 2 精确优先、混合检索和图扩展 | 实现/真实探针 | identifier → sparse/strong、get_neighbors/find_paths；旧检索算法复用 |
| 3 预算内拆问/改写 | 实现/开发轨迹 | 模型计划及原 question、实际工具 query、返回来源保存；质量未标注 |
| 4 双侧与动态未知 | 实现/工程验证 | snapshot 校验、Base 删除追踪、graph_evidence 暴露 unresolved，不补造边 |
| 5 去重、重排与新证据 | 实现/真实探针 | RRF/CrossEncoder、完整 chunk 证据 ID、source hash、truncated 标记 |
| 6 不可用时显式降级 | 实现/工程验证 | 本地模型/索引校验，basic-fallback 原因，禁止静默在线下载 |

Evidence Recall@k、答案支持率和相对固定检索的正式质量对照仍缺少独立相关性/语义标签。功能可运行性不替代这些指标。

## T05：上下文与追问

| 项 | 状态 | 权威入口 |
| --- | --- | --- |
| 1 问题相关 repo map | 实现 | 复用 AST/NetworkX 数据，按相关性/预算选取；显式为样本而非完整目录 |
| 2 工作集、全文、历史分离 | 实现/工程验证 | journal artifacts、working_context、最新观察保留、活跃假设和 typed references |
| 3 摘要出处与原证据 | 实现，语义保真待复核 | 内容寻址 hash、遗漏标记、源证据回读；最终对照优先保留两侧来源；保留摘要误导的负例 |
| 4 tokenizer 与最终回答预留 | 实现/工程验证 | 本地 tokenizer 模型/revision/文件校验；未知模型按 UTF-8 上界；预算优先收尾 |
| 5 同 SHA 关联追问 | 实现/真实 UI | child run、父报告 hash 不变、源码索引复用，授权不继承 |
| 6 跨 SHA 失效 | 实现/工程验证 | 新快照新作用域；新增测试确认只带问题背景、不带旧 Head 证据或执行状态 |

同版本追问目前复用源码证据和问题背景，不把父任务的模型结论或测试通过状态自动变成子任务事实。长期跨任务经验记忆仍属 T11。

## T06：观测与工作台

| 项 | 状态 | 权威入口 |
| --- | --- | --- |
| 1 分层事件和版本/用量 | 实现/真实轨迹 | agent events、wire artifact/hash、canonical/wire decisions、关联 execution ID |
| 2 失败、拒绝、未知用量与费用 | 实现/工程验证 | 失败诊断、tool_rejected、finish；未配置价格/未知用量保持未知 |
| 3 调查面板 | 实现/真实 UI | 计划、时间线、引用、未决问题、token 与预算时长；复用源码与执行面板 |
| 4 暂停/恢复/刷新/追问 | 实现/真实 UI与契约 | `agent-ui-v2-2026-09-19.json` 与 `agent-ui-postrepair-2026-09-19.json`（最新子任务预算停止）；SSE cursor、刷新后持久状态重建 |
| 5 离线回放 | 实现/工程验证 | replay 不构造 Provider，不请求模型或执行测试；无效输出只保留诊断 |
| 6 本地默认与可选 OTLP | 实现，外部 collector 未联调 | metadata-only OTLP JSON/HTTP；失败不改报告；无 prompt/源码/凭据导出 |

有真实的错误符号请求→查得正确符号→继续查询轨迹，也有引用合法但语义错误的保留样例。**这证明可定位、可回放，不证明 Agent 能稳定自行纠正所有语义误判。**

## T07：正式评测和材料

| 项 | 状态 | 权威入口/缺口 |
| --- | --- | --- |
| 1 30 条独立复核开发集与后续 holdout | 未完成外部复核 | 30 条待审任务已冻结，18 条真实历史；全为 unreviewed，120 仍是建设目标 |
| 2 类别与语义标签 | 部分 | 场景/来源已覆盖；reference answer、必要证据、关键错误等人工标签未填 |
| 3 来源组与防泄漏 | 实现校验，裁决未完成 | origin_group 检查拒绝跨 split 同源；人工分组确认与新 holdout 未完成；预训练见过代码无法完全排除 |
| 4 原 B0–B4 与额外工程基线 | 部分 | 原定义保留；额外四方案对照已运行，未冒充完整 B3/B4 质量结论 |
| 5 开发消融 | 已运行工程消融 | 去规划/图工具/动态查询/上下文，20 次；未在 holdout 上选赢家 |
| 6 同条件与实际消耗 | 已核对工程矩阵 | 24 次对照的源 hash、SHA、预算、profile、池一致；随机顺序，保留实际开销与失败 |
| 7 全部业务/质量/成本指标 | 部分 | 工具、重复、恢复、时延、token 已记录；语义支持率、无依据率、未知率、每业务成功成本待人工标签/价格 |
| 8 业务成功硬条件 | 实现评分门槛 | answers_question、证据支持、关键错误、必要验证；missing/failed 保留分母；语义数值未填 |
| 9 独立人工审阅/辅助 judge | 人工未完成 | 正式入口拒绝 model/codex 标签；没有用模型结果自标 gold；辅助 judge 一致性也未证明 |
| 10 重复与分组区间 | 部分 | 重复运行完成，配对分组 bootstrap 代码保留；当前同源少样本不输出正式质量区间 |
| 11 完整证据包 | 工程包已交付，语义部分待补 | manifest、轨迹、指标、负面/更慢样例、复现命令齐备；正式语义复核仍缺 |

正式完成需要独立评审者填写并确认开发标签、来源分组与答案复核，再冻结未见 holdout 并运行原 B0–B4 的质量比较。工程成果和面试技术材料可以先使用，但不得改写这条完成门槛。
