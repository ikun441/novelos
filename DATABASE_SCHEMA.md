# NovelOS 数据库结构与迁移

创作类型即题材（genre，如玄幻、言情、都市，支持自定义），新建、作品设置、书架及编辑器共用；默认玄幻，保留已有作品题材。作品模板按最新用户指示撤销，既有模板表/列仅为旧备份兼容保留。

文档补录 v1.3.14 Phase 4 地图增量，数据库基线沿用 v1.2.0；Phase 1 仍进行中。写作、世界设定、人物领域和地图 CRUD 使用 ORM/repository/UnitOfWork，其他 API 仍部分使用 raw SQL。v1.3.13 已实现人物状态、认知、出场、关系、历史及状态建议基础记录。

## 当前连接和迁移

SQLAlchemy 2.x Engine 管理 SQLite 连接；写作、世界设定、人物领域和地图 CRUD 使用 declarative ORM、Session、repositories 与 UnitOfWork。Alembic `0002_worldbuilding` 增加世界设定字段与版本表，`0003_character_profiles` 增加人物档案/荣格八维/八字字段，`0004_ocean_character_profile` 增加独立 OCEAN 字段，`0005_chapter_versions` 建立章节完整版本，`0006_chapter_version_order` 增加章节目录并发保护，`0007_character_domain` 建立人物动态记录与历史，`0008_character_history_ownership` 加强人物历史归属，`0009_character_analysis_runs` 关联分析执行，`0010_character_state_suggestions` 建立人物状态建议，`0011_world_maps` 建立世界地图表及绑定删除保护；应用启动自动执行至 head。旧库迁移前通过 SQLite online backup 保存副本到数据库同目录 backups 子目录，目录权限 0700、备份文件 0600。downgrade 被禁用以防数据丢失；当前迁移仅支持 SQLite，不支持 offline SQL 或自动生成迁移。

v1.3.5 后端 59 项测试包含迁移检查：旧库备份与数据保留、幂等升级、CLI revision、全表/seed 和 SQLite Row 兼容；目标迁移为 `0004_ocean_character_profile`。它不代表 PostgreSQL 或整个 Phase 1 完成。

## 当前表

最新增量为 Alembic `0011_world_maps`：新增 `world_maps`，以作品 ID、名称、JSON 画布文档、revision 和时间戳保存地图；作品内名称唯一，JSON 结构与 revision 有数据库约束，实体/章节绑定须属于同一作品，删除仍被地图引用的目标会被阻止。地图 CRUD 使用乐观 revision，但没有地图服务器版本历史。人物状态、认知、出场、关系、历史及 Agent 状态建议已由 `0007`–`0010` 建模并提供相应的 revision/历史/采纳流程；完整剧情事件领域仍未建立。

| 表 | 当前用途 | 限制 |
| --- | --- | --- |
| novels | 作品元数据与 genre；遗留 project_type_id、custom_fields 仅供旧备份兼容 | 新建/修改不再处理模板字段；无成员 ACL |
| project_types | 遗留名称/描述/schema_json/revision/archive/builtin/时间 | 只保留历史备份兼容，不再作为活动功能或扩展目标 |
| chapters | Markdown 源正文、状态、顺序、revision、时间 | 渲染 HTML 不回存；顺序更新需匹配作品 structure_revision |
| chapter_versions | 章节 revision、标题/正文/状态、来源、摘要、标记、创建时间 | 恢复追加新 revision；没有 actor 身份字段 |
| snapshots | 旧章节标题/正文快照 | 迁移兼容；新版本记录使用 chapter_versions |
| entities | 作品内角色/地点/设定源文本，世界条目结构、人物档案/荣格/八字/OCEAN JSON 和 revision | 人物动态领域由下列独立记录表示；完整剧情/事件与规则一致性证据未完成 |
| entity_versions | 设定更新前的结构化快照，最近 50 版 | 无 actor 归属；历史快照保留当时记录的关系 |
| character_states | 人物当前地点、阵营、故事时间、行动、目标、心理状态、事件、下次出场、自定义变量及 revision | 完整剧情/事件时间线未建模 |
| character_knowledge | 人物对实体/章节的已知、未知或怀疑记录、依据与 revision | 不从正文推导结构化引用 |
| character_appearances | 人物实际/计划出场、章节/事件关联与场景摘要 | 不等同完整剧情事件领域 |
| character_relationships | 同作品人物关系、双方认知、时间范围、关联事件与 revision | 批量审批和完整关系图版本工作流未完成 |
| character_domain_versions | 人物状态、认知、出场和关系记录的历史快照与修改原因 | 仅覆盖已建模的人物记录类型 |
| character_state_suggestions | Agent 状态变更建议、基准 revision、状态和采纳 revision | 过期建议不能直接采纳；不等同通用批量审批 |
| world_maps | 作品地图 JSON 文档、名称、revision 与时间戳 | 无服务器版本历史；对象绑定同作品实体/章节 |
| notes | 灵感/协作源文本，可关联作品或全局 | 阅读层渲染 Markdown；全局笔记不进入项目备份 |
| runs/tasks | 固定角色执行记录及原始输出 | 输出展示渲染 Markdown；进程内执行，重启标记 interrupted，不会恢复 |
| settings | Provider 地址、模型、请求格式、流式选项、目标、作者资料等 | API Key 不在此表持久化；旧库遗留值会于启动迁移到本机配置文件 |
| writing_log | 每日字数 | 非审计日志 |
| audit_events | 有限操作 action、target、details、时间 | 无 actor 身份列、防篡改或全量覆盖 |
| alembic_version | 当前迁移版本 | 0001–0011；0007–0010 人物领域，0011 世界地图 |

