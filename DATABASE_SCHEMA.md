# NovelOS 数据库结构与迁移

创作类型即题材（genre，如玄幻、言情、都市，支持自定义），新建、作品设置、书架及编辑器共用；默认玄幻，保留已有作品题材。作品模板按最新用户指示撤销，既有模板表/列仅为旧备份兼容保留。

当前代码版本 v1.3.12，数据库基线沿用 v1.2.0；Phase 1 仍进行中。写作、世界设定和人物档案 CRUD 已采用 ORM/repository/UnitOfWork，其他 API 仍部分使用 raw SQL。

## 当前连接和迁移

SQLAlchemy 2.x Engine 管理 SQLite 连接；写作和世界设定 CRUD 使用 declarative ORM、Session、repositories 与 UnitOfWork。其他端点仍有 raw SQL。Alembic `0002_worldbuilding` 增加世界设定字段与版本表，`0003_character_profiles` 增加人物档案/荣格八维/八字字段，`0004_ocean_character_profile` 增加独立 OCEAN 字段，`0005_chapter_versions` 建立章节完整版本，`0006_chapter_version_order` 增加章节目录并发保护；应用启动自动执行至 head。旧库迁移前通过 SQLite online backup 保存副本到数据库同目录 backups 子目录，目录权限 0700、备份文件 0600。已有业务表的无版本库先 stamp base，再原地补列/缺表并记录 alembic_version。downgrade 被禁用以防数据丢失；当前迁移仅支持 SQLite，不支持 offline SQL 或自动生成迁移。

v1.3.5 后端 59 项测试包含迁移检查：旧库备份与数据保留、幂等升级、CLI revision、全表/seed 和 SQLite Row 兼容；目标迁移为 `0004_ocean_character_profile`。它不代表 PostgreSQL 或整个 Phase 1 完成。

## 当前表

最新增量为 Alembic `0006_chapter_version_order`：新增 `chapter_versions` 完整版本表及作品章节顺序 revision；版本保存来源、摘要、可选标记与正文快照。备份升至 v5，导入将章节版本 ID 与其章节关联一并重映射，兼容 v1–v4。此前 `0004_ocean_character_profile` 为 entities 增加人物档案、荣格、八字和 OCEAN 字段；OCEAN 证据章节必须属于同一作品。八字不自动排盘。动态心理状态及具有双方认知的关系模型仍未建立。

| 表 | 当前用途 | 限制 |
| --- | --- | --- |
| novels | 作品元数据与 genre；遗留 project_type_id、custom_fields 仅供旧备份兼容 | 新建/修改不再处理模板字段；无成员 ACL |
| project_types | 遗留名称/描述/schema_json/revision/archive/builtin/时间 | 只保留历史备份兼容，不再作为活动功能或扩展目标 |
| chapters | Markdown 源正文、状态、顺序、revision、时间 | 渲染 HTML 不回存；顺序更新需匹配作品 structure_revision |
| chapter_versions | 章节 revision、标题/正文/状态、来源、摘要、标记、创建时间 | 恢复追加新 revision；没有 actor 身份字段 |
| snapshots | 旧章节标题/正文快照 | 迁移兼容；新版本记录使用 chapter_versions |
| entities | 作品内角色/地点/设定源文本，世界条目结构、人物档案/荣格/八字/OCEAN JSON 和 revision | 动态状态、人物关系与地图图层未建模；显式关系只支持同作品实体/章节 |
| entity_versions | 设定更新前的结构化快照，最近 50 版 | 无 actor 归属；历史快照保留当时记录的关系 |
| notes | 灵感/协作源文本，可关联作品或全局 | 阅读层渲染 Markdown；全局笔记不进入项目备份 |
| runs/tasks | 固定角色执行记录及原始输出 | 输出展示渲染 Markdown；进程内执行，重启标记 interrupted，不会恢复 |
| settings | Provider 地址、模型、请求格式、流式选项、目标、作者资料等 | API Key 不在此表持久化；旧库遗留值会于启动迁移到本机配置文件 |
| writing_log | 每日字数 | 非审计日志 |
| audit_events | 有限操作 action、target、details、时间 | 无 actor 身份列、防篡改或全量覆盖 |
| alembic_version | 当前迁移版本 | 0001 初始迁移、0002 世界观增量、0003 人物档案增量、0004 OCEAN 增量 |

世界条目状态为草稿、待整理、待确认、已确认或已归档。关联目标在写入时校验属于同一作品；规则包含生效条件、适用范围、例外、关联规则和首次出现章节。更新通过 revision 做并发冲突检查；恢复版本会新增 revision。影响分析只读列出显式的实体/章节关联，不自动修改内容。

## 遗留模板数据（非活动功能）

v1.2.0 的 7 种内置模板、自定义 typed schema 及字段值属于历史数据。v1.3.0 不提供模板管理、模板表单或活动 `/api/project-types` 端点，不再规划图标、模块、默认章节或 Agent/workflow 模板扩展。

旧 `schema_json` 是受控字段定义列表（key、label、type、required、options），不是通用 JSON Schema；可包含 string、number、boolean、date、text、select、multi_select、relation、json。仅旧备份兼容处理需要解释这些元数据及 relation，不构成新建/修改作品的模板契约。

保留 `project_types` 表和 `novels.project_type_id/custom_fields` 列及既有值，不删表、不删列、不批量清空，不为功能退役执行破坏性迁移。保留旧备份恢复所需的安全校验、ID 映射与事务边界；实际兼容行为待后端实现与主代理验证。

## Markdown 源文本与展示

章节、历史快照、笔记/设定和 Agent 输出保留源文本；基础格式工具栏只编辑 Markdown。共享 `react-markdown` + `remark-gfm` 负责阅读/预览，不执行原始 HTML，不将展示 HTML 写回数据库。渲染不要求转换已有内容或新增迁移；原文保存、恢复与导出一致性仍待验证。

## 项目 JSON 备份

novelos-project-backup version 5 包含当前已建模的作品资料、章节、章节版本/旧快照、实体/历史及本作品笔记；兼容 v1–v4 并为新字段提供默认值。JSON/ZIP/Markdown/TXT 导入上限 10 MiB；ZIP manifest 校验文件长度和 SHA-256，校验结构、重复 ID/JSON 键、归属和路径后为当前资源重建 ID；事务失败回滚，源作品不被覆盖。完整人物动态关系、地图/剧情/研究及媒体附件尚未建模，未来领域全量 round-trip 仍未实现。

项目包不包含 API key/settings、作者 profile、全局笔记、runs/tasks，也不包含尚未实现的完整人物关系/状态、地图、剧情、研究域和附件。它不是整库迁移备份；迁移备份可能含全部原库敏感数据。

## 后续数据模型

用户/成员 ACL、人物动态心理/认知/关系、知识关系、地图/图层/规则、剧情图/条件/时间线/伏笔、Agent/Provider/权限/团队/可恢复工作流、Proposal/Decision、研究文档/引用与未来全域备份仍未建模。除用户明确撤销的范围外，按 [REQUIREMENTS_TRACEABILITY.md](REQUIREMENTS_TRACEABILITY.md) 分期验收。
