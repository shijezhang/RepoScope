# RepoScope 升级交付状态

更新：2026-10-06（10-07 验收），0.2.0开发版。升级主线与新增调查运行时均已有工程验证；正式效果评测仍未完成。实现与验收分别列明，不把运行成功当作业务质量提升。

## 2026-10-07 工程交付验收

已完成事实 catalog 复核、Function/Method 上下文补足与真实解析器反例、关系/查询/复核工作台，以及本机只读演示和独立安装检查。最终后端 291 项、前端 9 项契约、Ruff/build 通过；真实模型+Docker UI 完成授权暂停/恢复、一次验证、同快照追问且不继承授权。两个公开仓库固定池 39/106 项已重复观测并形成产品报告。

最终 30 条全部形成引用有效回答，AI 源码评审为 **15 supported、14 partial、1 incorrect、0 no_answer**。复核 17 接受不改文、11 跳过、2 拒绝，未证明复核语义收益，默认关闭。最终轮 450,261 tokens，总新增记账 966,488，未知用量 0；中间失败和两轮完整结果均保留。模型实验 hash 与其后仅格式化的交付 hash 分列，55 文件 AST 相等且最终源码另测/打包。

入口、当前 T00–T07 映射、命令、机器证据和简历可用事实见 [交付验收](agent-delivery-2026-10-07.md)。工程闭环可以验收，独立人工金标、未见 holdout、正式 B0–B4 仍未完成，不能把 T00–T07 整体标完成。

## 2026-10-05：查询引用与预算内字段修正

新增 query_refs 与作用域核对；符合条件的 A→查询引用错误，通过原草稿 hash 约束的一次字段补丁修正，保留正文和其他引用，仍遵守原预算与未知响应不重试。最终 274 项后端测试及 ruff 通过。

两份历史复制件的真实提案均通过，合计 1,173 tokens，原运行未恢复/改分。三条新复验形成答案，一条采用查询引用，语义缺口仍保留。真实实验后补强了坏补丁结算路径，实验和最终实现分别留证。见 [阶段报告](agent-query-repair-2026-10-05.md)，本轮未重跑全 30 条，P1/P2 仍未整体验收。

## 2026-10-05：原 30 条完整开发回归

冻结 `58bafa7`，30 条各完成一次尝试：28 条有效答案、2 条引用类型错误后修正装箱失败。AI 源码评审为 **9 supported、11 partial、8 incorrect、2 no_answer**，不是独立人工金标。5 条任务提交的 7 条关系引用合法，其中整题仍有 1 条 incorrect。

审查 12 条接受但不改答案、5 条超长摘录拒绝、11 条覆盖门控跳过、2 条未请求；没有答案修订或语义改善。记账 468,373 tokens、未知用量 0。运行时未改，沿用同 hash 的 268 项工程测试证据；完整账本和来源审计已补齐。详见 [全量阶段报告](agent-full30-2026-10-04.md)。下一步优先修复查询 artifact/source ID 混用及修正装箱，P1/P2 仍未整体验收。

## 2026-10-04：结构化静态调用引用

新增 relation claim 与 artifact/原始边索引引用，服务端核对同 run 成功记录、hash、快照和 CALLS 端点，派生关系观察，candidate 不升级。268 项后端测试、ruff 通过；两条真实 fixture 主动使用并通过核对，但行为推断和模块导入风险仍有错误，未声明文本也不受此校验保护。

三条复验共 49,088 tokens，审查均未改答案。纠错机会仅完成离线测算，现有回答预留下装不进额外查找请求，未增加请求路径或放宽预算。下一步冻结并重跑原 30 条，详见 [阶段报告](agent-relation-refs-2026-10-04.md)。P1/P2 仍未整体验收。

## 2026-10-04：查询范围与未解析表达式原文

邻居查询现在显式显示对象/版本范围，未解析表达式附固定原文行及引用；两种投影均声明范围与省略，parser/图/预算不变。263 项后端测试、ruff 通过。

三条真实复验中，删除案例纠正了 total/legacy 的字面目标误读；继承案例仍错误扩大输入范围，两次符号错配虽被解释却未完成查找恢复。审查三条均未改答案，未证明整体语义收益；下一步推进结构化关系引用及有界纠错机会。详见 [阶段报告](agent-relation-scope-2026-10-04.md)，P1/P2 仍未整体验收。

## 2026-10-04：跨快照查询指引与调用观察保留

