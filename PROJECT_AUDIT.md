# NovelOS 项目审计

审计日期：2026-12-13。版本基线：v1.2.0（package、帮助信息与 API 已同步版本）。产品目标为 desktop only；桌面用户优先于原需求中的移动端适配文字。

## 结论与证据

Phase 0 文档基线已建立；**Phase 1 仍在进行中，完整 DOCX 来源需求未完成**。当前工作台已实现迁移、统一错误、类型字段管理、项目 JSON 备份与有限审计事件；这些增量不代表完整创作操作系统或完整阶段验收。

主代理本轮实际工具验证：migration 5 + workflow 8 + project type 4 + backup/error 13 + requestlimit 3，共 **33 tests 通过，TypeScript 与 production build 通过**。本轮按改动范围分次进行必要检查，没有浏览器复验；新增 API 对应 UI 仍待用户验收。

## 当前可核实现状

- 前端：Next.js 15、React 19、TypeScript、Tailwind CSS 4，保留工作台、作者资料、编辑器与 Liquid Glass 视觉。设置页新增作品模板管理和备份面板；新建作品和管理作品表单支持类型自定义字段。没有引入 React Flow、shadcn/ui 或 Zustand。
- 后端：FastAPI/Pydantic。写作 API 拆至 backend/app/api/writing.py，Agent 执行拆至 services/agent_runtime.py；另有 project_types、backups、audit、profile 路由与服务。部分设置和 run API 仍在 main.py；完整 repository/domain 分层尚未形成。
- 数据层：SQLAlchemy Engine 管理连接，实际读写为 raw SQLite connection、sqlite3.Row 和原始 SQL，**不是 ORM models**。Alembic 0001_initial_schema 在启动时自动升级旧库，迁移前用 SQLite online backup 留存旧库；重复启动幂等，迁移版本持久化。
- 数据表：原有 novels、chapters、snapshots、entities、notes、runs、tasks、settings、writing_log，新增 project_types、audit_events，以及 Alembic 版本表。作品增加 project_type_id、custom_fields，旧作品可不绑定类型继续使用。
- 类型：7 种内置模板，另支持自定义类型；9 种 typed field。服务端处理字段/选项/值校验、内置类型保护、同名冲突、revision 和已存作品兼容性。PUT/PATCH 使用 revision；DELETE 归档也必传 revision 查询参数并记录审计，不是物理删除。
- 可靠性：统一 error 信封、request ID；常规请求 3 MiB、恢复请求 10 MiB。JSON 项目备份含章节、快照、实体、作品笔记及类型 schema；恢复为新 ID 新副本，不覆盖原作品。外部 relation 不能随单作品包恢复，导出返回 409。
- 隐私边界：项目 JSON 不包含 API key、作者资料、全局笔记、runs/tasks，也不是整库备份。数据库迁移备份是原库快照，可能包含 settings 中的密钥和作者资料，必须按敏感本地数据保护。
- 审计：GET /api/audit-events 可读取有限操作事件；已有作品/章节保存、类型创建/更新、资料更新、备份导出/恢复记录。没有完整 actor 身份、全覆盖或防篡改保证。
- 运行：两个 loopback 服务，Next.js 2525 / FastAPI 8787；默认 SQLite 位于 backend/data/novelos.sqlite3，可由 NOVELOS_DATABASE 覆盖。--dev 使用 Uvicorn reload；Next 开发产物 .next-dev 与生产 .next 分离，可在开发服务运行时构建生产产物。

## 关键遗漏与后续门槛

1. ORM models、完整仓储/事务工作单元及全领域关系化模型未完成；当前 Alembic 只有初始迁移，PostgreSQL 未支持。
2. 类型名称/描述/typed schema CRUD 已落地；图标、默认/可选模块、默认章节结构、默认 Agent/工作流仍待 Phase 2 及后续。受控字段定义并非任意完整 JSON Schema 引擎。
3. Relation 当前允许现有作品 ID 或本作品实体 ID；可包含外部作品引用。可移植备份只允许本作品及本作品实体，不能误写为所有跨作品引用在创建时均被禁止。
4. 无用户认证、成员 ACL、Agent RBAC/capability 执行器、密钥加密存储、全局限流、完整上传防护、持久化可恢复 DAG 或逐项提案审批；当前仅适合受信任账户的本机运行。
5. 人物心理/关系、世界地图/规则、剧情图/事件/时间线/伏笔、研究检索、Blueprint、决策日志、分支与完整 ZIP/JSON/Markdown/TXT 导入导出均未完成。
6. 编辑器已有自动保存、Ctrl/Cmd-S、undo/redo、revision 冲突和最多 25 个快照；无完整版本 diff/provenance/全部历史保留。固定四角色 run 的中断标记不是任务恢复。
7. 33 项后端测试、TS/build 通过不能替代桌面 UI 用户验收、完整安全矩阵和最终 36 步端到端验收。

需求范围、可验收条件与阶段见 [REQUIREMENTS_TRACEABILITY.md](REQUIREMENTS_TRACEABILITY.md)。
