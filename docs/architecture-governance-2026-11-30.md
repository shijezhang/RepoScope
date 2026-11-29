# RepoScope 架构治理进度与任务池

更新：2026-11-30。分支：`zhangshijie/arch-governance`（独立 worktree）。
基线：`d866896`。基线验证：290 passed、1 skipped；Ruff check/format 通过。

本文是架构治理的唯一进度入口。每轮治理必须完成“扫描 → 方案 → 行为基线 → 迁移调用方 → 删除旧实现 → 独立复审 → 验证 → 防回归约束 → 记录”的闭环。未完成迁移的实现不得先合入新抽象。

## 1. 治理原则

- 业务事实、数据定义、配置和状态只有一个权威来源。
- 同一语义只保留一种实现；被替代的实现必须删除，除非有明确调用方或 ADR 记录的历史契约（当前只有 legacy Agent 实验臂）。
- 抽象必须封装复杂性。删除一层后复杂性扩散到调用方的，不保留。
- 依赖方向固定为：Core → Adapter → Domain → Agent → Application；内层不得依赖外层。
- 新增规范必须能由 pytest/Ruff/类型检查或契约测试自动阻止回归。

## 2. 当前架构地图

### 2.1 分层与包职责

| 层 | 包 | 职责 |
|---|---|---|
| Core | `models`、`config`、`versions`、`lifecycle`、`evidence`、`report_schema` | 数据契约、配置、版本、任务终态、源码证据身份、报告 schema |
| Adapter | `repository`、`graph.store`、`indexing`、`retrieval`、`coverage`、`execution`、`llm` | Git、SQLite、AST/分块、检索与索引发布、覆盖绑定、Docker 执行、模型传输 |
| Domain | `analysis`、`reports` | 影响传播、测试选择、报告校验与导出 |
| Agent | `agent` | 有界调查运行时、工具、引用校验、可选复核 |
| Application | `jobs`、`api`、`cli` | 队列/worker、HTTP 契约、命令行入口 |

`reports` 允许依赖 `agent.contracts`/`agent.verifier` 来校验最终答案；`agent` 不得反向依赖 `reports`、`jobs`、`api`、`cli`。

### 2.2 初始扫描发现的包级循环

1. `indexing ↔ retrieval`：`indexing/publication.py` 负责发布检索索引，却位于解析包。
2. `agent ↔ jobs`：`agent/recovery.py` 导入 `jobs.worker.compare_results`。
3. `agent ↔ reports`：`agent/recovery.py` 导入 `reports.render.validate_report`。
4. `agent ↔ llm`：`llm/investigation.py` 从 `agent.contracts` 读取 `PROMPT_VERSION`，而 `agent` 依赖 `llm` 的 provider。

四项均属于模块所有权错位，不是业务需要。

### 2.3 状态所有权

| 状态 | 权威存储 | 现状 |
|---|---|---|
| 仓库、快照、证据、任务、事件、报告 revision | `graph.store.Store`（SQLite） | 部分模块绕开 Store 直接执行 SQL |
| Agent 检查点、动作账本、工件、预算 | `agent.state.AgentJournal` | `relation_references` 直接读取其表 |
| 执行记录 | `execution.runner.TestRunner` | 自有 `executions` 表 |
| 调查报告 | 任务 `result` JSON，`revision` 递增 | 多个模块原地修改同一 dict（后续评估统一写入口） |
| 运行配置 | `Settings` + 服务端 JSON profile | `agent_budget`、provider、prices、tokenizer 各自读取文件 |

### 2.4 初始重复实现与规范偏离清单

