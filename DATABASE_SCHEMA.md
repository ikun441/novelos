# NovelOS 数据库结构与迁移

## 本机访问凭据与执行队列

业务迁移保持 0055，作品包保持 v31。启用登录后同目录的独立认证库使用 user_version 1，含 accounts、sessions 和 grants。授权按作品 ID 与创建时间共同校验，认证库不随作品导出。详见 [认证库维护](AUTHENTICATION.md)。工作流复用 workflow_runs、workflow_tasks 和 workflow_logs，按状态及 worker_id 认领，重启处置见 [工作流队列](WORKFLOW_WORKER.md)。

## 作品包 v31 · 人物及协作结构

数据库迁移保持 0055。人物身份、核心目标与逐项荣格资料沿用档案 JSON，旧内容不要求补写。人物事件关联由已有事件与实体引用承载。

v31 必须含 agent_profiles、agent_placeholders、agent_teams、workflows 四个数组；作者排除协作结构时这四项为空。恢复为独立的本书禁用档案，权限和模型绑定为空，团队成员和图节点重新映射。系统指令使用待复核提示，不保留工作流执行历史。导入前验证依赖、环、所属作品、目标和 ID，失败整批回滚。

## 0055 · 旧库约束修复

部分早期安装与全新建库虽有相同 Alembic 修订号，实际约束不同。升级按数据库实况补齐 Agent 档案复合唯一索引、成员外键及依赖检查，保留本书和全局成员；人物状态建议的来源运行删除后置空，不级联删除建议。同时补齐地图名称约束及实体、章节、作品删除保护，重建时在同事务暂存并还原地图历史；剧情节点和连线按对象与修订唯一。

迁移结束执行 SQLite 外键检查。不自动合并重复历史或删除无效引用；发现冲突时升级失败并回滚，请保留自动备份和原库后再处理。

## 0054 · 人物和设定提案 / 作品包 v30

proposals.chapter_id 改为可空，新增 entity_id 外键和按实体与状态查询的索引。ck_proposals_target 校验章节正文与两类实体说明互斥，实体原稿、建议稿和最终稿均限 20000 字。重建提案表前在同一事务暂存 proposal_reanalyses，重建后恢复原提案与替代提案引用。升级前自动备份，禁止自动降级。

decision_links 新增 world，条目在人物与非人物间变更类别时同步维护链接。v30 恢复时校验提案目标与首条实体证据，再映射新 ID；旧包仍只允许原有的章节提案决策。不导入原提案或任务。

## 提案引文（v1.8.19）

沿用 0053 和 v29。runs.context_json 内 tool_request.quote_chapters 仅记录本轮允许引用的章节 ID 与修订号，无选择时省略。已验证的引文写入提案证据，作者处理后按已有创作决策规则保存证据快照；作品包恢复时重映射章节 ID，保留标签与原文。运行与原提案不进作品包，工具审计摘要不含引文原文。

## 手选地图快照（v1.8.18）

沿用迁移 0053 和作品包 v29。档案 capabilities_json 可包含 read_world_map。手选时 runs.context_json 的 preview.selection.world_map 保存地图 ID、修订和有序对象 ID，preview.map_snapshot 绑定本轮选择及实际材料。私有 map_recipients 保存接收档案 ID 到修订号的映射，任务档案快照用 map_recipient 标记接收资格。只读地图材料不复制底图与绑定，不保存模型密钥。无地图的旧运行无需回填。

## 剧情接收范围（v1.8.17）

沿用迁移 0053 与作品包 v29。Agent 档案 capabilities_json 支持 read_plotlines、read_timeline，不回填原有综合授权。runs.context_json 的 preview.selection.include_plot_graph 记录实际附图选择；手选剧情时私有 story_recipients 记录档案 ID 到修订号的映射，任务档案快照内增加 story_recipient 布尔。模型密钥不写入这些字段。旧记录不改写，缺失新冻结信息的手选剧情运行不能续跑。

## 正文提案工具（v1.8.16）

沿用 0053 和 v29。运行的 context_json 可含 tool_request（任务绑定与作者确认的版本信息）和 tool_result（结果状态、创建成功时的提案 ID）。不新增密钥或可重放的进程许可。正式任务产物与提案仍按原规则存储，授权、无效回复和执行结果使用 agent_tool.* 审计，不附模型原文。创建待审提案、工具结果和完成状态同事务；正文及版本到审批通过时才变更。运行和提案不进入作品包。

## 档案长期偏好（v1.8.15）

迁移 head 为 0053_agent_long_term_memory。agent_long_term_memories 以 profile_id 为主键并引用 agent_profiles.id，随档案级联删除。content 为最多 2000 字且不含 NUL 的非空类型 TEXT，revision 为正整数，updated_at 为时间文本。新建档案默认无记录，清空保留空字符串和递增版本。升级不复制作品笔记、正文或会话，不允许自动降级丢失偏好。

长期偏好继承档案范围，单独保存在本机数据库，不在 v29 作品包中。引用摘要按查询作品和当前版本实时计算，不持久化授权。保存及审计同事务，审计仅含范围、修订和字数；协作选择只登记任务、运行与版本，不代表模型已收到。实例级数据库备份含原文，请按私有资料保管。

## 作品记忆接收端（v1.8.13）

0052_memory_recipient 接续 0051。agent_project_memories 增加可空 TEXT recipient_digest；ck_agent_memory_recipient 强制关闭时为 NULL，开启时为无 NUL 的 64 位小写十六进制文本。只存绑定摘要，不另存模型地址或凭据。它不加密笔记，也不代表服务账号身份。

升级前自动备份。旧启用笔记逐条写入 agent_project_memory.revoked 审计、关闭并增加一次 revision，保留正文；旧关闭笔记的文本、版本和时间均不变。重复启动不重复撤权。运行中变更服务或档案时同事务撤销不再匹配的许可。禁用自动降级，作品包仍为 v29。

## Agent 作品记忆（v1.8.12）

0051_agent_project_memory 接续 0050，新建 agent_project_memories，以 (novel_id, profile_id) 为主键，分别级联引用 novels、agent_profiles；ix_agent_memory_profile 支持按档案撤权。写入触发器限制为本书专属或全局档案。content 为不含 NUL 的文本，最多 4000 字；enabled 默认为 0，开启要求有内容；revision 从 1 递增，updated_at 保存最近写入时间。旧档案不自动创建笔记，重复启动不重置记录，禁止自动降级。

首次写入使用唯一键冲突保护，后续按版本条件更新；同时复核档案版本，修改、清空和记忆审计同事务提交。清空保留空记录防止旧版本覆盖；停用、撤权和改绑 Provider 仅关闭发送并推进相应版本。笔记在本机数据库和整库备份内，不进入 v29 作品包，不构成加密存储。

## Agent 会话参考偏好（v1.8.9）

0050_agent_session_memory 在 0049 后向 agent_profiles 增加 session_memory_enabled BOOLEAN NOT NULL DEFAULT 1，检查值为 0/1。旧档案回填开启但保留原指令、revision、created_at 与 updated_at；自动 downgrade 禁用，避免丢失作者关闭偏好。启动重复迁移不改数据。

