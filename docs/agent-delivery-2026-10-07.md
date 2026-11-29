# RepoScope 交付验收 · 2026-10-07

用户于 2026-10-06 要求持续推进到可完整交付，计划于北京时间 2026-10-07 10:00 验收。本次交付覆盖可独立完成的工程闭环；正式人工金标、未见 holdout 和 B0–B4 质量结论仍有独立门槛。可直接按下列入口验收；已知语义缺口与正式质量门槛单独列明。

## 本次完成的增量

- 调查上下文覆盖 Function、Method、TestCase。已知 callable 的纯注释改动降低优先级；预算允许时展示小属主的完整 parser span，或包含变更的完整调用语句，保留条件消费位置。装不下则回退基本窗口，完整原文保留在 artifact。parser v5、图边和默认固定流程保持原契约。
- 可选源码复核从模型复制摘录改为选择服务端 `fact_id`。事实来自实际提供的固定源码视图，最多 12 个完整行/2,048 bytes；服务端重新验证快照、原引用、必要版本和目标集合，失败保留原答案，整份补丁原子应用。选中合法事实不能证明自然语言正确，因此默认仍关闭。
- 工作台显示关系/查询观察、候选关系状态、结果范围与截断、复核状态和预算记账，可读取当前任务的原始 artifact。空查询不等于无调用方；任务完成和答案完整分开显示。
- 提供只读历史演示、真实产品验证报告、源码/账本审计、独立 wheel 安装验证与本次完整开发评审。原失败记录均保留。

## 验收方式

在项目根目录运行：

```bash
uv sync --frozen --extra agent --extra dev
npm --prefix apps/web ci
npm --prefix apps/web run build
uv run --frozen --extra agent python -m benchmarks.runners.agent_demo --list
uv run --frozen --extra agent python -m benchmarks.runners.agent_demo --case httpx-01
```

最后一条命令输出带 run ID 的本地网址，默认端口 18497，仅绑定 `127.0.0.1`。浏览完按 Ctrl+C 停止；切换 `--case` 可看其他案例，端口冲突可用 `--port 18498`。演示不启动 worker，不发送模型请求、不执行目标测试，写接口返回 `demo_read_only`。Agent artifact/回放/源码读取仍使用真实 API。

演示案例清单保存在 [机器清单](../benchmarks/results/agent-delivery-demo-2026-10-07.json)。`artifacts/` 不进入 Git，新克隆只带代码和结果摘要，不会凭空拥有本机历史状态。没有本地证据时脚本明确报错；可以按 [使用说明](agent-investigation.md)自行创建新分析，或按冻结协议重放公开开发任务，不能把新输出冒充本轮结果。

建议顺序：先看一次静态变更与带引用回答，再看关系/查询的范围及未知项，随后查看 Click/HTTPX Docker 对照，最后查看授权暂停/恢复的保存轨迹、截图与关联追问。可选择 `httpx-01` 查看正确静态调查，`fixture-06` 查看引用有效但语义错误的反例；`click-01-docker`/`httpx-02-docker` 查看真实测试，`live-approval`/`live-followup` 查看授权链路和子任务。原轮无效引用失败也保留在其独立数据目录。只读演示展示历史，不把旧任务重新置为待批准。

## 验证记录

当前源码调查协议为 `investigation-v17-method-context`，可选复核为 `source-review-v4.1-fact-catalog`。模型实验实现 hash：`e9bc1f8fedd4f97c105a815b899e94a36b502a9670c1baddaa54737a7dd99e4a`（提交 `87dece9`）。交付源码 hash：`ba5353413313d7ed978b8d02faca2a3533df6e209731df8a3d1ec0913c4914bb`。模型实验后 Ruff 将 `change_evidence.py` 的一条条件折行；55 个 Python 文件的 AST（含 type comments）逐一相等。两种字节 hash 均保留，最终源码另跑完整回归并重新打包/安装；没有把实验冒称为最终字节版本上的新请求。

