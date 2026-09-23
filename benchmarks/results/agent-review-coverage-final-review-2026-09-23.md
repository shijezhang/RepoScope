# 开发预测语义评审（AI 辅助）

本表由 Codex 对照固定版本源码评审，不是独立人工金标或正式准确率。
supported=核心静态结论有支持；partial=缺少关键调查；incorrect=核心结论错误；no_answer=停止占位。

共 30 条：`{'incorrect': 5, 'partial': 13, 'supported': 11, 'no_answer': 1}`。

| 任务 | 结论 | 发现 |
| --- | --- | --- |
| click-01 | incorrect | 操作符字面变化正确，但把 min_open=True 的等号行为反向解释；实际 Head 的 lt_min 不再拒绝等于 min，审查没有纠正。 |
| click-02 | partial | 单元素列表与不再拆分的变化正确，实际 Parameter/Option 环境变量读取调用链未查清，仅以 repo_map 命中猜测调用方。 |
| click-03 | supported | 识别新增注释、未改可执行逻辑，未将源码位置变化说成运行时变化；动态工具影响保留未知。 |
| httpx-01 | supported | 正确解释 HTTP 200 被排除及 Response.is_success 委托关系，没有把未知调用点当作已经验证的回归。 |
| httpx-02 | supported | 正确解释 4xx 排除、5xx 保留及 Response.is_error 委托，未外推未读的异常处理行为。 |
| httpx-03 | partial | 注释未改逻辑的核心解释正确，但把检索命中说成 30 个 import 命中，没有建立真实调用/导入计数；影响范围未核实。 |
| fixture-01 | supported | 正确区分非负分支增加一、负数分支保留，识别 order/legacy 直接调用方并保留动态关系和未执行边界。 |
| fixture-02 | partial | 新增上下文已包含 Head 残留 import，审查仍沿用原解释和未知项，未补足导入阶段影响。 |
| fixture-03 | supported | 新增完整模块证据后，修订明确确认 Head 仍导入/调用 legacy，识别重命名造成的 api.py 破坏；未声称执行测试。 |
| fixture-04 | partial | 识别 getattr 目标变更和测试调用方，仍没有解释 legacy 包装 total、普通数值结果预计相同的关键对照。 |
| fixture-05 | no_answer | 预算中止，只保留停止占位，没有进入收尾审查；原失败保留，不重跑替换。 |
| fixture-06 | incorrect | [-1,0) 的输出对照被说反，Base 的负数本来返回 0；还误称 order 经 Special 调 Base.price，实际 order 直接调用 total。完整小模块进入审查后这两点仍未纠正。 |
| click-agent-history-01 | supported | 说明 HelpOption 缓存避免重复对象，并明确联系 invocation_order.index(item) 的对象匹配与调用排序；未声称实际测试通过。 |
| click-agent-history-02 | partial | 摘要正确解释传递 color 和非 TTY 强制颜色，但 C1 称旧调用没有参数，实际已有 file、只是未传 color；审查失败后这处不准确表述保留。 |
| click-agent-history-03 | supported | 说明空串默认值新增显示分支及测试断言，保留 show_default、布尔旗标和实际执行的边界。 |
| click-agent-history-04 | incorrect | 把 re.ASCII 说成第三位置参数并称该位置是 count；原调用实际第四参数才是 count，第三是 string。审查没有纠正核心接口事实。 |
| click-agent-history-05 | partial | 只说明 cls keyword-only，漏掉移除默认值后变为必需参数及无 cls 时的泛型误匹配；未解释类型测试的实际目的。 |
| click-agent-history-06 | partial | 识别 _Decorator 删除与 command 的 cls keyword-only，未覆盖多个装饰器 Callable[[FC],FC] 返回注解及必需 cls 的完整类型变化。 |
| click-agent-history-07 | supported | 正确解释 Zsh loadautofunc 时直接调用、其他情况继续 compdef 注册，保留真实 shell 行为和未执行测试的边界。 |
| click-agent-history-08 | partial | 正确读出 return cls 与参数/返回注解变化，仍未解释 TypeVar 子类保持及装饰器用途，调用方语义未答全。 |
| click-agent-history-09 | supported | 正确限定为 Path docstring 的 type/path_type 文案修正，未把实际参数或运行逻辑说成发生变化，参数正文未读明确保留未知。 |
| httpx-agent-history-01 | incorrect | dict 转换说明正确，但把 MutableMapping 到 Mapping 的输入类型变化称为更严格，未区分接口可用方法与可接受输入范围；外层别名/浅拷贝影响也未解释。 |
| httpx-agent-history-02 | partial | 摘要已纠正为新增并保留原参数，但仍保留 C3 关于旧代理/目标共用 SSL 配置的无证据说法，尚未完成旧行为核查。 |
| httpx-agent-history-03 | incorrect | 仍保留错误的 send 内创建 Request 解释，且修订摘要删掉原先正确的 AsyncClient.send 覆盖；裁决分类相同不代表内容没有退化。 |
| httpx-agent-history-04 | supported | 正确说明同步/异步 app 为 truthy 时的警告，并区分仅异步移除 app is None 的代理条件变化；未把弃用说成删除。 |
| httpx-agent-history-05 | partial | 已说明无 qop 的 HA1 重复输入被移除，但仍未说明有 qop 分支的 HA1 调整及有效组成保持，且以列表近似表述 key_digest 未区分 join 中间值。 |
| httpx-agent-history-06 | partial | 正确说明 percent_encoded 与保留已有 %xx 的 quote，仍未区分 URL query safe 与 urlencode/params 中斜杠编码。 |
| httpx-agent-history-07 | supported | 正确说明 NO_PROXY 含协议时直接使用原 URL mounts 键，新增测试仅作为断言源码引用，没有宣称通过。 |
| httpx-agent-history-08 | partial | 仍未找到 TextChunker.decode 的空串过滤核心修改；pragma 只能说明覆盖配置，不能作为实际是否有测试的执行证据。 |
| httpx-agent-history-09 | partial | 修订仍声称新增测试，但 C2 删除了包含新测试的 Head 引用，只保留 Base 中邻近旧测试；补一句来源限制不能代替正确证据。源码回读确认这是证据退化。 |