普通配置 revision 条件更新与脱敏审计同事务，PUT 省略保留该列。固定角色/团队运行冻结该严格布尔值，配置变化或旧活动快照缺字段拒绝执行/恢复；不增加长期记忆表，不删除完整任务产物。作品包仍为 v29，不包含 Agent 档案或该偏好。

## Agent 头像（v1.8.7）

0049_agent_avatars 在 0048_agent_behavior 后为 agent_profiles 新增可空 avatar_url TEXT，旧档案默认 null，不改变原配置、修订或时间。数据库约束只允许 null 或以 data:image/webp;base64, 开头且最多 500000 字符的文本，自动 downgrade 禁用。管理 API 在写事务外解码、限字节/像素、裁剪并重新编码，数据库约束不代替图片验证。

专用头像更新用 revision 条件更新，图片与 agent_profile.avatar_updated 审计同事务；审计只含 revision 与 has_avatar，不含图片。普通档案更新不操作该列。Agent 档案不进入 v29 作品包；模型配置快照显式排除头像。

## 持久历史界面与删除基线（v1.8.3）

继续使用 0047/v29，无新表或迁移。剧情线元数据历史及已删列表已开放前端；活动线恢复不改节点修订或归属，已删线恢复为原 ID 空线，原成员仍不重连。前端发送可选最新删除版本 ID，后端在既有 BEGIN IMMEDIATE 内比较最新墓碑再写入，拒绝读列表后发生恢复/再删除的陈旧凭据，不留下部分版本或审计。会话结构凭据仍不进入作品包。

## 前端会话结构历史（v1.8.2）

数据库仍为 0047、作品包仍为 v29，无新表或迁移。前端剧情线新建/删除/成员恢复已使用原子结构命令，逆操作只存在当前页面的最多 50 项混合栈，不写浏览器持久存储。刷新清理会话栈，不删除服务器元数据历史。普通历史恢复仍为元数据恢复或已删空线恢复，私有会话成员凭据仍不进入作品包。

## 剧情线会话结构凭据（v1.8.1）

复用 0047 的 story_plot_line_versions.snapshot_json，在原子删除快照中保存私有 _deleted_node_versions 成员索引（node_id、对应删除前节点版本 ID、原关联创建时间）。元数据解析严格校验索引并仅返回标准元数据；普通删除不伪造结构凭据。恢复在同一事务核对最新线墓碑及成员历史、当前其他归属，保留节点当前正文/备注，只归档并推进节点修订、重新加入该线关系。线恢复审计 metadata_only=false，成员恢复另记不含正文的数量审计。

v29 导出在完整校验后剔除成员凭据，导入和 ID 重映射只保存标准线元数据；跨备份不保留会话结构恢复能力。迁移与包格式不变，原有元数据空线恢复继续可用。

## 剧情线持久元数据历史（v1.8.0）

0047_plot_line_history 在 0046 后新增 story_plot_line_versions：id 主键、line_id、novel_id、revision、snapshot_json、source、created_at。novel_id 外键随作品级联；line_id 不连接活动线外键，删除线后历史仍可读取。line_id/revision 唯一索引，另有作品索引；约束 revision 为正整数、snapshot 为 JSON 对象，source 限 update/delete/restore。旧记录不回填伪造历史，自动 downgrade 禁用。

更新、删除和覆盖恢复前归档旧元数据；恢复已删线以最新删除修订号 +1 新建原 ID，不重连已解除的节点归属。活动线恢复不更新节点 revision 或归属。写锁覆盖检查、旧版入库、元数据写入和审计，不跨外部请求。

作品包 v29 导出 plot_line_versions 并严格校验完整元数据和身份；归档版本、线身份和节点历史中的剧情线引用共同重映射。缺少当前线时必须有最新 delete 墓碑，禁止把孤儿 update 冒充删除记录。v1–v28 继续可导入但不允许夹带非空新历史；缺新表禁止完整导出与 v29 恢复。前端会话结构逆操作尚未实现，不能靠恢复空线冒充恢复归属。

## 协作授权复核事务（v1.7.20）

复用 runs、tasks、Agent 档案/Provider/团队与 audit_events，无新表或迁移。每次 runtime 检查以运行中 run 的无值变更写入取得 SQLite 写锁，读取当前配置并比对冻结快照；结果接收在同一事务完成，避免检查后被另一写者撤权再提交旧输出。锁不跨网络 await，不改变正常检查的更新时间。

撤权失败状态与 run.authorization_revoked 审计原子保存；记录只含任务 ID，不保存被丢弃的响应、指令或密钥。已完成成果保留，活动与未开始兄弟任务由既有失败转换取消/跳过。迁移 head 0046、作品包 v28 不变，执行配置仍不进入作品包。

## 团队中断续跑（v1.7.19）

复用 runs、tasks、团队/档案/Provider 及现有 run.resumed 审计，无新表或迁移。新建无图团队 run 可获 recovery_supported；历史 false 不回填。恢复创建独立 run 与全新任务 ID，在新任务的非敏感档案快照中重映射 depends_on_task_ids，保留原团队快照和 profile 依赖 ID，不改写原记录。completed 的成果/时间以及 continue 失败/skipped 的错误/时间保留，仅 interrupted 重新排队。

作品写锁、唯一 resumed_from_id 与事务覆盖配置复核、任务复制和审计，竞争只有一个成功。图片和密钥不写数据库；run/task、团队、档案与 Provider 仍不进入作品包。迁移 head 0046、作品包 v28 不变。

## 剧情线编辑会话逆操作（v1.7.18）

复用 story_plot_lines 的 revision 乐观锁与既有更新逻辑，不增加表、迁移或剧情线持久版本历史。客户端七类混合栈仅存可写快照，撤销/重做按最新 revision 更新元数据，不修改节点或归属。剧情线新建/删除尚无会话结构恢复；迁移 head 0046、作品包 v28 不变。

## 原子复制与同 ID 副本恢复（v1.7.17）

复制命令复用现有 story_plot_nodes、story_plot_node_references、story_plot_node_lines 与审计，不新增表或迁移。BEGIN IMMEDIATE 覆盖完整图清单、源记录、命名/位置避让、独立引用及归属；失败整批回滚。撤销复用节点删除历史，重做恢复同 ID、created_at 和下一 revision，源记录与源历史不变。客户端命令栈不导出，数据库 head 0046、作品包 v28 保持兼容。

## 节点结构逆操作（v1.7.16）

复用 story_plot_nodes、story_plot_edges 及现有版本/关联表，无新表或迁移。原子删除在节点删除快照增加私有 _deleted_edge_versions（本次关联边 ID 与删除版本 ID），用于阻止恢复命令漏边或夹带其他删除记录；不改变标准 CRUD 历史展示。

恢复在同一事务核对节点及每条边的最新删除版本，恢复原 ID、created_at、备注/引用/归属与条件，各自 revision +1。缺目标、归属或任何连线恢复失败时回滚全部写入与审计。作品包导出剔除私有会话索引，保留标准节点/边历史并兼容 v28 验证和重映射；导出不修改数据库原凭据。迁移 head 0046 不变。

## 连线结构逆操作（v1.7.15）