| 验证 | 实际结果 | 证据 |
| --- | --- | --- |
| 后端与静态检查 | 291 项通过；Ruff check/format、diff 检查通过。1 项 Starlette TestClient 弃用警告 | [机器汇总](../benchmarks/results/agent-delivery-2026-10-07.json) |
| 前端 | npm ci/build；9 项 Playwright 契约通过（有 mock，单列） | [日志](../artifacts/agent-delivery-2026-10-07/frontend-tests-final.log) |
| 最终 30 条 | 各一次尝试，30 次 model_finished；AI 源码评审 **15 supported / 14 partial / 1 incorrect / 0 no_answer** | [逐题评审](../benchmarks/results/agent-delivery-v17-final-review-2026-10-07.md)、[明确裁决](../benchmarks/agent/delivery-2026-10-07/answer-notes-v17.json) |
| 可选复核 | 17 接受且文字不变，11 覆盖不足跳过，2 拒绝；没有答案修改 | [配对评审](../benchmarks/results/agent-delivery-v17-comparison-2026-10-07.json) |
| 来源与账本 | 224 次前后阶段引用核对，128 个复核源码 view，10 条声明关系/1 条查询观察，30 个邻居绑定核对；130 份参考源码文件 SHA 对齐 | [只读审计](../artifacts/agent-delivery-final-2026-10-07/audit.json) |
| 真实 UI | 无 mock：授权暂停/恢复、一次双侧验证、回答、同快照追问；父报告不变，授权不继承，离线回放外部请求 0 | [运行记录](../artifacts/agent-delivery-2026-10-07/live-ui/ui-verification.json) |
| 真实页面与安装 | 3 个真实 API 案例，1440/640 宽度无页面错误/横向溢出；独立 wheel 环境 CLI 分析/证据校验与首页/API 通过 | [页面检查](../artifacts/agent-delivery-final-2026-10-07/demo-visual.json)、[独立安装](../artifacts/agent-delivery-final-2026-10-07/wheel-verification-delivery.json) |

复核的两个拒绝分别为：zsh 案例对同一目标选择超过 4 个事实；app 弃用案例未保留原支持版本。两者均保留原答案和原响应，没有放宽保护以追求接受数。最终 `fixture-06` 虽有合法关系引用和复核完成，仍把 +1 参数变化误说成所有输入返回值改变；这是“结构校验不等于语义正确”的保留反例。HTTPX 空块案例在 Method 修复后读到实际逻辑，但不能用这一改善掩盖其他题的退化或缺证。

两个真实仓库的登记固定池已各完成 Base/Head 两次重复 Docker 观测：Click 39 项，Base 全通过、Head 35 通过/4 失败；HTTPX 106 项，Base 全通过、Head 105 通过/1 失败。另用当前产品任务流程各跑了一次，形成可在工作台打开的原生报告。只覆盖登记池；重复一致仍不等于排除 flaky，更不能宣称全仓库验证。

本轮先冻结了 `913507e` / v16 完整回归，该轮 AI 评审为 14 supported / 14 partial / 1 incorrect / 1 no_answer（[原轮评审](../benchmarks/results/agent-delivery-final-review-2026-10-07.md)）。随后发现真实解析器把类内 callable 标为 Method，而上下文实现遗漏该类型。新反例在修复前出现两个失败，修复后通过；最终轮重新运行同 30 条任务，未替换旧预测。两轮与五条协议探针分开记录，避免把不同实现混算。

## 预算与复现

每条开发任务保持 24,000 tokens、8 次模型决策、1,200 输出 tokens 上限，模型预测集不提供 `run_tests`。语义复核显式启用，产品默认仍关闭。前后配对指同一次调查的复核前 finish receipt 与最终答案，并非独立 feature-off 对照；两轮实现差异和模型随机性也使历史数字不能直接当因果收益。

