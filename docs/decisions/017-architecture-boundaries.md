# ADR 017：架构边界、单一实现与机器可执行约束

日期：2026-11-30。状态：已实施并收口。配套进度与任务池见 [架构治理](../architecture-governance-2026-11-30.md)。

## 背景

RepoScope 从升级计划连续演进到 0.2.0，功能链路已完整，但模块所有权和重复实现开始累积：源码证据在多个 agent/report 模块手工构造，包级存在 `indexing ↔ retrieval`、`agent ↔ jobs`、`agent ↔ reports`、`agent ↔ llm` 四组循环，任务终态和报告限制文案各有多个副本。继续叠加功能会让“改一个业务概念只改一处”失效，也妨碍多个 Agent 并行开发。

## 决策

1. **固定依赖方向**：Core → Adapter → Domain → Agent → Application。
   - Core：`models`、`config`、`versions`、`lifecycle`、`evidence`、`report_schema`，只依赖标准库与 pydantic。
   - Adapter：`repository`、`graph.store`、`indexing`、`retrieval`、`coverage`、`execution`、`llm`。
   - Domain：`analysis`、`reports`；`reports` 可依赖 `agent.contracts`/`agent.verifier` 校验最终答案。
   - Agent：`agent` 不得依赖 `jobs`、`api`、`cli`、`reports`。
   - Application：`jobs`、`api`、`cli` 可依赖其下所有层。
2. **包级依赖必须无环**，由 `tests/reposcope/test_architecture.py` 机器检查。
3. **证据只有一个权威构造/校验入口**：`reposcope.evidence` 统一 `snapshot_id/path/start/end/source/content_hash` 的身份与校验。调用方不得再手写该 dict 或自行比较 hash。
4. **版本与生命周期词汇只有一个来源**：`reposcope.versions` 提供 parser/prompt/schema 版本；`reposcope.lifecycle` 提供任务终态；包版本以 `reposcope.__version__` 为准。
5. **模块所有权按业务职责，而不是历史位置**：
   - 索引发布属于 `retrieval`（AG-008）。
   - 报告恢复属于 `jobs`（AG-007）。
   - 测试结果对照属于 `execution`（AG-006）。
6. **删除被替代实现**：迁移完成后删除旧函数/模块，不保留转发层。唯一例外是 ADR 015 保留的 legacy Agent 实验臂，它保持冻结，不参与新协议演进。
7. **报告 schema 单一权威，外部仍是 JSON dict**：`report_schema.AnalysisReport` 是唯一结构定义；`analyze` 通过模型构造，`validate_report` 用 `normalize` 校验、补默认值并写入 `schema_version`，worker/recovery 持久化规范化后的文档。API、前端和已归档报告继续使用 JSON dict；旧报告缺少 `schema_version` 时在首次校验/写回时迁移，扩展字段由 `extra="allow"` 保留。不删除或重命名现有字段，避免破坏对外契约。离线迁移使用 `reposcope migrate-reports`：默认 dry-run，`--apply` 先在 SQLite 备份后单事务更新任务报告和 revision 文档，坏文档逐条报告且不阻塞其他迁移。
8. **Benchmark runners 是冻结证据工具**：它们必须导入 `src/reposcope/` 的权威实现，不得复制产品算法；`tests/reposcope/test_benchmark_runners.py` 在独立进程中验证可导入性并拒绝已迁移模块。`agent_delivery_audit.py` 是带必选参数的归档模块级脚本，作为唯一记录例外。

## 代价与失效边界

- 依赖方向测试使用 AST 白名单；新增合法依赖必须显式更新规则，属于有意的架构变更。
- 证据统一后，缺失路径/越界范围会统一抛 `invalid_evidence`，不再依赖调用方的 `KeyError` 或局部文案。
- `reports → agent.contracts/verifier` 是受控例外；若未来报告导出需要独立部署，应将答案校验提取为注入式验证器。
- 报告 schema 迁移是惰性的：未被重新校验/写回的旧报告在数据库中保持原样，读取 API 仍返回旧 dict；需要全量离线迁移时应单独立项并备份。
- 本轮不改变任何分析、执行、检索或 Agent 语义；所有迁移以现有测试、前端契约和真实 CLI 分析为行为基线。