结构命令复用 story_plot_edges 和 story_plot_edge_versions，在同一写事务内核对全部图版本、记录删除快照或恢复同 ID。恢复要求精确最新删除记录，且恢复后的 revision 为删除版本 +1，保留创建时间。节点、归属和剧情线不变；不新增命令日志表或持久化客户端栈。迁移 head 0046、作品包 v28 不变，既有删除历史随作品备份处理。

## 剧情线归属逆操作（v1.7.14）

归属撤销/重做复用现有节点与剧情线成员关系、revision、节点版本和审计，每次成功产生新的节点版本。客户端核对成员集合及各线计数，不直接回滚数据库或旧历史；最多 50 项混合操作和勾选草稿仅保留于当前工作台。无新表或迁移，head 0046、作品包 v28 不变。

## 连线编辑逆操作（v1.7.13）

连线编辑撤销/重做沿用 story_plot_edges、既有连线历史及 revision 乐观锁，每次成功均推进版本并保留审计。与节点/布局共用的 50 项客户端栈不写数据库或作品包；切书、手动刷新、冲突及未支持的结构操作清理失效历史。无新迁移，head 0046、作品包 v28 不变。

## 剧情图临时视口（v1.7.12）

缩放倍率和视口滚动仅存于当前浏览器工作台，切书复位，不写数据库、节点历史、审计或作品包；保存位置继续使用未缩放的模型坐标。无新迁移，head 0046、作品包 v28 不变。

## 节点编辑逆操作（v1.7.11）

节点编辑撤销/重做复用 story_plot_nodes、显式引用和既有节点版本历史，每次成功均推进 revision；不覆写或删除旧历史，不恢复已失效引用。混合操作栈仅在浏览器当前工作台会话中保存，最多 50 项，不写入数据库或作品包；手动刷新、切书及未支持的图操作会清空。无新迁移，head 0046、作品包 v28 保持不变。

## 布局生命周期加固（v1.7.10）

本批仅加固客户端布局请求、回执和会话内位置历史，不新增表、迁移或持久化操作日志。迁移 head 保持 0046_foreshadow_plot_links，作品包保持 v28。布局继续复用节点 revision 与既有节点历史：自动布局推进全部节点一版，positions 仅为坐标变化节点记历史、推进版本；取消客户端等待不回滚已提交事务。

## 伏笔剧情目标迁移（v1.7.9）

该版迁移 head 为 0046_foreshadow_plot_links（父级 0045_plot_node_notes）。在 foreshadowing_links 上批量重建 ck_foreshadowing_links_target_type，允许 entity、story_event、timeline、plot_node、plot_line；原主键、作品/伏笔外键、父项级联与已有链接保留，不新增表。多态目标由仓储和作品包验证同书存在性；不自动降级以免丢失剧情关联。

v28 作品包保留两类新链接，恢复时按目标类型重映射剧情节点/剧情线 ID，并兼容 v1–v27；新类型不得伪装旧包。删除被链接目标前拒绝写入，显式解除由伏笔 revision 保护。目标改名不会改写伏笔修订或作者正文，节点历史恢复不复活已解除链接。

## 伏笔草稿并发

客户端固定编辑时的 foreshadowings.id/revision，刷新和回执不绕过既有服务器乐观锁；不新增草稿表或改变删除语义。迁移 head 仍为 0045_plot_node_notes，JSON/ZIP 作品包仍为 v27。

## 伏笔审查取材

复用 foreshadowings、story_plot_node_references、chapters 与 analysis_reports，不新增字段或回填权限。新能力 read_foreshadowing 仅作为已有档案权限数组中的显式选项，旧数组保持原样。报告仅保存来源清单、摘要及非敏感授权快照，不写入伏笔状态和实际回收章。迁移 head 保持 0045_plot_node_notes，作品包仍为 v27。

## 人物移动与地点时间核对

继续复用事件、引用、实体与多线成员，不新增表或写入推断事实。仅精确关系「移动人物」「出发地点」「到达地点」「发生地点」参与计算；移动人物同时加入生命边界核对。JSON/ZIP v27 恢复后按新 ID 重算，迁移 head 仍为 0045_plot_node_notes。

## 人物生命时间检查

复用 story_events.world_time_order、story_event_references 与 entities，不新增表或推断生日。仅精确关系「出生人物」「死亡人物」「参与人物」且目标为同书角色时参与核验。报告读取不创建状态、出场、版本或审计；v27 作品包恢复重映射后重新计算。迁移 head 保持 0045_plot_node_notes。

创作类型即题材（genre，如玄幻、言情、都市，支持自定义），新建、作品设置、书架及编辑器共用；默认玄幻，保留已有作品题材。作品模板按最新用户指示撤销，既有模板表/列仅为旧备份兼容保留。

文档同步至 v1.7.7：`0026_agent_profile_novel_scope` 为 Agent 档案增加可空作品外键，`0027_agent_context_capabilities` 增加默认拒绝的只读能力配置，`0028_agent_providers` 新增命名 Provider，`0029_run_recovery` 为 run 增加图片请求、受限恢复标记及唯一续跑来源关系，`0030_agent_teams` 新增作品级团队及成员职责/依赖数据，`0031_proposals` 新增章节提案与逐项审批，`0032_proposal_reanalysis` 关联复核运行，`0033_workflow_engine` 新增工作流定义、运行、节点任务与日志，`0034_book_blueprints`、`0035_blueprint_grants` 增加蓝图与运行授权快照，`0036_research_library` 新增研究资料与引文，`0037_decision_log` 新增决策记录与关联，`0038_chapter_volumes` 增加卷和章节归属，`0039_analysis_reports` 增加分析报告，`0040_knowledge_search` 安装实体与决策全文索引，`0041_story_branches` 增加实验分支与版本，`0042_branch_reports` 允许报告关联实验分支，`0043_story_search` 为当前章节、剧情节点与剧情线增加本地全文索引，`0044_plot_levels` 保存本书剧情等级，`0045_plot_node_notes` 增加节点备注；密钥只存于本机 `.env.local`，不进入数据库。作品备份为 v27，已包含蓝图输入与快照、节点备注、剧情等级、决策、关联、实验分支与修订，尚未包含 Agent 档案、Provider、团队、Proposal、工作流、蓝图分工或分析报告。图片只在当前请求中转发，不存入 run/task。Phase 0 文档基线之外仍为部分实现、待开发或待验收。写作、世界设定、人物领域、地图 CRUD/历史恢复、规则证据、故事事件/时间线、伏笔、剧情图、Agent 档案/Provider/团队和 Proposal 使用 ORM/repository/UnitOfWork，其他 API 仍部分使用 raw SQL。

## 正式蓝图建档

