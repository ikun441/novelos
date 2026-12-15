# NovelOS 部署与数据保护

## 支持形态

当前代码版本 v1.3.12，沿用单用户本机桌面浏览器形态，desktop only。scripts/serve.py 分别监听 127.0.0.1:2527（Next.js）和 127.0.0.1:8787（FastAPI），同源 `/api` 由 Next rewrite 转发；`NOVELOS_API_URL` 可调整 Next rewrite 目标。默认 SQLite 为 backend/data/novelos.sqlite3，可用 NOVELOS_DATABASE 覆盖。不是原生桌面安装包，也不是多用户服务器。

**不要**将服务绑定公网、开放端口、配置外部反向代理或作为共享服务运行。当前缺少登录、成员 ACL、CSRF/session、完整 Agent 授权与生产 hardened deployment；loopback 是重要边界。

## 迁移与恢复

服务启动自动运行 Alembic upgrade head。既有库升级前创建 SQLite online backup，存于数据库同目录 backups 子目录，0700 目录、0600 文件。当前迁移包括 `0001_initial_schema`、`0002_worldbuilding`、`0003_character_profiles` 和 `0004_ocean_character_profile`；仅支持 SQLite，downgrade 被禁用。升级前应停止其他数据库写入者，并留存/保护该副本。该副本是原库快照，可能包含 settings 凭证、profile 等全部原库数据。

v1.3.0 撤下作品模板 UI、新建/修改处理及活动 `/api/project-types` 端点；genre 仍为玄幻、言情、都市等题材。既有 `project_types`、`project_type_id`、`custom_fields` 只为旧备份兼容保留；不得删表/删列或清空旧值，不增加破坏性迁移。兼容结果待本轮验证。

应用内作品备份导出 v5 单作品 JSON 或 ZIP，限 10 MiB；包含当前已建模的作品、章节及版本、实体/历史和作品笔记，并兼容 v1–v4 包。ZIP 附带 SHA-256 manifest。恢复创建新副本，不覆盖源作品；包排除 key、profile、全局笔记和 runs/tasks。完整未来领域和媒体附件尚未建模；本轮 Phase 2 验收按用户要求跳过。没有原生安装包、云同步或数据库备份加密。

Provider Key 可通过 `OPENAI_API_KEY` 注入，也可经设置以 0600 权限保存到 Git 忽略的仓库根 `.env.local`；不写入 SQLite。启动时会迁移并删除旧数据库中的 Key。保护本机账户及数据库/迁移备份文件权限，不要公开上传数据库、`.env*`、日志或备份。

## 进程和开发构建

生产使用 npm run build 与 python scripts/serve.py。开发使用 python scripts/serve.py --dev；Uvicorn reload，Next 开发目录 .next-dev，与生产 .next 隔离，开发服务运行时可以构建生产 bundle。脚本拒绝 2527/8787 已占用。生产 bundle 不会被开发构建覆盖。

服务重启会把活跃 runs/tasks 标记 interrupted；没有 DAG 恢复能力。SQLite 是唯一支持后端；PostgreSQL、Docker、云托管均非当前交付。

默认 Tiptap 实时写作保留 Markdown 源码/分栏/阅读；共享 `react-markdown` + `remark-gfm` 用于阅读/预览，存储与导出仍用 Markdown。v1.3.5 本轮验证结果见 CHANGELOG.md；全量 UI 与 DOCX 需求验收仍未完成。

## 后续上线门槛

公网或共享部署前须先实现并验收：身份认证、服务端授权和项目隔离、密钥安全存储、限流、完整请求/上传校验、敏感数据日志控制、可恢复任务、备份恢复演练、TLS/reverse proxy 安全配置、迁移策略与受支持平台。安全、导入导出和完整域模型仍未完成；原 36 步编号保留，第 2 步模板使用按最新指示撤销，其余 35 步仍待验收。详见 REQUIREMENTS_TRACEABILITY.md。
