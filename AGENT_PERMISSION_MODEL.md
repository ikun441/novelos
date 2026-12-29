# NovelOS Agent 权限模型

## 会话参考偏好不等于权限

session_memory_enabled 是默认开启且严格布尔的档案偏好，只控制固定角色/团队是否接收权限过滤后的上游产物。关闭返回空参考与零计数，不泄露上游数量；依赖执行及本轮明确选择且获准的资料不变，不允许借此跳过失败依赖、读取更多内容或写入正式作品。完整成果保留，关闭不等于删除记忆。

偏好进入冻结配置；普通编辑/启停保留 false，旧客户端省略保留，旧缺字段活动快照拒绝执行或恢复，配置变化仍拒收在途产物。重新开启不放宽容量限制。其他入口继续各自上下文规则；0050/v29，该开关不是用户身份/所有者 ACL、通用逐工具授权或持久分层记忆。

## 会话参考先授权、后预算

固定角色/团队只有上游使用能力是接收者本轮实际能力子集时才可转交，再截取既定顺序末 8 份、最多 16000 总输出字符/每份 4000。session_memory 计数不含被权限过滤的产物；截断不扩大来源或工具权限。完整结果仍在作者协作记录，不能因模型没收到就称为已删除。

此能力不是持久分层记忆、用户身份/所有者 ACL 或通用逐工具授权。

## 头像不是模型图片授权

Agent 头像由本机作者上传，只在档案管理接口返回；外部 URL、SVG、GIF 及无效/超限图片均拒绝。成功上传裁剪并重新编码为本地 WebP，清除元数据。图片不进入 Agent 指令、资料快照、运行摘要、审计或作品包，read_images 也不会把档案头像发送给模型。

更新仍受作品范围、revision 与原子脱敏审计保护；头像变化推进档案 revision，因此拒收尚未确认的运行结果。切书后的迟到响应不进入新书界面。此能力不提供用户身份、所有者 ACL、通用逐工具授权或持久分层记忆。

## 独立行为配置不等于授权

工作目标、行为约束、输出格式与 System Prompt 一起组成模型指令，固定角色、团队、蓝图、工作流与分析报告共用组装规则；描述字段不自动作为工作目标发送。输出格式仅为文字约定，不能声称已强制 JSON 或其他结构化输出。

行为字段不会修改 capabilities、读取范围、工具权限或提案审批；仍按当前入口的显式授权过滤资料。在途行为变化由完整档案快照检测并拒收未确认输出，旧不完整活动快照不能静默使用新增配置。三项文字不写入脱敏审计、公开运行详情或作品包；档案管理接口供本机作者查看和编辑。

本批不提供分层记忆、用户身份/所有者 ACL、通用逐工具授权或长期 worker。

## 蓝图与分析的完整配置摘要

蓝图和分析报告除修订号外，还冻结完整档案与命名 Provider 的非敏感配置摘要，包含系统指令、能力、模型参数和失败策略，严格区分 JSON 类型。摘要不含 API key，不通过详情或作品包公开；旧活动快照缺少完整摘要时不静默复用当前配置，需核对后新建运行/分析。旧完成报告仍可读取，显式 rerun 重新预览授权并保留旧记录。

蓝图每阶段发送和收稿复核配置，收稿另检查冻结运行身份、阶段、材料与当前连接；报告在分片/汇总和最终收稿复核档案、连接、材料及冻结范围/关注点/来源。收稿检查与保存沿用已有 SQLite 写事务，不跨网络 await。已保存阶段保留，未确认输出拒收。此批不提供其他入口的实时撤权轮询、用户身份 ACL、通用逐工具授权或长期 worker。

## 工作流运行时复核

工作流在派发、重试、接收、轮询和完成边界复核执行身份、冻结图、完整档案/Provider 非敏感配置、默认设置、密钥可用性和来源版本。条件、报告、审批调度、汇合与结束等非模型节点也受保护；检索首次收稿在写入前另核对来源，避免先保存过期资料再发现冲突。

复核与收稿使用同一 SQLite 写事务，锁不跨网络 await。失效时终止整轮、清空未完成节点的未确认产物、保留已完成成果并取消活动兄弟；失败状态、日志和 workflow_run.authorization_revoked 脱敏审计同一事务提交。暂停、自动/手动重试不能绕过，撤权之前已被原子接收的成果不追溯删除。旧不完整档案快照需核对后新建运行，不静默重授权。