仅从 book_blueprints.published_json 读取正式模块。分卷与新章归属追加到 chapter_volumes、volume_chapters，沿用 novels.structure_revision。chapters 只建空白草稿，大纲保存在 chapter_versions 的首版 summary，不改变旧卷或旧章。章节分配复用 character_appearances（仅 planned）、character_domain_versions、story_plot_node_references、story_plot_node_versions 和 story_event_references；追加引用时保留既有关联和证据，并提升节点或事件版本。无新表，迁移仍为 0045，作品包仍为 v27。确认建档复用 entities、world_maps、character_relationships、story_plot_lines、story_plot_nodes、story_plot_node_lines、story_plot_edges、story_events、story_event_references、story_timelines、story_timeline_events、foreshadowings 和 foreshadowing_links 及其既有写入流程。伏笔以 open 创建，埋设与计划回收章节使用已有外键，人物、事件和时间线使用关联表，不填实际回收章节或作者备注。事件与引用一并创建；时间线先建 r1，再在同一事务设置有序成员至 r2。连线以 r1 独立创建，不修改端点；后续编辑沿用连线历史。节点与初始多线归属同批写入，不增加修订号或生成历史。地图以 r1 独立创建，图层、对象与地点绑定存入地图文档，编辑后按既有规则留存历史。人物关系写入双方 character_domain_versions 历史，不建草稿与档案的同步绑定。blueprint.adopted 仅记录作品、蓝图、两种修订号与数量等元数据。v27 同时备份蓝图本身和已建档的数据，不保留本机分工及运行。

## 剧情节点备注

复制节点新建 revision 1 的 story_plot_nodes 记录及独立引用和剧情线归属，既不复制历史也不创建连线。story_plot_node.duplicated 审计记录作品、源节点及版本和副本版本，不保存备注、标题或引用证据。

该版 head 为 `0045_plot_node_notes`。`story_plot_nodes` 增加 `author_notes`、`agent_notes`、`plot_logic`、`creative_intent`，均为非空 TEXT，默认空串。逐列检测已有列，不重写原历史。历史快照保留四项，旧快照四项均缺时恢复为空串。

## 剧情等级配置

`0044_plot_levels` 建立剧情等级表。story_plot_levels 的 novel_id 是主键，随作品级联删除。revision 从 1 开始，levels_json 依优先级保存五个 code/name/style，updated_at 为最后变更时间。无记录时读取默认等级，旧库不做全书回填。修改配置不写节点历史。

## 协作取材快照

协作取材沿用运行记录，无新增表。runs.context_json 内的 preview.selection 增加 plot_line_ids、time_range；手选剧情时 preview.story_snapshot 记录选择与纳入材料的摘要，included 固定剧情线、节点、内部连线和区间事件。手选研究资料时，preview.selection.research_documents 保留 ID 与修订号；运行私有材料固定资料正文及元数据，角色档案快照记录 research_recipient。历史记录不回填，作品包不包含运行记录。

## 分支分析记录

`0042_branch_reports` 支持分支分析。SQLite 迁移在新表重建 analysis_reports 及其同书自引用，复制旧数据，再替换旧表并恢复三项索引。scope 为 branch 时 target_id 必填；sources_json 用分支版本标记所有来源，不复制正式稿或基线到来源清单。

## 实验分支与版本

`0041_story_branches`：story_branches 按作品约束名称唯一，记录当前版本、条目数与冻结的内部连线。父分支与复制版本以延迟复合外键指向同书 story_branch_versions。版本表以作品、分支、revision 为主键；items_json 保存基线和实验稿，targets_json 仅保存该次操作的条目引用。触发器禁止修改历史。正式目标删除后仍能对照实验稿，删除整书则级联清理。

## 跨库检索索引

`0043_story_search` 为 chapters、story_plot_nodes 和 story_plot_lines 分别回填同名后缀 `_fts` 索引和 `_fts_keys` 映射表，按源表安装新增、删除和字段变化触发器。按当前作品和业务状态读取，不索引历史及分支。状态由源表实时判断，不作为检索文本。缺少 FTS5/trigram 时回退到子串检索。

`0040_knowledge_search`：entities_fts 和 decision_records_fts 使用 FTS5 trigram，无内容索引经独立的 *_fts_keys 整数键映射原始 ID 与作品，避免 VACUUM 改变物理行号造成错配。升级回填已有数据，增删改触发器与业务事务一同生效。无 FTS5 时使用逐字段子串检索；索引不进入作品包。

## 分析报告

`0039_analysis_reports`：analysis_reports 保存分析请求、重点、模型名、权限和连接摘要、来源清单与摘要、正文、错误及状态。目标不设活动对象外键，来源被移除后仍可查阅历史并标为过期。previous_id 与 novel_id 组成同书自引用外键，删除作品级联清理报告。部分唯一索引限定每书仅一项 queued/running，另有作品历史与目标索引。仅 running 允许持有 worker_id。审计只记作品与状态，不保存输入材料原文或密钥。报告尚不进入 v22 备份。

## 章节分卷

`0038_chapter_volumes` 新增两张表。chapter_volumes 保存卷 ID、作品 ID、卷名、摘要和位置；卷名及从零开始的卷序各自在书内唯一。volume_chapters 使用 chapter_id 主键和两组含 novel_id 的复合外键，防止跨书归属。删除卷或章节仅级联删除归属，不删除对方。旧章节默认未分卷。

卷结构与增删、重排章节共用 novels.structure_revision。整组写入、推进目录版本与 volumes.updated 审计同事务。章节归档保留原卷身份，不按名称猜测归属。v22 起备份将归属放入各卷的 chapter_ids，并保留研究资料文本、引文和目标。恢复生成副本 ID，全文索引由触发器重建，不复制索引表或原始附件。

## 创作决策

迁移 `0037_decision_log`：decision_records 保存作品、来源、设定前后正文、理由、作者决定、原始/当前状态、证据快照和 revision。作者替代使用唯一前后任与延迟复合外键，旧记录不可覆盖。decision_links 以决策、目标类型、目标 ID 去重，目标删除后仍保留历史引用。作品删除级联清理决策和关联。

迁移从已批准、修改、拒绝、被取代的章节提案回填记录。proposal_id 唯一，后续审批在同一事务中写入决策、章节变更和审计；仅请求复核或取消不记作作者决定。v24 起作品包保留决策和证据快照；原提案及任务不进入副本，仅映射为独立归档标识。

## 研究资料与引文

迁移 `0036_research_library`：research_documents 以显式整数 rowid 对接全文索引，业务 id 唯一，按 novel_id 级联删除。保存标题、来源、分类、标签 JSON、状态、格式、正文和 revision。research_citations 经 (document_id, novel_id) 复合外键归属资料，保存来源版本、码点范围、摘录、备注和可选关联。关联仅在创建时校验，目标删除不抹去摘录。写入、索引和审计在同一事务中。

支持 FTS5 trigram 的 SQLite 建立 research_documents_fts 外部内容表，迁移时回填并以触发器同步。查询标题、正文、来源和分类时，短于 3 码点或无索引时使用 instr；标签用 json_each 逐值匹配。可通过 session.info 中的 research_retriever 注入其他检索条件，最外层始终限制作品范围。

## 分析数据来源

分析中心在单个 SQLite 只读事务内查询当前作品的章节、版本、人物、出场、剧情线、节点、连线及伏笔。新增字数使用相邻章节版本，避免把未分作品的 `writing_log` 混入作品统计。仅在请求时聚合，不保存分析快照，不新增表或更改作品包。

## 当前连接和迁移

