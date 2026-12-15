# NovelOS 项目审计

审计日期：2026-12-13。历史版本基线 v1.2.0；本轮目标 v1.3.0（计划中），package/帮助/API 版本同步由主代理确认。产品为 desktop only；最新用户指示优先于 DOCX 中的移动端与作品模板要求。

## 结论与证据

Phase 0 文档基线已建立；**Phase 1 仍在进行中，完整 DOCX 来源需求未完成**。既有迁移、统一错误、JSON 备份与有限审计仅是增量，不代表完整创作操作系统或完整阶段验收。作品模板已由最新用户指示撤销，不再规划模板扩展；旧库元数据仅供旧备份兼容保留，不做破坏性迁移。

v1.2.0 历史工具记录：migration 5 + workflow 8 + project type 4 + backup/error 13 + requestlimit 3，共 33 tests、TypeScript 与 production build 通过；题材修复另记 1 项 API 检查与 TS 通过，无浏览器复验。这些均未在本轮重新验证。v1.3.0 所有实现/检查证据待主代理补填，本文档轮未运行测试或构建。

## v1.3.0 交接范围（待验收）

- 默认写作由 Tiptap 提供真正可编辑、实时渲染 Markdown 的富文本体验，不是只在分栏/阅读时渲染。保留 Markdown 源码编辑、分栏预览与阅读模式，提供基础格式工具栏；保存、快照与导出仍使用 Markdown，不以 HTML 替代源文本。各模式往返保真、保存与冲突处理待验证。
- 主代理统一 `react-markdown` + `remark-gfm` 共享阅读/预览组件，覆盖章节阅读、分栏、笔记/设定阅读和 Agent 输出；不执行原始 HTML，过滤危险链接协议。
- 主代理正在排查 Agent“启动协作”按钮裁切，修复与桌面窗口验收尚待确认，不宣称已修复。
- 全部模板 UI、新建/修改处理及活动 `/api/project-types` 端点退役；genre 保留玄幻、言情、都市等题材与自定义。后端代理负责退役/旧包兼容，旧库/旧包数据保留结果待确认。
- 本文档编辑不改代码/依赖/数据库、不提交 Git、不停止/重启运行中的服务。

## v1.2.0 基线与本轮边界

- 前端基线：Next.js 15、React 19、TypeScript、Tailwind CSS 4，保留工作台、作者资料、编辑器与 Liquid Glass；v1.3.0 目标为默认 Tiptap 实时富文本与源码/分栏/阅读切换，不保留模板管理/表单。实现和往返一致性待验证。没有引入 React Flow、shadcn/ui 或 Zustand 的记录来自 v1.2.0。
- 后端基线：FastAPI/Pydantic。写作 API 在 backend/app/api/writing.py，Agent 执行在 services/agent_runtime.py；backups、audit、profile 各有模块。模板活动路由本轮应退役；部分设置和 run API 仍在 main.py，完整 repository/domain 分层尚未形成。代码状态待后端代理确认。
- 数据层：SQLAlchemy Engine 管理连接，实际读写为 raw SQLite connection、sqlite3.Row 和原始 SQL，**不是 ORM models**。Alembic 0001_initial_schema 在启动时自动升级旧库，迁移前用 SQLite online backup 留存旧库；重复启动幂等，迁移版本持久化。
- 数据表：v1.2.0 基线为 novels、chapters、snapshots、entities、notes、runs、tasks、settings、writing_log、project_types、audit_events 及 Alembic 版本表。project_types 与 novels.project_type_id/custom_fields 本轮仅为旧备份兼容保留；不得清空旧值或执行破坏性迁移。
- 题材：新建/设置、书架与编辑器仍共用 genre（玄幻、言情、都市等，可自定义），不是作品模板；本轮一致性待重新验收。
- 可靠性基线：统一 error/request ID，常规请求 3 MiB、恢复请求 10 MiB；JSON 作品副本备份含章节、快照、实体及作品笔记。旧包模板元数据和包外 relation 的安全兼容待验证，不重新启用模板功能。
- 隐私边界：项目 JSON 不包含 API key、作者资料、全局笔记、runs/tasks，也不是整库备份。数据库迁移备份是原库快照，可能包含 settings 中的密钥和作者资料，必须按敏感本地数据保护。
- 审计基线：GET /api/audit-events 查询有限操作；旧模板事件保留为历史记录。没有完整 actor 身份、全覆盖或防篡改保证。
- 运行：两个 loopback 服务，Next.js 2527 / FastAPI 8787；默认 SQLite 位于 backend/data/novelos.sqlite3，可由 NOVELOS_DATABASE 覆盖。--dev 使用 Uvicorn reload；Next 开发产物 .next-dev 与生产 .next 分离，可在开发服务运行时构建生产产物。

## 关键遗漏与后续门槛

1. ORM models、完整仓储/事务工作单元及全领域关系化模型未完成；当前 Alembic 只有初始迁移，PostgreSQL 未支持。
2. 类型名称/描述/typed schema CRUD 已落地；图标、默认/可选模块、默认章节结构、默认 Agent/工作流仍待 Phase 2 及后续。受控字段定义并非任意完整 JSON Schema 引擎。
3. Relation 当前允许现有作品 ID 或本作品实体 ID；可包含外部作品引用。可移植备份只允许本作品及本作品实体，不能误写为所有跨作品引用在创建时均被禁止。
4. 无用户认证、成员 ACL、Agent RBAC/capability 执行器、密钥加密存储、全局限流、完整上传防护、持久化可恢复 DAG 或逐项提案审批；当前仅适合受信任账户的本机运行。
5. 人物心理/关系、世界地图/规则、剧情图/事件/时间线/伏笔、研究检索、Blueprint、决策日志、分支与完整 ZIP/JSON/Markdown/TXT 导入导出均未完成。
6. 编辑器已有自动保存、Ctrl/Cmd-S、undo/redo、revision 冲突和最多 25 个快照；无完整版本 diff/provenance/全部历史保留。固定四角色 run 的中断标记不是任务恢复。
7. 历史 33 项后端测试及 TS/build 不代表 v1.3.0 已验证。Tiptap 实时写作与源码/分栏/阅读往返、Markdown 安全、模板退役/旧备份兼容、题材一致性及“启动协作”按钮裁切均待补证。原 36 步保留编号，第 2 步模板使用已撤销，其余 35 步和新增兼容验收尚未完成。

需求范围、可验收条件与阶段见 [REQUIREMENTS_TRACEABILITY.md](REQUIREMENTS_TRACEABILITY.md)。