| ID | 问题 | 证据 | 处置 |
|---|---|---|---|
| D1 | 证据记录（范围、内容 hash、ID）在 6 处手工构造/校验 | `graph/store.py:219`、`agent/change_evidence.py:123,267`、`agent/relation_context.py:11`、`agent/retrieval.py:117`、`agent/verifier.py:9`、`reports/render.py:24` | AG-001 统一到 `evidence.py` |
| D2 | 任务终态集合定义 3 份，SQL 再手写 1 份 | `jobs/submission.py:8`、`jobs/worker.py:16`、`graph/store.py:147,200`、`api/app.py:16` | AG-002 统一到 `lifecycle.py` |
| D3 | “测试未收集/已收集/覆盖不可用”等限制文案跨模块比较字符串 | `analysis/impact.py:137`、`jobs/worker.py:329-398`、`jobs/recovery.py`（原 `agent/recovery.py:84-98`） | AG-003 统一到 `limitations.py` |
| D4 | parser/prompt 版本字面量重复，包版本重复 | `models.py:43` vs `indexing/parser.py:13`；`api/app.py:30,80` vs `__init__.py:3`；`llm/investigation.py:12` | AG-004 统一到 `versions.py`/`__version__` |
| D5 | 执行 profile 的路径校验与结构校验分处 runtime/runner | `agent/runtime.py:58-84`、`execution/runner.py:86-153` | AG-005 统一校验入口 |
| D6 | 测试结果对照函数位于 worker，被 agent recovery 与 benchmark 复用 | `jobs/worker.py:19`、`agent/recovery.py:57` | AG-006 移到 execution |
| D7 | 报告恢复属于应用编排，却位于 agent 包 | `agent/recovery.py` | AG-007 移到 jobs |
| D8 | 索引发布属于检索域，却位于 indexing 包 | `indexing/publication.py` | AG-008 移到 retrieval |
| D9 | `execution/runner.py` 自建 Git 子进程封装 | `execution/runner.py:159-160` | AG-009 复用 repository.git |
| D10 | 多个模块直接读 `index_publications`、`agent_runs`、`revisions`、`jobs` 表 | `agent/retrieval.py:36`、`agent/relation_references.py:15`、`api/app.py:246,271`、`jobs/submission.py:12` | AG-010 收敛到 Store/AgentJournal |
| D11 | Legacy 与 durable 两套 provider HTTP/用量处理 | `llm/provider.py:64-116`、`llm/investigation.py:339-424` | AG-011 提取共享传输层 |
| D12 | `agent/runtime.py` 1016 行混合启动校验、schema、状态机、LangGraph、报告投影 | `agent/runtime.py` | AG-012 按内部接缝拆分 |
| D13 | 包目录缺少统一 `__init__.py` | `agent/`、`analysis/` 等 9 个包 | AG-013 规范化 |
| D14 | 没有机器可执行的依赖方向/循环检查 | 无 | AG-014 增加架构测试 |
| D15 | 前端 `main.tsx` 1009 行，状态、请求、视图混合 | `apps/web/src/main.tsx` | AG-015 提取组件与 hook |
| D16 | 测试 `test_investigation.py` 2739 行 | `tests/reposcope/test_investigation.py` | AG-016 按职责拆分 |
| D17 | 报告 dict 无唯一写入口 | `analysis/impact.py`、`jobs/worker.py`、`agent/runtime.py`、`jobs/recovery.py` | AG-017 已由 `report_schema.AnalysisReport` 统一构造/校验，旧报告惰性迁移 |
| D18 | 测试计划选择逻辑与 Store 耦合在 worker | `jobs/worker.py:206-274` | AG-019 移到 `analysis/planning.py`，保留 benchmark 兼容入口 |
| D19 | 前端 `Run.created_at` 与 API `created` 契约不一致，历史日期不显示 | `apps/web/src/types.ts`、`Sidebar.tsx` | AG-021 对齐为 `created` 秒级时间 |

## 3. 任务池

状态：`todo` / `doing` / `done` / `blocked` / `wontfix`。

