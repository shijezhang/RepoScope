# 开发预测语义评审（AI 辅助）

本表由 Codex 对照固定版本源码评审，不是独立人工金标或正式准确率。
supported=核心静态结论有支持；partial=缺少关键调查；incorrect=核心结论错误；no_answer=停止占位。

共 30 条：`{'partial': 14, 'supported': 14, 'no_answer': 1, 'incorrect': 1}`。

| 任务 | 结论 | 发现 |
| --- | --- | --- |
| click-01 | partial | 识别 min_open=True 比较从 <= 变 <；缺少闭区间下界等号行为与 IntRange/FloatRange 消费方，未执行说明成立。 |
| click-02 | supported | 正确说明拆分改为单元素列表，实际读取 Parameter.value_from_envvar 在 nargs!=1 时消费并返回结果；未宣称测试通过。 |
| click-03 | partial | 纯注释无执行逻辑变化的核心方向正确，但摘要混称类 docstring 增加内容，并笼统称所列子类继承该 docstring；实际改动在字符串外。 |
| httpx-01 | supported | 正确定位仅 200 被排除及 Response.is_success 候选调用，保留静态关系和未执行边界。 |
| httpx-02 | supported | 正确解释 4xx 被排除、5xx 保留及 Response.is_error 委托；未外推 raise_for_status 或测试结果。 |
| httpx-03 | partial | 识别纯注释改动，但把符号检索只有定义表述成未找到调用方；限制文字承认未做调用点调查，核心调查不完整。 |
| fixture-01 | supported | 说明非负 +1、负数不变，识别 order/legacy/Base.price 三个静态调用方，保留 getattr 动态目标和未执行边界。 |
| fixture-02 | partial | 删除及 Base old_order 调用识别正确；漏掉 api.py 未更新的 from calc import legacy，影响可早于调用发生于模块导入。 |
| fixture-03 | partial | 正确描述 legacy 重命名及旧调用方，但未调查残留 import 导致的模块导入风险。 |
| fixture-04 | supported | 正确描述 getattr 目标 total→legacy，找到 test_plugin 消费方；对未读 legacy→total 正文明确保留缺证，未断言等价或测试通过。 |
| fixture-05 | partial | 新增模块属性及函数体不变有支持，但以不完整检索断言没有任何引用且不改变行为，未区分新增可观察模块 API 与外部消费者。 |
| fixture-06 | no_answer | 候选回答包含无效静态关系引用，被校验拒绝；最终为停止占位，不能算已回答。 |
| click-agent-history-01 | partial | 正确识别帮助选项缓存和对象匹配排序因果；漏查初始化，把测试概括为 help 总先于其他回调，未说明同为 eager 时仍按调用顺序。 |
| click-agent-history-02 | supported | 识别 Windows echo 向 ANSI 包装传递 color 及新 stream 测试，未宣称 Windows 执行通过；C1 without arguments 应精确为未传 color，原调用仍传 file。 |
| click-agent-history-03 | supported | 正确说明空串改成带引号显示而不被 truthiness 省略，并准确引用新增测试仅为源码。 |
| click-agent-history-04 | supported | 正确区分 re.sub 第四位置参数 count 与 flags 关键字，说明 ASCII 语义意图并保留未执行。 |
| click-agent-history-05 | partial | 识别 group 重载 keyword-only 和新增类型测试，但漏掉 cls 从默认省略变为必填这一关键匹配约束。 |
| click-agent-history-06 | partial | 识别 command keyword-only 与类型测试，但漏查 _Decorator 别名删除及多个装饰器返回标注变化，已明确全文未覆盖。 |
| click-agent-history-07 | supported | 准确描述 loadautofunc 直接调用并转发参数、其他情况保留 compdef；复核失败保留原答案，语义判断来自源码阅读。 |
| click-agent-history-08 | partial | 正确解释 return cls、保留注册副作用和装饰器用途；未读新增 TypeVar 的绑定及保持子类类型这一类型修复。 |
| click-agent-history-09 | supported | 准确识别 versionchanged 示例 type→path_type，未误称新增参数或执行逻辑；__doc__ 文本仍有可观察变化。 |
| httpx-agent-history-01 | supported | 识别 Mapping 注解及 Request/Response 两个 dict 拷贝，不再误称纯类型修改；拷贝为浅拷贝，嵌套值共享未展开。 |
| httpx-agent-history-02 | partial | 识别 AsyncHTTPProxy 新增独立代理上下文，但摘要把旧 httpcore 回退行为当成事实；未读依赖实现，无法证明旧版采用目标站点上下文。 |
| httpx-agent-history-03 | partial | 正确说明缺 timeout 才填入且同步 send 调用，但漏查异步调用；把动机猜作内部重定向/auth 新建请求，实际新增测试为外部构造 Request 直接 send。 |
| httpx-agent-history-04 | supported | 两类客户端弃用提示和仅 AsyncClient 去掉 app is None 均识别，未误称移除参数；保留尚未执行和快捷 transport 路径未读。 |
| httpx-agent-history-05 | incorrect | C1 正确认出旧无 qop 分支重复 HA1，但摘要又称旧 digest_data 缺少 HA1，自相矛盾；C3 把原本已有的 nc/cnonce 条件写成新增行为。 |
| httpx-agent-history-06 | partial | 正确解释 quote 保留既有 %xx 与 urlencode 切换，但漏查 URL query 的 / 安全字符变化以及非法百分号边界。 |
| httpx-agent-history-07 | supported | 正确解释 :// 条目直接成为 mounts 键且值 None，不外推禁用所有代理；未执行说明成立。 |
| httpx-agent-history-08 | partial | 只解释 pragma 与 LineDecoder 注释，没有回答 TextChunker.decode 空串由 [空串] 变 [] 的关键修复；确认类方法上下文排序遗漏是工程原因。 |
| httpx-agent-history-09 | supported | 正确解释转义点号限定字面点及异常主机测试，未声称测试执行通过；对证据展示的自我描述不够精确，但核心修复有源码支持。 |
