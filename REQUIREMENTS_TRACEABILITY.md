# NovelOS 需求追踪与验收矩阵


题材修复补充：新建/作品设置共用 GenrePicker，书架卡片与分类、编辑器读取同一 genre；类型改名后失效的书架筛选回到全部。额外 1 项真实 API 集成检查通过，涵盖创建、修改、书架读取及备份恢复后的题材一致性；TypeScript 检查通过，未进行浏览器复验。

## 基线与状态规则

v1.2.0，2026-12-13；需求源 work/novelos-requirements.txt，保留完整27部分、36步最终验收和24项交付物。完整DOCX来源需求仍未完成；Phase0文档基线完成，Phase1仍进行中。

主代理实际工具证据：migration5+workflow8+project type4+backup/error13+requestlimit3，共33 tests通过；TS/build通过。按改动范围分次进行必要检查，无浏览器复验；新增API/UI待用户验收。

“部分”表示有实际功能但未满足整项验收；“未实现”表示无对应实现；“待验收”不得当作通过。桌面用户优先，desktop only；移动端不列为交付项。类型字段是typed定义列表，不是通用JSON Schema。原范围不因分期删除。

## 27 部分逐项追踪

| ID / 源章节 | 必须保留的验收范围 | 当前现状 / 缺口 | 阶段 / 验收方式 |
| --- | --- | --- | --- |
| RQ-01 / §1 产品定位 | 作品、人物心理、世界地理、分支剧情、故事时间、伏笔正文、Agent 团队/工作流、审批、版本、研究/知识与分析须有真实跨域连接；桌面/本地优先、作者决策、Schema 扩展、重要变化可追溯，不得用静态页冒充。 | 现有桌面工作台、编辑器及有限作品/设定/灵感/Agent API；其余领域及真实跨链接未建。 | Phase 0–10；完整 journey 与跨域 FK/导航验证。 |
| RQ-02 / §2 开发前检查 | 目录、依赖、前后端/API/数据/配置/Git 审计；保留视觉和技术栈，文档/恢复/测试/diff 留证。 | Phase 0 十份文档与需求矩阵已建立；v1.2.0 按实际代码和工具验证更新，不以文档替代产品验收。 | Phase 0 文档完成；所有工程阶段继续遵守审计与验证要求。 |
| RQ-03 / §3 技术与架构 | 延续 Next/React/TS/Tailwind、FastAPI/Pydantic；SQLAlchemy/Alembic、SQLite 默认、未来 PostgreSQL；本地文件/备份、Provider adapter、FTS5/向量接口、SSE、后端分层。 | SQLAlchemy Engine + raw SQLite Row/SQL，Alembic 0001 自动升级/旧库备份；writing router、Agent runtime 已拆分。无 ORM models/完整仓储、FTS5/SSE/Provider adapter。 | Phase 1 进行中；后续 Phase 6 provider、Phase 9 search；不把连接管理描述成 ORM。 |
| RQ-04 / §4 作品管理 | 完整作品字段/生命周期、归档/复制/导入导出/备份；内置类型及自定义；图标/描述、9 类字段、默认/可选模块、章节/Agent/workflow 模板和独立空间。 | 7 内置模板+自定义已实现，9 typed 字段、revision/值校验/已存兼容、CRUD/归档与 UI、项目 JSON 备份。schema_json 为字段列表，非通用 JSON Schema。图标/模块/默认章节/完整复制导入导出未完。 | Phase 1 基础已落地但仍进行中，新 UI 待用户验收；Phase 2 模板与完整导入导出，Agent 默认配置依赖 Phase 6–7。 |
| RQ-05 / §5 Agent Studio | 无限量自定义 Agent/Provider/密钥引用/模型参数、行为与分层记忆/能力；每次工具检查 RBAC+capability；Agent 团队职责/依赖/并行/失败策略；结构化上下文任务；七阶段 Book Blueprint、分块审批/重生成/拒绝/保存、任务持久化中断恢复。 | 固定四角色顺序 pipeline、模型设置、local fallback、run/task/cancel/apply；没有可配置团队、权限边界、工作流 DAG/恢复、提案审批或 Blueprint。local fallback 不是模型执行。 | Phase 6 Agent/provider/team/permission；Phase 7 workflow/approval；Phase 8 Blueprint。按未授权/恢复/作者草稿审批场景验收。 |
| RQ-06 / §6 人物 | 可扩展基础档案；14 区域人物详情工作台；荣格八功能含证据且不宣称科学测量；分离 OCEAN 数值/证据/历史与独立八字历法时区模块；自定义动态心理状态/快照/原因；实时位置/时间/阵营/行动/目标/心理/知道与不知道/关系/事件/下次出场；交互且允许双方认知不同的关系图/历史。 | 仅 entities kind 角色与自由文本；无人物、心理、状态、知识边界、关系表/视图或人物 Agent 报告。 | Phase 3。分别核对模型/证据/状态 history/FK，执行非对称关系和时间状态 UI/API 测试；验证八字时区/缺失时间和心理模型互不混存。 |
| RQ-07 / §7 世界观 | 分类/状态/范围/关联/版本知识；可编辑矢量地图 SVG/底图导入、绘制/编辑/缩放/平移/图层/撤销重做/导出；独立特征及地理/行政/政治/文化/历史/剧情/自定义图层；区域实体绑定；结构化世界规则；变更影响列出相关所有对象但作者批准后才更新。 | 仅有限 entities 角色/地点/设定 CRUD 和卡片列表；无版本化知识、SVG 地图、规则引擎、影响关系/分析。 | Phase 4。验收每个地图区域/图层独立编辑可重开，绑定跨域查询，规则检索证据和影响列表；确认前关联数据不变。 |
| RQ-08 / §8 剧情 | 有向图、多前驱汇合、多剧情线归属；完整节点字段/类型/等级、自定义级别；连接/分支合并/条件/互斥/平行线/多结局/布局/导出/撤销重做；安全声明式 AND/OR/NOT；一致性报告提供节点证据。 | 无 plotline/node/edge/condition 数据、画布和分析。 | Phase 5。集成图保存/加载/汇合/条件/并行分支/undo 与安全校验测试。 |
| RQ-09 / §9 故事时间线 | 分开故事世界时间、读者叙事次序、作者创作时间；全局/人物/地点/剧情/事件/平行线、闪回/预叙/跳跃；事件可属多线；能检测冲突且出生/死亡/移动/事件参与一致。 | 无 timeline/event 实体或时间冲突检测。 | Phase 5。构建跨时间线事件，测试排序冲突、地点/生死约束及叙事顺序与世界时间分离。 |
| RQ-10 / §10 伏笔 | 独立记录标题/描述/埋设和回收章节段落/表层和真实含义/人物剧情关联/状态/重要度；列表、图、时间线、超期提示和 Agent 建议；正式回收不可由 Agent 自行确认。 | 无 foreshadowing 数据、UI、关联或 Agent review。 | Phase 5；验证全字段关联、超期报告有证据、Agent 建议不改变正式状态。 |
| RQ-11 / §11 编辑器 | 保留现有 editor；Markdown/富文本、自动和手动保存、统计、目录/段落定位/全文 search/hotkey/fullscreen/multiview/reorder/diff/history/restore；选中文字 AI 辅助六种动作且接受/部分接受/拒绝/编辑/重生成；每正式保存可追来源并 version diff；乐观锁及恢复新版本；用户选择上下文并看来源/长度/token estimate/排除项。 | 现有 Markdown textarea/章节目录、约 900ms autosave、快捷键 Ctrl/Cmd-S、局部 undo/redo、revision 冲突、最多 25 个快照预览/恢复、字数和 Markdown export。无富文本、搜索/多窗/重排/diff/完整版本 provenance/AI selection 提案/context manager。恢复快照目前把内容载入编辑态并等待自动保存，需验收新版本链。 | Phase 2。验证保存/重载、版本 diff/恢复新 revision、过期冲突、上下文 allowlist/token 可见性及 Agent 提案逐项控制。 |
| RQ-12 / §12 知识与研究 | 作品内部知识与外部研究分区；支持 Markdown/TXT/PDF/DOCX、标签/分类/引用/关联；SQLite FTS5 与向量 provider/interface 演进；正式/待确认/外部资料区分，引用不自动成为 canon。 | 当前通用实体/灵感卡与 agent 使用整章/设定；无分离研究库、文件上传、引文、FTS5、语义检索或资料信任标签。 | Phase 2 项目知识基础；Phase 9 研究库/检索。上传格式/隔离/索引与正式设定转换需独立测试。 |
| RQ-13 / §13 提案审批 | 提案含 agent/task/目标/修改类型/原因/前后内容/证据/时间/状态；支持 approve/reject/revise/partial/reanalyse；apply 校验 revision；批量逐项审批，不能任务级隐式全批。 | run apply 一次保存 run 结果为笔记/章节草稿；没有 Proposal/Review/Diff/状态或逐项审批。现有 apply 不等于提案系统。 | Phase 7（依赖 Phase 6/版本底座）。正常/冲突/逐项批处理/审计集成测试。 |
| RQ-14 / §14 工作流 | 持久化任务分配/依赖/顺序/并行/条件/失败重试/取消/暂停/恢复/超时/日志；Agent Task、User Approval、Condition、Parallel、Merge、Search、Retrieval、Report、End 节点；可视化编辑、校验、拒绝环依赖/越权节点，重启可恢复。 | runs/tasks 持久化表、API 查询/取消，但执行仅进程内 asyncio；重启将 active 任务标记 interrupted；无 DAG/暂停/恢复/可视化/依赖/边权限。 | Phase 7。进程重启恢复、 DAG 校验、并行失败/取消及越权节点集成测试。 |
| RQ-15 / §15 分析中心 | 写作目标/字数/频率/章节；人物出场/篇幅/关系/弧光/状态；剧情线/节点/转折/分支/伏笔/停滞；节奏/冲突密度/视角/对话比例/场景切换；依据可解释，Agent 报告可存档比较追踪。 | 已有统计汇总今日字数/目标/周字数/连写天数/章节数；无其它领域指标/证据报告/历史比较。 | Phase 9。指标复核与数据来源、样本边界、主观 Agent 报告区分验证。 |
| RQ-16 / §16 决策记录 | Decision Log 记录原始/修订设定、原因/作者决定/人物章节节点提案关联及 Accepted/Rejected/Revised/Superseded；Agent 可查历史，不能无新证据重复推翻否决。 | 无 decision log 与否决建议历史。 | Phase 9。决策检索及同一否决建议去重/新证据例外测试。 |
| RQ-17 / §17 平行世界 | Branch/Fork/Merge、替代命运结局、隔离比较和独立 Agent 分析；实验变更不进入正式世界，合并前作者显式选择/审核。 | 无 branch 或差异/合并模型。 | Phase 9。跨分支隔离、冲突比较、未经确认拒绝合并测试。 |
| RQ-18 / §18 工作台/导航 | 全局 dashboard/Agent/workflow/研究；项目全部领域导航与活动/审批/冲突/失败/伏笔汇总；系统模型/权限/工具/存储/备份/审计/外观设置。 | 既有书架/工作台/Agent/World/外观/资料，新增类型管理与备份面板、创建/管理 typed 表单；其余域与审计管理 UI 未完。 | Phase 1 新 UI 待用户验收，无浏览器复验；Phase 2–9 按真实领域数据逐步验收。 |
| RQ-19 / §19 视觉/交互 | 延续沉浸、克制的现有风格，局部 Liquid Glass，编辑可读，动效适度/尊重 reduced motion；桌面目标 Mac/Windows 大屏 1440/1600/1920；控件、菜单、表单、加载/空/错状态行为真实。按用户指示 desktop only，不要求手机 UX。 | 已有既定风格和组件，作者资料/外观控件功能存在；未逐页证明所有按钮可用、无障碍/键盘/reduced-motion 或所有页面状态达标。 | 每个 UI 阶段；用真实桌面尺寸与键鼠流程检验，不以手机布局取代桌面交互。 |
| RQ-20 / §20 数据模型 | 保留完整 User/Project/Member、ChapterVersion、人物心理/状态/关系、知识、世界地图、剧情时间线、Agent/权限/团队/DAG、提案/审计/决策、研究/备份/event 模型要求，FK/版本/删除/迁移规则可验证。 | 11 张业务表加 alembic_version；新增 project_types/audit_events，novels 类型列；SQLAlchemy 连接管理及初始迁移已实现。无 ORM models，完整领域对象仍缺。 | Phase 1 进行中；Phase 2–9 各域关系化，迁移/FK/并发/生命周期持续验收。 |
| RQ-21 / §21 安全可靠 | 认证/项目隔离/Agent 权限/密钥/参数/尺寸/限流/上传/路径/日志/事务/并发/恢复/备份/审计及 prompt injection 边界。 | error/request ID、3 MiB/10 MiB 限制、类型 revision、备份结构/关系/副本事务、有限 audit 已实现。无认证/ACL/capability、key 加密、全局限流、完整上传与日志审计、DAG 恢复。整库迁移备份含敏感原库数据。 | Phase 1 仍进行中；Phase 6–7 工具授权和审批；Phase 10 全面安全验收，不因局部已测而删除剩余要求。 |
| RQ-22 / §22 导入/导出 | JSON/Markdown/TXT/ZIP 完整包含 manifest、各领域对象、versions/assets；校验 schema/完整性/重复 ID、冲突预览与显式处理，无默认覆盖。 | Markdown 导出+项目 JSON v1 副本恢复已实现，含当前章节/快照/实体/作品笔记/类型；排除 key/profile/global note/run，外部 relation 导出409。不含完整域/ZIP/manifest/附件。 | Phase 1 备份基础；Phase 2 完整交换包；Phase 10 全域 round-trip。 |
| RQ-23 / §23 测试质量 | 后端/前端/集成/API/db/provider/授权/审批/版本/audit 全矩阵；TS/lint/build/migration、真实场景验证，mock 不冒充生产。 | 主代理实际执行 migration5+workflow8+project type4+backup/error13+requestlimit3，共33 tests，TS+build通过。无浏览器复验，新增API/UI待用户验收；前端/E2E、完整领域/安全矩阵仍缺。 | 每阶段实际留证；Phase 10 完整矩阵及36步。 |
| RQ-24 / §24 分期交付 | Phase0审计；1架构/DB/错误/备份/项目；2编辑/交换；3人物；4世界地图；5剧情时间线；6Agent权限；7审批工作流；8Blueprint；9高级功能；10全验收，逐阶段留证。 | Phase0文档完成；Phase1迁移/错误/类型/备份/有限审计已落地，但 ORM/完整安全与阶段验收未完。Phase2–10完整范围保留。 | Phase1仍进行中；不能以版本1.2.0或33 tests关闭整阶段。 |
| RQ-25 / §25 最终场景 | 完整36步：自定义作品模板、权限团队、Blueprint、人物心理/关系/地图/剧情/时间线/伏笔、提案diff/批准/新版本/审计/恢复，完整导出后在空测试库重导入验证。 | 当前类型、基础作品、有限版本/事件和JSON副本恢复覆盖局部；完整领域/审批/整书链路未实现，不能判定整旅程通过。 | Phase10按下表逐步实际执行及核对关系数据。 |
| RQ-26 / §26 交付物 | 保留24项源码/模型/迁移/Agent权限/workflow/各域UI/交换/测试/OpenAPI/文档/环境模板及可选Docker。 | 已有工作台、API、SQLAlchemy连接、Alembic迁移、类型/备份、局部测试与文档；完整域、ORM、权限/工作流、全量交换/测试矩阵未完成。 | Phase10逐项文件与真实行为验收，Docker按适用性决定。 |
| RQ-27 / §27 工程边界 | 不删功能/改定位/静态冒充、不绕权限审批、revision不可忽略；困难记录方案；测试失败不声称完成。 | 延续现有技术栈和真实持久化，按v1.2.0实际能力记录；完整DOCX需求未完，新增UI待验收。 | 全阶段适用，核对实际diff、负例、并发、测试与完成状态。 |