| ID | 任务 | 价值 | 风险 | 状态 |
|---|---|---|---|---|
| AG-001 | 统一源码证据构造与校验 | 高 | 低 | done |
| AG-002 | 统一任务生命周期词汇 | 中 | 低 | done |
| AG-003 | 统一报告限制文案 | 中 | 低 | done |
| AG-004 | 统一版本来源 | 中 | 低 | done |
| AG-005 | 统一执行 profile 校验 | 中 | 中 | done |
| AG-006 | 对照逻辑归入 execution | 中 | 低 | done |
| AG-007 | 报告恢复归入 jobs | 中 | 低 | done |
| AG-008 | 索引发布归入 retrieval | 中 | 低 | done |
| AG-009 | runner 复用 Git 适配器 | 低 | 低 | done |
| AG-010 | 收敛持久化查询与私有访问 | 高 | 中 | done |
| AG-011 | 提取共享 provider 传输层 | 中 | 中 | done |
| AG-012 | 拆分 AgentRuntime 内部接缝 | 高 | 中 | done |
| AG-013 | 规范化包入口 | 低 | 低 | done |
| AG-014 | 架构依赖/循环/SSOT 防回归测试 | 高 | 低 | done |
| AG-015 | 拆分前端工作台 | 中 | 中 | done |
| AG-016 | 拆分调查测试 | 中 | 低 | done |
| AG-017 | 报告构造与校验权威入口 | 高 | 高 | done |
| AG-018 | 提取调查/复核 prompt 文案 | 中 | 低 | done |
| AG-019 | 测试计划选择归入 analysis | 中 | 中 | done |
| AG-020 | 强检索缓存目录绑定 Settings.home | 中 | 低 | done |
| AG-021 | 对齐前端运行历史时间契约 | 低 | 低 | done |
| AG-022 | CI 执行前端 Playwright 契约测试 | 中 | 低 | done |
| AG-023 | Benchmark runner 导入边界与冒烟测试 | 中 | 低 | done |

## 4. 待确认 / 不实施

- **删除 legacy Controller**：ADR 015 明确保留为实验对照臂，且 `agent_backend=legacy` 仍是公开选项；不具备删除条件。
- **Benchmark runners 全面重写**：脚本仍保持自包含以复现归档证据；已建立“导入权威实现 + 不复制算法”的边界、README 和独立进程冒烟测试（AG-023），不重写脚本本体。
- **多 worker/多租户 Store**：当前产品定位是单机单 worker 演示，不在治理范围。
- **报告离线迁移**：提供 `reposcope migrate-reports`：默认 dry-run；`--apply` 在 SQLite 备份后单事务规范化任务报告与 revision 文档，坏文档逐条报告。

## 5. 轮次记录

### Round 0：基线

- 命令：`uv sync --frozen --extra dev --extra agent`、`uv run --frozen pytest -q`、`ruff check`、`ruff format --check`。
- 结果：290 passed、1 skipped；Ruff 全部通过。
- 初始包级循环 4 组，已登记 AG-007/AG-008/AG-004 与 AG-006。

### Round 1a：单一事实来源原语（AG-001–AG-004）

- 新增 `evidence.py`：唯一证据记录构造、`content_hash` 计算、身份校验、快照范围校验。`Store.evidence`、变更窗口、未解析摘录、强检索命中、review 合并、`verifier`、`reports.render` 全部迁移；删除 5 处手写证据 dict/校验。
- 新增 `lifecycle.py`：`TERMINAL_JOB_STATES` 统一 Store、submission、worker、API；删除 3 份终态集合与 2 处 SQL 字面量。
- 新增 `limitations.py`：报告限制文案与 add/discard helper 统一 impact、worker、recovery；删除跨模块字符串比较。
- 新增 `versions.py`：parser/schema/prompt 版本唯一来源；API 使用 `__version__`，删除重复字面量。
- `Snapshot.source_lines` 统一证据/检索的源码行切片；`artifact_context` 复用证据字段集合。
- 验证：`pytest -q` → 290 passed、1 skipped；`ruff check` 通过。
- commit：`refactor: establish canonical evidence, lifecycle, version and limitation sources`。

### Round 1b：模块所有权与包级循环（AG-005–AG-009）

- `execution/profile.py`：profile 路径、读取、结构校验统一；`TestRunner.profile` 与 `AgentRuntime.validation_scope` 共用同一读取逻辑，分别保留“执行必须校验”和“授权仅绑定身份”的语义。
- `execution/comparison.py`：`compare_results` 从 worker 移入执行域，worker、jobs recovery、测试及 5 个 benchmark runner 迁移。
- `agent/recovery.py` → `jobs/recovery.py`：报告恢复属于应用编排，解除 agent → jobs/reports 依赖。
- `indexing/publication.py` → `retrieval/publication.py`：索引发布属于检索域，解除 indexing ↔ retrieval 循环。
- `execution/runner.export_tree` 复用 `repository.git`，删除本地 Git 子进程封装。
- 删除旧位置文件，不保留转发层。
- 包级循环：4 组 → 0；`agent` 不再依赖 `jobs/reports/api/cli`，`llm` 不再依赖 `agent`，`indexing` 不再依赖 `retrieval`。
- 验证：`pytest -q` → 290 passed、1 skipped；`ruff check`/`format` 通过；AST 包依赖扫描 0 循环。
- commit：`refactor: move publication and recovery to their owning layers`。

