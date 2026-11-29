# 开发预测语义评审（AI 辅助）

本表由 Codex 对照固定版本源码评审，不是独立人工金标或正式准确率。
supported=核心静态结论有支持；partial=缺少关键调查；incorrect=核心结论错误；no_answer=停止占位。

共 30 条：`{'incorrect': 8, 'partial': 11, 'supported': 9, 'no_answer': 2}`。

| 任务 | 结论 | 发现 |
| --- | --- | --- |
| click-01 | incorrect | 识别 min_open 运算符交换，但摘要/C2 错称与 max_open 对称；比较结果用于拒绝条件，当前等于开放下界被接受、等于关闭下界被拒绝，不能称对称修复。 |
| click-02 | partial | 正确描述拆分改为单元素列表，列出两个确实存在的调用方候选；未读其正文或解释消费方式，明确保留了这一缺口。 |
| click-03 | supported | 固定 diff 仅增加注释；正确区分继承关系和调用关系，限定无代码逻辑变化，并保留未执行和工具解析未知。 |
| httpx-01 | no_answer | 候选 finish 的引用类型不合法，保留原错误候选；随后修正上下文超过剩余预算，只发布停止占位，未形成通过引用校验的任务答案。 |
| httpx-02 | supported | 正确说明 4xx 被移出 error 范围，保留 5xx；用 candidate CALLS 引用识别 Response.is_error，并保留运行时/测试未知。 |
| httpx-03 | supported | diff 仅插入注释；正确限定无可执行逻辑变化，未将未执行测试标为通过，并保留依赖源码文本/行号工具的未知。 |
| fixture-01 | supported | 正确限定非负输入增加一，三个 Head 静态调用方均有关系引用，getattr 保持未解析，未冒充运行验证。 |
| fixture-02 | no_answer | 候选 finish 的引用类型不合法，保留原错误候选；随后修正上下文超过剩余预算，只发布停止占位，未形成通过引用校验的任务答案。 |
| fixture-03 | incorrect | Base old_order 调用关系有效，但将字面 getattr(calc, total) 作为可能指向 renamed 的依据，缺少支持；Head 残留 import/调用也未查清。 |
| fixture-04 | partial | 正确识别动态属性名 total 改 legacy，并用关系引用找到 test_plugin；未读 legacy 包装 total 的源码，未完成实际行为对照。 |
| fixture-05 | incorrect | 常量新增判断正确，但把七个符号搜索命中称为七个 import hits，甚至将 plugin 当导入模块证据；这些是检索排名而非导入关系。 |
| fixture-06 | partial | 参数加一和 Base old_order 调用关系有支持；没有实际查询 Base.price 调用方，其未找到表述不能作为已查无结果，继承调用和负数边界仍未闭环。 |
| click-agent-history-01 | partial | 正确识别 HelpOption 缓存和对象比较意图，但未追到 invocation_order.index 的身份匹配机制，测试与具体 eagerness 场景仍列未知，因果解释未闭环。 |
| click-agent-history-02 | supported | 正确解释 echo 向既有 auto_wrap_for_ansi 传入 resolved color、wrapper 传给 strip，并区分新增测试断言与执行结果；实际 Windows 行为保持未验证。 |
| click-agent-history-03 | supported | 正确识别 default_value 为空串时设为两个引号以通过后续非空检查；明确新测试只是源码断言、未执行。 |
| click-agent-history-04 | partial | 第四位置参数 count 改 flags 的判断正确；但将问题主要归因于替换次数上限，没有清楚解释 Base 的 Unicode word 与 Head 的 ASCII word 语义差异，only ASCII non-word 表述也不精确，解释不完整。 |
| click-agent-history-05 | partial | 识别 cls keyword-only 和新增 typing 测试，但遗漏移除默认值使 cls 必需、从而避免无 cls 调用误选泛型 overload 的核心原因。 |
| click-agent-history-06 | partial | 只覆盖 command 的 cls keyword-only 与类型测试新增，遗漏 required cls、各 option/argument/辅助装饰器的 Callable[[FC],FC] 改写和类型链路，核心范围未答全。 |
| click-agent-history-07 | partial | 正确说明 loadautofunc 直接调用、其他场景 compdef 注册；但在测试正文未充分查看时断言当前套件未覆盖 fpath，测试覆盖结论依据不足。 |
| click-agent-history-08 | supported | 正确指出新增 return cls、TypeVar 绑定及输入/输出类型保持，明确区分静态源码推导与未执行测试。 |
| click-agent-history-09 | partial | docstring 的 type 改 path_type 描述正确，但又把未读正文的符号元数据说成实际签名的依据，且未知项自问是否确有该参数；源码确认尚未完成。 |
| httpx-agent-history-01 | incorrect | Mapping/dict 复制改动识别正确，但把 Mapping 说成不可变类型、泛称外部变化无法再影响对象；真实 dict 仍可写且只是浅复制，嵌套别名并未隔离。 |
| httpx-agent-history-02 | incorrect | 正确识别新增 proxy_ssl_context 且保留 ssl_context，但误称参数加在 AsyncHTTPTransport 构造调用；真实接收者是其 __init__ 内的 httpcore.AsyncHTTPProxy，调用对象被混淆。 |
| httpx-agent-history-03 | incorrect | 新增 helper、仅缺 timeout 时写入和同步/异步 send 插入点正确；摘要却保证 auth 内新建 Request 继承 timeout，实际 auth_flow 新请求直接进入 redirect handling，不再次经过此 helper。 |
| httpx-agent-history-04 | supported | 正确区分同步/异步的 truthy app 弃用警告，以及仅异步去掉 app is None 的代理条件；未声称测试已执行。 |
| httpx-agent-history-05 | incorrect | 把 Base 无 qop 分支说成遗漏 HA1；源码本来已含 HA1，旧最终拼接又添加一次才是重复来源。没有正确完成分支与最终消费方对照。 |
| httpx-agent-history-06 | partial | 保留合法 %xx 与原始 URL query 放宽斜杠的解释正确，但遗漏 urlencode 改用 percent_encoded、params 路径仍编码斜杠的差异，不能推广到所有 query 构造。 |
| httpx-agent-history-07 | partial | 新增 scheme 判断、直接保留键和值 None、测试断言描述正确；但旧键举例遗漏实际 all://* 前缀中的星号，前后具体键转换不精确。 |
| httpx-agent-history-08 | incorrect | 错误声称 Head 的 TextChunker.decode 没改逻辑、只加 pragma/注释；实际首个 hunk 加了空串过滤，是修复的核心。 |
| httpx-agent-history-09 | supported | 正确说明点从任意字符改为字面分隔符，并描述稀有主机名新增测试断言；没有冒充测试执行，完整解析链路仍明确未验证。 |