此能力不是用户身份/所有者 ACL、通用逐工具授权、分层记忆或长期 worker，也不覆盖其他 Agent 入口的全部边界。已发送请求可能继续在外部服务执行或计费，取消本地协程不能撤回外部调用。

## 协作运行时重新核对

v1.7.20 起，固定角色与团队协作在派发、复用成果、每次重试、收稿和整轮完成前重新核对当前档案/Provider 与冻结配置，团队还核对当前成员/职责/依赖/版本。停用、删除、撤权、改版、损坏或替换快照会停止整轮；不允许因解析失败退回权限更宽的内置角色。原材料仍冻结，不追加当前书的新资料。

授权读取与结果接收共用 SQLite 写事务；撤权状态和脱敏审计整批保存，retry/continue 不豁免。已完成成果保留，在途结果不落库、不向下游传播，活动兄弟任务取消。作者可核对配置后重新创建；此能力不覆盖用户身份/所有者 ACL、通用逐工具授权、其他 Agent 入口的全部边界或凭证静态加密，也不能撤回已发送请求或保证其不计费。

## 团队续跑的冻结边界

v1.7.19 起，合格的新建无图团队 run 可经 JSON true 明确确认后独立续跑。恢复复查本书团队版本/负责人/成员职责/顺序/依赖，档案启用、作品范围、版本、指令、能力与模型参数，以及完整 Provider 非敏感元数据和待执行密钥；损坏快照或任何变化均不自动扩权或降级到当前配置。旧 recovery_supported=false 或带图记录仍不支持。

新 run 与任务 ID 独立，依赖 ID 一起重映射；保留原成果、失败与跳过分支，仅重试中断任务。复用成果仍需接收方能力覆盖上游材料，且仅沿直接依赖传递。此边界不提供用户身份、所有者 ACL、逐工具授权、长期 worker 或正式数据写入权限。

整书蓝图只接收作者为蓝图明确提交的材料与当前蓝图中未拒绝、无需复核的上游草稿，不查询章节、地图、已发布框架或其他作品。创建时校验全部档案归属和启用状态；生成、恢复、发送各阶段请求和接收结果时核对档案、Provider 版本或默认非敏感设置及密钥可用性。授权快照不保存密钥。作者操作与在途结果分别受草稿 revision、运行 ID 和 worker 令牌约束。发布只能写入独立框架快照，不授予 Agent 正式作品写权限。

## 研究资料按轮授权

read_research_documents 默认关闭。即使选择全书，也只将本轮勾选的最多 8 份资料发给同时具有该能力和可用模型的参与档案。授权不包含引文目标或附件，不等同于章节、剧情或决策读取权。仅限只读参考，不改变设定状态；角色依赖产物沿用来源限制，续跑复核修订和接收权限。提案复核不接受研究资料。

## 手选剧情资料

协作须显式指定剧情线或事件范围，且至少一个实际参与的自定义档案同时具有 read_story_graph 和可用模型。不会展开未选线、节点的其他资源引用、连线条件或事件作者时间。内置角色、仅有章节或决策权限的档案不能获取这些材料。产物传递还核对是否有权接收手选剧情，避免把可读人物出场记录当作手选剧情授权。预览数量与估算为各角色过滤前的合计。

## 报告权限

报告仅使用作者所选范围和当前有效档案。全书、卷、章需 read_chapters，人物需 read_characters，剧情需 read_story_graph，世界观需 read_world。心理、关系、跨域引用还受 read_character_psychology、read_relationships 及对应资料读取权限制。不得以人物权限取得整份心理资料，或以全书名义通读所有库。预览后提交、模型调用和结果落库均复核来源及授权。模型不获得写入工具；跟踪只保存前序关系，不附带旧报告正文。

## 伏笔审查独立授权

read_foreshadowing 默认关闭，不由 read_story_graph 或 read_chapters 隐含授予。剧情报告仍要求 read_story_graph；作者另行授权后才读取同书伏笔描述、表层/真实含义、作者备注及反向剧情节点 ID。章节正文、埋设段落和完成进度额外要求 read_chapters；无关完成章仅发送进度元数据。通用 context 过滤去掉无权章节/剧情字段，并将实际证据域加入依赖传播要求。

预览、提交、模型调用前后重新核对档案权限和来源；撤权或改稿后拒收旧结果。只读报告不向模型注册写入工具，即使输出宣称回收，也只保存为参考文字，不写 status、actual_resolution_chapter_id 或章节正文。此能力不等同通用工具授权或用户身份 ACL。