### Round 1c：持久化所有权（AG-010）

- `Store` 新增 `revision`、`test_jobs`、`publication`、`find_publication`、`pending_recoveries`、`finish_recovery`、`tool_calls`、`record_tool_call`；`_event` 改为公开的 `record_event`（要求调用方持有事务）。
- `AgentJournal.state_and_artifact` 原子读取检查点与工件；`relation_references` 不再直接查询 agent 表。
- submission、API 导出/取消、worker recovery、retrieval publication、agent retrieval、legacy Controller 的裸 SQL 全部迁移。
- 结果：`Store`/`AgentJournal`/`TestRunner`/`EmbeddingCache` 之外的 `store.connect()` 与 `db.execute` 为 0。
- 验证：`pytest -q` → 290 passed、1 skipped；`ruff check` 通过。
- commit：`refactor: own persistence queries in store and journal`。

### Round 1d：模型传输（AG-011）

- `llm/provider.py` 新增 `post_chat`，统一 endpoint、Authorization、超时与 HTTP dispatch。
- Legacy 与 investigation adapter 保留各自用量记账、错误码和 receipt 语义；仅删除重复传输代码。
- 验证：protocol/provider/scope 测试 38 passed；全量测试通过。
- commit：`refactor: share one chat-completion transport across provider adapters`。

### Round 1e：AgentRuntime 接缝与可执行架构（AG-012–AG-014）

- 提取 `agent/manifest.py`（实现 hash、验证作用域、manifest 构造）、`agent/phases.py`（停止/步骤阶段）、`agent/langgraph_backend.py`（可选控制后端）、`agent/report_projection.py`（报告投影）。`runtime.py` 1016 → 844 行，`run()` 只保留状态机入口。
- `semantic_review` 不再访问 `_measured_action_seconds`，改用 `record_action_seconds`。
- 10 个包补齐 `__init__.py`；`implementation_hash`/`validation_scope` 在 runtime 保留 re-export，兼容 benchmark 证据脚本。
- 新增 `tests/reposcope/test_architecture.py` 8 项约束：包入口、包级无环、分层白名单、持久化所有权、版本字面量、限制文案、任务终态、发布版本一致性（pyproject/package.json/`__version__`）。
- 验证：`pytest -q` → 298 passed、1 skipped；`ruff check`/`format` 通过。
- commit：`refactor: split runtime seams and enforce architecture rules`。

### Round 2a：前端工作台拆分（AG-015）

- `main.tsx` 1009 → 11 行，只负责挂载；`App.tsx` 保留状态、请求和布局（416 行）。
- 按界面区块提取 `Sidebar`、`CreateAnalysis`、`ReportHeader`、`Conclusions`、`ImpactPanel`、`TestPlanPanel`、`FollowupPanel`、`TracePanel`、`PathGraph` 和共享 `Badge`。
- DOM 结构、类名、可访问名称与文案保持不变；状态仍由 App 单一持有。
- 验证：`npm run build` 通过；Playwright 9/9 契约测试通过。
- commit：`refactor: split workbench into section components`。

### Round 2b：调查测试拆分（AG-016）

- 2739 行 `test_investigation.py` 按职责拆为 runtime（31 tests）、context（18）、references（26）、review（25）；共享脚本 provider、答案和引用 fixture 移入 `_agent_support.py`，`investigation` fixture 移入 conftest。
- 拆分只移动顶层测试函数与 helper，不改断言；测试总数保持 298 passed、1 skipped。
- 验证：四个拆分文件 122 passed；全量 298 passed、1 skipped；`ruff check`/`format` 通过。
- commit：`test: split investigation suite by responsibility`。

### Round 2c：报告访问器与标签（AG-017 子集）