原阶段上限 780,000；首轮和两批探针实际合计 487,569。发现可复现 Method 实现缺陷后，发出新请求前另冻结修复后完整回归上限 720,000、真实 UI 两任务上限 48,000，合计最坏 1,255,569，连续交付总上限 1,300,000。此为工程追加验证，单任务上限未增加，旧用量未清零，未知响应不自动重试。协议见 [初版](../benchmarks/agent/delivery-2026-10-07/protocol.json)、[catalog 首轮](../benchmarks/agent/delivery-2026-10-07/protocol-catalog.json)、[Method 修复后](../benchmarks/agent/delivery-2026-10-07/protocol-final.json)。初版/catalog 文本中的 line-range 表述是阶段沿用说明，实际 wire、schema、实现 hash 和 `fact_format` 分别绑定 V4 / V4.1，最终新请求使用 catalog。

重核本机最终完整回归来源、引用、图查询、补丁及账本（只读，不调用模型）：

```bash
uv run --frozen --extra agent python -m benchmarks.runners.agent_delivery_audit \
  --root artifacts/agent-delivery-final-2026-10-07 \
  --protocol benchmarks/agent/delivery-2026-10-07/protocol-final.json \
  --frozen-source artifacts/agent-delivery-final-2026-10-07/frozen-source/reposcope
```

新跑开发集可使用 `python -m benchmarks.runners.agent_dataset_run --semantic-review --tokens 24000 --decisions 8 --max-model-tokens 720000`；需要先准备任务文件列出的公开仓库固定对象和服务端模型环境。该命令会产生新费用和新状态，不是离线回放。API/worker 必须使用相同的模型、预算和 home 配置；凭据不在仓库或报告中分发。

## T00–T07 交付映射

| 阶段 | 本次交付与验收范围 | 未完成或不能外推的部分 |
| --- | --- | --- |
| T00 任务/契约 | 原 30 条固定任务、SHA、来源文件与协议；两轮独立状态 | 开发数据反复使用，来源分组仍非人工最终裁决 |
| T01 工具/回答 | Pydantic 工具、类型引用、源码/关系/查询归属、事实选择与原子补丁；反例测试 | 合法引用不证明文本真实，未声明的关系文本不受图引用保护 |
| T02 持久执行/授权 | SQLite 预留结算与检查点、范围绑定、恢复对账；本轮真实 UI 验收 | 单机边界；历史 Docker 中断证据不扩称分布式 exactly-once |
| T03 调查/反例 | 模型计划、工具反馈、终止条件；整轮保留未知与错误 | 不保证每次主动补齐关键调用方或纠正错误假设 |
| T04 检索 | 既有 BM25/RRF 与可选本地 Dense/CrossEncoder、冻结 publication、缺失回退 | 本轮用 basic；不声称本轮验证强检索收益或新模型权重 |
| T05 上下文/追问 | Method 修复、消费上下文、有界原文回读；同快照子任务和授权不继承 | AST span 不含全部外部上下文；动态关系可能缺失 |
| T06 观测/工作台 | 真实关系/查询 artifact、复核和用量状态、离线回放；桌面/窄屏验收 | OTLP 本地导出已有工程能力；外部 collector 部署不在本轮证据内 |
| T07 评测/材料 | 完整开发回归、逐题 AI 源码评审、失败/预算审计、演示/安装/面试导航 | **正式人工金标、未见 holdout、B0–B4 质量与置信区间仍未完成** |

原任务清单保留在 [ToDoList](reposcope-agent-roadmap.md)，细项映射见 [历史审计](agent-upgrade-audit-2026-09-19.md)。本表没有将工程完成合并成正式质量完成。

## 面试可讲的工程事实

