# NovelOS 数据库结构与迁移

术语：创作类型即题材（genre，如玄幻、言情、都市，支持自定义）；作品模板（project_type_id）定义长篇、剧本等结构和字段。新建、作品设置、书架及编辑器共用 genre，默认玄幻；保留原有作品题材。

版本 v1.2.0；Phase 1 仍进行中。

## 当前连接和迁移

SQLAlchemy 2.x Engine 管理 SQLite 连接，连接配置 sqlite3.Row、外键和事务；业务访问通过 raw driver connection 与原始 SQL，当前没有 ORM models、Session、完整 repository/unit-of-work。Alembic 0001_initial_schema 是唯一迁移；应用启动自动执行至 head。旧库迁移前通过 SQLite online backup 保存副本到数据库同目录 backups 子目录，目录权限 0700、备份文件 0600。已有业务表的无版本库先 stamp base，再原地补列/缺表并记录 alembic_version。downgrade 被禁用以防数据丢失；当前迁移仅支持 SQLite，不支持 offline SQL。

主代理本轮实际运行并通过 migration 5 项测试：旧库备份与数据保留、迁移幂等、CLI revision 提交、全表/seed、SQLite Row 兼容。这不代表 ORM、后续迁移、PostgreSQL 或整个 Phase 1 完成。

## 当前表

| 表 | 当前用途 | 限制 |
| --- | --- | --- |
| novels | 作品元数据，新增 project_type_id、custom_fields | 旧作品可不绑定类型；无成员 ACL |
| project_types | 名称/描述/schema_json/revision/archive/builtin/时间 | schema_json 是 typed 字段定义列表，不是通用 JSON Schema 标准引擎；无图标/模块/章节/Agent 模板 |
| chapters | 作品正文、状态、顺序、revision、时间 | 有限版本能力 |
| snapshots | 章节标题/正文快照 | UI 最多 25 项；无完整 diff/provenance |
| entities | 作品内角色/地点/设定自由文本 | 不是结构化人物、地图、世界知识模型 |
| notes | 灵感/协作笔记，可关联作品或全局 | 全局笔记不进入项目备份 |
| runs/tasks | 固定角色执行记录 | 进程内执行；重启标记 interrupted，不会恢复 |
| settings | Provider 设置、目标、作者资料等 | API key 可存于其中，静态加密未实现 |
| writing_log | 每日字数 | 非审计日志 |
| audit_events | 有限操作 action、target、details、时间 | 无 actor 身份列、防篡改或全量覆盖 |
| alembic_version | 当前迁移版本 | 仅 0001 初始迁移 |

## 类型定义与值验证

内置 7 种：长篇小说、短篇小说、轻小说、剧本、游戏剧情、互动小说、世界观设定集。自定义类型支持创建、修改、归档。内置类型不可修改/归档；归档保留已有作品关联，不物理删除。

schema_json 保存最多 40 个 typed field 定义：key、label、type、required、options。type 取 string、number、boolean、date、text、select、multi_select、relation、json。key 小写字母开头，后接小写字母/数字/下划线，长度 1–40 且唯一；label 1–60。类型名 1–60，描述最多 500。options 最多 30 个，去空格后非空、唯一且不超过 80 字；select/multi_select 必须有 options，其他类型不允许 options。

值约束：string <=500，text <=10,000；number 必须有限且不接受 bool；boolean 必须为 bool；date 为 ISO YYYY-MM-DD；select/multi_select 必须匹配 options；relation 为 1–120 字符字符串；json 必须可序列化、拒绝 NaN，序列化后 <=20,000 字符。拒绝未知字段、缺失 required 字段和超过字段数上限的输入。更新类型时重验所有关联作品；不兼容返回 409，更新不落库。PUT/PATCH 使用 revision 乐观并发。DELETE 归档接口必须提供 revision 查询参数且 >=1，记录审计；设置管理 UI 使用 PATCH。

relation 验证可接受现存作品 ID 或实体 ID；实体选项限定所选作品。作品模板字段不是任意可查询的关系图。单作品备份遇到指向包外资源的 relation 会 409，因为无法完整保留其目标。

## 项目 JSON 备份

novelos-project-backup version 1 包含作品资料、自定义类型 schema、章节、快照、本作品实体和本作品笔记。restore 限制 10 MiB；校验结构、重复 ID、归属、类型值和关系，再以新 ID 重建副本，标题/恢复类型追加副本标识；事务失败回滚，源作品不被覆盖。外部 relation 导出返回 409。

项目包不包含 API key/settings、作者 profile、全局笔记、runs/tasks，也不包含完整 DOCX/ZIP 产品需求中的人物、地图、剧情、研究域和附件。它不是整库迁移备份；迁移备份可能含全部原库敏感数据。

## 后续数据模型

用户/成员 ACL、完整 Project/ChapterVersion、人物心理/状态/知识/关系、知识关系、地图/图层/规则、剧情图/条件/时间线/伏笔、Agent/Provider/权限/团队/可恢复工作流、Proposal/Decision、研究文档/引用与完整备份清单仍未建模。保持完整需求范围，按 [REQUIREMENTS_TRACEABILITY.md](REQUIREMENTS_TRACEABILITY.md) 分期验收。
