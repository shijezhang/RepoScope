# 有界回读与引用修正阶段报告

2026-09-22。本阶段完成 [下一阶段计划](agent-reliability-next-plan-2026-09-22.md) 中 P0 的实现与验证：原预算内处理放不下的大型回读，并保留错误候选答案供一次引用修正。定向八条都形成了回答，但仍有三条核心解释错误、一条调查不完整。P1 语义核查与 P2 正式质量验收尚未完成。

## 实现与边界

- 大型 `read_result` / `read_evidence` 的嵌套源码和 Base/Head 配对窗口可按完整源码单元省略正文，保留 snapshot、范围、hash 与引用身份，并明确标为未读。如果元数据仍过大，保留工具执行状态和 artifact 指针。原完整 artifact 不变，不切断代码，也不把指针当作已经读过的事实。
- 引用类型错误时保存未通过校验的结构化候选答案和最多八条类型提示。只有当前任务已经登记了同一规范 ID 的正确类型别名，才提供对应提示；否则不猜 ID。候选草稿以字符串保存，避免把已有别名再次编码。仍只允许一次修正，并通过原有引用、范围与 hash 校验后才能发布。
- 修正请求减少重复的仓库目录和调查历史，为候选答案保留空间。原始失败动作保留；响应未知不会因此自动重试。原 parser v5、固定分析、图关系、Docker 执行器、schema 和预算不变，prompt 升级为 `investigation-v9-bounded-artifact-repair`。

## 验证结果

后端完整回归 **221 passed**；针对性测试 **54 passed**；ruff check 与 format 通过（101 个文件）。一条既有 Starlette/AnyIO 弃用警告。前端未修改，本轮未重跑前端。新增测试覆盖配对/嵌套正文省略、超大非源码回读、严格类型提示、一次修正成功及再次错误后终止。

离线回放使用 `bbdb740` 的旧装箱实现和候选实现，分别读取复制的历史数据库，在同一剩余预算下装入最终请求；不调用模型，也不迁移或恢复旧运行：

| 历史任务 | 剩余 tokens | 旧实现 | 候选实现 |
| --- | ---: | --- | --- |
| httpx-03 | 12,423 | 拒绝装入 | 装入上界 10,776，明确未读指针 |
| click-agent-history-08 | 12,878 | 拒绝装入 | 装入上界 11,313，省略双侧正文 |
| httpx-agent-history-05 | 16,617 | 拒绝装入 | 装入上界 11,167，省略双侧正文 |
| click-agent-history-07 | 9,449 | 拒绝装入 | 仍拒绝；历史记录没有保存错误候选答案，无法回放新修正流程 |

前三条只证明同预算下可装入，不能据此声称模型成功。第四条没有伪造旧草稿补做成功记录。

## 八条真实模型复验

冻结候选后，选取四条历史预算失败和四条历史语义错误进行单次新运行。每任务仍为 24k tokens、8 次决策和 1,200 输出预算；两批各四条，保留全部结果。逐项核对 Base/Head、parser、检索、模型、服务地址、请求选项、tokenizer、预算、功能开关和 schema 一致。所有任务只读调查源码，没有执行目标仓库测试。

| 任务 | 上轮完整回归中的裁决 | 本轮 AI 辅助裁决 |
| --- | --- | --- |
| click-01 | incorrect | incorrect：将拒绝条件误读为接受条件 |
| httpx-03 | no_answer | supported：注释变更与未执行边界清楚 |
| click-agent-history-02 | incorrect | supported：颜色参数传递解释有支持 |
| click-agent-history-04 | incorrect | supported：区分 `re.sub` 的 count 与 flags |
| click-agent-history-07 | no_answer | supported：Zsh 分支解释有支持 |
| click-agent-history-08 | no_answer | partial：未确认新增 return 与装饰器行为 |
| httpx-agent-history-02 | incorrect | incorrect：仍把新增参数说成替换原参数 |
| httpx-agent-history-05 | no_answer | incorrect：漏读 Base 无 qop 分支重复加入 HA1 |

合计 **4 supported、1 partial、3 incorrect、0 no_answer**。八条均 `model_finished`，但不等于八条语义成功。历史对应八条是 4 incorrect、4 no_answer，属于按失败选择的开发子集，不能推出总体准确率或因果收益。原 30 条完整回归仍为 **10 supported、11 partial、4 incorrect、5 no_answer**；没有将本轮结果拼接替换进去。

33 个实际模型请求的 wire artifact 已逐个校验：1 个请求使用嵌套源码省略，3 个请求保留未读指针；Zsh 任务实际发生 `invalid_reference_type`，因将 artifact `A1` 放入 `evidence_ids` 而失败，下一次请求携带错误草稿和类型提示，经一次修正后通过原校验并形成答案。没有直接接受错误草稿，也没有放宽前缀要求。

本轮答案中的 **27 个任务内去重引用**全部匹配固定 SHA 的 Git 原文、行范围、内容 hash 和引用 ID。这是来源一致性检查，三条错误答案同样能持有合法引用。

记账 tokens 为 **118,837**，历史对应任务为 **102,779**；本轮未知用量为 0。形成更多回答也增加了用量，不宣称成本下降。单次抽样、供应商模型别名和并行运行均限制比较，不作墙钟速度声明。

## 下一步及交付证据

P1 优先解决三类已复现的语义错误：条件分支的接受/拒绝方向、Base/Head 的新增与替换关系、跨分支表达式组成。建立逐项事实对照与缺证据标记，同时检查摘要和 claim；不能仅把错误内容改成 `unknown` 就视为质量提升。实现后按固定预算进行原 30 条成对完整回归。P2 再冻结方案、建立排除调试任务及同源变体的未见任务集，完成人工复核与 B0–B4。

- [冻结协议](../benchmarks/agent/reliability-2026-09-22/protocol.json)
- [逐题 AI 裁决](../benchmarks/results/agent-reliability-review-2026-09-22.md)及 [显式裁决输入](../benchmarks/agent/reliability-2026-09-22/answer-notes.json)
- [验证与证据 hash 清单](../benchmarks/results/agent-reliability-validation-2026-09-22.json)

本地原始证据保留在 `artifacts/agent-reliability-2026-09-22/`：完整测试日志、离线回放结果及复制状态、合并模型报告、条件对照、引用核对和实际请求核对；两份原始模型批次由合并报告的 `source_shards` 索引。`audit.py` 可重新核对来源绑定和请求记录，不发送外部请求。

本轮仍由同一助手参与实现与源码评审，**不是独立人工金标**，正式质量指标保持空值。不宣称 T00–T07 全部验收完成。