世界条目状态为草稿、待整理、待确认、已确认或已归档。关联目标在写入时校验属于同一作品；规则包含生效条件、适用范围、例外、关联规则和首次出现章节。更新通过 revision 做并发冲突检查；恢复版本会新增 revision。影响分析只读列出显式实体/章节及人物结构化引用，并通过独立 `map_references` 数组返回地图区域对象的实体绑定；总 count 包含地图引用，不自动修改内容，也不把正文同名当作显式引用。

## 遗留模板数据（非活动功能）

v1.2.0 的 7 种内置模板、自定义 typed schema 及字段值属于历史数据。v1.3.0 不提供模板管理、模板表单或活动 `/api/project-types` 端点，不再规划图标、模块、默认章节或 Agent/workflow 模板扩展。

旧 `schema_json` 是受控字段定义列表（key、label、type、required、options），不是通用 JSON Schema；可包含 string、number、boolean、date、text、select、multi_select、relation、json。仅旧备份兼容处理需要解释这些元数据及 relation，不构成新建/修改作品的模板契约。

保留 `project_types` 表和 `novels.project_type_id/custom_fields` 列及既有值，不删表、不删列、不批量清空，不为功能退役执行破坏性迁移。保留旧备份恢复所需的安全校验、ID 映射与事务边界；实际兼容行为待后端实现与主代理验证。

## Markdown 源文本与展示

章节、历史快照、笔记/设定和 Agent 输出保留源文本；基础格式工具栏只编辑 Markdown。共享 `react-markdown` + `remark-gfm` 负责阅读/预览，不执行原始 HTML，不将展示 HTML 写回数据库。渲染不要求转换已有内容或新增迁移；原文保存、恢复与导出一致性仍待验证。

## 项目 JSON 备份

novelos-project-backup version 9 包含当前已建模的作品、章节及历史、实体及历史、作品笔记、人物状态/认知/出场/关系/历史/状态建议和地图；支持旧版本兼容。JSON/ZIP/Markdown/TXT 导入上限 10 MiB；ZIP manifest 校验长度和 SHA-256，校验结构、重复 ID/JSON 键、归属和路径后为新副本重建 ID，并重映射地图对象绑定的实体/章节 ID；事务失败回滚，源作品不被覆盖。备份预览包含 `world_maps` 数量。地图服务器版本历史、完整剧情/事件/研究及媒体附件仍未实现，全域 round-trip 未完成。

项目包不包含 API key/settings、author profile、全局笔记、runs/tasks，也不包含地图服务器版本历史、完整剧情/事件/研究域和媒体附件。它不是整库迁移备份；迁移备份可能含全部原库敏感数据。

## SVG 导入与存储边界

受限可编辑 SVG 导入由主线程补齐中，待合入；前端将 `polygon`、`polyline`、`path`、`rect`、文字、圆及 `translate` 转为地图文档对象，再通过既有地图 API 保存到 `world_maps`，不新增 SVG 原文件表或额外迁移。渐变、蒙版、旋转、外链不在导入支持范围内，不承诺任意 SVG 的保真往返。v9 备份覆盖已保存地图文档及对象绑定重映射，不据此宣称原始 SVG 文件或外链资源归档。服务器版本历史仍未实现。

## 后续数据模型

用户/成员 ACL、完整剧情与事件领域、世界规则一致性证据、地图服务器版本历史、批量审批、Agent/Provider/权限/团队/可恢复工作流、Proposal/Decision、研究文档/引用与未来全域备份仍未完成。已落地的人物基础领域和地图 CRUD 不代表完整需求已验收。除用户明确撤销的范围外，按 [REQUIREMENTS_TRACEABILITY.md](REQUIREMENTS_TRACEABILITY.md) 分期验收。
