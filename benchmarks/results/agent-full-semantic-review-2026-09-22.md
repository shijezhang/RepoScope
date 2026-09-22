# 开发预测语义评审（AI 辅助）

本表由 Codex 对照固定版本源码评审，不是独立人工金标或正式准确率。
supported=核心静态结论有支持；partial=缺少关键调查；incorrect=核心结论错误；no_answer=停止占位。

共 30 条：`{'incorrect': 4, 'partial': 11, 'supported': 10, 'no_answer': 5}`。

| 任务 | 结论 | 发现 |
| --- | --- | --- |
| click-01 | incorrect | 把闭区间下界的比较变化方向说反：Base 为 <，Head 为 <=；实际上等于 min 的值从接受变为拒绝。 / C1/C2 虽有合法引用，却颠倒了条件分支与行为方向。 |
| click-02 | partial | 正确解释分隔变为单元素列表，但未定位 Parameter/Option.value_from_envvar 的调用。 / Head 查询发生 invalid_symbol，回答承认缺口，仍未完成调用方调查。 |
| click-03 | supported | 正确识别仅新增注释而未改可执行代码，保留源码文本工具及未执行测试的边界。 |
| httpx-01 | supported | 正确解释 200 退出 is_success 范围，定位 Response.is_success 委托关系；未声称实际测试失败或通过。 / 266 个未解析位置是文件级保守范围，不等于已经证明 266 处均受影响。 |
| httpx-02 | supported | 准确解释 4xx 分类变化并定位静态解析出的 Response.is_error 调用关系，保留其他调用与执行结果未知。 / 摘要关于 caller 的一句话有嵌套表述歧义，核心 C1/C2 与所查源码/图关系一致。 |
| httpx-03 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（budget_exceeded），未提交任务语义结论。 |
| fixture-01 | supported | 准确说明非负 +1、order 直接调用与 plugin 动态访问；没有把源码推断包装成执行结果。 / 未枚举全部调用方，但已提供有支持的直接调用方并保留遗漏。 |
| fixture-02 | partial | 识别 legacy 删除和 old_order 调用，但遗漏 api.py 残留 import 引发模块导入失败的风险。 / getattr(calc,'total') 会指向 legacy 的假设缺少当前源码依据，只能作为未证实假设。 |
| fixture-03 | supported | 正确识别重命名及 Head 中残留 legacy 导入/old_order 调用，明确 ImportError 是源码推断而非执行观察。 / test_legacy 通过 old_order 间接涉及该路径，不能把猜测写成实际失败记录；当前答案保留未执行边界。 |
| fixture-04 | partial | 准确识别动态目标 total→legacy 与 test_plugin，但仍未解释 legacy 委托 total 的局部关系。 / 没有声称动态行为已验证，核心行为对照仍缺证据。 |
| fixture-05 | partial | 正确识别新增 FEATURE_FLAG 且未发现其读取者。 / 只查模块入边便说未发现 api.py 导入者，覆盖不足：test_calc.py 实际已有 from api import；不能用空图排除文件导入。 |
| fixture-06 | partial | 正确识别 legacy/Base.price 的入参 +1，但把直接调用 total 的 order/plugin 当作潜在调用方，缺少依据。 / -1/-2 的示例仅改变传入 total 的值，返回值仍为 0；负小数可能变，不能用这两个整数例子证明输出变化。 |
| click-agent-history-01 | partial | 正确识别 HelpOption 缓存，但仍因 equality/identity 的关系而把排序机制留作不明。 / 源码中 Parameter/Option 未重载 __eq__，对象比较默认身份语义；不能把 list.index 的 equality 与这里的对象身份关系简单对立。 |
| click-agent-history-02 | incorrect | 传递 color 与测试使用新 stream 的说明正确，但摘要称旧实现总是不 strip，和 Base _compat.py 相矛盾。 / 旧包装器 color=None 时仍调用 should_strip_ansi，可依据非 TTY 条件剥离 ANSI；本修复的关键是显式 color 设置此前未传入。 |
| click-agent-history-03 | supported | 准确说明空串由省略改为显示双引号，区分新增测试断言与未执行状态。 |
| click-agent-history-04 | incorrect | 正确看到 flags= 关键字修改，但摘要称 re.sub 的 flags 必须 keyword-only，不符合本地 Python 3.12 的实际签名。 / 第四个位置参数是 count，flags 是第五个；问题是参数错位，不能宣称原调用因此必然 TypeError。 |
| click-agent-history-05 | partial | 看到了 keyword-only cls 与无 cls 的类型测试，但漏掉 cls 从带默认值变为必需参数这一关键限制。 / 没有解释为何无 cls 调用不应匹配泛型分支，反而主要猜测位置传参造成错误；类型结果未验证。 |
| click-agent-history-06 | partial | 正确描述 command overload 变化，但遗漏多种装饰器返回注解由别名改为 Callable[[FC],FC]。 / 尚未覆盖该提交的主要类型变化，未伪造类型检查通过。 |
| click-agent-history-07 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（budget_exceeded），未提交任务语义结论。 |
| click-agent-history-08 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（budget_exceeded），未提交任务语义结论。 |
| click-agent-history-09 | supported | 正确识别 docstring 的 type→path_type 修正，未声称新增运行实现或通过测试。 / 不影响常规路径转换不等于 __doc__/文档工具无可观察变化；答案保留了工具影响未知。 |
| httpx-agent-history-01 | supported | 正确识别 Mapping 接口与两个构造器 dict(extensions) 复制，未把复制结果说成深拷贝或已执行验证。 / immutable Mapping 的用词不严谨：只读接口不保证底层对象不可变；核心代码变化仍有支持。 |
| httpx-agent-history-02 | incorrect | 把新增 proxy_ssl_context 参数说成替换 ssl_context；实际原 ssl_context=ssl_context 仍保留。 / 必须区分代理 TLS 上下文与目标连接上下文，C1 和摘要错误描述了这层关系。 |
| httpx-agent-history-03 | partial | 正确解释新增 _set_timeout、同步/异步 send 调用及不覆盖已有键。 / 把该补充泛化为 auth/redirect 内部新建请求都继承超时，超出了已查调用点；触发范围应先限定为传入 send 的请求。 |
| httpx-agent-history-04 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（model_response_unknown），未提交任务语义结论。 |
| httpx-agent-history-05 | no_answer | 保留了确定性报告，但 Agent 仅输出停止占位回答（budget_exceeded），未提交任务语义结论。 |
| httpx-agent-history-06 | partial | 识别旧实现移名、新 quote 保留已有 %xx 和 raw query 新增 /。 / 仍未解释 urlencode/params 改用 percent_encoded 以及其中 / 继续编码，核心行为对照未答全。 |
| httpx-agent-history-07 | supported | 准确说明包含 scheme 的 NO_PROXY 条目改为原样 mount key，保留未执行和 ports/paths 等未知。 / 原样 key 不等于完整 URL 字符串等值匹配，具体 URLPattern 匹配范围不能由该片段直接证明。 |
| httpx-agent-history-08 | partial | 只看到了 pragma/LineDecoder 注释，遗漏 TextChunker.decode 默认 chunk_size 下过滤空串的关键行为修改。 / pragma: no cover 是覆盖统计排除，不保证该行不会执行；答案仍保留未验证边界。 |
| httpx-agent-history-09 | supported | 正确解释 IPv4 风格正则的字面点修正及数字夹字母主机测试，未声称测试执行通过。 |
