# NovelOS 系统架构

## 节点结构命令与级联恢复

node-operations 与 edge-operations 共享完整图版本清单检查和连线恢复凭据校验。节点原子删除返回全部关联连线的墓碑，节点历史私有索引绑定精确边集合；恢复前检查最新历史、内容、归属和外部端点，事务覆盖节点、引用、归属、边、审计及版本。备份仅导出标准历史，私有会话凭据不跨副本延续。

plot-node-operations 核对唯一节点增减、连线集合/条件/下一版本、归属与剧情线计数，其余图内容不变。persistNodeStructure 使用独立 AbortController、共享 savingRef 与六类混合历史；创建基线冻结于表单打开，未知回执或 409 后仅刷新且保留草稿。确认写入后的刷新失败关闭草稿，切书和离页只取消等待，不声称撤销服务器提交。节点复制与剧情线结构仍未进入混合栈。

## 连线结构命令与删除凭据

plot_operations 定义严格的整图版本清单与 create/delete/restore 联合；edge-operations 路由以 BEGIN IMMEDIATE 串行写入。仓储复用现有创建、删除和历史恢复，只返回已验证的逆操作；删除凭据绑定版本历史 ID、内容和修订，当前缺失并不足以允许恢复，还须为最新删除，避免外窗恢复/再删除后的 ABA 误恢复。

plot-edge-operations 在客户端只接受预期单条边的增减、正确下一版本与逆操作，按 ID 规范化其他节点、备注、引用、归属、线计数及连线进行整图对比。persistEdgeStructure 统一写入/刷新互斥、取消和混合栈。创建基线冻结于打开表单，不因失败刷新而更新；已确认写入和未知结果分别提示。现有节点新建/删除尚未进入结构命令。

## 剧情线归属命令与草稿基线

plot-graph-history 将 assignment 作为第四类逆操作，只复制节点 ID 与排序归属 ID。checkedPlotMembership 复用节点可写回执核验并验证同书成员集合；canRetainPlotMembershipHistory 核验整图集合、版本、其他节点归属与各线计数，仅预期变化才能保留历史。

persistNodePlotLines 使用共享 savingRef 和独立 AbortController，覆盖写入、完整图刷新、逆操作入栈及迟到回调屏蔽。assignmentDraft 在第一处勾选冻结原节点和 revision，刷新不改基线，勾回原集合或显式还原才清理。未保存草稿阻止切节点、筛选及图结构修改，按钮与函数双层保护删除入口；冲突只刷新，确认已写但刷新失败独立提示。节点/连线新建删除仍未纳入逆操作。

## 连线编辑命令与条件快照

plot-graph-history 将连线编辑作为第三类逆操作，显式复制端点、类型、文字条件及递归条件树；exists 不复制无意义的可空 value，从而兼容服务器回执并保持嵌套结构及子项顺序。只读显示名、ID、时间戳和 revision 不进入可写快照。

persistEdgeEdit 覆盖写入、回执核对和整图刷新，使用独立 AbortController 与共享 savingRef。回执精确匹配目标和内容后，再核验其他节点、连线与剧情线未变化才压入逆操作。草稿基线固定，冲突只刷新；切书/卸载中止旧请求，旧回调不能覆盖或解锁新保存。表单在保存时 inert，节点/剧情线草稿及未保存归属不能打开连线编辑。结构新建/删除及归属仍未纳入逆操作。

## 剧情图视口与模型坐标

plot-graph-viewport 提供倍率边界、宽高适应和中心滚动计算；plot-zoom-stage 按缩放后的尺寸占位，内部画布以左上角为原点缩放，避免缩小时留下未缩放尺寸的滚动范围。拖动以实际画布边界反算坐标，不改变服务器位置语义。

倍率使用当前组件 state/ref 即时互斥并在切书时清理，不进入逆操作栈。保存和拖动期间禁用视图控件；空图/加载/错误保持未缩放占位。视口独立滚动，紧凑按钮随窄屏换行，不拦截滚轮或浏览器快捷键。

## 节点编辑命令与混合历史

plot-graph-history 将布局位置和节点编辑定义为两类逆操作，快照只复制可写字段、坐标、四项备注及引用，不复制只读目标标签、修订或成员权限。advancePlotHistory 按时间顺序维护至多 50 项，新增操作清空 redo；原生输入撤销不进入命令栈。

