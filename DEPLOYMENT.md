# NovelOS 部署与数据保护

## 支持形态

NovelOS 仍在开发中，支持本机浏览器、一名所有者和可选的只读账号。`scripts/serve.py` 启动 Next.js（127.0.0.1:2527）和 FastAPI（127.0.0.1:8787）；前端 `/api` 同源转发到后端，构建时可通过 `NOVELOS_API_URL` 指定本机目标。SQLite 默认位于 `backend/data/novelos.sqlite3`，可用 `NOVELOS_DATABASE` 指定其他本机文件。

**不要**将服务绑定公网、开放端口、配置外部反向代理或作为共享服务运行。工作区默认无需登录。启用 [账号和按书授权](AUTHENTICATION.md) 后，建议固定 `NOVELOS_REQUIRE_AUTH=1`，并单独保护业务库旁的认证目录。整个设置仍依赖可信的本机系统账号。

## 迁移与恢复

如果旧库出现 agent_team_members 与 agent_profiles 的外键不匹配，请停止旧服务，再用新版启动器升级。0055 会补回所需索引和外键，不需要删除数据库或修改迁移标记。若提示历史修订重复、约束不符或无效引用，请保留原库及备份，先在副本核对冲突。不要强行跳过迁移。

服务启动自动运行 Alembic upgrade head。既有库升级前创建 SQLite online backup，存于数据库同目录 backups 子目录，0700 目录、0600 文件。当前迁移路径及 head 见 [数据库说明](DATABASE_SCHEMA.md)；仅支持 SQLite，downgrade 被禁用。升级前应停止其他数据库写入者，并留存/保护该副本。该副本是原库快照，可能包含 settings 凭证、profile 等全部原库数据。

v1.3.0 撤下作品模板 UI、新建/修改处理及活动 `/api/project-types` 端点；genre 仍为玄幻、言情、都市等题材。既有 `project_types`、`project_type_id`、`custom_fields` 只为旧备份兼容保留；不得删表/删列或清空旧值，不增加破坏性迁移。

应用内导出单作品 JSON 或 ZIP（v31，兼容 v1–v30），文件及项目 JSON 各限 10 MiB，ZIP 解压总量限 50 MiB。ZIP 包含 SHA-256 清单和正式章节 Markdown。整书蓝图输入、草稿和正式框架、节点私有备注、实验分支、基线、修订、创作决策与证据摘录只进入项目 JSON。文件可能含被否决的原稿和建议，分享前请先核对。工作流节点提示词会随协作结构导出，分享前可以取消勾选。导入档案禁用且不带权限。作品包不含模型连接与凭证、作者资料、全局笔记、全局档案、运行任务、蓝图分工、提案原件、分析报告或原始附件，不能用作完整实例备份。恢复蓝图后，请先在目标工作区重新分配六个阶段的 Agent，再确认生成。

恢复演练：在独立目录设置空白 `NOVELOS_DATABASE`，不复制密钥。启动后先预览备份，对照章节、卷、人物、地图、剧情、决策关联及分支修订数量。确认恢复为新副本后，重新打开副本，检查引用、父分支版本和正式稿。预览或校验失败时保留原库及原包，不要手工改版本号重试。

Provider Key 可通过 `OPENAI_API_KEY` 注入，也可经设置以 0600 权限保存到 Git 忽略的仓库根 `.env.local`；不写入 SQLite。启动时会迁移并删除旧数据库中的 Key。保护本机账户及数据库/迁移备份文件权限，不要公开上传数据库、`.env*`、日志或备份。

可选 `NOVELOS_SECRET_BACKEND=keyring`。先阅读 [安装、预演及迁移](CREDENTIALS.md)，仅切换模式不会移动原有凭据。使用系统密钥库时，请保留项目原路径。只允许一个应用进程操作同一个业务库，工作流自动恢复策略见 [工作流队列](WORKFLOW_WORKER.md)。

## 进程和开发构建

生产使用 npm run build 与 .venv/bin/python scripts/serve.py。启动器先检查 2527/8787 是否空闲，再核对 .next/BUILD_ID 的版本前缀。缺失、旧格式或版本不符时会先重建，失败时不会启动数据库。构建 ID 还含随机后缀；相同版本下若改了源码或转发地址，请手动重新构建。开发使用 .venv/bin/python scripts/serve.py --dev，Uvicorn reload，Next 开发目录 .next-dev 与生产 .next 隔离。任一子服务意外退出时启动器会停止另一端并报错，避免只剩一端运行。

服务重启会将活跃协作任务标记为中断；符合条件且未携带临时图片的运行可手动续跑。持久化工作流可从中断状态恢复，恢复前重新校验权限与配置。不要假设外部请求只执行一次。仅支持 SQLite；PostgreSQL、容器及云托管不是当前交付。

默认 Tiptap 实时写作保留 Markdown 源码/分栏/阅读；共享 `react-markdown` + `remark-gfm` 用于阅读/预览，存储与导出仍用 Markdown。各版本验证结果见 CHANGELOG.md；全量 UI 与 DOCX 需求验收仍未完成。

## 隔离离线验收

开发依赖安装后运行 `.venv/bin/python -m backend.acceptance`，无需关闭现有服务或提供模型密钥。使用临时 SQLite 与本地凭证路径，并阻断 Python 网络/端口操作；登记的 API 旅程在进程内调用，JSON/ZIP 恢复各用空库。报告仅含脱敏计数，`--json-output` 只新建 0600 文件，不覆盖已有文件或符号链接。

该命令不证明真实 Provider、浏览器、部署安全或完整文档验收，不能作为公网开放依据；详见 [ACCEPTANCE.md](ACCEPTANCE.md)。

## 后续上线门槛

公网或共享部署前须先实现并验收：身份认证、服务端授权和项目隔离、密钥安全存储、限流、完整请求/上传校验、敏感数据日志控制、可恢复任务、备份恢复演练、TLS/reverse proxy 安全配置、迁移策略与受支持平台。安全、导入导出和完整域模型仍未完成；原 36 步编号保留，第 2 步模板使用按最新指示撤销，其余 35 步仍待验收。详见 REQUIREMENTS_TRACEABILITY.md。
