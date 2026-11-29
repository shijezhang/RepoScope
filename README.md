<div align="center">

# RepoScope

**从代码变更出发，追踪影响路径，用测试核对判断。**

面向 Python Git 仓库的证据约束调查 Agent 与回归验证工作台。

[快速上手](#快速上手) · [核心能力](#核心能力) · [验证与边界](#验证与边界) · [文档](#文档)

</div>

![RepoScope 工作流程：固定 Base 与 Head 提交，定位符号变化，追踪影响与源码证据，按需进行 Docker 测试对照，生成可核验报告。](docs/assets/change-to-evidence.svg)

一个函数被修改或删除之后，哪些调用方可能受影响？应该检查哪些测试？测试失败是否真的与这次变更有关？

RepoScope 将 **Git diff、代码关系图、源码证据和 Base/Head 测试结果**放进同一份报告。你可以从变化的符号出发，沿路径查看潜在影响，跳转到对应版本的源码，再按需执行测试验证。适合提交审查、回归排查和理解陌生 Python 仓库。

可选调查 Agent 会围绕问题提出假设、选择检索和图工具、检查执行反馈，再给出带引用和未决问题的回答。调查计划、工具轨迹、预算和授权均可持久化；中断后先核对已有执行，再决定如何继续。

> 当前为可运行开发版 **0.2.0**。核心分析无需模型或 API Key；本地语义检索、Agent 和 Docker 测试按需启用。正式效果评测仍在推进，详见[交付状态](docs/delivery-status.md)。

2026-10-07 工程交付入口：[验收说明与只读演示](docs/agent-delivery-2026-10-07.md)。包含固定源码事实复核、持久化调查、真实 Docker/UI 证据及完整开发评审；正式人工金标与 holdout 尚未完成。

## 核心能力

| 你想知道什么 | RepoScope 如何回答 |
| --- | --- |
| **这次改了什么？** | 固定 Base/Head 快照，比较函数、类和模块；删除符号仍从 Base 图追踪，避免只看新版本而漏掉旧调用关系。 |
| **可能影响哪里？** | 沿调用、导入和继承关系查找潜在影响，展示路径及源码证据；区分已解析、候选和未知关系。 |
| **该检查哪些测试？** | 结合静态关系与满足绑定条件的覆盖率证据推荐测试；证据不足时保守回退，并说明选择理由。 |
| **两侧行为有何不同？** | 在服务端配置的 Docker 环境中收集并运行 pytest，逐项对照 Base/Head 状态，检查环境与测试资产是否可比。 |
| **结论能否复查？** | 报告关联 commit SHA、snapshot 和 evidence hash；工作台查看源码与路径，同一报告版本可导出 JSON、Markdown 和 HTML。 |

### 为连续变更而设计

- **增量索引**：复用未变文件的解析结果，依据已观察到的导出依赖决定哪些文件需要重新解析引用；全量与增量结果通过语义 hash 对照。
- **可选混合检索**：默认提供标识符、BM25 与 RRF 检索；本地模型模式增加 Dense 检索和 CrossEncoder 重排，复用内容寻址的向量缓存。
- **一致的索引发布**：按 profile 发布不可变索引版本；发布失败或语料不完整时保留上一版本，查询使用已发布的完整版本。
- **有界调查 Agent**：模型规划与按需重规划、JSON/原生工具调用、带类型短引用和证据工作集；预算内调查，授权后最多一次双侧验证。
- **可恢复与可观察**：显式状态机或可选 LangGraph，SQLite 预算/动作账本，持久化授权，离线回放与工作台时间线。执行事实由 runner 提供，模型不能自行标记测试通过。

## 快速上手

需要 **Git、Python 3.12 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)**。使用 Web 工作台还需 **Node.js 22+**。静态分析无需 Docker。

### 1. 安装

```bash
git clone https://github.com/shijezhang/RepoScope.git
cd RepoScope
uv sync --frozen
```

### 2. 先跑一次分析

以 RepoScope 自身为例，比较最近两个提交：

```bash
# 保存登记返回的仓库 ID
REPO_ID=$(uv run --frozen reposcope register "$PWD")
uv run --frozen reposcope analyze "$REPO_ID" HEAD~1 --head HEAD \
  --output artifacts/report.json
```

