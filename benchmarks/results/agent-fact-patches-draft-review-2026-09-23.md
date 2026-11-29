# 开发预测语义评审（AI 辅助）

本表由 Codex 对照固定版本源码评审，不是独立人工金标或正式准确率。
supported=核心静态结论有支持；partial=缺少关键调查；incorrect=核心结论错误；no_answer=停止占位。

共 30 条：`{'partial': 9, 'incorrect': 7, 'no_answer': 4, 'supported': 10}`。

| 任务 | 结论 | 发现 |
| --- | --- | --- |
| click-01 | partial | 正确识别 min_open 下操作符变更，但没有说明等于下界时拒绝/接受方向及 closed 分支变化；审查未完成目标覆盖而保留原答案。 |
| click-02 | incorrect | 拆分改为单元素列表正确，但将 CONTAINS 的属主 ParamType 说成已解析的调用方；结构包含关系不是调用关系。 |
| click-03 | no_answer | 初始调查遇到 model_response_unknown，保留停止占位和未知用量，不重跑替换。 |
| httpx-01 | supported | 正确说明 200 被排除及 Response.is_success 委托，区分实际已见调用方和其余未知；未宣称执行测试。 |
| httpx-02 | supported | 正确说明仅 4xx 被排除、5xx 保留，并识别 Base 的 Response.is_error 候选及未执行边界。 |
| httpx-03 | partial | 注释不改逻辑正确，但从有限标识符检索推断无直接调用者，未建立真实导入/引用范围。 |
| fixture-01 | supported | 正确说明非负输入增加一、order/legacy 调用和 getattr 动态边界；新审查保留该答案，未伪造执行结论。 |
| fixture-02 | partial | 识别 legacy 删除及 Base 的 import/call，但未确认 Head 残留导入，且混淆导入期与调用期异常，影响说明未闭环。 |
| fixture-03 | partial | 识别重命名和 Base 残留调用风险，未确认 Head api.py/test_calc.py 未更新；新审查漏目标被拒绝。 |
| fixture-04 | partial | 识别 getattr 目标变化和测试调用，仍未解释 legacy 包装 total 的行为对照。 |
| fixture-05 | no_answer | 调查阶段 budget_exceeded，没有形成候选，原停止占位保留。 |
| fixture-06 | incorrect | 正确识别入参增加一及 clamping 阈值移动，但误称 api.order 调用 legacy；实际 order 直接调用 total。 |
| click-agent-history-01 | supported | 识别 HelpOption 缓存与 invocation_order.index(item) 的对象匹配因果，测试仅描述新增而未称通过；新审查未采纳改写。 |
| click-agent-history-02 | no_answer | 初始调查遇到 model_response_unknown，未产生实质候选，也未进入新审查；原失败计入本轮。 |
| click-agent-history-03 | supported | 正确解释空串显示分支和新测试断言，清楚区分测试源码与执行结果。 |
| click-agent-history-04 | incorrect | 将 re.ASCII 说成第三位置参数并对应 count，实际第四才是 count、第三是 string；新协议未纠正。 |
| click-agent-history-05 | partial | 识别 cls keyword-only，但漏掉移除默认值后 cls 必需及无 cls 时避免泛型误匹配的机制。 |
| click-agent-history-06 | partial | 只说明 cls keyword-only 和别名删除，未覆盖多个装饰器的 Callable[[FC],FC] 返回类型与必需 cls 变化。 |
| click-agent-history-07 | supported | 正确说明 loadautofunc 分支直接调用、其余 compdef 注册，并保留真实 Zsh 执行未知。 |
| click-agent-history-08 | supported | 明确新增 return cls、TypeVar 绑定与子类返回类型保持，未声称类型测试或运行测试已通过。 |
| click-agent-history-09 | supported | 正确限定为 Path 文档参数名示例修正，没有声称实现或签名发生改变；实际参数正文的核查仍列为未知。 |
| httpx-agent-history-01 | partial | 识别 Mapping 注解与 Request/Response 的 dict 复制，但未解释外层别名解除、嵌套仍共享的边界；修订因漏审目标被拒绝。 |
| httpx-agent-history-02 | incorrect | 摘要称替换 ssl_context，C1 又称新增并保留，核心版本关系矛盾；补丁未完整审查所有目标而拒绝，原错误保留。 |
| httpx-agent-history-03 | incorrect | 新增方法及同步 send 调用正确，但误把主要触发说成重定向中创建 Request，异步调用亦未查明；修订没有被采纳。 |
| httpx-agent-history-04 | supported | 正确区分同步/异步弃用警告和仅异步移除 app is None 的代理条件，没有声称删除 app 或测试通过。 |
| httpx-agent-history-05 | incorrect | 误称旧两条分支都未在 digest_data 放入 HA1；Base 的无 qop 分支已包含 HA1，核心重复 HA1 原因被漏读。 |
| httpx-agent-history-06 | partial | 说明新 quote 保留 %xx 和 query safe 放宽，未解释 urlencode/params 仍编码斜杠的差异。 |
| httpx-agent-history-07 | supported | 正确说明带 scheme 的 NO_PROXY 直接作为 mounts 键、值 None，未声称真实代理测试通过。 |
| httpx-agent-history-08 | incorrect | 只看到 pragma/注释就称实际行为未变，漏掉 TextChunker.decode 的空串过滤实际修改；未知测试不消除该错误断言。 |
| httpx-agent-history-09 | no_answer | 首条初始模型请求 ReadTimeout，保留未知用量与停止占位；未重发该任务，也未进入新审查协议。 |