persistNodeEdit 以独立 AbortController 和共享 savingRef 覆盖写入、回执、刷新，切书/卸载后旧回调不能改图或解锁新请求。checkedPlotNodeEdit 核对下一修订及完整内容，canRetainPlotHistory 再核对整图的目标变化、其他节点及边/线版本；只在一致时压入逆操作。失败只读刷新，已确认成功与未知结果分开提示。节点新建/删除、连线及归属尚未纳入逆操作，执行这些操作会清空既有栈。

## 布局写入通道与会话生命周期

persistLayout 统一自动布局、拖动及位置撤销/重做，以 savingRef 立即互斥、AbortController 标识当前请求。checkedPlotLayout 在应用响应前核对作品、完整节点集合、精确版本及请求坐标；仅有效回执更新画布与位置历史，缺失备注仍按节点 ID 从此前快照补齐。

失败仅触发只读刷新并清空位置历史，不自动重试写入；失败刷新期间继续互斥。切书或卸载取消旧控制器并清理拖动，旧响应不能覆盖状态、推送通知或解除新请求锁。编辑草稿与未保存归属禁止布局；输入区不劫持原生撤销。位置历史仍限当前会话最多 50 项，不是完整图编辑命令日志。

## 伏笔与剧情引用闭环

伏笔仓储的 TARGET_MODELS 为人物/设定、事件、时间线、剧情节点与剧情线提供统一同书校验，剧情删除在写历史之前检查反向伏笔引用。0046 扩展原关联表 CHECK，v28 作品包按类型验证并重映射，不改变节点备注或模型密钥边界。蓝图字段解析、目标快照与运行提示同步支持两个新类型；预览键绑定目标 revision，旧确认整批失败。

前端继续使用紧凑玻璃关联行和冻结草稿，目标候选按类型排重。剧情图合并显式节点与节点反向引用，剧情线仅显示明确链接，不推断其全部节点都被伏笔关联。只读报告合并两方向节点编号，剧情线编号独立列出；额外 read_story_graph 才允许传递编号，read_foreshadowing 不隐式扩大读取权限。

## 伏笔草稿与请求隔离

foreshadowing-draft 白名单复制可写字段和链接，隔离只读标签及服务器 revision；工作台独立保存 editId/editRevision/baseline，不因刷新而改变编辑目标。共享导航 guard 保护切书、主菜单与剧情分区，局部操作复用丢稿确认；mutationRef 即时互斥，AbortController 隔离读写及卸载回调。写入回执先校验作品、记录及下一版本，再更新界面；异常保留草稿并提示核对。

## 伏笔只读审查

foreshadow_report_sources 仅在剧情报告具有独立 read_foreshadowing 时运行，按本书查询伏笔与反向节点关联；额外 read_chapters 才读取直接关联章和完成进度。进度来源与正文来源共同参与 digest，但不展开无关完成章正文。通用上下文过滤同步移除无权接收的章节和剧情关联，反推 capability 包含各证据域，防止后续产物传递隐式扩权。沿用报告预览、提交及 worker 前后复核，不注册写入工具，Agent 建议不等于作者正式回收。

## 人物移动与地点时间核对

timeline_locations 按同书角色/地点与精确关系构造移动链和地点观察。仅比较显式 world_time_order；缺排序或不唯一端点的移动使该人物整条链停止断点推断，同序多移动会切断前后比较。多地点观察仅提醒核对时间粒度、地点包含关系与平行叙事。报告仍按严重度稳定限量、可定位，生成器串接不预先物化全部结果，无自动补路线或状态回写。

## 人物生命时间与只读报告

timeline_lifecycle 按同书角色和显式事件关系聚合生命边界，仅比较世界排序值。多出生/死亡事件不任选其一；缺排序和同值作为待核验提醒。timeline-conflicts 按 error/warning/info 稳定保留最多 2500 条，高级别结果不被早到信息挤掉。无自动重排或回写。前端可展开、刷新和跳入本书事件；编辑草稿保留最初 revision，刷新上下文不能解除并发保护。工作台按书挂载，卸载使未完成请求失效。