SQLAlchemy 2.x Engine 管理 SQLite 连接；写作、世界设定、人物领域、地图 CRUD/历史恢复、规则证据、故事事件/时间线、伏笔、剧情图和 Agent 配置档案使用 declarative ORM、Session、repositories 与 UnitOfWork。Alembic `0002_worldbuilding` 增加世界设定字段与版本表，`0003_character_profiles` 增加人物档案/荣格八维/八字字段，`0004_ocean_character_profile` 增加独立 OCEAN 字段，`0005_chapter_versions` 建立章节完整版本，`0006_chapter_version_order` 增加章节目录并发保护，`0007_character_domain` 建立人物动态记录与历史，`0008_character_history_ownership` 加强人物历史归属，`0009_character_analysis_runs` 关联分析执行，`0010_character_state_suggestions` 建立人物状态建议，`0011_world_maps` 建立世界地图表及当前绑定删除保护，`0012_world_map_versions` 新建空的地图历史表，不回填当前状态或伪造既往历史，`0013_world_rule_evidence` 增加规则独立版本号与正文证据表，`0014_story_events_timelines` 增加故事事件、实体/章节引用、时间线和有序成员表，`0015_foreshadowings` 建立伏笔、章节/段落、关联目标、回收计划与状态表，`0016_story_plot_graph` 建立有向剧情节点与连线表，`0017_plot_node_references` 建立节点到人物/设定、章节和故事事件的关联表，`0018_plot_condition_expressions` 为连线增加可选 condition_json，`0019_plot_reference_targets` 扩展节点关联到时间线与伏笔，`0020_story_event_time_semantics` 增加作者时间、叙事模式与结构化排序字段，`0021_chapter_deletion_archives` 建立作品级章节删除归档，`0022_story_plot_lines` 建立作品级剧情线和同作品节点多对多归属，`0023_agent_profiles` 建立全局 Agent 配置档案；应用启动自动执行至 head。旧库迁移前通过 SQLite online backup 保存副本到数据库同目录 backups 子目录，目录权限 0700、备份文件 0600。downgrade 被禁用以防数据丢失；当前迁移仅支持 SQLite，不支持 offline SQL 或自动生成迁移。

后续 `0024_run_agent_profiles` 为任务增加 `agent_profile_snapshot_json`，冻结该次运行选择的档案与模型配置；`0025_plot_graph_history` 建立 `story_plot_node_versions`、`story_plot_edge_versions`；`0026_agent_profile_novel_scope` 为档案增加可空 `novel_id`，null 表示全局共享，非空值通过 `ON DELETE CASCADE` 绑定作品；`0027_agent_context_capabilities` 为 `agent_profiles` 增加非空 `capabilities_json`，默认 `[]`；`0028_agent_providers` 新建 `agent_providers`，并增加可空 `agent_profiles.provider_id`（`ON DELETE RESTRICT`）。Provider 表保存名称、地址、模型、API 格式、流式开关、revision 和时间戳，不保存密钥。`0029_run_recovery` 为 `runs` 添加非空 `images_requested`、`recovery_supported`，以及可空、唯一且自引用的 `resumed_from_id`；迁移为既有行提供 false 默认值，因此历史 run 默认不可续跑。`0030_agent_teams` 新增团队与成员/职责/依赖表；`0031_proposals` 新增 `proposals`，保存作品、章节、来源任务/Agent、正文快照、证据、base revision、逐项审批状态、处理说明和重新分析请求计数。`0033_workflow_engine` 落地 DAG；`0034_book_blueprints` 创建蓝图及阶段运行表；`0035_blueprint_grants` 增加运行授权快照，兼容缺少 `grants_json` 的早期 0034，取消缺少授权快照的活动运行，保留已有草稿。`0036_research_library`、`0037_decision_log`、`0038_chapter_volumes` 分别负责研究资料、决策记录与章节分卷。提案不纳入 v22 作品包；降级迁移被禁用以保留审批记录。剧情历史不对活动节点/连线建立外键，因此删除对象后仍可保留历史；迁移不回填旧状态。既有 Agent 档案在迁移后保持 null 作品范围及空能力、Provider。

迁移验证仅涵盖实际运行的 SQLite 升级与数据保留，不作为 PostgreSQL 验证结论。Agent 档案虽支持作品范围，仍未进入作品包导入/导出；该数据往返属于后续待完成项。

## 当前表

### 剧情图、条件与持久化历史

Alembic `0016_story_plot_graph` 新增 `story_plot_nodes` 与 `story_plot_edges`。节点字段为 `id`、`novel_id`、`title`、`summary`、`kind`、`level`、`position_json`、`status`、`revision`、`created_at`、`updated_at`；连线字段为 `id`、`novel_id`、`source`、`target`、`kind`、`condition`、可空 `condition_json`、`revision`、`created_at`、`updated_at`。节点位置是含数值 `x`/`y` 的 JSON 对象，连线端点通过复合外键绑定同作品节点并禁止自环，节点删除级联删除连线。`condition_json` 只接受固定字段与白名单操作符组成的声明式树，不执行任意表达式。`0017_plot_node_references` 新增 `story_plot_node_references`，保存节点的 `target_type`、`target_id`、`relation`、`evidence` 和时间戳；节点删除级联清理，目标实体/章节/故事事件删除通过迁移触发器清理关联。

剧情图 API 和工作台已支持整图读取、节点/连线 CRUD、独立剧情线与节点多线归属、位置保存、跨域关联选择与保存、嵌套声明式条件编辑、作品归属校验、revision 乐观锁、条件只读评估及结构/跨域一致性报告。条件评估只读取起点节点上下文，不修改数据。自动布局、会话内最多 50 步位置撤销/重做及持久化节点/连线历史恢复已存在；后者包含已删除对象，但不是完整的全图操作级撤销栈。

`0011_world_maps` 的 `world_maps` 以作品 ID、名称、JSON 画布文档、revision 和时间戳保存当前地图；作品内名称唯一，JSON 结构与 revision 有数据库约束。`0012_world_map_versions` 记录 update/restore 所替换的状态；当前版本不进入历史列表。`0013_world_rule_evidence` 为全部世界规则（含尚无结构化条款的旧规则）增加 `rule_revision`，并将作者标注的连续正文证据保存在独立表；证据同时引用规则、章节及两者 revision，并保存规则快照和原文偏移。章节或规则实质内容更新后读取时标记证据过期，不自动推断语义矛盾。`0014_story_events_timelines` 新增 `story_events`、`story_event_references`、`story_timelines`、`story_timeline_events`：事件保存世界时间、叙事时间、文本、revision 和时间戳；引用记录保存实体/章节目标类型、关系与证据；时间线保存六类 kind、可选范围 ID、说明和 revision；成员表保存事件在每条线中的 position，同一事件可进入多条线。`0015_foreshadowings` 新增 `foreshadowings`：记录标题、描述、埋设章节/段落、计划/实际回收章节/段落、表层与真实含义、状态、重要度、作者备注、实体/故事事件/时间线关联、revision 和时间戳。状态为 `open`、`partial`、`resolved`、`abandoned`；服务端按章节序号计算计划回收超期，并在删除关联目标时阻止遗留引用。`0020_story_event_time_semantics` 为故事事件增加作者时间、叙事模式和排序字段；`0021_chapter_deletion_archives` 新增仅关联作品的 `chapter_deletion_archives`，不对已删除章节 ID 建外键，以保留原 ID 和完整 JSON 归档。归档表保存标题、删除时间及章节/版本/快照/引用 JSON，并以 `(novel_id, deleted_at, id)` 索引。作品归属由迁移外键约束到作品；事件引用、时间线范围和伏笔关联目标由 repository 在写入时校验。人物状态、认知、出场、关系、历史及 Agent 状态建议已由 `0007`–`0010` 建模。

