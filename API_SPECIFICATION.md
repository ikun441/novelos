# NovelOS API 规范与现状

术语：创作类型即题材（genre，如玄幻、言情、都市，支持自定义）；作品模板（project_type_id）定义长篇、剧本等结构和字段。新建、作品设置、书架及编辑器共用 genre，默认玄幻；保留原有作品题材。

版本 v1.2.0。FastAPI 通过 Next.js 同源 /api rewrite 提供本机 API（Next 2525，FastAPI 8787）。本轮新增 API 与对应 UI 尚待用户验收，没有浏览器复验。

## 通用错误与请求限制

错误响应包含 error 对象，字段 code、message、request_id；detail 保留兼容，验证错误的 detail 为去敏字段位置。每个应用错误均有 X-Request-ID，包括 500；request limit 413 也返回该头。验证失败 422 validation_error，SQLite integrity 409 database_conflict，SQLite error 503 database_unavailable，内部错误 500 internal_error，HTTPException 使用 http_<status>。错误体不暴露原始异常。

常规请求上限 3 MiB；精确路径 POST /api/backups/restore 上限 10 MiB。超限 413。尚无全局 rate limiter、用户认证或完整文件上传扫描。

## 项目类型

schema_json 是 9 种受控字段定义的 JSON 列表，不是通用 JSON Schema 标准引擎。字段为 key、label、type、required、options；详见 DATABASE_SCHEMA.md。

| 方法与路径 | 行为 |
| --- | --- |
| GET /api/project-types?include_archived=false | 列表；默认不含归档，内置项优先并按名称排序 |
| POST /api/project-types | body: name、description、fields；创建自定义类型，201；活动名称不区分大小写唯一；记录 created event |
| PUT /api/project-types/{id} | body 带 revision>=1；修改自定义类型。内置、同名、旧 revision、与已存字段值不兼容时 409；成功递增 revision 并记 event |
| PATCH /api/project-types/{id} | body: revision、archived；管理 UI 使用的归档/恢复入口，校验并发并记录 event |
| DELETE /api/project-types/{id}?revision=N | revision 必传且 >=1；归档自定义类型、递增 revision 并记 event；内置或版本冲突 409；不物理删除 |
| GET /api/project-types/references?novel_id=… | 返回活动作品；指定 novel_id 时再返回该作品的实体，供 relation 选择 |

## 项目备份

| 方法与路径 | 行为 |
| --- | --- |
| GET /api/novels/{novel_id}/backup | application/json attachment；filename novel-backup-{id}.json；最大 10 MiB；存在包外 relation 返回 409 |
| POST /api/backups/restore | application/json raw body，最大 10 MiB；成功 201 返回新副本 id/title；不覆盖已有作品。媒体类型错误 415，结构/关联错误 422，超限 413 |

包格式 novelos-project-backup v1，包含作品、类型定义、章节、快照、本作品实体及笔记。恢复重新映射资源 ID。排除 API key/settings、author profile、全局笔记、runs/tasks。不是完整作品导入导出。

## 有限审计查询

GET /api/audit-events?limit=50&before=<timestamp>。limit 为 1–200；before 筛选严格早于指定时间；按时间倒序并解析 details。当前事件包括资料更新、类型创建/更新、作品/章节保存、备份导出/恢复。没有 actor 身份、全量覆盖、防篡改或专用 UI，因此不构成完整审计系统。

## 既有端点

| 方法/路径 | 用途 |
| --- | --- |
| GET /api/health | 状态及 v1.2.0 版本 |
| GET /api/bootstrap?utc_offset=… | 工作台初始化数据 |
| GET/PUT /api/profile | 作者资料；PUT revision 冲突保护 |
| POST /api/novels | 创建作品；可选 project_type_id、type_revision、custom_fields；未选类型兼容旧项目 |
| GET/PATCH /api/novels/{id} | 作品读取/更新；PATCH 支持 genre 修改已有作品题材，并支持 custom_fields/type_revision；genre 与模板关联独立，不自动重写旧题材 |
| POST /api/novels/{id}/chapters；PATCH /api/chapters/{id} | 章节创建/乐观 revision 保存，保存产生快照 |
| GET /api/chapters/{id}/history | 有限历史快照 |
| POST /api/notes；PUT/DELETE /api/notes/{id} | 笔记 CRUD |
| POST /api/novels/{id}/entities；PUT/DELETE /api/entities/{id} | 受限类型自由文本实体 CRUD |
| PUT /api/settings；POST /api/settings/test | 模型设置及连通性测试 |
| POST /api/runs；GET /api/runs/{id}；POST /api/runs/{id}/cancel、/apply | 固定角色 run 管理；非可配置 Agent、Proposal 审批或恢复 DAG |
| GET /api/novels/{id}/export | Markdown 正文导出，不是备份 |

FastAPI /docs 和 /openapi.json 提供接口发现。人物/心理/关系、地图/规则、剧情图/时间线/伏笔、研究检索、Proposal、可恢复工作流及完整 ZIP/JSON 导入导出 API 仍缺。新 API 与 UI 待用户验收，无浏览器复验。
