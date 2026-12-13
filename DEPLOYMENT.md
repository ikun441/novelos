# NovelOS 部署与数据保护

## 支持形态

v1.2.0 面向单用户本机桌面浏览器。scripts/serve.py 分别监听 127.0.0.1:2525（Next.js）和 127.0.0.1:8787（FastAPI），同源 /api 由 Next rewrite 转发。默认 SQLite 为 backend/data/novelos.sqlite3，可用 NOVELOS_DATABASE 覆盖。不是原生桌面安装包，也不是多用户服务器。

**不要**将服务绑定公网、开放端口、配置外部反向代理或作为共享服务运行。当前缺少登录、成员 ACL、CSRF/session、完整 Agent 授权与生产 hardened deployment；loopback 是重要边界。

## 迁移与恢复

服务启动自动运行 Alembic upgrade head。既有库升级前创建 SQLite online backup，存于数据库同目录 backups 子目录，0700 目录、0600 文件。当前唯一 migration 为 0001_initial_schema；仅支持 SQLite，downgrade 被禁用。升级前应停止其他数据库写入者，并留存/保护该副本。该副本是原库快照，可能包含 settings 凭证、profile 等全部原库数据。

应用内项目备份导出单作品 JSON，限 10 MiB；包括作品、章节、快照、实体、作品笔记与类型 schema。恢复创建新副本，不覆盖源作品。包排除 key、profile、全局笔记、runs/tasks；包外 relation 导出 409。它不是整库备份或总需求中的全域 ZIP 导出。没有原生安装包、云同步或数据库备份加密。

当前 Provider key 可从环境变量注入，也可经设置保存于 SQLite；数据库静态密钥加密未实现。限制本机账户和数据库/迁移备份的文件权限，不要公开上传数据库、.env、日志或备份。

## 进程和开发构建

生产使用 npm run build 与 python scripts/serve.py。开发使用 python scripts/serve.py --dev；Uvicorn reload，Next 开发目录 .next-dev，与生产 .next 隔离，开发服务运行时可以构建生产 bundle。脚本拒绝 2525/8787 已占用。生产 bundle 不会被开发构建覆盖。

服务重启会把活跃 runs/tasks 标记 interrupted；没有 DAG 恢复能力。SQLite 是唯一支持后端；PostgreSQL、Docker、云托管均非当前交付。

## 后续上线门槛

公网或共享部署前须先实现并验收：身份认证、服务端授权和项目隔离、密钥安全存储、限流、完整请求/上传校验、敏感数据日志控制、可恢复任务、备份恢复演练、TLS/reverse proxy 安全配置、迁移策略与受支持平台。总需求的安全、导入导出、域模型和完整 36 步验收仍未完成。详见 REQUIREMENTS_TRACEABILITY.md。
