# NovelOS 系统架构

## v1.4.18 运行路径

写作、作者资料、模型设置、初始化读取/统计、审计查询和 Agent run 生命周期使用 SQLAlchemy 仓储及 UnitOfWork。档案可绑定到固定角色；任务创建事务将所选档案的 revision、指令、模型、参数和失败策略写入独立快照，档案后续编辑不改变既有任务。模型请求在事务之外运行；run/task 状态用条件更新保护取消后的迟到写入，Agent 支持停止、最多三次重试和失败后继续。备份和种子/迁移初始化保留旧 SQL 路径；身份/权限和可恢复工作流仍未实现。

当前代码版本：v1.4.18；更新日期：2026-12-20。Phase 1、Phase 4、Phase 5 和 Phase 6 均未完成。规则正文证据在世界知识库规则详情中读写并显示过期状态；世界观冲突检查以显式选择的规则为准，只注入当前有效的作者正文依据；影响分析附显式引用来源类型、记录 ID、字段和修订号，并展示人物动态状态、认知、出场及关系的来源字段；章节正文名称命中列为待核验候选，作者确认后可整理为显式章节关联。故事事件/多时间线 API 支持世界时间、叙事时间、实体/章节引用及有序多线成员；伏笔 API 与伏笔工作台已支持独立记录、章节/段落、关联目标、回收计划和超期提示；剧情图 API 与工作台支持节点、连线、声明式条件组合编辑、只读条件评估、位置保存、结构分析、跨域一致性报告和时间线/伏笔可点击联动，并关联人物/设定、章节、故事事件、时间线和伏笔。章节历史使用 chapter_versions，项目备份使用 v20 JSON/安全 ZIP；Alembic head 为 `0024_run_agent_profiles`。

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
SQLite：novels / chapters / chapter_versions / snapshots / entities / notes
        runs / tasks(agent_profile_snapshot_json) / agent_profiles / settings / writing_log / audit_events
        story_events / story_event_references / story_timelines / story_timeline_events
        story_plot_nodes / story_plot_edges / story_plot_node_references
        project_types / novels 模板列（仅旧备份兼容）
        Alembic 0001_initial_schema … 0024_run_agent_profiles / alembic_version
~~~

写作 CRUD、人物领域、地图 CRUD/历史、世界规则正文证据、故事事件/时间线、伏笔和剧情图已 ORM 化并使用 repository/unit-of-work；其他 API 路由仍有 raw SQL，数据库 schema 仍由 Alembic 管理，迁移不是自动生成。事件引用、timeline scope 和伏笔关联目标在写入时检查作品归属，并由实体删除入口保护已知关联、事件删除入口清理时间线成员、伏笔删除入口保护其关联数据；章节删除 API 尚未提供。规则证据由作者手工标注，不包含自动语义一致性分析；SQLite 是唯一实现的数据后端。

main 保留启动、bootstrap、模型设置及 run 接口；写作 CRUD 已拆到 writing router 与 SQLAlchemy 仓储，执行逻辑在 agent_runtime，备份/审计/资料各有模块。`model_provider` 同时服务 Agent 生成与连接测试，按保存设置选择 Responses 或 Chat Completions，并处理流式与非流式响应。API Key 保存于被 Git 忽略且权限为 0600 的 `.env.local`，兼容迁移旧 SQLite Key。模板 UI、新建/修改处理和整个 `/api/project-types` 活动路由族已撤下；遗留模板数据仅供旧备份兼容。这是增量拆分，尚未达到所有领域均完整分层。

事件引用已接入世界设定影响分析；实体删除入口阻止已知事件引用和时间线范围引用，事件删除会清理其时间线成员，章节删除 API 尚未提供。

## Markdown 展示边界（本轮待验收）

主代理统一 `react-markdown` + `remark-gfm` 共享组件，覆盖章节阅读、编辑器分栏预览、笔记/设定阅读及 Agent 输出；基础格式工具栏操作 Markdown 源文本。阅读层不执行原始 HTML，拦截危险链接协议；数据库、快照与导出保留源文本，不做 HTML 回存或内容迁移。该展示安全边界不能代替后端 Agent 权限检查。

## 启动与迁移