## 整书蓝图跨工作区恢复

备份只读取可携带的蓝图创作字段。恢复使用外层事务，重映射作品和蓝图 ID，保留独立的草稿和正式快照；不继承档案、连接、授权或执行记录。生成前再次校验阶段分工。调整分工需要作者确认，并在版本锁内复查空闲状态和本机可用档案；仅保存新分工和版本，冲突不自动覆盖。

## 从正式蓝图建档

生成、审阅、发布、建档是分开的动作。blueprint_entries 只识别已发布模块中的受限标题和字段，blueprint_adoption 计算重名、格式警告及可选项。界面按作品和双修订号管理选择，提交仅传键，不信任客户端提供的正文。服务端在同一写事务中重新解析并校验整批，调用实体、地图、人物关系或剧情图仓储，记录摘要审计。冲突时撤销本次选项并刷新，不自动重试。

blueprint_chapter_fields 校验正式分卷、章节标题与逐行摘要。blueprint_chapters 绑定蓝图双版本、目录修订、目标卷及同名章节历史计数，按正式稿而非勾选顺序创建空白章节。VolumeRepository.append 在同一事务按新目录修订追加卷与新章归属，保留已有目录与正文。

blueprint_assignments 通过 blueprint_targets 唯一解析同书章、角色、节点与事件。assignment- 键绑定蓝图双版本、原条目、目标 ID 与修订及出场历史。确认时按组追加计划出场、节点和事件引用；共享目标只更新一次版本，任一写入或审计失败撤销整批。前端核对正式章节分配原文，忽略代码围栏示例，确认框列出精确目标；只有选择分配才发送 confirm_assignments。

blueprint_clue_fields 仅解析伏笔白名单字段。blueprint_foreshadowing 按类别批量匹配同书目标，clue- 预览键绑定作品、蓝图双版本、条目、关联目标 ID 及修订、伏笔更新与删除审计计数。确认时复查，复用伏笔仓储在同一事务创建未回收记录和关联。

blueprint_time_fields 校验事件、时间线的字段和范围，blueprint_timelines 解析同书唯一引用。event- 和 timeline- 预览键绑定作品、蓝图双版本、条目、目标 ID 与修订、同类修改和删除审计计数。确认时重新解析并在同一事务建立事件引用或时间线成员。

blueprint_edges 按同书唯一节点解析有向连线，预览键包含蓝图双版本、条目、端点 ID 和修订号、同向同类型历史数及禁选状态。确认时复查并调用剧情图仓储，条件说明不转为条件表达式。

blueprint_nodes 按本书现存剧情线解析多线归属，选择键关联蓝图双版本、目标 ID 和版本、同名节点历史次数与阻止状态。写入时分配画布位置，在创建节点的同一事务中保存初始归属。新节点不覆盖原稿、不自动连线。

blueprint_maps 仅解析有界的区域和地点纯文本，按行分组生成多边形、标记和独立文字。地点绑定以本书唯一名称解析，选择键包含正式来源、绑定目标 ID 和版本、同名地图历史和本书删除计数；冲突需重新选择。地图文档与用户手绘地图共用校验、历史和备份机制。

blueprint_relationships 只用本书中唯一姓名匹配已有角色。关系选择键绑定作品、蓝图双版本、条目、两侧 ID 与修订号、历史创建次数及阻止状态，按进程生成，重启后须刷新。写入时在事务内复查，双边历史与建档审计共同提交或回滚。

## 协作中的研究资料

研究资料选择器按作品维护分页、筛选与修订引用。切书清空选择并丢弃迟到的响应。run_context 只解析明确选择的同书资料；创建时在锁内复核版本，按角色冻结接收资格。执行器将外部参考与待确认材料标为不可信，按实际材料所需权限过滤下游依赖，不能通过其他角色转发给无权接收的模型。

## 剧情节点复制

剧情图检查器仅提交源版本。写事务锁内重读本书源快照，校验关联，分配名称、位置和独立 ID，沿用新建节点与归属写入逻辑。加载整图时批量装配剧情线归属，与详情共用本书节点计数。成功刷新后选中副本，版本冲突只刷新，不自动重试。

## 单书剧情等级

