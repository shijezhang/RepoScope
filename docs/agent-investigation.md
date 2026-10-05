# 使用 RepoScope 调查 Agent

当前是增量开发能力，当前工程与效果状态以 [交付验收](agent-delivery-2026-10-07.md) 为准。固定分析仍是默认入口。

## 启动

配置模型使用现有 `REPOSCOPE_LLM_CONFIG` 或环境变量；配置文件与凭据不提交。新协议默认 JSON 模式；服务明确支持原生函数调用时可设置 `REPOSCOPE_LLM_TOOL_MODE=native`。

可选 `REPOSCOPE_AGENT_SEMANTIC_REVIEW=1` 在新任务的引用校验后追加一次预算内源码审查，API 与 worker 应使用相同服务端配置。默认关闭；失败或预算不足保留原答案，审查完成不等于独立验证。原答案、覆盖缺口和修订动作可由账本复核，详见 [P1 使用与完整开发对照](agent-semantic-review-p1-2026-09-22.md)。

当前审查版本 `source-review-v4.1-fact-catalog` 由服务端从实际送达的源码视图生成 `fact_catalog`；模型只选择 `fact_id`，不能自行编造摘录或行范围。每个事实最多 12 个完整源码行和 2,048 UTF-8 bytes；服务端再核对引用、快照、版本、行范围和内容 hash。摘要及全部原 claim 必须出现，原引用/未知项不能丢弃，验证后整份原子应用。可选审查只是受约束的第二次模型意见，选中了合法事实也不能证明论断成立。

claim 优先装箱、精确目标和可审状态继续保留。如果实际正文或可选事实不能覆盖必要版本，发送前记录 `skipped/source_coverage_blocks_revision`，保存准备输入和原答案，不新增模型 action。已有 reserved/settled 动作先核对；未知响应不重发。旧 quote/range 补丁保留历史读取兼容，产品新请求使用 catalog，默认仍关闭。

`get_neighbors` 的 `relationship_summary` 将 CALLS 与非调用边分开，incoming/outgoing 分别说明调用方/被调用方方向；投影计数仅描述实际显示的边，静态图未找到不代表运行时不存在。`call_neighbors` 进一步提供 CALLS 邻居的名称、现有证据引用和对应边索引；裁剪后重新生成，candidate 不升级、缺失引用明确标注。repo_map、搜索和实体记忆仅用于导航。当前调查版本为 `investigation-v17-method-context`，parser 不变。跨快照符号错误附带真实绑定和查找建议，仍拒绝错配；较早邻居结果放不下时尝试紧凑保留，索引明确指向原 artifact。查询同时显示实际符号名称和版本；未解析诊断附完整源码行，明确不是查询对象的调用方清单。紧凑观察在 1,600 bytes 内保留最多两条完整诊断，否则明确省略。

存在已观察 CALLS 时，finish schema 开放 `kind=relation` 与 `relation_refs`，复制命名邻居的 `relation_ref`（artifact + 原始边索引）。服务端核对本次 run 的成功查询、快照和真实 CALLS，派生 `relation_observations`；`passed_for_declared_references` 只说明这些引用有效，未声明时为 `not_requested`。不支持据此证明无调用方，不验证自然语言或行为；candidate 保持原状态。审查会保留并重新核对关系引用。验证与剩余限制见 [结构化关系报告](agent-relation-refs-2026-10-04.md)。 历史 [30 条完整开发回归](agent-full30-2026-10-04.md) 保留了两条 A/E 引用混用后的预算停止，以及引用有效但整题错误的案例；这些结构状态均不能当作语义成功。

查询范围/结果使用 `query_refs`（A 类型 artifact），服务端生成 `query_observations`，不是源码 `evidence_ids`，也不是无运行时调用方的证明。特定 A-in-E 错误可在原一次修正额度内提交字段迁移补丁，必须匹配草稿 hash 和全部原引用位置；正文/其他引用不变，坏补丁保留并拒绝，未知响应不重试。见 [字段修正报告](agent-query-repair-2026-10-05.md)。