| 表 | 当前用途 | 限制 |
| --- | --- | --- |
| novels | 作品元数据与 genre；遗留 project_type_id、custom_fields 仅供旧备份兼容 | 新建/修改不再处理模板字段；无成员 ACL |
| project_types | 遗留名称/描述/schema_json/revision/archive/builtin/时间 | 只保留历史备份兼容，不再作为活动功能或扩展目标 |
| chapters | Markdown 源正文、状态、顺序、revision、时间 | 渲染 HTML 不回存；顺序更新需匹配作品 structure_revision |
| chapter_versions | 章节 revision、标题/正文/状态、来源、摘要、标记、创建时间 | 恢复追加新 revision；没有 actor 身份字段 |
| chapter_deletion_archives | 删除章节的原始 ID、标题、删除时间，以及章节、快照、版本和引用 JSON | 归档随作品删除级联；原章节 ID 不设外键；恢复会重新校验关联并返回警告 |
| snapshots | 旧章节标题/正文快照 | 迁移兼容；新版本记录使用 chapter_versions |
| entities | 作品内角色/地点/设定源文本，世界条目结构、人物档案/荣格/八字/OCEAN JSON、通用 revision 与规则专属 `rule_revision` | 人物动态领域及剧情/事件另有独立表；完整跨域时间约束仍未覆盖 |
| entity_versions | 设定更新前的结构化快照，最近 50 版 | 无 actor 归属；历史快照保留当时记录的关系 |
| character_states | 人物当前地点、阵营、故事时间、行动、目标、心理状态、事件、下次出场、自定义变量及 revision | 人物出生/死亡/移动与事件参与的一致性约束尚不完整 |
| character_knowledge | 人物对实体/章节的已知、未知或怀疑记录、依据与 revision | 不从正文推导结构化引用 |
| character_appearances | 人物实际/计划出场、章节/事件关联与场景摘要 | 不等同完整剧情事件领域 |
| character_relationships | 同作品人物关系、双方认知、时间范围、关联事件与 revision | 批量审批和完整关系图版本工作流未完成 |
| character_domain_versions | 人物状态、认知、出场和关系记录的历史快照与修改原因 | 仅覆盖已建模的人物记录类型 |
| character_state_suggestions | Agent 状态变更建议、基准 revision、状态和采纳 revision | 过期建议不能直接采纳；不等同通用批量审批 |
| world_maps | 当前作品地图 JSON 文档、名称、revision 与时间戳 | 当前对象绑定须指向同作品内有效实体/章节；历史由独立表保存 |
| world_map_versions | 被替换状态的名称、document_json、revision、归档操作 source、恢复目标 restored_from_revision 与归档时间 | 按 map_id/revision 唯一；当前 revision 不在历史列表；允许保留已删除的绑定目标，恢复时重新校验 |
| world_rule_evidence | 规则/章节 ID 与 revision、精确原文、字符偏移、支持/反例/例外标签、备注及规则快照 | 仅记录作者标注；读取根据 revision 判断是否过期，不自动做语义分析；删除规则或章节时级联删除 |
| foreshadowings | 伏笔标题/描述、埋设与计划/实际回收章节/段落、表层/真实含义、状态、重要度、作者备注、实体/故事事件/时间线关联、revision 与时间戳 | 状态为 open/partial/resolved/abandoned；按章节序号计算计划回收超期；关联目标由 repository 校验同作品归属；正式回收状态不能由 Agent 自动确认 |
| agent_profiles | 可配置 Agent 名称、角色标识、描述、系统指令、模型覆盖、受限模型参数、失败策略、启用状态、revision 与时间戳；`novel_id` 可空；`capabilities_json` 保存受限只读能力列表 | null 表示全局共享；非空档案绑定单一作品并随作品删除；能力默认空并在 runtime 过滤本次上下文，不构成用户身份或通用工具授权；不含 API 密钥；尚未进入作品包 |
| agent_providers | 命名 Provider 的 `name`、`base_url`、`model`、`api_format`、`streaming`、revision 与时间戳 | 密钥只保存在仓库根 `.env.local`；`agent_profiles.provider_id` 在删除前须解除关联；不进入作品包 |
| story_events | 作品内故事事件标题/说明、世界时间、叙事时间、作者时间、叙事模式、世界/叙事排序值、revision、创建/更新时间 | 已有只读结构化时间冲突报告；没有独立事件历史表或完整人物/地点约束 |
| story_event_references | 事件到同作品实体/章节的目标类型、目标 ID、关系说明及证据 | 事件归属有复合外键；目标 ID 由业务校验，章节删除时活动引用解除并在归档中保存 |
| story_timelines | 作品内时间线名称、kind、scope_id、说明、revision 与时间戳 | global/parallel 不需范围；其他类型校验同作品实体、剧情线或事件及适用类型，兼容旧剧情线实体范围；scope_id 主要由业务校验 |
| story_timeline_events | 时间线与事件的同作品多对多有序成员及 position | 复合外键保护时间线/事件/作品归属；每条线 position 唯一且非负 |
| story_plot_nodes | 作品内剧情节点的标题、摘要、四项备注、类型、等级、画布位置、状态、revision 与时间戳 | 历史与已删恢复由独立版本表提供；不等同全图操作级撤销 |
| story_plot_lines | 作品内唯一命名的剧情线、类型、说明、颜色、排序位置、revision 与时间戳 | 作品内名称唯一；删除剧情线会清除节点归属并推进受影响节点 revision |
| story_plot_node_lines | 节点与剧情线的同作品多对多归属及创建时间 | 复合外键强制节点、剧情线属于同一作品；组合主键阻止重复归属 |
| story_plot_edges | 同作品剧情节点之间的有向连线、类型、条件文本/声明式 JSON、revision 与时间戳 | source/target 必须属于同一作品且不可自环；白名单声明式条件可只读评估，文本条件不执行 |
| story_plot_node_versions | 节点原 ID、作品 ID、revision、完整 snapshot_json、归档 source 与 created_at | `(node_id, revision)` 唯一；只对作品建级联外键，删除节点不删除历史 |
| story_plot_edge_versions | 连线原 ID、作品 ID、revision、完整 snapshot_json、归档 source 与 created_at | `(edge_id, revision)` 唯一；只对作品建级联外键，删除连线不删除历史 |
| story_plot_node_references | 剧情节点到同作品人物/设定、章节、故事事件、时间线和伏笔的关系与证据 | 每个目标只能关联一次；目标 ID 由业务校验，删除目标时由迁移触发器清理 |
| notes | 灵感/协作源文本，可关联作品或全局 | 阅读层渲染 Markdown；全局笔记不进入项目备份 |
| runs/tasks | 固定角色执行记录及原始输出；run 保存图片是否请求、是否符合本版恢复条件、唯一续跑来源；task 可包含 `agent_profile_snapshot_json`，保存该次运行使用的档案 ID、名称、role/revision、prompt、模型、参数、失败策略与 capability | API 仅返回档案摘要，不返回完整快照；图片附件只在当前请求/进程参数中存在，不写入 run/task、审计或作品包；已支持部分成功成果采用，失败/跳过输出不进入正文；run/task 仍由进程内 worker 执行，启动时将活跃 run 标为 interrupted；仅本版新建且无图片的合格记录可创建独立续跑 run，非完整 DAG 或任务调度恢复 |
| settings | Provider 地址、模型、请求格式、流式选项、目标、作者资料等 | API Key 不在此表持久化；旧库遗留值会于启动迁移到本机配置文件 |
| writing_log | 每日字数 | 非审计日志 |
| audit_events | 有限操作 action、target、details、时间 | 无 actor 身份列、防篡改或全量覆盖 |
| agent_teams / agent_team_members | 作品级 Agent 团队、成员职责、负责人及有向任务依赖 | 团队和成员写入校验同作品档案、唯一成员与无环依赖；运行快照包含依赖和可选并行开关，不含 ACL 或作品备份 |
| proposals | 作品级章节提案，绑定来源任务、Agent、目标章节和 base revision；保留原文、建议正文、证据、审批结果及重新分析计数 | API 校验同作品来源与 revision；逐项批准通过章节版本服务落新 revision；不进作品包；多份建议仍逐项审批 |
| proposal_reanalyses | run_id 主键、proposal_id、target_revision、唯一可空 replacement_id、创建时间 | 复核与替代稿关联，不保存密钥；替代仍须审批 |
| workflows / workflow_runs / workflow_tasks / workflow_logs | 作品级工作流定义、运行快照、节点状态/输出/来源 revision、执行日志 | DAG 与权限在启动/恢复/审批时校验；运行只产生草稿/报告，不进入正文、世界库或作品备份；活动运行有唯一约束 |
| book_blueprints | 作品、输入、阶段档案分配、模块草稿/决策/复核状态、正式框架快照、revision 与时间戳 | 作品删除级联；作者选择发布，不改其他领域；v27 排除 profiles_json，恢复时六阶段分工置空 |
| book_blueprint_runs | 蓝图与作品联合外键、草稿版本、请求阶段、当前游标、状态、worker、非敏感授权快照和时间戳 | SQLite 部分唯一索引限制每份蓝图最多一个活动运行；阶段保存与游标推进在同一事务完成 |
| alembic_version | 当前迁移版本 | 0001–0032；0007–0010 人物领域，0011 世界地图，0012 地图历史，0013 规则正文证据，0014 事件/时间线，0015 伏笔，0016 剧情图，0017 节点跨域关联，0018 声明式条件，0019 时间线/伏笔目标，0020 故事时间语义，0021 章节删除归档，0022 剧情线和节点多线归属，0023 Agent 档案，0024 run 任务档案快照，0025 剧情节点/连线历史，0026 Agent 档案作品范围，0027 Agent 只读上下文能力，0028 命名 Agent Provider，0029 受限 run 续跑，0030 Agent 团队配置，0031 章节提案，0032 提案复核 |