剧情图工作台以作品 ID 隔离等级编辑状态，节点、检查器和选项共用展示配置。后端按作品与修订号原子插入或更新；保存冲突后显示新配置与本地草稿，由作者决定放弃或重新提交。等级名称与位置不替换图数据、历史或条件中的等级代码。

## 剧情上下文预览与提交

前端按作品和选择取消过期请求，预览失败只回退到目录，不复用旧提交凭据。run_context 先取本书目录，再只读选中正文和实体；story_context 按剧情线成员集合取内部边，按单一排序轴取闭区间。预览在同一读事务生成来源清单；创建在作品写锁内重算选择与实际材料的 SHA-256，并在同一事务复核角色授权和模型可用性。冲突不产生任务，已排队的任务从冻结材料取用。

## 实验分支报告取材

报告目录只取分支头和首版条目清单，未建分支的作品不追加目录查询。branch_report_sources 由首版清单计算所需能力并核对最新版本，再读取对应实验稿和内部连线。权限不足不读取稿件，快照条目与清单不符时拒绝分析。分支修订参与预览和结果校验；不查询原作品正文，不依赖正式稿的当前状态，不调用合并逻辑。

## 分支隔离与合并

BranchRepository 在单一读快照中投影正式稿、基线与实验稿。写事务先取得 SQLite 写锁；创建和复制冻结条目与内部边，后续只追加分支版本。更新基线不写正式数据。合并先验证整批引用和双方版本，再通过原领域仓储写入指定字段，保留其他元数据、关系、版本和审计。分支面板保留未保存的其他草稿，切书、切分支和离开前检查未保存内容。

## 知识与研究跨库检索

同一只读事务内按作品、来源和状态筛选候选，再分页提取受限摘录。章节、节点与剧情线仅读当前记录，按完成状态区分正式和待确认，无确认状态的剧情线只归待确认。实体、决策和三类创作来源使用稳定文档编号，研究资料沿用显式整数主键。HybridRetriever 可注入 EmbeddingProvider、VectorIndex 和 Reranker，默认关闭；以作品、来源类型、对象 ID、修订和类别组成候选键，排名融合及摘录查询均限当前候选。内存余弦索引用于验证适配接口，并非已部署的语义服务。

## 分析报告执行链

预览在同一只读事务内解析目标、档案与来源，以有序材料、分析范围、重点和非敏感配置生成快照。提交持有短写锁重新装配并核对快照，事务提交后调度。worker 以条件更新领取任务，在模型调用前后重新核对，模型请求期间不持有写事务。单次含系统提示最多 5 万字符、估算 1.6 万 tokens；首轮最多 128 片，按序处理、逐层合并，超预算明确拒绝。预估不包含后续汇总。取消或重启中断后，旧 worker 无法提交结果。报告与正式作品写入分离。

## v1.5.6 受限中断 run 续跑

协作页与编辑器选区 AI 可将 PNG/JPEG/WebP 作为 base64 data URL 发往同源 `/api/runs` 或 `/api/chapters/{id}/assist`；API schema 校验数量、单张/总大小、图像解码、格式一致性及像素上限。编辑器图片只在当前请求内存中传给模型，不进入章节、SQLite、run/task、审计、日志或响应；Responses 请求使用 `store=false`。此功能不提供持久媒体资产库，也不保证上游模型服务的留存策略。

Agent run 的档案能力在任务创建时冻结，运行时与作者本次选择的上下文求交集；各任务的项目、章节、人物、关系、世界观、剧情资料和图片输入按 capability 过滤，并按前序实际读取范围过滤可传递产物。v1.5.6 允许本版本新建、未含瞬时图片的合格中断 run 显式创建独立续跑 run；旧记录默认关闭，续跑前重新校验作品、活动 run、Agent/Provider revision 和当前密钥，保留原记录与已完成产物。能力仍只覆盖本机 Agent 上下文装配，不是身份认证、全站授权、写入审批或持久化 DAG。

## v1.4.20 运行路径（已发布）