```bash
uv sync --frozen --extra agent --extra dev
uv run --frozen --extra agent reposcope analyze REPO_ID BASE_SHA --head HEAD_SHA \
  --agent --agent-backend langgraph --question "哪些调用方可能受到影响？哪些行为仍未验证？"
```

不安装 LangGraph 扩展时可以使用 `--agent-backend durable`。`legacy` 保留旧决策循环用于对照。三种入口都复用现有图、快照和执行器。

默认累计 12000 tokens、最多 6 次模型决策、12 个工具动作、一次双侧测试；新回答协议预留每次最多 1200 输出 tokens，计入同一总预算。模型未知 tokenizer 时用保守估计，实际用量缺失时显示未知并保留预留额度。

初始模型请求产生调查计划，后续按证据与预算决定是否重规划；低预算优先留出最终回答空间。复杂调查可通过服务端 `REPOSCOPE_AGENT_BUDGET_CONFIG` 指向 JSON，例如 `{"tokens":24000,"decisions":8,"active_seconds":60,"output_tokens":1200}`。此配置只在新任务启动时冻结，模型和继续请求不能自行扩额。对照实验必须使用相同配置，不能混算不同预算。

模型侧使用本任务内的带类型短引用（S 为符号、E 为源码证据、V 为快照、X 为执行）。所有工具执行前都还原并校验完整 ID；报告仍使用 canonical ID、SHA 与 evidence hash。短引用不跨任务复用。

## 测试与继续

`--allow-tests` 授权本分析在已有服务端 Docker profile 下进行一次验证。没有授权时，Agent 可以请求验证并暂停；工作台显示具体范围，批准后由 worker 从同一检查点继续。

```bash
uv run --frozen --extra agent reposcope agent-status RUN_ID
uv run --frozen --extra agent reposcope agent-resume RUN_ID VERSION \
  --action approve --scope-hash PENDING_SCOPE_HASH
uv run --frozen --extra agent reposcope worker
```

拒绝使用 `--action deny`；普通中断使用 `--action continue`。继续请求使用状态版本，重复请求不会创建第二次执行。执行结果不明确时先核对，不能用继续按钮绕过幂等检查。代码或模型配置变化时，旧 checkpoint 会拒绝直接恢复，需要新任务或显式迁移。

等待授权与 `completed` 不同；任务完成也不代表报告完整。引用校验只验证来源与版本，不证明自然语言解释正确。

## 检索与上下文

默认使用基础检索。强检索需先准备本地模型和完整发布索引，再在服务端 home 下创建 `retrieval-profiles/PROFILE.json`，指定 `mode=strong`、`publication_profile` 与已有模型清单对象 `models`，并设置 `REPOSCOPE_AGENT_RETRIEVAL_PROFILE=PROFILE`。

运行开始冻结两侧 publication ID；后续发布指针变化不会改变该调查的查询版本。找不到对应完整强索引或模型不能加载时，报告明确记录基础检索回退。不会在线下载权重。

大结果存入本地内容寻址 artifact，模型通过引用回读。追问创建关联子任务；父报告不变，切换 SHA 不继承旧测试结论。

2026-09-21 增加双侧 diff 窗口：按实际 hunk 位置从冻结快照生成带 hash 的源码片段，在预算允许时优先于宽泛的影响候选。基本窗口保留完整 hunk 与最多六行上下文，明确标为片段；插入/删除一侧的零行范围只是定位锚点，不表示整个符号不存在。最多装入四组配对窗口，未装入的数量显式保留。关键窗口先于较旧历史装箱；工具 schema 已占满常规装箱目标时，为源码预留额外空间，但仍受总预算约束。最新工具观察必须送达，必要时移除后面的可选窗口。窗口可通过现有源码引用接口查看，不改变 AST 解析规则和图边。