| 问题 | 实现与证据入口 | 应说明的取舍 |
| --- | --- | --- |
| 为什么不只是 RAG 问答？ | `agent/runtime.py` 的计划、工具、反馈、收尾与复核；[调查说明](agent-investigation.md) | 模型决定调查步骤，服务端决定可执行动作、引用与终止；简单任务仍走固定流程 |
| LangGraph 是否提供 exactly-once？ | `agent/state.py`、`recovery.py`、`jobs/worker.py`；已有真实执行中断记录 | checkpointer 保存控制指针，业务 SQLite 账本与 runner 执行事实负责对账；未知结果暂停而非盲重发 |
| 如何限制幻觉？ | `references.py`、`verifier.py`、`relation_references.py`、`review_patch.py` | 校验的是来源/类型/版本/范围；正确引用可以被错误解释，因此还要逐题语义评审 |
| 长上下文如何控制？ | `change_evidence.py`、`working_context.py` | 先保留实际改动与关键消费关系，工具 schema/输出也计预算；明确未读指针，不把截断当完整 |
| 测试结果由谁判定？ | `execution/runner.py`、服务端 profiles、工作台授权范围 | Docker 固定镜像/快照/测试资产，模型无法把未跑测试标 passed；Base/Head 失败需看可比性与偶发性 |
| 效果怎么证明？ | 固定原 30 条、明确 AI 标签、完整失败和用量账本 | 工程链路通过不等于任务成功；正式质量仍需独立人工裁决、未见 holdout、B0–B4 同条件比较 |

简历可以写：**基于 Python/FastAPI、Pydantic、NetworkX、SQLite 与可选 LangGraph 构建代码变更调查 Agent，围绕固定 Git 快照调用检索、关系和受授权 Docker 验证工具；实现类型化证据引用、预算预留结算、持久化授权与执行对账、可回放工作台，并建立保留失败样本的公开开发评测流程。** 暂不写准确率提升、节省多少测试或全自动消除幻觉。

## 正式质量与运维边界

本次可以验收工程交付，但不把 T00–T07 整体标完成。仍未完成独立人工金标/来源分组裁决、真正未见 holdout、正式 B0–B4 与置信区间；30 条是反复用于开发的已见集合，AI 标签不能更名为人工金标。语义复核未证明稳定净收益，默认关闭；动态反射与外部调用保持未知，不补造确定图边。

首次安装需下载依赖；模型模式需要自行配置 endpoint/key，Docker 需已登记镜像与 profile。应用 wheel 不包含前端静态资源，工作台需另构建 `apps/web/dist`，独立 wheel 服务使用 `REPOSCOPE_WEB_DIR` 指向该目录。当前真实验证平台为本机 Python 3.12 / macOS 与既有 Docker VM，不扩称所有操作系统通过。

异常处理：服务端口占用则换端口；Docker 不可用时先检查已有 daemon/profile/image，不改用宿主 pytest；checkpoint 实现或配置不匹配时创建新任务，不能强行恢复旧任务；模型用量未知保留预留并停在可检查状态。所有原始报告、日志、失败候选和基准证据保留在本机 artifacts，临时构建/安装文件清理与常驻进程状态见[机器汇总](../benchmarks/results/agent-delivery-2026-10-07.json)。


## 本机交付与停止状态

本次模型总记账 **966,488 tokens**：首轮 457,235、两批协议探针 30,334、最终轮 450,261、真实 UI 父/子任务 28,658；未知用量 0。最终轮复核已包含在其 450,261 中（复核部分 50,696），不能重复相加。费用未用未经核验的价格估算。

所有临时验收 HTTP 服务、浏览器已退出；本次启动的既有 `reposcope` Colima 实例已恢复停止，镜像/配置/执行证据保留。只读演示无需 Docker 或模型凭据；重新执行测试时先启动原实例：`colima start --profile reposcope`。旧早间提醒原本已 PAUSED，未创建新的定时循环。

代码保存在本地 `zhangshijie/agent-investigation` 分支，未推送远程。原有未跟踪的 `docs/interview-handbook-2026-09-10/` 未修改。运行证据和打包产物保留；临时安装环境/构建目录在验收检查后清理。源码包和 wheel 见 [打包目录](../artifacts/agent-delivery-final-2026-10-07/dist-delivery/)。

查看本次界面：[关系与复核状态](../artifacts/agent-delivery-final-2026-10-07/httpx-01-focus.png)、[Docker 对照](../artifacts/agent-delivery-final-2026-10-07/click-01-docker-focus.png)、[等待授权](../artifacts/agent-delivery-2026-10-07/live-ui/awaiting-approval.png)。