错配查询现在返回真实符号所属快照和显式查找建议，仍拒绝原请求、不猜对应符号。较早的 CALLS 结果通过紧凑观察在原预算内保留，最新错误不丢弃。259 项后端测试、ruff 通过；两条历史装箱回放保留原先省略的成功观察。

三条真实复验均保留了先前邻居结果，但仍有查询范围外推与动态目标误读；本轮未触发跨快照错误，不能称已验证真实模型纠错。审查三条均未改答案，未重跑完整 30 条，P1/P2 仍未整体验收。详见 [阶段报告](agent-query-recovery-2026-10-04.md)。

## 2026-10-04：调用邻居名称与来源绑定

已从快照验证的 CALLS 端点生成带名称、证据引用和边索引的调用邻居；裁剪后重新绑定，候选和缺失引用显式保留。搜索与排名仍只作导航，parser 和预算不变。255 项后端测试、ruff 通过。

三条真实复验中，删除案例正确追溯 old_order；两条暴露 Base 符号误用于 Head、收尾省略成功观察的问题。三条审查均未改答案，其中一条摘录超长被拒。没有证明语义收益，下一步处理跨版本查询指引和关键观察保留。详见 [阶段报告](agent-call-provenance-2026-10-04.md)，P1/P2 正式门槛仍未完成。

## 2026-10-04：审查门控与调用关系呈现

已增加发送前门控：当证据覆盖使整份补丁无法包含替换时，保留原答案和准备好的输入，跳过新增模型预留与请求。邻居结果明确区分 CALLS 与包含/导入/继承，并按实际展示边重算计数；不修改原图或 parser。

251 项后端测试、ruff 通过。三条真实复验中两条跳过审查且无审查模型动作，另一条正常审查但未改答案；本轮审查记账 2,543 tokens。调用方案例找到两个真实源码调用点，fixture 仍有错误影响推断，不宣称总体语义收益，默认关闭。详见 [阶段报告](agent-review-gate-2026-10-04.md)。

## 2026-10-04：逐目标可审状态

v3.2 为摘要和每条 claim 显式提供缺失正文、版本要求及可用动作，服务端从原候选独立重算；摘要采用原引用并集，未降低证据与原子应用约束。247 项后端测试及 ruff 通过。

首版提示挤占正文的问题已保留并修正，固定候选离线对照确认压缩恢复了部分覆盖。最终三条复验均遵守策略，共 13 个目标、6 个未审，所有答案不变；资料齐备的 fixture 仍有错误调用关系。默认关闭，不宣称语义收益。详见 [阶段报告](agent-target-readiness-2026-10-04.md)。下一步优先避免无修订可能的模型开销，并改善调查证据，P1/P2 正式门槛仍未完成。

## 2026-10-03：精确目标契约接续验收

当前 v3.1 将摘要和全部 claim 的 ID、精确目标数量写入请求 schema；保留事实摘录和原引用保护。重新运行完整后端 **244 项通过**，ruff 通过，前端未改。三条独立真实复验均返回完整目标，1 条接受但不改答案，2 条因正文不足拒绝；没有语义改善证据，默认关闭。

同时补正上轮中间状态：v3 的 30 条原始尝试已完成，未重发首次未知响应；前后均为 10 supported、9 partial、7 incorrect、4 no_answer。不得将本轮三条拼接替换进去。详见 [接续报告](agent-exact-targets-2026-10-03.md)。P1 可靠性及 P2 正式质量门槛仍未完成。

## 2026-09-23 P1：逐条事实与修订保护

已实现 `source-review-v3-fact-patches`：摘要和全部 claim 逐条提交完整源码行摘录，校验 Base/Head、覆盖与引用；补丁不能删除原 claim、引用、未知项或执行记录，验证后原子应用。243 项后端测试、ruff 通过，默认关闭。

历史 30 条只读保留性审计发现 8 条旧修订丢失源码 ID；不是新语义评分。新模型验证首条初始请求 ReadTimeout 后保留失败，只续发未发送任务，最终完成原 30 条各一次尝试。26 次审查中 25 次拒绝，1 次接受且不改答案；没有观察到语义改善。详见 [补正后的阶段报告](agent-fact-patches-2026-09-23.md)。

## 2026-09-23 P1：审查正文覆盖

已增加 claim 引用优先、跨引用源码合并、完整属主及小模块补充；版本/路径不混合，未读 ID 不当正文，原图和 parser 不变。固定候选离线覆盖从 71/124 增至 103/124；后端 233 项与 ruff 通过，前端未改。