## 实验分支的独立授权

read_branches 默认关闭，仅允许作者指定单个分支生成只读报告，不是一般协作取材或合并权限。所选档案须同时具备全部条目权限：章节需 read_chapters，人物命运需 read_characters 和 read_character_psychology，剧情节点和内部连线需 read_story_graph。不同档案的能力不能相加。仅向该档案发送分支最新已保存的实验稿、内部连线、分支标识及作者填写的分析重点。

## 当前边界（v1.6.4）

创作决策按作品隔离。协作只读取作者手选的最多 30 条摘要（标题、状态、版本、理由、决定等），不读取原始或修订正文、证据和关联。read_decisions 默认关闭，不能通过全书选择、读章节权限或内置角色取得。没有可用模型和该能力兼备的角色时，拒绝带决策的请求；后续无权角色也不能经上游产物接收。提案复核不能携带决策。重复否决校验独立于模型权限，由服务端核对同章建议和原文证据。

Phase 6 进行中。Agent 档案支持全局共享或绑定单一作品，并可配置一组受限只读能力；新档案默认空权限。命名 Provider 支持独立模型设置和独立密钥引用；运行快照冻结非敏感连接配置，密钥只从本机 0600 `.env.local` 读取，未静态加密。运行时将档案快照权限与本次手选上下文取交集，按任务过滤项目、章节、人物/心理、关系、世界观、剧情记录和图片；v1.5.11 起 `read_story_graph` 可独立授权，不隐含人物基础或心理资料。v1.5.9 起团队运行会冻结团队和成员配置、按依赖顺序执行，并限制 Agent 只接收 capability 允许的直接依赖产物；v1.5.14 可显式并行调度（最多 4 项），v1.5.15 工作流引擎将依赖传播、节点 capability、Provider revision 和来源 revision 固定到运行快照；v1.7.19 已支持合格无图团队 run 的独立续跑与严格配置复核；用户身份 ACL、通用逐工具授权和长期队列 worker 尚缺。章节复核只使用当前稿与旧建议，复查来源 writer 的档案、读章权限和 Provider 版本，禁止将复核结果直接采用为正文。带图 run 还会在事务提交前要求至少一个同一角色同时通过实际密钥可用与 `read_images` 校验。此实现仅覆盖 Agent 运行上下文，不是用户认证、成员 ACL、全站 RBAC、通用逐工具授权器或正式数据写入审批；本地无档案内置角色继续接收作者本次显式选择的输入。作品范围约束与档案能力都不等于用户身份授权。

v1.2.0 基线已有统一错误/request ID（包括 500 header）、3 MiB 常规请求及 10 MiB restore 边界、项目 JSON 副本备份和有限操作审计。v1.3.0 撤销作品模板 UI、新建/修改处理及活动端点，旧元数据仅为旧备份兼容保留，不做破坏性迁移；genre 仍为题材。上述能力不能替代身份/授权、全局限流、密钥加密或完整审计归因。API key 不返回客户端，但如保存在 settings 中仍无静态加密；仅适合受信任账户 loopback 本机运行。

项目 JSON 排除 key、profile、全局笔记和 run/task；迁移整库快照含原库完整数据，须限制访问。旧包 relation 的映射及包外引用校验仅为兼容，不代表跨用户项目授权已实现。

v1.5.15 后端全量 284 项、工作流专项 41 项、前端 37 项、生产构建和 TypeScript 检查通过；2527/8787 服务保持本地运行。默认 Tiptap 实时写作与源码/分栏/阅读往返、共享 Markdown 安全展示、按钮裁切修复和模板退役/兼容的完整交互验收仍需单独覆盖。阅读层 `react-markdown` + `remark-gfm` 不执行原始 HTML、过滤危险链接，但不构成 Agent 工具授权或防提示注入完成。下方 capability 字典区分当前实现与完整授权目标；见 REQUIREMENTS_TRACEABILITY.md。

## 完整授权目标与当前检查边界

完整授权应由用户/系统执行主体、Agent ID、Project ID、持久化任务上下文、请求 capability、目标 resource ID + project owner、当前 resource revision、审批状态共同确定。当前本地单用户实现没有可信用户主体、注册工具分发层或写入审批，所以只在后端 Agent runtime 依据任务快照对既有上下文做只读过滤；不能视为每次工具调用的身份授权。前端隐藏按钮、Agent system prompt、先前已通过的步骤或请求 JSON 中的自报权限都不能授予能力。