- `models.py` 新增 `REPORT_SIDES`、`symbol_label`、`snapshot_scope`、`report_sides`，统一用户可见符号标签和报告 side/snapshot 关系。
- tools、verifier、reports、relation references/context、working context、impact claim 文案迁移；删除 5 处重复拼接和 3 处 side 列表推导。
- `evidence.source_lines` 改用 `Snapshot.source_lines`。
- 当时完整 `Report` 模型仍待办；Round 5 已用 `report_schema.AnalysisReport` 和惰性迁移完成。
- 验证：`pytest -q` → 298 passed、1 skipped；`ruff check`/`format` 通过。
- commit：`refactor: centralize report-side and symbol-label accessors`。

### Round 2e：Prompt 文案与 wire 组装分离（AG-018）

- `llm/prompts.py` 收纳调查、答案、迁移、复核各版本与 plan 的系统提示；`llm/investigation.py` 只负责 schema 压缩、分支选择和 wire 组装。
- 逐个上下文对比新旧 `wire_request`：66 组组合 0 差异，保持 prompt 文案、顺序和预算不变。
- `investigation.py` 422 → 285 行；prompt 修改不再触碰协议代码。
- 验证：`pytest -q` → 298 passed、1 skipped；`ruff check`/`format` 通过。
- commit：`refactor: separate prompt copy from wire assembly`。

### Round 2f：CI 等价环境验证

- 在仅安装 `--extra dev`（无 `langgraph`）的干净同步下运行全量测试，发现 review 的 langgraph 参数分支缺少 `importorskip`；补上后 dev-only 环境 295 passed、4 skipped。
- 恢复 `--extra dev --extra agent` 后全量 298 passed、1 skipped；Ruff check/format 通过；真实 CLI 登记、分析、`verify` 报告校验通过，临时状态已清理。
- 说明：当时 CI 包含后端测试与前端构建，未运行 Playwright 契约测试；Round 5 已加入前端契约步骤。

### Round 3a：测试计划选择归入分析域（AG-019）

- `analysis/planning.py` 新增无存储依赖的 `select_test_plan(report, base, head, collection, base_collection, coverage_records, test_seconds)`；worker 只负责读取 coverage 记录并写回报告。
- 删除 worker 中 69 行选择逻辑；保留 `Worker.select_plan` 薄委托，供已归档 benchmark runner 继续调用，逻辑不复制。
- `test_worker` 直接测试纯函数；architecture 允许 `analysis → coverage`（coverage 仅依赖 core）。
- 验证：`pytest -q` → 298 passed、1 skipped；`ruff check`/`format` 通过；worker 369 → 306 行。
- commit：`refactor: move test-plan selection into analysis`。

### Round 3b：强检索缓存目录（AG-020）

- `Search(snapshot, cache_root=...)` 接受显式缓存根；product 路径（CLI、publication、FrozenRetrieval）传入 `store.settings.home / "vectors"`，不再依赖进程级 `REPOSCOPE_HOME` 读取。
- 直接构造 `Search` 的测试/证据脚本仍保留默认回退，行为不变。
- 验证：`test_chunked_search` 28 passed；全量测试通过；`ruff check` 通过。
- commit：`refactor: bind strong-retrieval cache to store settings`。

### Round 3c：前端 API 契约对齐（AG-021）

- `Run` 类型移除 API 不返回的 `created_at/repo_id/base/head/mode/question`，补充 `updated/kind/cancel`；历史时间改用 API 的 `created` 秒级时间。
- 修复历史上“分析历史不显示日期”的契约错配；跟进任务仍以 payload 的 repo_id 为准。
- 验证：`npm run build` 通过；Playwright 9/9 通过。
- commit：`fix: align workbench run contract with API time fields`。

### Round 4：独立复审与修复

独立复审覆盖 `d866896..7187873`，未发现分析/执行/检索主路径回归；报告三项问题并全部修复：

1. **Medium：只读调查被执行 profile 正则误伤。** `profile_binding` 复用了执行用的 `PROFILE_ID` 正则，`team.v2` 等合法单文件名会让 `AgentRuntime` 在计划前失败；基线只拒绝路径分隔符。修复：授权绑定只校验单路径组件，`load_profile` 继续要求完整协议 id；新增两个回归测试（接受 `team.v2`、拒绝 `team/v2`）。
2. **Low：模块级循环测试空转。** `module_graph` 用不带 `reposcope.` 前缀的键匹配带前缀导入，图永远无边。修复相对导入解析与前缀归一后，暴露 `llm.investigation ↔ llm.token_budget` 真实循环；将 `conservative_tokens` 下沉到 `llm/messages.py`，删除 lazy import，循环消除。
3. **Low：`Worker.select_plan` 兼容入口无测试。** benchmark 仍调用该入口；在 worker 测试中增加委托结果等值断言。