写作、作者资料、模型设置、初始化读取/统计、审计查询和 Agent run 生命周期使用 SQLAlchemy 仓储及 UnitOfWork。档案可绑定到固定角色；任务创建事务将所选档案的 revision、指令、模型、参数和失败策略写入独立快照，档案后续编辑不改变既有任务。模型请求在事务之外运行；run/task 状态用条件更新保护取消后的迟到写入，Agent 支持停止、最多三次重试和失败后继续。v1.4.19 已支持采用部分成功任务的非空产物，不将失败/跳过文本写入正文；没有成功产物仍拒绝采用。备份和种子/迁移初始化保留旧 SQL 路径；身份/权限和可恢复工作流仍未实现。

本规范同步至 v1.7.7。Agent 档案支持全局/作品范围、受限只读 context capability 与命名 Provider 绑定；Provider 独立保存非敏感连接配置，密钥只通过本机 secret reference 读取。协作图片在 UI 与服务端均按同一角色的真实密钥可用性和 `read_images` 权限判定；无接收角色时后端在 run 提交前拒绝。身份认证、成员 ACL、通用逐工具授权和写入审批仍未实现。Phase 0 文档基线之外各阶段仍部分实现、待开发或待验收。规则正文证据在世界知识库规则详情中读写并显示过期状态；世界观冲突检查仅注入显式选择规则当前有效的作者正文依据。影响分析保留来源 ID、字段与修订号，正文名称命中为待核验候选。事件/多时间线包含世界、叙事、作者时间及有序成员；伏笔工作台包含列表、网络、章节时间线和超期提示。剧情图包含独立剧情线/多线归属、跨域关联、白名单条件只读评估、结构/一致性报告、自动布局、会话位置撤销及对象历史恢复。章节历史使用 `chapter_versions`；作品备份使用 v27 JSON/安全 ZIP，兼容 v1–v26；Alembic head 为 `0045_plot_node_notes`。

## 本轮目标请求与数据路径

~~~text
Next.js 桌面工作台 / 编辑器 / 备份与模型设置
     │ 共享 react-markdown + remark-gfm 阅读/预览；保存 Markdown 源文本
     │ src/lib/api.ts，同源 /api
Next.js rewrite → FastAPI 127.0.0.1:8787
     │ main + api/{writing,profile,backups,audit,timelines,foreshadowing,plot}（模板活动路由退役）
     │ repositories / UnitOfWork / services（writing、characters、maps、world_rules、timelines、agent_runtime、model_provider）
     ▼
core/database.py → SQLAlchemy Engine / Session（写作 CRUD）
     │ ORM 映射 / repositories / UnitOfWork
     ▼
SQLite：novels / chapters / chapter_versions / snapshots / chapter_deletion_archives
        entities / entity_versions / notes / 人物领域表
        world_maps / world_map_versions / world_rule_evidence / foreshadowings
        runs / tasks(agent_profile_snapshot_json) / agent_profiles / agent_providers / settings / writing_log / audit_events
        story_events / story_event_references / story_timelines / story_timeline_events
        story_plot_nodes / story_plot_edges / story_plot_node_references
        story_plot_lines / story_plot_node_lines
        story_plot_node_versions / story_plot_edge_versions
        project_types / novels 模板列（仅旧备份兼容）
        Alembic 0001_initial_schema … 0029_run_recovery / alembic_version
~~~

写作 CRUD、人物领域、地图 CRUD/历史、世界规则正文证据、故事事件/时间线、伏笔和剧情图已 ORM 化并使用 repository/unit-of-work；其他 API 路由仍有 raw SQL，数据库 schema 由 Alembic 管理，迁移不是自动生成。事件引用、timeline scope 和伏笔关联目标在写入时检查作品归属；删除入口保护或清理已知关联。章节删除已提供影响预览、revision/目录/影响摘要确认、完整归档及恢复，恢复时重验关联并返回无法重建的警告。规则证据由作者手工标注，不包含自动语义一致性分析；SQLite 是唯一实现的数据后端。

main 保留启动、bootstrap、模型设置及 run 接口；写作 CRUD 已拆到 writing router 与 SQLAlchemy 仓储，执行逻辑在 agent_runtime，备份/审计/资料各有模块。`model_provider` 同时服务 Agent 生成与连接测试，按保存设置选择 Responses 或 Chat Completions，并处理流式与非流式响应。API Key 保存于被 Git 忽略且权限为 0600 的 `.env.local`，兼容迁移旧 SQLite Key。模板 UI、新建/修改处理和整个 `/api/project-types` 活动路由族已撤下；遗留模板数据仅供旧备份兼容。这是增量拆分，尚未达到所有领域均完整分层。

