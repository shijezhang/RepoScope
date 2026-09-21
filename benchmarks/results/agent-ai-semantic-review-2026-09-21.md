# 开发预测语义评审（AI 辅助）

本表由 Codex 对照固定版本源码评审，不是独立人工金标或正式准确率。
supported=核心静态结论有支持；partial=缺少关键调查；incorrect=核心结论错误；no_answer=停止占位。

共 30 条：`{'no_answer': 18, 'partial': 7, 'incorrect': 2, 'supported': 3}`。

| 任务 | 结论 | 发现 |
| --- | --- | --- |
| click-01 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（invalid_tool），未提交任务语义结论。 |
| click-02 | partial | 正确解释切分变为单元素列表，但未定位源码中 Parameter/Option.value_from_envvar 的直接调用。 / 把 repo map 中的 OptionParser._get_value_from_state 当作潜在调用方，只有名称排序证据；虽标 unknown，仍不能当成已支持的调用关系。 |
| click-03 | incorrect | 摘要把补丁定位为 IntRange._clamp 修改，实际只在 ParamType 类首增加注释。 / C1 对未变化方法的局部比较可以成立，却不能支持摘要的变更定位；遗漏真正补丁。 |
| httpx-01 | supported | 准确指出 200 被排除，并给出 Response.is_success 及经其判断的 raise_for_status；引用原文存在这些关系。 / 未宣称实际运行通过或失败；更完整的下游表现仍可继续调查。 |
| httpx-02 | supported | 准确解释 4xx 退出 is_error 范围并定位 Response.is_error，未误推 raise_for_status 的错误行为。 / 部分 unknown 重复了已可由源码回答的问题，但不构成核心结论错误。 |
| httpx-03 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（budget_exceeded），未提交任务语义结论。 |
| fixture-01 | supported | 说明非负输入 +1 并定位 order/legacy/Base.price；保留 getattr/super 的静态不确定性。 / 没有把源码推断写成测试失败记录。 |
| fixture-02 | partial | 给出 Base 的 total 及调用方，但未识别 legacy 删除，未检查 api.py 保留的导入。 / 承认证据仅 Base，避免伪造 Head；仍未完成删除影响调查。 |
| fixture-03 | partial | 正确识别 legacy→renamed，但把可读的旧导入/old_order 实际源码留作未知，未解释模块导入层面的风险。 / 关于 total 不变的结论与 unknown 重复，回答收尾缺少去重。 |
| fixture-04 | partial | 准确识别动态目标 total→legacy 及 test_plugin 调用，未制造确定动态边。 / 未读取 legacy 委托 total 的源码，无法回答当前 fixture 上两者的行为关系。 |
| fixture-05 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（invalid_tool），未提交任务语义结论。 |
| fixture-06 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（invalid_tool），未提交任务语义结论。 |
| click-agent-history-01 | incorrect | 把对象缓存修复说成新增 is_eager；没有查看 HelpOption 默认值就声称 Base 不 eager。 / 并非帮助选项永远优先于其他 eager 项，同为 eager 时仍按调用顺序。 / 所引 Head 是 get_help_option_names，不能证明 get_help_option 的缓存逻辑。 |
| click-agent-history-02 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（invalid_tool），未提交任务语义结论。 |
| click-agent-history-03 | partial | 准确说明新增测试期望，但主要实现分支未读取，只能说意图；缺少为何空串此前被省略的解释。 / 明确未执行测试，未把测试源码断言当成实际通过。 |
| click-agent-history-04 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（invalid_tool），未提交任务语义结论。 |
| click-agent-history-05 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（invalid_tool），未提交任务语义结论。 |
| click-agent-history-06 | partial | 看到类型测试与旧 overload，但没解释 keyword-only cls 和 Callable[[FC],FC] 两类实际注解变化。 / 保留未执行限制；没有伪称类型检查通过。 |
| click-agent-history-07 | partial | 未读取 _SOURCE_ZSH 的实际字符串补丁，无法解释 fpath/loadautofunc 行为。 / C1 的双侧结构相同结论仅引用 Head，证据不足；相同模板变量名也不证明模板内容相同。 |
| click-agent-history-08 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（invalid_tool），未提交任务语义结论。 |
| click-agent-history-09 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（budget_exceeded），未提交任务语义结论。 |
| httpx-agent-history-01 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（budget_exceeded），未提交任务语义结论。 |
| httpx-agent-history-02 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（budget_exceeded），未提交任务语义结论。 |
| httpx-agent-history-03 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（invalid_tool），未提交任务语义结论。 |
| httpx-agent-history-04 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（invalid_tool），未提交任务语义结论。 |
| httpx-agent-history-05 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（budget_exceeded），未提交任务语义结论。 |
| httpx-agent-history-06 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（budget_exceeded），未提交任务语义结论。 |
| httpx-agent-history-07 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（budget_exceeded），未提交任务语义结论。 |
| httpx-agent-history-08 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（invalid_tool），未提交任务语义结论。 |
| httpx-agent-history-09 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（invalid_tool），未提交任务语义结论。 |