验证：全量 302 passed、1 skipped；dev-only 299 passed、4 skipped；Ruff check/format 通过；架构测试 10 项通过（包级/模块级循环均为 0）。commit：`fix: preserve read-only profile identity and repair cycle guard`。

### Round 5：完整报告模型、CI 契约与 benchmark 边界

- `report_schema.py` 新增 `AnalysisReport`、side/change/impact/test-plan/mapping 模型；`analyze` 通过模型构造并写入 `REPORT_SCHEMA_VERSION`；`validate_report` 用 `normalize` 校验、补默认值、保留扩展字段，并返回规范化文档；worker/recovery 持久化规范化结果。旧报告没有 `schema_version` 时在首次校验/写回时惰性迁移，字段不删除、不改名。
- 新增 4 项报告 schema 测试：版本化 roundtrip、旧报告迁移、扩展字段保留、坏文档拒绝。
- CI 增加 `npx playwright test` 前端契约步骤；当时使用 runner 预装 Chrome，Round 6 改为固定 Chromium。
- Benchmark runners 建立边界：README 说明证据脚本规则；`test_benchmark_runners.py` 在独立进程导入所有 Python runner，拒绝已迁移模块，并记录 `agent_delivery_audit.py` 的模块级脚本例外。
- 验证：全量 308 passed、1 skipped；dev-only 305 passed、4 skipped；前端 build 与 Playwright 9/9；Ruff check/format 通过。
- commit：`feat: add versioned report schema, CI contract gate and benchmark boundary`。

### Round 6：报告离线迁移与浏览器固定

- 新增 3 个 `docs/examples` 归档报告迁移测试，证明规范化只增加 `schema_version`、不丢字段；新增 Store dry-run/apply/备份/坏文档隔离与 CLI 迁移测试，报告测试共 10 项。
- 新增 `reposcope migrate-reports`：默认 dry-run；`--apply` 用 SQLite backup API 备份后单事务更新 `jobs.result` 与 `revisions.data`，坏文档逐条报告且不阻塞其他迁移。
- Playwright 改为使用 Playwright 固定 Chromium；CI 先执行 `npx playwright install --with-deps chromium`；README 更新本地与维护命令。
- 验证：全量 314 passed、1 skipped；dev-only 311 passed、4 skipped；前端 build 与 Playwright 9/9；Ruff check/format 通过。
- commit：`feat: add report migration command and pin frontend browser`。

### Round 7：第二轮独立复审与修复

独立复审覆盖 `3b6bf42`（报告 schema、CI、benchmark 边界），无 high；1 个 Medium、4 个 Low，全部处理：

1. **Medium：嵌套扩展字段被静默丢弃。** `AnalysisReport.impacts[].symbol` 与 `claims[]` 复用 `Symbol`/`Claim`，二者默认忽略额外字段，与“扩展字段保留”承诺不符。修复：两个模型改为 `extra="allow"`；迁移测试增加 symbol/claim 嵌套扩展断言。
2. **Low：worker 在 `await_input`/`needs_attention` 早退前未规范化报告。** 修复：早退写库前执行 `validate_report`，与最终完成路径一致。
3. **Low：benchmark 迁移守卫可绕过且环境过窄。** 修复：同时检查 `from pkg import moved`、`import pkg.moved` 和 `importlib.import_module("pkg.moved")`；子进程继承完整环境并覆盖 `PYTHONPATH`；去掉恒真断言，新增守卫自测。
4. **Low：`analysis-report-v1` 未纳入版本字面量守卫。** 已加入 `VERSION_LITERALS`。
5. **Low：CI 依赖 runner Chrome。** 复审确认旧配置可用；Round 6 已改为 Playwright 固定 Chromium，作为更可复现的方案保留。