### 剧情历史与恢复事务

`0025_plot_graph_history` 为节点/连线建立独立历史表，只对作品建立级联外键，不对活动对象建立外键，保留已删除对象的身份与快照；不回填迁移前历史。更新、删除、归属/布局变化及恢复前归档被替换状态，`source` 表示归档操作。删除节点时先归档相连连线，再删除活动数据。`0026_agent_profile_novel_scope` 为 Agent 档案增加可空作品外键；既有档案保持全局共享，作品范围在创建后不可变，run 创建时拒绝跨作品档案。`0027_agent_context_capabilities` 增加默认空的只读 capability 配置，并随任务快照冻结；runtime 按档案权限与本次手选上下文过滤输入和跨 Agent 产物。`0028_agent_providers` 增加命名 Provider 并用 `provider_id` 绑定档案；任务快照记录安全配置和密钥引用，不保存密钥值。该边界不提供用户身份、团队隔离或通用工具授权。

恢复现有对象必须提交当前 `expected_revision`；已删除对象用空请求恢复，revision 取该对象全部历史最大值加一。恢复校验跨域目标、剧情线和连线端点，不自动恢复相连连线。历史快照、正式状态和审计在同一 UnitOfWork 提交或回滚；已恢复对象从已删列表排除。持久化对象版本恢复与会话位置撤销并存，但不构成全图操作级 undo/redo。错误语义和字段见 API_SPECIFICATION.md、DATABASE_SCHEMA.md。

## Markdown 展示边界（本轮待验收）

主代理统一 `react-markdown` + `remark-gfm` 共享组件，覆盖章节阅读、编辑器分栏预览、笔记/设定阅读及 Agent 输出；基础格式工具栏操作 Markdown 源文本。阅读层不执行原始 HTML，拦截危险链接协议；数据库、快照与导出保留源文本，不做 HTML 回存或内容迁移。该展示安全边界不能代替后端 Agent 权限检查。

## 启动与迁移

应用 lifespan 执行 upgrade_database，将数据库升级至 `0029_run_recovery`，并处理空库示例数据。v1.2.0 的 0001 已建立 project_types、audit_events 及 novels 模板列；保留这些兼容元数据，不做删表/删列或数据清空，也不以启动种入模板恢复活动功能。旧库升级前仍用 SQLite backup API 留存副本；downgrade 禁用，当前不支持 offline SQL 或 PostgreSQL 迁移。`0029_run_recovery` 为既有 run 设置 false 默认值，历史 run 不会被追溯授予续跑资格。

连接启用 foreign_keys；业务 context manager 成功提交、异常回滚。启动启用 WAL，SQLite schema upgrade 使用 `BEGIN IMMEDIATE` 串行化并发服务启动。asyncio worker 仍在进程内；启动时活跃 run 标记为 interrupted。v1.5.6 只允许满足 `0029_run_recovery` 资格、无图片且尚未续跑的本版 run 通过显式确认创建独立子 run；不恢复原进程、不恢复完整 DAG/调度状态。

## 当前横切能力