世界条目状态为草稿、待整理、待确认、已确认或已归档。关联目标在写入时校验属于同一作品；规则包含生效条件、适用范围、例外、关联规则和首次出现章节。更新通过 revision 做并发冲突检查；恢复版本会新增 revision。规则专属 `rule_revision` 仅在规则分类、正文、适用范围或结构化条款变化时递增；普通条目的正文编辑不推进它。证据创建必须提交当前 rule/chapter revision，服务端验证选定章节的连续原文；可提交 `quote_start` 区分重复段落，未提交时定位首次匹配。影响分析只读列出显式实体/章节及人物结构化引用，并通过独立 `map_references` 数组返回地图区域对象的实体绑定，规则证据则列为章节引用并带过期状态；每条引用携带 `source_type`、`source_id`、`source_field` 和 `source_revision`，规则证据另带其规则/章节 revision。对本作品各章节正文进行精确名称匹配，按章节返回首次上下文与命中次数，计入 `candidate_count` 并标为待人工核验；该候选不表示语义关系。`count` 包含普通引用和地图引用，不自动修改内容。

## 剧情历史记录契约

`story_plot_node_versions` 字段为 `id`、`node_id`、`novel_id`、`revision`、`snapshot_json`、`source`、`created_at`；连线表将 `node_id` 换为 `edge_id`。数据库约束 revision 为正整数、快照为有效 JSON 对象、source 为 `update`、`delete`、`restore`。source 表示触发归档的操作，不表示原始创建来源。

节点快照保留原 ID/作品/创建时间、标题、摘要、类型、等级、状态、位置、跨域 references 和 plot_line_ids；连线快照保留原 ID/作品/创建时间、端点、类型、条件文本和声明式条件。节点/连线修改、节点多线归属变化及位置变化前保存旧状态；删除节点前同时保存相连连线，再删除活动记录。历史列表只返回摘要，完整 JSON 用于服务端恢复和备份。

恢复现有对象必须匹配 `expected_revision`，先归档当前状态后递增 revision；恢复已删除对象提交空对象，revision 为该对象全部历史最大值加一。恢复前重新验证作品归属、关联目标、剧情线及连线端点；不自动恢复已删除关联目标或相连连线。快照、活动数据和审计共用事务，失败回滚。已删除列表取各对象最新 delete 记录并排除已恢复活动对象。缺失 revision/失效关联为 422，过期 revision/缺失历史剧情线为 409，不属于该对象的历史为 404；详细 API 契约见 API_SPECIFICATION.md。

## 地图历史记录契约

`world_map_versions` 字段为 `id`、`map_id`、`novel_id`、`name`、`document_json`、`revision`、`source`、可空 `restored_from_revision`、`created_at`。`map_id` 和 `novel_id` 分别外键关联地图与作品，删除级联；`(map_id, revision)` 唯一。revision 为正整数，document_json 必须是有效 JSON；非空 restored_from_revision 在 1 与该归档 revision 之间。source 允许 `update`、`restore`、`migration`、`import`，表示导致状态被归档的操作，并非快照内容最初创建来源；空表迁移本身不生成 migration 记录，备份导入保留已有来源。

update/restore 保留被替换状态的名称、文档与原 revision，然后以当前 revision 加一写入新当前地图；历史插入、当前状态写入与 `world_map.updated`/`world_map.restored` 审计在同一事务提交或回滚。恢复目标内容不会原地覆盖历史：例如当前 r3 恢复 r1，归档 r3 的 source 为 restore、restored_from_revision 为 1，当前成为 r4。历史列表按 revision 倒序，只取小于当前 revision 的记录；before_revision 为严格小于游标的分页条件。