## 最终验收场景 36 步

以下步骤均为 Phase 10 必验项目。状态表示审计时的功能覆盖估计，不等同测试执行结果；部分实现步骤仍须验证真实数据库操作及场景链路。

| 步骤 | 可验收动作 | 审计状态 / 证据或缺口 |
| --- | --- | --- |
| 1 | 创建新的小说作品 | 部分实现：有 POST /api/novels 和 UI，须集成串联验证。 |
| 2 | 使用自定义作品模板 | 基础已实现：类型CRUD、9类字段与新建/管理表单；project type 4 tests通过；UI待用户验收，无浏览器复验。 |
| 3 | 输入一句话故事创意 | 部分：run 有 prompt，但无 Blueprint 输入/阶段约束。 |
| 4 | 创建主编 Agent | 未实现：角色固定，不能配置 Agent。 |
| 5 | 创建人物分析 Agent | 未实现：无独立 Agent 配置及人物结构。 |
| 6 | 创建世界观 Agent | 未实现：固定 world pipeline 角色不等同配置实体。 |
| 7 | 创建剧情架构 Agent | 未实现：固定 planner 不等同可配置 Agent。 |
| 8 | 为每个 Agent 分配不同权限 | 未实现：无 RBAC/capability 服务。 |
| 9 | 创建 Agent 团队 | 未实现：无 team/职责/依赖。 |
| 10 | 启动整书框架生成任务 | 未实现：无 Book Blueprint Generator。 |
| 11 | Agent 建立初始世界观 | 未实现：无结构化生成/审批保存工作流。 |
| 12 | Agent 建立人物档案 | 未实现：无 character model。 |
| 13 | 生成荣格八维、大五人格分析建议 | 未实现：无心理模型/证据/建议提案。 |
| 14 | 创建人物关系网络 | 未实现：无关系实体/图。 |
| 15 | 生成世界地图初始数据 | 未实现：无 map/feature 数据及编辑器。 |
| 16 | 创建主线和多条支线 | 未实现：无 plotline。 |
| 17 | 生成多分支剧情图 | 未实现：无 node/edge/graph editor。 |
| 18 | 建立故事时间线 | 未实现：无 timeline/event。 |
| 19 | 建立伏笔记录 | 未实现：无 foreshadowing。 |
| 20 | 生成章节大纲 | 部分：固定 planner 可输出文本，但不生成结构化、可关联且审批的 Blueprint 章节大纲。 |
| 21 | 作者审核初始框架 | 未实现：无 Blueprint 模块级审查/确认。 |
| 22 | 作者修改一名人物 | 未实现：无角色工作台。 |
| 23 | 人物关系网络同步显示相关变化 | 未实现：无关系模型/UI。 |
| 24 | 作者打开地图编辑区域 | 未实现：无 SVG 编辑器。 |
| 25 | 作者修改一个剧情节点 | 未实现：无剧情节点。 |
| 26 | Agent 对第三章进行连续性审查 | 部分：固定模型 pipeline 可接收 prompt，但无上下文管理器、权限选择或节点/证据关联。 |
| 27 | Agent 提交正文修改提案 | 未实现：输出采用并非有 diff/审批的 proposal。 |
| 28 | 作者比较修改前后文本 | 未实现：无 proposal diff UI。 |
| 29 | 作者批准提案 | 未实现：无逐项审批服务。 |
| 30 | 系统创建新的正文版本 | 部分：章节保存会做快照/revision；尚未证明“批准提案→新版本”的同一链路。 |
| 31 | 审计日志记录操作 | 部分：audit_events记录有限保存/类型/资料/备份事件；无完整actor/审批链/防篡改。 |
| 32 | 作者恢复之前的版本 | 部分：UI 有快照预览/载入编辑并自动保存；须验证恢复生成新 revision 且保留原记录。 |
| 33 | 系统保留全部版本历史 | 未实现：现有 UI 最多 25 快照，不满足完整历史保留。 |
| 34 | 导出完整作品 | 部分：Markdown与当前项目JSON可导出；不含未实现的完整域/资产/manifest，最终完整包未完成。 |
| 35 | 清空测试环境后重新导入 | 部分：JSON可校验后恢复新ID副本，backup/error测试通过；完整域清库重导入旅程仍未验收。 |
| 36 | 验证人物、剧情、地图和正文数据完整 | 未实现：全量实体未建、round-trip 一致性未实现。 |