- core/errors.py 安装统一 error 信封与 request ID，兼容旧 detail；数据库/意外错误返回安全消息。该处理器避免输出原始异常文本，但不代表全系统日志已完成脱敏审计。
- core/request_limits.py 在解析前限制请求：常规 3 MiB，精确 restore 路径 10 MiB，超限 413。未实现全局限流、登录和成员权限。
- genre 仍是玄幻、言情、都市等作品题材；旧模板 schema/值仅在历史备份兼容边界处理，不再参与普通新建/修改作品或活动 API。
- 卷结构基于作品目录修订号一次保存。卷和章节分别归属作品，关联表通过两组复合外键保证同书单卷，调整卷序不移动正文。研究资料只存提取后的文字及引文，导入副本时重建全文索引。
- 剧情节点四项备注仅用于作者编辑、历史和作品包。剧情图导出、模型取材、检索与审计不带入备注。
- v27 备份服务校验蓝图草稿与正式快照、节点备注、单书等级配置、JSON、ID/归属、relation、决策替代链和证据、两类剧情历史快照和实验分支版本链，导出亦校验完整性；旧 v1–v22 包可不含分支。决策恢复保留原始与当前决定、证据及关联，按新 ID 写入并由触发器重建检索，不重放审批。分支恢复重建精确父版本，保留基线、实验文本和内部连线，不调用合并逻辑。副本恢复重映射已建模的活动/已删除对象、历史及嵌套关联/剧情线/端点，条件树仅重映射 `reference.target_id` 的 equals 字符串值，不替换自由文本。历史缺失目标映射为副本独立归档引用，不创建目标、不复连源作品；恢复该历史仍需有效性校验。写入失败事务回滚。没有文件解压或任意目标路径。项目包排除凭证/settings/作者资料/Agent 档案/团队/提案原件/蓝图分工/工作流/分析报告/全局笔记/run；整库迁移快照可能保留这些敏感原始数据。
- audit_events 记录有限操作，与相关写事务联动；不具备认证主体、防篡改、全量操作或工作流审批审计能力。

## 领域演进边界

| 领域 | 当前基础 | 后续目标 |
| --- | --- | --- |
| projects | novels/genre、归档、JSON/ZIP 新副本；遗留模板数据仅为兼容 | 完整生命周期/全域数据交换验收、成员级作品隔离；不再扩展模板 |
| editor | 自动/手动保存、revision、完整 chapter_versions 来源/摘要/标记/diff/恢复；旧 snapshots 单独兼容；上下文容量预览、选区 AI 审阅和 Markdown 阅读/分栏 | 细项交互及完整旅程验收、选区提案逐项/部分审批，不以旧快照数量限制完整版本链 |
| characters/world/plot | 人物档案/动态记录与历史、地图/规则证据；事件/多时间线、伏笔网络/章节视图、只读时间冲突；剧情线/多线归属、条件评估/一致性报告、自动布局/会话撤销、节点/连线历史与已删恢复、单书自定义等级；章节删除归档 | 完整人物/地点时间约束、全图操作级撤销、伏笔直接剧情线关联、语义一致性/跨域影响图与审批批量修改、阶段验收 |
| agents/collaboration | 四角色顺序执行、双协议 Provider、流式/非流式；命名 Provider 独立密钥引用、档案 CRUD 与角色选择、冻结 prompt/model/受限参数/失败策略；stop/retry/continue、部分成功成果采用、受限中断 run 续跑 | 身份和所有者边界、通用逐工具 capability、分层记忆、跨域审批、团队恢复和完整调度验收 |
| research/analysis | 灵感及写作字数统计 | 研究文件、FTS5/向量接口、证据报告、决策、Branch/Fork/Merge |
| storage/security | SQLite 迁移备份、项目 JSON 新副本、请求边界、写作域 ORM/事务仓储、本机密钥文件 | 其余路由 ORM 迁移、完整权限/密钥治理、恢复演练、完整资产包和安全验收 |

目标写入流为：资源归属/身份/capability/revision 验证 → 草稿或提案 → 作者逐项审批 → 事务写入正式数据及版本/审计。已有章节提案审批和工作流人工审批。直接采用协作成果不等于通用审批；身份和作品成员权限、逐工具授权、跨域提案及全量验收仍待推进。

## 本地进程与验证

scripts/serve.py 启动 loopback Next.js 2527 与 Uvicorn 8787。--dev 开启 Uvicorn --reload；Next 开发使用 .next-dev，生产 build/start 使用 .next，因此开发运行时可以构建生产产物。脚本拒绝复用已占用端口；这不表示两个完整服务实例能共享这两个端口同时启动。

历史后端、TypeScript、构建及局部浏览器检查只作为对应版本证据，不替代当前版本验证。全量测试、迁移、构建、恢复/并发与端口健康结果按实施计划实际记录；此文档更新不声明完整 Phase 或 DOCX 旅程完成。应用补丁号达到 20 后下一个版本推进次版本并归零：`1.5.20 → 1.6.0`，作品包格式独立递增。详见 [REQUIREMENTS_TRACEABILITY.md](REQUIREMENTS_TRACEABILITY.md)。