读取历史允许保留已删除的实体/章节绑定；恢复时重新按目标类型校验其存在且属于当前作品，缺失或跨作品返回 422，过期 revision 返回 409，版本不属于该地图返回 404。校验或审计失败不会留下部分恢复。

## 遗留模板数据（非活动功能）

v1.2.0 的 7 种内置模板、自定义 typed schema 及字段值属于历史数据。v1.3.0 不提供模板管理、模板表单或活动 `/api/project-types` 端点，不再规划图标、模块、默认章节或 Agent/workflow 模板扩展。

旧 `schema_json` 是受控字段定义列表（key、label、type、required、options），不是通用 JSON Schema；可包含 string、number、boolean、date、text、select、multi_select、relation、json。仅旧备份兼容处理需要解释这些元数据及 relation，不构成新建/修改作品的模板契约。

保留 `project_types` 表和 `novels.project_type_id/custom_fields` 列及既有值，不删表、不删列、不批量清空，不为功能退役执行破坏性迁移。保留旧备份恢复所需的安全校验、ID 映射与事务边界；实际兼容行为待后端实现与主代理验证。

## Markdown 源文本与展示

章节、历史快照、笔记/设定和 Agent 输出保留源文本；基础格式工具栏只编辑 Markdown。共享 `react-markdown` + `remark-gfm` 负责阅读/预览，不执行原始 HTML，不将展示 HTML 写回数据库。渲染不要求转换已有内容或新增迁移；原文保存、恢复与导出一致性仍待验证。

## 项目 JSON 备份

当前项目备份格式为 v28，兼容 v1–v27，纳入伏笔直接剧情节点/剧情线关联和 `blueprints`（不含分工、运行、授权），保留节点四项备注，保留 `plot_levels`，保留 `decision_records` 和 `decision_links`；保留 `story_branches` 和 `story_branch_versions`。保留分卷、研究资料与引文，保留 `plot_node_versions` 和 `plot_edge_versions`，包括已删除节点/连线的历史；旧包缺失字段按空列表处理，不补造历史。章节归档继续包含正文、快照、完整版本记录与受影响的引用记录。

`novelos-project-backup` version 21 包含当前已建模的作品、章节及历史、章节删除归档、实体及历史、作品笔记、人物状态/认知/出场/关系/历史/状态建议、`world_maps`、`world_map_versions`、`world_rule_evidence`、`story_events`、`story_event_references`、`story_timelines`、`story_timeline_events`、`plot_nodes`、`plot_lines`、`plot_node_lines`、`plot_edges`、`plot_node_references`、两类剧情历史、连线 `condition_json` 和 `foreshadowings`。JSON/ZIP/Markdown/TXT 导入上限 10 MiB；ZIP manifest 校验长度和 SHA-256。历史快照须与外层身份/作品/revision 一致，历史 ID 和对象/revision 不重复，活动记录历史早于当前 revision；校验位置边界、端点及已知关联类型，并拒绝跨类型 ID 碰撞。导出也执行完整性校验，损坏或跨域错误数据不作为有效备份输出。

副本导入统一重映射活动及已删除节点/连线、历史 ID、快照中的对象/作品/关联/剧情线和边端点；活动与历史条件树只递归替换 `reference.target_id` 且 `op=equals` 的字符串值，不替换自由文本。历史缺失目标生成新副本独立的归档引用，不创建目标、不复连源作品；之后恢复仍需目标存在且归属正确。预览和恢复计数纳入节点/连线历史。导入写入失败回滚；历史迁移未就绪返回 503，结构校验失败返回 422。

导入重建作品、地图、版本及绑定目标 ID；同一地图当前文档与所有历史共享 layer/object ID 映射，保持跨版本稳定，不同地图独立映射。当前地图绑定必须在包内按 entity/chapter 类型有效；历史允许目标已删除，对包内仍存在的目标映射到新副本记录，对缺失目标按 `(target_type, target_id)` 生成类型独立、实际不存在的 `archived-map-entity`/`archived-map-chapter` 引用。此类引用只保留历史，不创建实体/章节、不误连源作品或其他旧项目；以后恢复该地图历史仍须有效绑定校验，失败返回 422。

项目包不包含 API key/settings、author profile、Agent 档案（包括全局和作品级）、全局笔记、runs/tasks，也不包含提案原件、蓝图分工、工作流、分析报告、未来领域和媒体附件；v27 已覆盖当前已建模的剧情线、剧情图及历史、时间线、伏笔和章节删除归档，但不代表完整产品数据或全域 round-trip 验收已完成。作品级 Agent 档案的导入/导出仍待完成。它不是整库迁移备份；迁移备份可能含全部原库敏感数据。

## SVG 导入与存储边界

受限可编辑 SVG 导入已落盘；前端将 `polygon`、`polyline`、`path`、`rect`、文字、圆及 `translate` 转为地图文档对象，再通过既有地图 API 保存到 `world_maps`，不新增 SVG 原文件表或额外迁移。渐变、蒙版、旋转、外链不在导入支持范围内，不承诺任意 SVG 的保真往返。v10 备份覆盖已保存地图文档、地图历史及对象绑定重映射，不据此宣称原始 SVG 文件或外链资源归档。地图历史保存被替换的地图文档。

## 后续数据模型

故事事件引用已进入世界设定影响分析；实体删除入口会阻止已知事件引用和时间线范围引用，事件删除会清理其时间线成员并推进相关时间线 revision。章节删除使用影响预览和归档，并在恢复时重新校验引用；完整人物/地点时间约束、数据库级多态引用外键和 Phase 5 验收仍待完成。

已有白名单 AND/OR/NOT 只读评估、结构/一致性报告、结构化时间冲突分析、自动布局、会话位置撤销/重做、剧情历史恢复，以及伏笔网络/章节时间线；不再将这些写成未建模。已实现自定义等级、显式人物生命/移动核对和只读 Agent 伏笔建议；全图操作级撤销、人物/地点完整时间约束、规则自动语义一致性和完整跨域影响图仍未完成。

Agent 档案 CRUD、全局/作品范围、Provider 绑定/密钥引用、运行前跨作品校验、固定角色运行快照和部分成功成果采用已有实现；受限只读上下文 capability 已接入 runtime，但尚非通用工具授权。v1.5.6 增加受限、显式 run 续跑；v1.5.7 增加团队/成员职责/依赖配置与 API 环校验，v1.5.14 已支持团队顺序和并行调度；v1.7.19 支持合格无图团队 run 的独立续跑和依赖重映射；完整身份/所有者边界、逐工具授权、分层记忆和长期队列 worker 仍待完成。Phase 7 章节提案已支持逐项审批与模型复核；持久 DAG 与整书蓝图已接入，决策及研究全文检索已接入，分支快照、独立分析及显式合并已接入。外部语义检索、全域备份和最终验收仍保留。实体删除入口保护已知关联，事件/时间线/伏笔删除会清理节点引用，章节删除提供保护与归档，但多态目标 ID 没有全部数据库外键。按 [REQUIREMENTS_TRACEABILITY.md](REQUIREMENTS_TRACEABILITY.md) 继续开发和验收，不以局部实现宣称 Phase 完成。应用为 `1.7.6`，与备份 v27 独立。