新完整 30 条配对由 11 supported、12 partial、6 incorrect、1 no_answer 变为 11 supported、13 partial、5 incorrect、1 no_answer。两条改善、一条退化，充分支持数未增加；审查仍默认关闭。29 次实际审查请求、156 个源码 view 和 244 个阶段引用绑定已核对，不能据此推出语义正确。见 [阶段报告](agent-review-coverage-2026-09-23.md)。下一步转向逐 claim 事实对照及修订证据保留；P2 与正式质量门槛仍未完成。

## 2026-09-22 P1：预算内答案复核首版

新增可选收尾审查：使用固定双侧源码修订摘要和 claim，复核全部引用，保留原答案与审查账本；预算不足或修订失败不抹掉原答案，未知响应不自动重试。默认关闭。

完整 30 条同运行前后配对已完成：候选 10 supported、12 partial、7 incorrect、1 no_answer；最终 11 supported、13 partial、5 incorrect、1 no_answer。17 条修订通过工程校验不等于 17 条语义改善，只有两条裁决改善。新增审查记账 85,028 tokens（包含一次未知预留）。后端 230 项、前端 8 项契约与构建、ruff 通过。详见 [P1 报告](agent-semantic-review-p1-2026-09-22.md)。P1 可靠性尚未达标，P2 独立人工、holdout 和 B0–B4 未完成。

## 2026-09-22 后续：有界回读与引用修正

已实现大型嵌套/配对源码的显式未读投影，以及保留错误候选答案的一次严格引用修正。221 项后端测试、ruff check/format 通过；四条历史预算失败的离线装箱回放中三条可装入，另一条因旧错误草稿缺失仍拒绝。

八条定向真实模型复验均形成回答，AI 复核为 4 supported、1 partial、3 incorrect；不能替换原完整 30 条回归。实际请求已触发未读投影与一次引用修正；27 个去重引用的来源绑定通过。语义核查仍待开发，人工复核、未见 holdout 和正式 B0–B4 仍未完成。见 [下一阶段计划](agent-reliability-next-plan-2026-09-22.md)与 [阶段报告](agent-reliability-phase-2026-09-22.md)。

## 2026-09-22：完整开发集回归

已实现重叠证据窗口合并与回读目录空间保留，并完成原 30 条任务的整轮回归和 AI 语义复核：10 supported、11 partial、4 incorrect、5 no_answer。25 条模型结束不能算 25 条语义成功。214 项后端测试、ruff check/format 通过。

完整回归暴露出条件/版本关系错读、接口知识推断和大型配对结果的预算问题。不能将之前六条精选案例的结果推广为总体质量。详见 [完整回归报告](agent-full-regression-2026-09-22.md)；独立人工复核、holdout 和正式 B0–B4 比较仍未完成。

## 2026-09-21 后续阶段：改动排序与回答预算

已增加问题相关 hunk 排序、未读配对窗口回读目录、冻结来源缓存、回答空间预测、大图结果有界投影及超大源码的显式未读指针。原解析器/图关系/测试执行器不变。后端 **212 项通过**，ruff check/format 通过。

同组六条开发复验最终为 5 supported、1 partial、0 incorrect、0 no_answer；记账 tokens 为 85,991，历史参照为 101,558。三轮候选的全部失败保留，原 30 条尚未重跑，因此不能推广为总体质量或成本收益。URL 编码任务仍未答全，正式人工复核和 holdout 仍待完成。详细边界与证据见 [阶段报告](agent-ranking-budget-2026-09-21.md)。

## 2026-09-21 AI 辅助语义评审与证据保留

用户授权的 30 条开发任务语义评审已完成，明确标为 AI 辅助评审。原始预测分类为 3 supported、7 partial、2 incorrect、18 no_answer；另审此前 11 条选择性重跑，结果单独保留。74 个原始引用与 160 份参考源码/diff 文件绑定校验通过，但引用合法不等于语义正确。

据此增加固定快照的配对 diff 窗口，并修复工具 schema 占满常规装箱目标时关键证据被挤出的缺陷。保留最新工具观察、总预算、明确省略和现有引用校验；parser 与图关系未改。最终后端 203 项通过，ruff check/format 通过。前端未变更，沿用 09-19 的 8 项契约与构建记录。

选定六条开发任务进行了控制组与两次工程迭代，逐条结论、负例及局限见 [阶段报告](agent-semantic-review-2026-09-21.md)。这不是正式准确率或 holdout 评测。独立人工复核、新 holdout 和原 B0–B4 的正式比较仍未完成，T00–T07 不整体标完成；AI 评审可用于继续开发，不再把等待人工当成全部开发的前置条件。

## 2026-09-19 Agent 增强

