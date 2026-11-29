# 开发预测语义评审（AI 辅助）

本表由 Codex 对照固定版本源码评审，不是独立人工金标或正式准确率。
supported=核心静态结论有支持；partial=缺少关键调查；incorrect=核心结论错误；no_answer=停止占位。

共 30 条：`{'incorrect': 5, 'partial': 13, 'supported': 11, 'no_answer': 1}`。

| 任务 | 结论 | 发现 |
| --- | --- | --- |
| click-01 | incorrect | 收尾审查仍保留版本方向错误，引用有效没有修正核心结论。 |
| click-02 | partial | 审查保留实现解释，也保留调用方和空串行为缺口，没有形成完整影响结论。 |
| click-03 | supported | 识别类前新增注释且 docstring/逻辑未变，保留源码工具影响和未执行边界。 |
| httpx-01 | partial | HTTP 200 排除及 Response.is_success 委托关系正确，但 C3 把检索候选数量说成引用次数；候选命中不是静态调用引用计数。 |
| httpx-02 | supported | 正确说明仅 4xx 从 True 变 False、5xx 保留，并识别 Base 的 Response.is_error 候选，Head 未查全和未执行均明示。 |
| httpx-03 | partial | 注释未改变逻辑的核心解释正确，但把一次有限检索未命中说成文件未被其他模块导入；_models.py 实际使用 codes，影响调查结论有缺口。 |
| fixture-01 | supported | 正确说明 total 仅非负分支增加一，识别 order/legacy 直接调用方并保留 getattr 动态关系及未执行边界；未宣称调用集穷尽。 |
| fixture-02 | incorrect | 审查在 limitations 承认 getattr 目标为 total，但没有修正错误 claim，且仍漏掉导入阶段失败。 |
| fixture-03 | partial | 识别重命名及 Base 的遗留 import/call，但未查 Head api.py，未确认残留导入导致的实际静态故障范围。 |
| fixture-04 | partial | 识别 getattr 目标从 total 改为 legacy 和测试调用方，但未读 legacy 对 total 的包装，核心普通输入行为对照仍未知。 |
| fixture-05 | supported | 保留新增属性与未见读取逻辑的核心结论，没有把属性新增误说成完全无可观察变化。 |
| fixture-06 | incorrect | 审查未纠正 order/plugin 的错误影响候选，也没有补足 old_order 和继承路径。 |
| click-agent-history-01 | partial | 审查追加初始化缺口，未查清实际排序依赖；不能把缓存说明等同于完整故障机制解释。 |
| click-agent-history-02 | incorrect | 参数传递及测试变化正确，但摘要声称旧行为留下 ANSI 而新传 color=False 才 strip；旧包装器也会按流条件决定 strip，未读 Base 不能断言该因果。 |
| click-agent-history-03 | supported | 正确解释新增空串分支与后续 truthiness 过滤，区分测试源码和实际执行结果。 |
| click-agent-history-04 | supported | 准确区分 re.sub 第四位置参数 count 与 flags 关键字；未声称 flags 强制 keyword-only，并保留未执行边界。 |
| click-agent-history-05 | partial | 识别 overload 中 cls 变为必需关键字，未解释无 cls 时 GrpType 误匹配及为何应推断 Group，类型修复机制未闭环。 |
| click-agent-history-06 | no_answer | 模型返回错误后保留停止占位，没有形成实质答案，也没有进入收尾审查；不做选择性重跑。 |
| click-agent-history-07 | supported | 正确解释 loadautofunc 下直接调用、其他情况 compdef 注册，明确未做真实 Zsh 验证。 |
| click-agent-history-08 | partial | 审查确认 now explicitly returns cls，纠正隐式返回错误；仍未解释 TypeVar 子类保持和装饰器用途，核心影响调查尚不完整。 |
| click-agent-history-09 | partial | 审查因引用未提供正文的证据而被拒绝，原答案的参数来源缺口保留。 |
| httpx-agent-history-01 | partial | 审查未被采纳，保留 dict 转换说明及浅拷贝语义缺口。 |
| httpx-agent-history-02 | supported | 审查纠正摘要的替换说法，与 C1 的新增 proxy_ssl_context 且保留 ssl_context 一致；下游 TLS 实际行为保留未知。 |
| httpx-agent-history-03 | incorrect | 新增方法、已有 timeout 不覆盖及双侧 send 调用正确，但摘要把触发对象说成 send 内因重定向/认证新建的 Request；补丁直接覆盖传入 send 的 Request，未建立所述具体因果。 |
| httpx-agent-history-04 | supported | 同时识别同步/异步 deprecation warning 和仅异步移除 app is None 的代理条件变化；没有声称参数已删除或测试通过。 |
| httpx-agent-history-05 | partial | 已正确识别无 qop 时重复 HA1 和外层 hash 调整，但未说明有 qop 分支同时将 HA1 移入 digest_data、最终有效组成保持不变。 |
| httpx-agent-history-06 | partial | 正确说明新 quote 保留已有 %xx 和 query safe 增加斜杠，未说明 urlencode 改用 percent_encoded 及 params 斜杠仍编码的区别。 |
| httpx-agent-history-07 | supported | 正确识别 NO_PROXY 含协议时原值作为 mounts 键、值为 None；新增测试被明确当作源码断言，未称执行通过。 |
| httpx-agent-history-08 | partial | 仍只确认 pragma 与注释变化，没有读到 TextChunker.decode 的空串过滤核心改动；没有将这两处误报为修复，但问题未答全。 |
| httpx-agent-history-09 | supported | 正确解释 IPv4 匹配从任意分隔字符改为字面点，结合新增主机名测试而不声称已执行。 |