验证：全量 315 passed、1 skipped；Ruff check/format 通过；架构 10 项、报告 schema/迁移 10 项、benchmark 3 项。commit：`fix: preserve nested report extensions and harden migration guards`。

（后续轮次在此追加：改动、删除项、验证命令、commit。）

## 6. 治理后验收状态

治理范围：`d866896..HEAD`，每批独立 commit。核心结论：包级循环 4 → 0、模块级循环 0；证据/限制/版本/任务终态/执行 profile/结果对照/索引发布/报告恢复/测试计划选择各有唯一权威实现；核心规范由 `tests/reposcope/test_architecture.py` 持续检查。

| 验收项 | 证据 |
|---|---|
| 核心业务概念有权威实现 | `report_schema.py`、`evidence.py`、`limitations.py`、`versions.py`、`lifecycle.py`、`execution/profile.py`、`execution/comparison.py`、`retrieval/publication.py`、`analysis/planning.py` |
| 模块职责与公开接口清晰 | ADR 017 分层 + 包级依赖图；`docs/architecture-governance-2026-11-30.md` 第 2 节 |
| 无未说明的平行实现 | legacy Agent 仅保留 ADR 015 的实验臂；provider 共享传输但协议语义分离；benchmark 保留历史脚本，由导入冒烟测试确保不复制产品逻辑 |
| 核心模块无未批准循环 | `test_no_package_dependency_cycle`、`test_no_module_dependency_cycle`；包级/模块级扫描均 0 循环 |
| 业务逻辑与 UI/存储/框架解耦 | `analysis/planning.py` 无 Store；前端 `App` 持状态、区块组件无请求；`Store`/`AgentJournal` 拥有 SQL |
| 新功能有明确边界 | 分层白名单测试；新增模块必须先通过依赖规则 |
| 关键规范自动防回归 | 10 项架构测试 + 10 项报告 schema/迁移测试 + 3 项 benchmark 守卫测试 + Ruff + 315 项后端测试 + CI 中 9 项前端契约测试 |
| 现有功能与契约保留 | 315 passed、1 skipped；dev-only 312 passed、4 skipped；前端 build 与 Playwright 9/9；真实 CLI 分析/导出/verify/migrate-reports |
| 删除旧实现 | 删除 `agent/recovery.py`、`indexing/publication.py` 旧位置；删除重复证据构造、终态集合、限制文案、版本字面量、profile 校验、裸 SQL、worker 选择逻辑 |

### 剩余风险与后续

1. **报告迁移**：新写入自动规范化；旧记录可用 `reposcope migrate-reports` 预览，`--apply` 自动备份后单事务迁移。执行前仍应停止 worker，避免与写任务并发。
2. **Benchmark runners 仍自包含**：已建立导入边界、README 和冒烟测试，但不重写 5k 行证据脚本，避免破坏归档命令与输出。
3. **CI 前端契约测试**：已加入固定 Chromium 安装与 `npx playwright test`；浏览器版本由 Playwright 包锁定，不再依赖 runner 的 Chrome 镜像。
4. **`implementation_hash` 语义**：任何源码改动都会使旧 Agent 检查点按既有设计拒绝恢复；历史 benchmark 协议 hash 是历史证据，不应与当前实现 hash 比较。
5. **AGENTS.md 兼容入口**：保持现状；本治理的长期规则以 ADR 017 和架构测试为准。

### 复审记录

- Round 1–3 每批在迁移后运行目标测试与 Ruff；最终运行全量后端、前端构建、Playwright 契约和真实 CLI 分析/校验。
- 第一轮独立复审输入：`d866896..7187873` 全量 diff；发现 1 个 Medium（只读 profile 身份）、2 个 Low（循环测试空转、兼容入口无测试），均已在 Round 4 修复并补测。
- 第二轮独立复审输入：`3b6bf42`；发现 1 个 Medium（嵌套扩展字段丢失）、4 个 Low（中途落库未规范化、benchmark 守卫可绕过、版本字面量缺口、CI Chrome 耦合），已在 Round 6/7 修复或由固定 Chromium 方案取代。
- 复审确认无回归的区域：证据身份/校验、limitations 语义、生命周期 SQL、prompt/wire 文案、报告投影、测试计划选择、检索缓存路径、模块迁移调用方、测试拆分等价性、归档报告字段兼容。
