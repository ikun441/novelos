# NovelOS 系统架构

版本：v1.2.0；更新日期：2026-12-13。Phase 1 进行中，以下明确区分当前实现与后续目标。

## 当前请求与数据路径

~~~text
Next.js 桌面工作台 / 编辑器 / 类型与备份设置
     │ src/lib/api.ts，同源 /api
Next.js rewrite → FastAPI 127.0.0.1:8787
     │ main + api/{writing,profile,project_types,backups,audit}
     │ schemas / services（含 agent_runtime）
     ▼
core/database.py → SQLAlchemy Engine.raw_connection()
     │ driver_connection + sqlite3.Row + 原始 SQL
     ▼
SQLite：novels / chapters / snapshots / entities / notes
        runs / tasks / settings / writing_log / project_types / audit_events
        Alembic 0001_initial_schema / alembic_version
~~~

SQLAlchemy 提供连接配置、生命周期和提交/回滚；业务 SQL 仍由 SQLite driver 执行。当前没有 declarative ORM models、Session、完整 repository/unit-of-work；Alembic target_metadata 为 None，不能声称 ORM 或自动生成迁移已就绪。SQLite 是唯一实现的数据后端。

main 保留启动、bootstrap、模型设置及 run 接口；写作 CRUD 已拆到 writing router，执行逻辑在 agent_runtime，类型/备份/审计/资料各有模块。这是增量拆分，尚未达到所有领域均完整分层。

## 启动与迁移

应用 lifespan 先执行 upgrade_database，将数据库升级至 head，再种入 7 种内置模板及空库示例数据。旧库在 revision 不一致且已含业务表时先以 SQLite backup API 保存副本到数据库同目录的 backups 子目录。0001 原地补充 project_types、audit_events 以及 novels 类型列，保留原数据；记录 alembic_version。downgrade 禁用以避免破坏数据，当前不支持 offline SQL 或 PostgreSQL 迁移。

连接启用 foreign_keys；业务 context manager 成功提交、异常回滚。启动启用 WAL。运行中的旧任务标记 interrupted，不能跨进程恢复；asyncio worker 仍在进程内。

## 当前横切能力

- core/errors.py 安装统一 error 信封与 request ID，兼容旧 detail；数据库/意外错误返回安全消息。该处理器避免输出原始异常文本，但不代表全系统日志已完成脱敏审计。
- core/request_limits.py 在解析前限制请求：常规 3 MiB，精确 restore 路径 10 MiB，超限 413。未实现全局限流、登录和成员权限。
- 类型 schema 是最多 40 项受控字段列表；服务端验证 9 种值类型、选项、必填与已存项目兼容性。PUT/PATCH 乐观 revision；DELETE 归档必传 revision>=1 查询参数，同样校验版本并记录审计；UI 实际使用 PATCH。
- 备份服务严格验证 JSON 结构、ID/归属及 relation；副本恢复重映射所有资源 ID，在事务中写入。没有文件解压或任意目标路径。项目包排除凭证/profile/global note/run；迁移整库快照则保留这些原始数据。
- audit_events 记录有限操作，与相关写事务联动；不具备认证主体、防篡改、全量操作或工作流审批审计能力。

## 领域演进边界

| 领域 | 当前基础 | 后续目标 |
| --- | --- | --- |
| projects | novels、project_types、自定义字段/归档、JSON 副本 | 图标/模块/章节/Agent/workflow 模板、复制、全量导入导出与项目隔离 |
| editor | revision、最多 25 快照、自动/手动保存 | 完整来源/摘要/diff/恢复版本链、上下文 allowlist/token、选区 AI 提案 |
| characters/world/plot | 通用文本 entities | 心理/认知/非对称关系、知识规则、SVG 图层区域、剧情图/条件/事件/时间线/伏笔 |
| agents/collaboration | 四角色顺序执行、run/task 查询取消采用 | Provider adapter、可配置团队、工具授权、提案审批、持久化 DAG/恢复、Blueprint |
| research/analysis | 灵感及写作字数统计 | 研究文件、FTS5/向量接口、证据报告、决策、Branch/Fork/Merge |
| storage/security | SQLite 迁移备份、项目 JSON 新副本、请求边界 | ORM/完整权限/密钥保护、恢复演练、完整资产包和安全验收 |

目标写入流为：资源归属/身份/capability/revision 验证 → 草稿或提案 → 作者逐项审批 → 事务写入正式数据及版本/审计。此流的大部分仍未实现，现有 run apply 不能当作审批系统。

## 本地进程与验证

scripts/serve.py 启动 loopback Next.js 2525 与 Uvicorn 8787。--dev 开启 Uvicorn --reload；Next 开发使用 .next-dev，生产 build/start 使用 .next，因此开发运行时可以构建生产产物。脚本拒绝复用已占用端口；这不表示两个完整服务实例能共享这两个端口同时启动。

主代理本轮实际工具验证 33 tests、TS/build 通过。无浏览器复验，新增 API/UI 待用户验收；完整 Phase 1 和 DOCX 来源需求仍未完成。详见 [REQUIREMENTS_TRACEABILITY.md](REQUIREMENTS_TRACEABILITY.md)。
