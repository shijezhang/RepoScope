# ADR 015：证据约束的调查运行时

2026-09-19，实施中。对应 `reposcope-agent-roadmap.md` 的 T00–T07，不表示正式效果验收已完成。

保留固定快照、有限静态图、确定性影响集合与测试计划、Docker runner 和不可变报告。旧 Controller 作为 `legacy` 对照保存，新运行时通过显式 `agent_backend` 选择。新能力不改变 parser 规则。

工具 schema 和实现抽取到共用模块；模型输出经过参数、作用域和证据验证，不能直接标记测试通过或删除保守回退范围。最终答案单独保存在 `agent_answer`，确定性报告始终可用。

Store 中的 Agent 状态、预算账本、动作意图、授权与报告是业务事实。可选 LangGraph 编排只保存控制状态及业务记录引用；恢复先对账，不能覆盖已确认执行。副作用结果不明确时停止自动重试。单分析仍最多一次双侧测试，T08 另行决策。

预算包含模型请求前预留、实际用量结算、未知用量的保守占用；重启和人工等待不清零。暂停释放 worker，授权绑定快照、计划、环境和预算。原有 `allow_tests` 授权有效时不重复询问。

新运行时仍默认累计 12000 tokens、6 次决策、一次验证。真实 UI 实验记录了旧单次 600 输出 token 在生成带引用答案时 `finish_reason=length`，因此新协议将单次输出上限改为 1200；该预留计入同一累计预算，不提高总额。历史旧 Controller 的 600 配置与失败结果保留。新的工程对照通过独立实验适配器统一每次输出上限，并明确记录，不能把不同配置的历史数字混成同条件收益。

新 JSON 动作的简短叙述可省略，此时使用程序生成的动作名作为显示标签，与原生 tool calling 一致；工具身份、参数和引用校验不放宽。旧 Controller 的必填 summary 协议保持不变。最终回答使用独立 JSON schema，避免外层动作 summary 与内层答案 summary 混淆。

时间预算包含动作耗时与持久化的编排耗时，排除等待授权。正在执行或结果未知的动作保留保守时间预留，因此 UI 显示的是“时长预算占用”。未知只读动作最多重放一次，保留旧预留并同时计入工具次数；验证动作不重放。恢复可以从相同 SHA、环境 hash 且清理完成的 executor 记录重建缺失报告。旧授权过期不阻止读取已经确认的结果，但新执行仍必须检查有效授权。

评测开发任务及旧实现基线见 `benchmarks/agent/`。现有历史 holdout candidates 已被检查与诊断，本轮不冒充未见测试集。正式语义金标需要独立人工复核；自动检查、模型审阅和开发 fixture 只产生工程证据。

参考：[LangGraph 状态图](https://docs.langchain.com/oss/python/langgraph/graph-api)、[持久化](https://docs.langchain.com/oss/python/langgraph/persistence)、[interrupt 重入语义](https://docs.langchain.com/oss/python/langgraph/interrupts)。实际依赖版本及兼容验证在锁文件和阶段记录中保存。