应用 lifespan 执行 upgrade_database，将数据库升级至 head，并处理空库示例数据。v1.2.0 的 0001 已建立 project_types、audit_events 及 novels 模板列；本轮保留这些兼容元数据，不做删表/删列或数据清空，也不以启动种入模板恢复活动功能。旧库升级前仍用 SQLite backup API 留存副本；downgrade 禁用，当前不支持 offline SQL 或 PostgreSQL 迁移。启动/兼容行为由后端代理落实，待验证。

连接启用 foreign_keys；业务 context manager 成功提交、异常回滚。启动启用 WAL。运行中的旧任务标记 interrupted，不能跨进程恢复；asyncio worker 仍在进程内。

## 当前横切能力

- core/errors.py 安装统一 error 信封与 request ID，兼容旧 detail；数据库/意外错误返回安全消息。该处理器避免输出原始异常文本，但不代表全系统日志已完成脱敏审计。
- core/request_limits.py 在解析前限制请求：常规 3 MiB，精确 restore 路径 10 MiB，超限 413。未实现全局限流、登录和成员权限。
- genre 仍是玄幻、言情、都市等作品题材；旧模板 schema/值仅在历史备份兼容边界处理，不再参与普通新建/修改作品或活动 API。
- 备份服务严格验证 JSON 结构、ID/归属及 relation；副本恢复重映射所有资源 ID，在事务中写入。没有文件解压或任意目标路径。项目包排除凭证/profile/global note/run；迁移整库快照则保留这些原始数据。
- audit_events 记录有限操作，与相关写事务联动；不具备认证主体、防篡改、全量操作或工作流审批审计能力。

## 领域演进边界

| 领域 | 当前基础 | 后续目标 |
| --- | --- | --- |
| projects | novels/genre、归档、JSON 副本；遗留模板数据仅为兼容 | 作品复制、全量导入导出与项目隔离；不再扩展模板 |
| editor | revision、最多 25 快照、自动/手动保存；共享 Markdown 阅读/分栏与基础工具栏待验收 | 完整来源/摘要/diff/恢复版本链、上下文 allowlist/token、选区 AI 提案 |
| characters/world/plot | 人物领域、结构化世界规则/证据、可编辑地图及历史；故事事件、多时间线、伏笔和剧情图后端 CRUD/排序/关联；剧情图工作台支持节点拖动保存、连线维护、人物/设定/章节/事件/时间线/伏笔关联和声明式条件保存 | 条件执行/一致性推理、自动布局、撤销/重做、伏笔图与时间线可视化、创作时间语义/冲突分析、章节引用删除保护及 Agent 伏笔建议 |
| agents/collaboration | 四角色顺序执行、双协议 Provider、流式/非流式请求；可按角色选择已启用档案，冻结 prompt/model/受限参数/失败策略并记录任务摘要；stop/retry/continue | 身份和作品/团队归属、Provider 密钥引用、工具授权、Proposal 审批、持久化 DAG/重启恢复、Blueprint |
| research/analysis | 灵感及写作字数统计 | 研究文件、FTS5/向量接口、证据报告、决策、Branch/Fork/Merge |
| storage/security | SQLite 迁移备份、项目 JSON 新副本、请求边界、写作域 ORM/事务仓储、本机密钥文件 | 其余路由 ORM 迁移、完整权限/密钥治理、恢复演练、完整资产包和安全验收 |

目标写入流为：资源归属/身份/capability/revision 验证 → 草稿或提案 → 作者逐项审批 → 事务写入正式数据及版本/审计。此流的大部分仍未实现，现有 run apply 不能当作审批系统。

## 本地进程与验证

scripts/serve.py 启动 loopback Next.js 2527 与 Uvicorn 8787。--dev 开启 Uvicorn --reload；Next 开发使用 .next-dev，生产 build/start 使用 .next，因此开发运行时可以构建生产产物。脚本拒绝复用已占用端口；这不表示两个完整服务实例能共享这两个端口同时启动。

历史验证记录：早期版本曾通过后端测试、TypeScript 检查、生产构建及局部浏览器检查；当前 v1.4.7 已通过本轮记录的生产构建、Python 编译、隔离数据库迁移和关联清理脚本，完整测试与浏览器验收仍未运行。完整浏览器、Phase 1 和 DOCX 来源需求仍未完成。详见 [REQUIREMENTS_TRACEABILITY.md](REQUIREMENTS_TRACEABILITY.md)。
