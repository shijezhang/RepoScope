# P1：调用邻居名称与来源绑定

2026-10-04，基线 `f0b7f7b`。本轮完成调用邻居的结构化呈现与来源校验，最终 **255 项后端测试通过**。三条真实开发复验确认新列表进入模型请求，但仍有跨快照查询错误、成功观察被省略和无依据的影响推断；未证明整体语义收益，审查继续默认关闭。

## 实现与边界

`get_neighbors` 在原始边与 `relationship_summary` 之外增加 `call_neighbors`。每项包含邻居 symbol ID、`path:qualname` 名称、现有 evidence ID、resolution，以及对应返回边的 `edge_index`。incoming 显示 caller，outgoing 显示 callee。名称只由查询快照中的 CALLS 端点与已生成的源码引用连接得到；包含、导入和继承边不产生调用邻居。

服务端检查查询锚点与引用快照。引用未返回时只保留已有符号 ID/边索引，并明确 `source_reference_omitted`，不补造名称或引用；candidate 不升级为 resolved。装入上下文时从实际展示的边和引用重新生成列表与索引，原始结果仍保留在 artifact，不能带入已省略调用方的名称。

`repo_map` 明确标为排名导航，search/find_symbol 的命中明确不是调用点或调用次数；调查与收尾提示要求 CALLS 或实际调用源码支持调用关系，实体记忆不能替代此证据。调查提示升级为 `investigation-v11-named-call-neighbors`，parser 仍为 v5，没有修改解析规则、生成新边或提高预算。

## 工程验证

- 首次定向运行 85 passed、1 failed：增加的重复提示导致既有默认预算缓存测试提前收尾。压缩重复说明后，两项针对性复查通过；没有提高预算或放宽既有断言。
- 最终 `uv run --frozen pytest -q`：**255 passed**，1 条既有依赖弃用警告。新增四项测试覆盖方向与实际 CALLS 绑定、候选/引用省略、跨快照和错误锚点、裁剪后的索引和名称，以及导航来源界限。
- `ruff check src tests benchmarks` 与 `ruff format --check src tests benchmarks` 通过，131 个文件格式一致。
- 前端未改，本轮未重跑前端；没有执行目标仓库测试。

## 三条真实复验

每条 24k tokens、8 次决策、1,200 输出 tokens，总预留上限 72k。每条独立新运行，不向模型提供参考答案，不拼接替换旧 30 条结果，也不自动重试未知请求。

| 任务 | 实际观察 | 尚存问题 |
| --- | --- | --- |
| click-02 | Base 邻居查询成功，CALLS 列表为空；改动描述基本对应源码 | 随后拿 Base 符号查 Head，被拒为 invalid_symbol；答案误述两个版本均查询失败，未继续源码搜索调用方 |
| fixture-06 | Base 查询确实返回并向模型展示 `api.py:old_order` | 随后同样跨快照误用符号；收尾请求省略此前成功观察，只保留最近错误，答案又将 order/plugin 等排名结果列为潜在调用方 |
| fixture-02 | 正确使用 Base 追溯删除的 legacy，列表与源码回读支持 `old_order -> legacy` | 将 `plugin` 中读取 total 的动态表达式联系到 legacy，缺少支持；没有完整解释模块导入失败影响 |

上述为 **AI 辅助源码观察，非独立人工金标**。例如 fixture 中 `order` 调用 total，`plugin` 读取字符串 `"total"`；它们不能作为调用 legacy/Base.price 的证据。删除案例中 api.py 仍导入 legacy，模块导入风险与 plugin 的调用目标是不同关系，不能混写。静态图未解析出调用边也不证明没有调用方。

总记账 **50,738 tokens**，其中三次审查记账 **7,554**，未知用量 0。两次审查接受但没有改答案；Click 的补丁因完整函数摘录超过单条 quote 的 240 字符上限被拒绝，原答案保留。三条答案均未因审查发生变化。本轮任务组合和新生成轨迹与上轮不同，不计算总体质量或成本改善。

只读审计核对了 **36 个阶段引用**的固定 Git 正文、范围与 hash，以及 **7 份返回/实际请求中的邻居绑定**。模型请求累计出现 3 条命名邻居记录（重复出现计次，并非三个独立调用方）。审查结果也按原补丁规则重放，未修改运行库。这些检查证明来源和结构一致，不证明自然语言正确。

## 下一阶段计划

1. **跨版本查询指引**：错误返回提供已有符号的真实快照和可执行的重新查找入口；仍拒绝错配，不自动把 Base 符号猜成 Head 符号，也不额外发送隐式模型请求。
2. **关键观察保留**：在固定预算下保留已验证的调用邻居及其查询方向、版本、artifact 引用，避免后续错误完全挤掉成功关系；最新错误和明确省略仍要保留。先在本轮两条失败状态的复制件上做离线装箱验证。
3. **稳定后扩大验证**：先检查这些失败与删除反例，再做原 30 条完整回归；记录所有失败、用量和语义退化，不能靠精选案例替换全量结果。

本轮完成的是调用关系呈现子阶段，P1 可靠性仍未达标。P2 的独立人工复核、未见 holdout、B0–B4 正式比较均未完成；不将 T00–T07 整体标为完成。

## 复现与证据

本地只读重验：`.venv/bin/python artifacts/agent-call-provenance-2026-10-04/audit.py`。该脚本检查实现 hash、读取已保存的 SQLite/模型请求并核对固定 Git，不发模型请求，不改原始结果。`run.py` 的 started 标记阻止无意重复付费运行。

- [冻结协议](../benchmarks/agent/call-provenance-2026-10-04/protocol.json)
- [运行结果与源码观察](../benchmarks/results/agent-call-provenance-2026-10-04.json)
- [验证与证据索引](../benchmarks/results/agent-call-provenance-validation-2026-10-04.json)

完整运行、失败日志、审计和实际请求轨迹保留在 `artifacts/agent-call-provenance-2026-10-04/` 与结果索引指向的三个独立运行目录。