本轮按 T00–T07 增量开发，保留原固定流程、parser v5、图/覆盖/runner 与旧 Controller。新增模型规划、结构化引用回答、typed references、可选 LangGraph 与显式运行时、预算及动作账本、执行对账、授权恢复、冻结强检索、上下文装箱、关联追问、观测与离线回放。

- 当前完整后端回归 192 项通过，包含授权/跨版本/越权及并发恢复边界；前端 8 项契约、build 与 lint 通过。
- 真实 UI v2 在模型和 Docker 下完成授权暂停、恢复、一次验证、引用回答和同快照追问，见 [机器证据](../benchmarks/results/agent-ui-v2-2026-09-19.json)。
- 实际 executor 落库后、报告保存前注入中断，恢复未创建新执行，四份原始执行记录 hash 不变，见 [恢复证据](../benchmarks/results/agent-recovery-2026-09-19.json)。
- 24 次工程对照与 20 次消融已完成，见 [评测记录](agent-engineering-evaluation-2026-09-19.md)。多步 Agent 更贵；引用有效回答不等于完成验证或语义正确。
- 30 条公开开发任务的待审包已建立，其中 18 条来自真实历史变更。正式人工语义复核、来源分组裁决、holdout 与正式 B0–B4 质量结论仍缺失；T07 不标完成。

详细连续记录见 [阶段报告](agent-upgrade-progress-2026-09-19.md)，使用入口见 [调查 Agent](agent-investigation.md)。以下阶段表保留 2026-09-10 的历史边界，新 Agent 证据以上述本轮记录为准。

| 阶段 | 当前状态 | 已实现/验证 | 剩余门槛 |
|---|---|---|---|
| M0 | 主要可行性已验证 | Python3.12、两仓库固定SHA、650/1413测试收集、12条变异、Docker、两本地模型revision与资源实测、锁文件/ADR | 首次历史下载及首轮镜像构建成本未完整采集 |
| M1 | 主要实现已验证 | 固定Git快照、有限AST图、SQLite、标识符/BM25/RRF、Dense/CrossEncoder真实探针、版本绑定向量cache、实际模型文件核验、CLI显式强检索入口 | 真实tokenizer分块已接入，语料仍partial；质量标签与正式B1质量基线待完成；CLI已有按配置发布，运行时测试目录仍独立 |
| M2 | 核心实现已验证 | 双侧diff、删除/改名、类头/模块变更、作用域与重复定义反例、受限图遍历、连续路径与源码证据 | 30条复核开发集、正式图贡献比较 |
| M3 | 真实链路已验证 | fixture及Click/HTTPX固定池Docker、nodeid/context、覆盖失效、选择/回退、两侧结果与复跑、实际取消/超时回收 | 全仓库稳定池扩展，T-cov完整对照，正式检出率与成本实验 |
| M4 | 开发用例已闭环，正式对照待完成 | 结构化工具、快照校验、预算/去重、持久轨迹、降级；默认只读，显式授权后一次验证及反馈；固定流程同执行器 | 03:15两个开发fixture均完成模型测试反馈收尾，但比fixed慢；正式对照与更多场景仍待完成 |
| M5 | 解析/向量增量与CLI事务发布已验证 | AST复用+已观测导出依赖失效；12/12开发变更及2条历史修复的parser v5全量/增量一致；强bundle与SQLite发布指针/CAS；完整内容向量复用；真实Click全量对照排名一致、单次3.33倍 | 文件级失效已实现，非表达式级理论最小；运行时测试目录独立；稳定多样本加速未证明 |
| M6 | 工作台主流程已验证 | 创建/历史、SSE、图/源码、任务与完整度分开、逐测试Base/Head、显式重试/取消、导出；真实Docker UI联调 | 真实模型交互体验、更多中断组合场景 |
| M7 | 开发证据与文档已交付，正式评测待完成 | 两仓库真实回归、机器结果、选择无收益观察、强检索局限、Compose analysis-only实测、报告/面试/演示/清理；指标脚本拒绝未复核金标 | 正式标注/holdout、B0–B4与消融、置信区间 |

## 验证入口