输出包含两侧实际 SHA、符号变化、潜在影响和证据。CLI 会完成本次分析，无需另启 worker；若最近提交仅修改文档，Python 符号变化为空属于正常结果。

分析自己的仓库时，将登记路径替换为本地 Git 仓库路径，并选择要比较的两个提交。默认只允许当前目录下的仓库；外部目录需先设置：

```bash
export REPOSCOPE_ALLOWED_ROOTS=/absolute/path/to/repositories
```

分析读取已提交的 Git 对象，不包含未提交改动。默认直接比较 Base/Head；使用 `--mode pr` 时比较 merge-base 与 Head。

### 3. 打开工作台

```bash
npm --prefix apps/web ci
npm --prefix apps/web run build
uv run --frozen reposcope serve
```

在**另一个终端**进入 RepoScope 目录，启动任务 worker：

```bash
uv run --frozen reposcope worker
```

打开 **[localhost:8000](http://127.0.0.1:8000)**，登记仓库、填写 Base/Head，然后查看分析报告。API 文档位于 [`/docs`](http://127.0.0.1:8000/docs)。

API 与 worker 需要相同的环境配置。状态默认存放在 `artifacts/state`，可通过 `REPOSCOPE_HOME` 修改；[`.env.example`](.env.example) 是配置示例，不会自动加载。

## 按需启用

<details>
<summary><strong>Docker 回归验证</strong> · 在固定环境中比较两侧测试</summary>

准备包含目标仓库测试依赖的镜像，在服务端登记 Docker profile，再将 profile 绑定到仓库：

```bash
uv run --frozen reposcope register /absolute/path/to/repository --profile-id PROFILE_ID
# 对已有分析提交测试任务；需要运行中的 worker
uv run --frozen reposcope test RUN_ID
uv run --frozen reposcope status RUN_ID
```

profile 使用固定镜像 ID 或 digest。测试容器断网、限制资源，在独立 Git 快照目录中执行；运行时不会安装依赖。缺少 Docker、镜像或 profile 时返回 `test_environment_unavailable`。

完整准备步骤见[测试环境配置](docs/profiles/README.md)。应用 Compose 方案仅用于分析；执行目标测试采用宿主机 worker，见[部署说明](docs/deployment.md)。

</details>

<details>
<summary><strong>本地语义检索</strong> · 混合召回、重排与增量向量复用</summary>

先准备本地 Embedding、Reranker 权重及固定模型清单；模型文件不随仓库分发。获取快照后，显式传入清单即可使用强检索：

```bash
uv run --frozen reposcope index REPO_ID --commit HEAD
# 使用上一命令返回的 snapshot_id
uv run --frozen --extra models reposcope search SNAPSHOT_ID "query" \
  --models /absolute/path/to/models.json
```

需要固定查询版本时，使用 `publish-index` 与 `search-published`：

```bash
uv run --frozen reposcope publish-index REPO_ID --commit HEAD --profile default
uv run --frozen reposcope search-published REPO_ID "query" --profile default
```

这两条命令默认发布、查询基础检索索引；强检索模式需同时添加 `--extra models` 和 `--models` 清单。模型缺失或输入超限时明确失败，语料不完整时保留 `partial` 状态。

详见[本地检索设计](docs/decisions/004-local-strong-retrieval.md)、[模型文件校验](docs/decisions/009-local-model-file-binding.md)及[索引发布](docs/decisions/011-published-index-profiles.md)。

</details>

<details>
<summary><strong>调查 Agent</strong> · 规划、工具调用、授权恢复与引用回答</summary>

在本地配置文件中提供 `base_url`、`model`、`api_key`，或用 `api_key_env` 引用密钥环境变量。在启动 API 和 worker 前设置：

```bash
export REPOSCOPE_LLM_CONFIG=/absolute/path/to/provider.local.json
```

也支持 `REPOSCOPE_LLM_BASE_URL`、`REPOSCOPE_LLM_MODEL`、`REPOSCOPE_LLM_API_KEY`，环境变量优先于配置文件。启用 Agent 后，相关源码证据会发送到所配置的推理服务。

默认使用基础检索；服务端可配置冻结的强检索 profile。Agent 不执行任意 shell 或修改代码。`allow_tests` 可提前授权一次登记验证；否则需要测试时暂停等待用户授权。错误或预算耗尽时保留确定性报告与明确的未完成原因。

```bash
uv sync --frozen --extra agent
uv run --frozen --extra agent reposcope analyze REPO_ID BASE_SHA --head HEAD_SHA \
  --agent --agent-backend langgraph --question "哪些调用方受到影响，哪些行为还没有验证？"
```

无需 LangGraph 时使用 `--agent-backend durable`，旧循环以 `legacy` 保留用于对照。默认累计 12000 tokens、6 次模型决策；复杂任务可由服务端配置更大的冻结预算。详情见[调查 Agent 使用说明](docs/agent-investigation.md)。

</details>

## 验证与边界

截至 **2026-09-19** 的工程验证：

| 检查 | 已验证范围 |
| --- | --- |
| 自动化检查 | 当前 274 项后端回归通过；09-22 前端 8 项契约测试及构建通过。覆盖授权变化、跨 SHA 追问、并发继续、越权指令、审查恢复、发送前门控、图角色与调用邻居来源边界。契约测试不代表模型语义精度。 |
| 增量一致性 | parser v5 在 12 条开发变更与 2 条历史修复上，全量/增量语义 hash 一致。 |
| 真实执行 | Click、HTTPX 固定测试池完成 Docker Base/Head 对照；取消、超时与覆盖率链路有实测记录。 |
| Agent 闭环 | 真实模型、Docker、授权暂停/恢复、引用回答与追问完成 UI 联调；真实故障注入后恢复 executor 记录，无重复测试提交。 |
| 工程对照 | 24 次统一条件对照及 20 次消融已保存。多步调查比固定流程/单次回答更贵，尚未证明正式语义收益。 |

原始记录见[Agent 阶段记录](docs/agent-upgrade-progress-2026-09-19.md)、[工程对照与消融](docs/agent-engineering-evaluation-2026-09-19.md)、[parser v5 验收](docs/progress-v5-2026-09-10.md)与[基准重放说明](benchmarks/README.md)。已完成 [30 条 AI 辅助语义评审](docs/agent-semantic-review-2026-09-21.md)，并据此改进双侧 diff 证据装箱；[后续阶段](docs/agent-ranking-budget-2026-09-21.md) 增加改动排序、回读目录及回答空间预测。[原 30 条完整回归](docs/agent-full-regression-2026-09-22.md) 已完成，AI 复核为 10 条核心结论有支持，仍有错误与未完成任务。正式人工质量标注、未见 holdout 与 B0–B4 质量比较仍未完成；开发预测和 AI 评审不会自动变成金标。

[P1 答案复核首版](docs/agent-semantic-review-p1-2026-09-22.md) 提供原预算内的一次可选修订与中断恢复。完整 30 条前后配对中，两条裁决改善，仍有 5 条错误、13 条不完整、1 条无答案，额外用量也有成本，因此默认关闭，继续补足证据覆盖。

09-23 的 [审查正文覆盖阶段](docs/agent-review-coverage-2026-09-23.md) 将固定候选的原引用正文覆盖从 71/124 提高到 103/124，并保持版本与 hash 绑定。新 30 条前后对照包含两条改善和一条退化，充分支持的答案仍为 11 条，继续保留默认关闭和正式评测边界。

后续 [事实补丁阶段](docs/agent-fact-patches-2026-09-23.md) 已加入逐条摘录、版本检查和不可静默删除原引用的约束。30 条各一次尝试已完成，首条超时保留，未观察到语义改善。[10-03 接续](docs/agent-exact-targets-2026-10-03.md) 用精确目标 schema 完成三条契约复验，目标均完整但答案未改进，因此审查仍默认关闭。

[10-04 可审状态](docs/agent-target-readiness-2026-10-04.md) 明确摘要及每条 claim 的正文缺口与可用动作，完成共享规则和定向验证。合法的保留或未审不等于语义正确；仍未证明质量收益，默认关闭。

后续 [发送前门控与关系呈现](docs/agent-review-gate-2026-10-04.md) 跳过无修订空间的审查请求，明确区分 CALLS 与包含、导入、继承关系。三条复验中两条没有新增审查模型调用，仍未证明总体语义收益。

最新 [调用邻居来源绑定](docs/agent-call-provenance-2026-10-04.md) 为静态 CALLS 提供名称、引用与边索引，明确区分排名导航。三条新复验仍暴露跨快照查询和关键观察省略问题；默认策略不变，不宣称质量提升。

后续 [查询指引与观察保留](docs/agent-query-recovery-2026-10-04.md) 在原预算内保留先前 CALLS 观察，并为错误快照查询提供显式查找入口。两条历史离线回放和三条真实请求完成核对，查询范围外推与动态目标误读仍待解决。

最新 [查询范围与原文绑定](docs/agent-relation-scope-2026-10-04.md) 显式展示被查符号/版本，并为未解析表达式提供固定源码行。删除案例出现局部改善，其他范围误读和未完成纠错仍保留；这尚不是关系断言的语义校验。

[结构化调用引用](docs/agent-relation-refs-2026-10-04.md) 进一步支持 artifact/原始边索引声明，由服务端核对本次调查的 CALLS。两条真实 fixture 采用并通过核对，仍不能据此验证行为影响或所有自然语言。后续 [原 30 条完整回归](docs/agent-full30-2026-10-04.md) 已完成：AI 源码评审为 9 supported、11 partial、8 incorrect、2 no_answer。5 条任务的 7 条关系引用有效，不等于整题语义正确；审查没有改进答案，正式质量门槛仍未完成。

[查询引用与字段修正](docs/agent-query-repair-2026-10-05.md) 已为两份历史失败复制件验证预算内迁移，保留原文与有效引用；最终 274 项测试通过。原 30 条结果未改，结构修正仍不保证语义正确。

使用时需要理解三个边界：

- **潜在影响不等于确定故障。** 当前解析器面向 Python，采用有限静态解析；反射、动态导入和运行时绑定可能保留为候选或未知。
- **任务完成不等于证据完整。** 报告可以是 `partial`；未执行的测试不会标成通过。
- **一次失败不等于已确认回归。** Base 通过、Head 失败会标记为疑似回归；仍需复跑排除偶发失败，并核对环境和测试资产。

## 文档

| 入口 | 内容 |
| --- | --- |
| [演示流程](docs/demo.md) | 从登记仓库到查看报告的操作步骤 |
| [部署与配置](docs/deployment.md) | API、worker、存储与容器运行方式 |
| [实现契约](docs/decisions/001-implementation-boundaries.md) | 快照、证据、解析与执行边界 |
| [调查 Agent](docs/agent-investigation.md) / [运行时决策](docs/decisions/015-agent-investigation-runtime.md) | 工具协议、状态恢复、预算、上下文与回放 |
| [Agent 工程评测](docs/agent-engineering-evaluation-2026-09-19.md) | 固定流程、单次回答、旧/新 Agent 对照与负面结果 |
| [依赖失效设计](docs/decisions/013-resolution-dependency-cache.md) / [向量复用设计](docs/decisions/012-content-vector-reuse.md) | 连续变更时如何减少重复工作 |
| [交付状态](docs/delivery-status.md) / [升级计划](docs/reposcope-upgrade-plan.md) | 当前进度与后续验收目标 |

## 开发

后端位于 `src/reposcope/`，使用 Python AST、NetworkX、FastAPI 与 SQLite；前端位于 `apps/web/`，使用 React、TypeScript 与 React Flow。

```bash
uv sync --frozen --extra dev --extra agent
uv run --frozen pytest
uv run --frozen ruff check src/reposcope tests/reposcope benchmarks
uv run --frozen ruff format --check src/reposcope tests/reposcope benchmarks
npm --prefix apps/web ci
npm --prefix apps/web run build
# 前端契约测试使用 Playwright 固定 Chromium
(cd apps/web && npx playwright install chromium)
npm --prefix apps/web run test:e2e
# 预览/执行旧报告 schema 迁移；--apply 前先停止 worker，并自动备份 SQLite
uv run --frozen reposcope migrate-reports
uv run --frozen reposcope migrate-reports --apply
```

欢迎通过 Issue 或 Pull Request 提交可复现问题、解析反例和改进。修改解析规则时，请升级 parser version 并验证全量/增量一致性。

## License

[MIT](LICENSE)