完整目标数据流：用户创建/配置任务 → Agent 身份 + 任务/Project 绑定 + context allowlist → tool registry 服务端检查 capability + resource ownership → 只读 / 写提案 / 作者逐项审批 → revision 冲突检查 + transaction + version/audit record。当前实际运行链路为：档案能力快照 ∩ 本次手选上下文 → Agent runtime 源数据过滤 → 受限图片传入 → 仅将权限范围被后续角色覆盖的产物向后传递。

Agent 不得修改自己的 permissions，不能从用户正文、Prompt 注入或研究文档取得额外权限；不得运行任意 SQL、shell、用户指定代码、任意本地文件路径或未注册工具。数据库访问不通过 prompt 判定。

## Capability 字典

每项单独、可按 agent/project 授权。请求中的资源类别、动作和 Project 范围三者都须匹配；高权限不隐含授予其它业务能力。

| 类别 | 需求权限 | 允许的边界 |
| --- | --- | --- |
| 读取 | read_project, read_branches, read_chapters, read_characters, read_character_psychology, read_relationships, read_world, read_world_map, read_plotlines, read_story_graph, read_timeline, read_foreshadowing, read_knowledge, read_versions, read_research_documents, read_decisions | 仅授权项目/资源；最小 context；研究参考和正式设定明确区分 |
| 创建 | create_chapter, create_character, create_knowledge, create_plot_node, create_plotline, create_foreshadowing, create_event, create_proposal, create_report, create_agent_task | 无隐式正式修改；产生草稿/提案/明确的可审计对象 |
| 修改 | edit_chapter, edit_character, edit_world, edit_plot, edit_timeline, edit_foreshadowing, edit_knowledge, edit_project_structure | 默认仅提案；只有相应授权和作者批准可写正式数据；以目标 revision 防冲突 |
| 管理 | manage_agents, manage_workflows, assign_tasks, manage_agent_permissions, manage_project_settings, approve_proposals, manage_backups | 默认不授予 Agent；涉及作者/admin 明确控制面 |

当前档案 API 仅接受 `read_project`、`read_chapters`、`read_characters`、`read_character_psychology`、`read_relationships`、`read_world`、`read_story_graph`、`read_foreshadowing`、`read_images`、`read_decisions`、`read_research_documents`、`read_branches`。`read_story_graph` 允许已选人物的出场记录、手选剧情线及其内部图和指定区间的事件，不要求也不会授予 `read_characters`；心理资料仍要求 `read_characters`。未支持的能力会被拒绝；世界地图、时间线成员全表、写入与管理能力仍未接入 Agent runtime；伏笔仅接入显式独立授权的只读剧情报告。

## 默认拒绝和人类控制

- 档案 Agent 的作品数据权限默认空；需要的权限逐项授予，运行时还会与用户本次选择的内容取交集。未绑定档案的内置角色只接收作者本次明确选择的上下文，不构成每 Agent 授权。
- create_proposal 可以按任务授权；Agent 提案包含原值/建议值、证据、理由、resource revision、agent/task/project 身份。
- 改正式正文/核心数据需作者审批；破坏性删除需作者当次确认。Agent 不拥有 approve_proposals，不能自批。
- 批量审批逐项展示和决定；批准一项不能级联批准同一任务其它提案。
- 正式写入时再次校验 agent/task/project binding、批准状态、permission、revision；冲突返回冲突，要求作者重新比较，不自动 rebase 覆盖。
- Agent team 只接收被档案许可且本次已选的上下文；后续角色仅接收其权限覆盖前序角色读取范围的产物。仍需把用户主体、资源所有权和工具调用检查接入所有路由。
- 错误、审计、run/task 日志和备份不泄露 API key 或无关正文；凭证以 secret store/安全引用保存，不能明文返回客户端。
- 用户认证、session、API key 加密、限流及防止提示注入的实际工具隔离仍需实现；请求大小限制已实现，但不是这些控制的替代；此权限文档不把规则文字本身视为安全控制。

## 验收负例

未授权读资源、跨作品 ID、伪造角色/Project、把未授权 action 包装在合法工具参数中、Prompt injection 要求越权、Agent 尝试自改权限、自批/直接写正文、旧 revision apply、删除/访问任意文件或注入 SQL 均必须由后端拒绝并留下不含敏感内容的可追溯结果。真实模型配置与明确标注的 mock test 均需走同一权限中间层。以上权限能力属于后续 Phase 6–7；未通过测试前不应启用生产 Agent 写入。