## 24 项最终交付物清单

| # | 交付物 | 当前状态 |
| --- | --- | --- |
| 1 | 完整前端源码 | 有工作台/章节/简化设定/Agent/设置源码；要求的全模块前端未完成。 |
| 2 | 完整后端源码 | 有 FastAPI 基线；全领域 API/service/权限未完成。 |
| 3 | 数据库模型 | 11业务表+Alembic版本表；SQLAlchemy连接管理与raw SQL/Row；ORM及完整领域模型未实现。 |
| 4 | 数据库迁移 | Alembic0001自动迁移与旧库备份已落地，migration5 tests通过；后续完整域迁移未完成。 |
| 5 | Agent 系统 | 有固定 pipeline；可配置 Agent/team 未实现。 |
| 6 | 权限系统 | 未实现；见 AGENT_PERMISSION_MODEL.md。 |
| 7 | 工作流系统 | 有进程内顺序 run；可编辑/持久恢复 DAG 未实现。 |
| 8 | 地图编辑器 | 未实现。 |
| 9 | 剧情图编辑器 | 未实现。 |
| 10 | 人物管理系统 | 只有自由文本人物 entities；完整模型未实现。 |
| 11 | 小说编辑器 | 已有 Markdown 编辑器；完整需求见 RQ-11。 |
| 12 | 数据导入导出 | Markdown+当前项目JSON新副本恢复；完整全域交换包未完成。 |
| 13 | 自动化测试 | 主代理33 tests、TS/build通过；无浏览器复验，全矩阵未完成。 |
| 14 | OpenAPI 文档 | FastAPI 可生成 /docs、/openapi.json；内容限现有 endpoints，完整 API 未实现。 |
| 15 | README.md | 已更新 v1.2.0 功能、运行和安装入口。 |
| 16 | INSTALLATION.md | 本轮按现状重写安装说明，待随功能变更更新。 |
| 17 | DEPLOYMENT.md | 本轮按当前 loopback 限制记述；公网部署不支持。 |
| 18 | API_SPECIFICATION.md | v1.2.0实际错误信封、类型/备份/审计及旧接口。 |
| 19 | DATABASE_SCHEMA.md | 记录实际表、Alembic0001/raw Row、typed schema与未实现ORM/领域。 |
| 20 | AGENT_PERMISSION_MODEL.md | 本轮明确必需策略；代码执行器未实现。 |
| 21 | SYSTEM_ARCHITECTURE.md | 本轮区分当前请求路径与目标分层。 |
| 22 | CHANGELOG.md | 已记录 v1.2.0 增量、验证结果与未完成范围。 |
| 23 | .env.example | 文件存在；需随实际凭证/存储设置变更审核。 |
| 24 | Docker 配置（如适用） | 仓库未发现 Dockerfile/compose；属于待决可选交付，未实现。 |