当前版本按问题、既有符号与改动文本排序窗口，并用 `change_catalog` 暴露预算内的未读片段入口；通过现有 `read_result` 回读，artifact 仍绑定当前 run。每轮还预测最终回答所需空间，余额不足以继续调查并收尾时优先回答，总预算不扩大。大图结果使用完整边/路径的有界投影；过大源码可转为明确标注的未读指针，完整原文不删除、不伪装为已阅读。详细行为与局限见 [排序与预算阶段记录](agent-ranking-budget-2026-09-21.md)。

当前窗口还覆盖解析器的 Function、Method、TestCase：已知完整 callable 的 AST 无变化时，注释改动不再仅因名称命中而优先于实际逻辑变化。小属主可在预算内展开到现有 parser span（最多 60 行/6,000 bytes），较长函数尝试补足包含变更的完整语句/调用；放不下时回退到基本窗口，完整 artifact 仍可回读。`complete_owner` 不表示包含装饰器、导入或整个文件。此处 AST 只用于上下文排序与显示，parser v5、关系图和边置信状态不变。

工作台直接展示已核对关系、查询范围、实际结果数与裁剪，以及审查保留/失败/跳过状态。候选关系不升级为确定关系；空查询不证明运行时无调用方。查询 artifact 可按当前 run 回读，不能跨任务展示。只读验收入口见 [交付验收](agent-delivery-2026-10-07.md)。

## 回放与观测

```bash
uv run --frozen reposcope agent-replay RUN_ID --output artifacts/replay.json
uv run --frozen reposcope agent-export-trace RUN_ID artifacts/trace.otlp.json
```

回放读取已记录的动作、结构化输出与输入 artifact，不发送新模型请求、不执行测试。引用解码失败时可保留未通过校验的结构化候选答案用于一次有界修正；它不是正式答案或推理正文。其他无效模型响应保存诊断，不保存推理正文。

大型嵌套/配对源码回读装不下时，保留双侧身份和明确的 `source_body_omitted`；如果元数据仍过大，则给出 `payload_not_in_prompt` 与 artifact 指针，不能据此推断正文。引用修正只使用已登记映射，错误前缀和未知 ID 仍由原校验拒绝，不增加总预算或重试未知响应。真实运行、离线回放及剩余语义缺陷见 [有界回读与引用修正](agent-reliability-phase-2026-09-22.md)。

OTLP 默认仅保存本地 JSON。显式 `--endpoint` 才发送元数据到配置的 collector；不导出源码、prompt、工具参数或凭据。鉴权头可通过 `REPOSCOPE_OTLP_HEADERS` 的 JSON 配置，失败只返回错误类型，原报告不变。collector/Langfuse 的实际部署联调仍需按环境验证。

可在服务端 home 下提供 `model-prices.json`：包含三字母 `currency`，及按模型名映射的 `models`，每项给出 `input_per_million`、`output_per_million`。费用是带配置 hash 的估算；用量或价格未知时不输出假精确值。

## 评测边界

`benchmarks/runners/agent_experiment_matrix.py` 提供独立状态、固定预算、随机顺序和重复运行的工程对照。它不把工具调用成功、合法引用或 worker 完成直接当作业务成功。

正式评分入口 `benchmarks/runners/agent_evaluation.py --formal` 要求独立人工语义复核、来源分组确认及绑定 report hash 的答案复核。当前待审开发包尚未满足这个门槛；不能从它宣称准确率或 Agent 收益。

用户授权的 [30 条 AI 辅助语义评审](../benchmarks/agent/ai-review-2026-09-21/README.md) 用于诊断、修复和开发复验。独立的 `agent_ai_review.py` 只汇总显式裁决并核对绑定，不把 AI 标签送入正式人工评分入口。

2026-09-22：双侧上下文重叠且属主相同的 hunk 可合并为一个窗口，保留原始范围清单；正文装箱前为未读片段目录留空间。完整开发回归结果见 [30 条回归报告](agent-full-regression-2026-09-22.md)，不能仅凭引用校验或模型结束状态判断正确性。
