# 开发预测语义评审（AI 辅助）

本表由 Codex 对照固定版本源码评审，不是独立人工金标或正式准确率。
supported=核心静态结论有支持；partial=缺少关键调查；incorrect=核心结论错误；no_answer=停止占位。

共 30 条：`{'partial': 14, 'supported': 15, 'incorrect': 1}`。

| 任务 | 结论 | 发现 |
| --- | --- | --- |
| click-01 | partial | 识别开/闭最小值比较运算符互换，并正确限制静态调用观察；未解释等号接受/拒绝结果，也未完成 convert 的调用方调查。 |
| click-02 | partial | 拆分改为单元素列表解释正确，明确 repo_map 不是调用证据；未找到和读取 Parameter/Option.value_from_envvar 的真实消费点。 |
| click-03 | supported | 正确指出在 docstring 前新增注释且无可执行逻辑改变，未把继承候选当运行回归；工具/文档解析影响保留未知。 |
| httpx-01 | supported | 正确指出仅 200 被排除，读取并引用 Response.is_success 委托，保留候选关系和未运行测试的边界。 |
| httpx-02 | partial | 4xx 排除、5xx 保留正确，但未读取 Response.is_error 调用方，仅把它保留为假设；符号搜索不能完成调用调查。 |
| httpx-03 | partial | 纯注释判断正确，但仅做截断符号搜索并未追踪消费者；已承认该来源不等于调用点，问题调查尚不完整。 |
| fixture-01 | partial | 非负 +1、三个直接调用方与 getattr 动态边界正确；却将负数行为仍列未知，未完成 unchanged total 分支的必要说明。 |
| fixture-02 | partial | 删除与 Base old_order 调用正确；仍漏查残留 import，未识别正常导入 api 即可能失败的模块级影响。 |
| fixture-03 | partial | 重命名及旧调用方正确，但未核对 Head 的残留 import/old_order；未完成兼容性风险调查。 |
| fixture-04 | supported | 识别动态字符串目标 total→legacy 及 test_plugin，明确未读委托正文和未运行；没有把动态调用建成确定边或断言无条件等价。 |
| fixture-05 | supported | 识别新增模块属性、所给片段未见读取者，明确外部/省略源码未知；模块图空查询不能证明无常量消费者，答案保留该限制。 |
| fixture-06 | incorrect | 识别 legacy/Base.price 调用参数 +1 与 old_order，但摘要/C2 错称所有输入返回值均改变；total 对足够小的负数前后仍返回0。有效关系引用和复核完成没有消除此语义错误。 |
| click-agent-history-01 | partial | 帮助选项缓存和对象匹配动机正确；未读初始化、排序实现与测试，未解释 eager/同为 eager 的顺序边界。 |
| click-agent-history-02 | supported | 正确识别 Windows echo 传递 color、包装中的 strip 计算与新 StringIO 测试；未宣称 Windows 实测通过。 |
| click-agent-history-03 | supported | 空串默认显示为带引号文本、后续 truthiness 和新增测试解释有支持；测试定义与执行结果区分明确。 |
| click-agent-history-04 | supported | 准确区分 re.sub 第四位置 count 和 flags=re.ASCII，并解释非 ASCII 字符处理风险；未声称已执行目标测试。 |
| click-agent-history-05 | partial | 识别 cls keyword-only，但漏掉默认值移除使无 cls 调用不再匹配该重载；把无 cls 类型测试视为未验证改动，未解释其回归意义。 |
| click-agent-history-06 | partial | command 重载与新增类型测试描述正确，但漏掉 _Decorator 删除及多项返回类型重写；未声称类型检查实际通过。 |
| click-agent-history-07 | supported | 正确解释 loadautofunc 直接调用并转发参数、其他路径保留 compdef；原答案在复核失败后保留，语义标签来自单独源码评审。 |
| click-agent-history-08 | partial | return cls、注册副作用和装饰器用法正确；未读取 ShellCompleteType 的 TypeVar 定义与保留子类类型契约。 |
| click-agent-history-09 | supported | 准确识别 docstring 示例 type→path_type，没有编造新增参数或转换逻辑；__doc__ 文本本身可观察变化仍需限定。 |
| httpx-agent-history-01 | partial | 两个构造器转新 dict 的说明正确，但没读 _types.py 中 MutableMapping→Mapping 的关键注解变化；明确其缺证，不能算完整回答标题问题。 |
| httpx-agent-history-02 | supported | 明确 AsyncHTTPTransport/AsyncHTTPProxy 传入独立代理 SSL 上下文，并核对 Proxy.ssl_context；不再把未读的旧依赖回退行为当确定事实。 |
| httpx-agent-history-03 | partial | 缺 timeout 才填入及同步 send 调用正确；漏掉 AsyncClient.send，并误猜内部创建 Request 的动机，实际新增测试为外部构造 Request 后直接 send。 |
| httpx-agent-history-04 | supported | 两个客户端弃用提示、只修改异步环境代理条件及 app 不再抑制代理均正确；未声称 app 参数已删除或测试已通过。 |
| httpx-agent-history-05 | supported | 准确展开旧无 qop 输入重复 HA1 与新 join，说明有 qop 的 HA1 从外层移入列表；两分支最终输入可对照，未编造测试通过。 |
| httpx-agent-history-06 | partial | 正确说明 quote 分段保留 %xx 与 urlencode 切换，但遗漏 query 中 / 安全字符变化和非法百分号边界。 |
| httpx-agent-history-07 | supported | 准确说明 :// 条目直接成为 mounts 键而非 all://* 前缀，CHANGELOG 只作说明而非测试证据。 |
| httpx-agent-history-08 | supported | 已读到 TextChunker.decode 的实际修复：chunk_size=None 且空内容时 [空串]→[]，并说明 iter_text 消费路径；正确区分 pragma 与运行逻辑，保留未执行与未读其他场景。 |
| httpx-agent-history-09 | supported | 准确列出正则通配点改为字面点，以及 023b76x43144 回归测试意图；未将静态源码推断或新增测试声明为已执行结果。 |