## Phase 完成判据

| Phase | 源计划范围 | 状态 |
| --- | --- | --- |
| 0 | 仓库检查、前后端/DB 审计、架构文档、实施计划 | 文档基线完成，已更新v1.2.0产品现状。 |
| 1 | 后端基础、SQLAlchemy/Alembic 迁移、统一 API/错误、本地存储/安全备份、作品管理/类型 Schema | 进行中：迁移/错误/类型/备份/有限审计落地，33 tests、TS/build通过；ORM/完整安全与新增UI验收未完。 |
| 2 | 类型模板、章节编辑/autosave/versions、导入导出 | 规划中；已有局部能力不等于完整验收。 |
| 3 | 人物/心理/动态状态/关系/认知/时间线 | 规划中，未实现。 |
| 4 | 知识/规则/地图/SVG/绑定/影响分析 | 规划中，未实现。 |
| 5 | 剧情线/图/条件/时间线/伏笔/分析 | 规划中，未实现。 |
| 6 | Provider、Agent、工具、权限、任务、团队 | 规划中，未实现。 |
| 7 | 提案审批/diff/冲突/audit/Agent workflows | 规划中，未实现。 |
| 8 | Blueprint 与多 Agent 整书生成/一致性/作者审批 | 规划中，未实现。 |
| 9 | 分析/研究/搜索/决策/平行分支 | 规划中，未实现。 |
| 10 | 全量联调/安全/备份恢复/36 步 journey/安装部署验收 | 规划中；不得把任何前述阶段的文档描述当作完整产品通过。 |

矩阵须随每次实际代码交付更新：记录 endpoint/model/UI 所在文件及实际运行测试结果；如果未验收，保留“未实现/待验收”状态。阶段计划见 IMPLEMENTATION_PLAN.md。