- 最终命令与数量：[validation.json](validation.json)。后端测试覆盖版本/作用域/删除/路径篡改、API幂等/SSE/取消、Agent预算/授权/反馈、runner回收、重放保留历史、向量cache与指标边界。
- 前端：TypeScript/Vite与5项Playwright契约通过；契约mock不等于后端精度证明。
- 真实UI：环境不足报告显式attempt2重试，Docker完成后revision3；Base4通过、Head1通过3失败，展示疑似回归，最终JSON一致，浏览器0错误。[记录](examples/workbench-verification.json) / [截图](examples/workbench.png) / [对照](examples/workbench-results.png)。
- 两仓库准备：[preparation.json](../benchmarks/results/preparation.json)，650/1413是宿主完整collection数。
- 应用Compose：[compose-validation.json](../benchmarks/results/compose-validation.json)，独立端口/state、首页200、异步分析、22个源码hash一致；analysis-only模式。
- 自建样例Docker：[docker-validation.json](../benchmarks/results/docker-validation.json)，包含实际运行中取消、timeout、隔离参数和清理。
- 两真实仓库Docker：[public-docker-validation.json](../benchmarks/results/public-docker-validation.json)，Click39/HTTPX106是各登记固定池，非全仓库套件。
- 选择工程对照：[public-selection-engineering.json](../benchmarks/results/public-selection-engineering.json)，39/39、106/106，缩减率0%；未将head失败清单送入选择器。
- 03:15 Agent功能：[agent-night-0315.json](../benchmarks/results/agent-night-0315.json)，两例验证及反馈后结束均完成；更慢，不宣称收益。见ADR007。
- 夜间Agent进展：[agent-night-0230.json](../benchmarks/results/agent-night-0230.json)，原预算内一例已触发测试；另一例明确length/空JSON。见ADR006，不覆盖原失败。
- 真实Agent：[agent-validation-assessment.json](../benchmarks/results/agent-validation-assessment.json)，4次请求、8658输入/1497输出tokens，两case均未验证测试；固定流程完成了同池对照。
- 强检索bundle：[strong-retrieval-bundle-0430.json](../benchmarks/results/strong-retrieval-bundle-0430.json)，4查询/2次复读一致，Click/HTTPX复读约2.05/1.72秒；产品默认发布指针未接线，见ADR010。
- 分块强检索：[strong-retrieval-chunks-0330.json](../benchmarks/results/strong-retrieval-chunks-0330.json)，4查询/2次磁盘复读通过，超限源码明确partial，成本与覆盖统计见ADR008。
- 强检索：[strong-retrieval-probe.json](../benchmarks/results/strong-retrieval-probe.json)，4个英文开发query；2次磁盘复读排名相同。质量未标注，HTTPX有不理想结果。
- 历史v3全量/解析增量：[index-consistency.json](../benchmarks/results/index-consistency.json)，12条v3全部ready/equal；每次重放保留独立run目录及Git对象。
- 历史对象恢复：[recovered-snapshot-objects.json](../benchmarks/results/recovered-snapshot-objects.json)，源码、commit与tree精确核对后恢复，未修改历史报告。

## 尚未证明的效果

没有正式的图召回提升、测试节省、Agent收益或2倍增量结论。12条仍是unreviewed开发变异，没有独立人工金标和holdout。强检索真实运行不代表质量达标。首次准备成本有明确缺口，未用在线或pytest阶段耗时掩盖它。

## 继续验收

1. 保留原始Agent失败和独立的新成功实验，扩展同预算反馈验证场景；两条开发fixture闭环不等于正式收益成立。
2. 使用[源码复核包](../benchmarks/review/README.md)完成Codex源码与Docker复核12条后，扩展开发集、按变更来源冻结测试集；`benchmarks/runners/metrics.py`会拒绝未复核或跨split同源样本。
3. 运行强检索、图/覆盖/Agent消融与成本实验，保留负面结果；依据证据决定启用条件与增量投入。
4. wheel、Compose、工作台最终源码验收已补齐；CLI发布指针与向量内容复用已落地。继续评估运行时测试目录的独立边界和最小依赖失效投入。

## 本次继续推进

已完成的部署补验、125项后端/5项前端测试、CLI事务发布、向量增量实测和12条Codex复核，统一见[继续推进报告](continuation-2026-09-10.md)。机器复核有真实执行证据，但仍不是独立人工金标。

## parser v4 与真实历史来源

文件级依赖失效、138项自测、2条冻结历史修复、B0/B1检索与B2/B3工程对照及独立补充诊断见[本轮报告](progress-v4-2026-09-10.md)。原测试未检出缺陷，补充诊断才复现修复前失败/修复后通过；两类实验不混作正式盲测。

## 本轮最终版本 parser v5

收尾新增反例确认了同名导入覆盖直接导出的旧问题，已修复并升级v5。最终140项自测、12+2条全量/增量一致性及重新打包部署见[最终报告](progress-v5-2026-09-10.md)。v4阶段记录保留为历史，不作为当前源码验收入口。
