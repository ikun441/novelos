# NovelOS 本地安装

## 适用范围

当前代码版本 v1.3.22，基线为 v1.2.0。NovelOS 仅支持本机桌面浏览器，不是原生 macOS/Windows 安装包。服务绑定 loopback：Next.js 2527、FastAPI 默认 8787。请从仓库根目录操作。

## 依赖

- Node.js 20.9+/npm，使用 npm lockfile；Tiptap 与共享 Markdown 渲染依赖由主代理处理，本文档不改包文件。
- Python 3.12 与 venv/pip。
- Python requirements 含 FastAPI、Uvicorn、httpx、Pillow、SQLAlchemy 2.x 与 Alembic 1.x。

## 安装和启动

    npm ci
    python3.12 -m venv .venv
    .venv/bin/python -m pip install -r backend/requirements.txt
    npm run build
    .venv/bin/python scripts/serve.py

浏览器打开 http://127.0.0.1:2527。首次应用启动自动将 SQLite 数据库升级至 Alembic head；旧库会在需要迁移时先创建 SQLite 快照，位于数据库同目录 backups 子目录。不要手动删除迁移备份。

开发模式：

    .venv/bin/python scripts/serve.py --dev

--dev 使用 Uvicorn reload，并以 .next-dev 存放 Next 开发产物；生产 build/start 使用 .next。可在开发进程运行时执行 npm run build，二者构建目录隔离。serve 脚本要求 2527/8787 端口空闲并同时启动两个服务，Ctrl+C 会停止它们。

Windows venv 解释器为 .venv/Scripts/python.exe；上述 shell 命令需替换为 Windows 对应路径。

## 模型与数据

设置页可选择 Responses/Chat Completions 请求格式和流式开关。API Key 保存到仓库根目录 `.env.local`，程序将文件限制为当前用户可读写（0600）；不要提交或分享此文件。也可从 shell、IDE 或进程管理器注入 `OPENAI_API_KEY`、`OPENAI_BASE_URL`、`OPENAI_MODEL`、`OPENAI_API_FORMAT`，环境变量优先。`.env.example` 只提供默认项参考，scripts/serve.py 不会加载它。`NOVELOS_DATABASE` 默认 backend/data/novelos.sqlite3。空 Key 时的 local analysis 是本地逻辑，不是真实模型响应。

## 数据和排错

- 端口已占用时沿用既有 NovelOS 实例；仅首次安装或用户授权的维护窗口才按上述步骤启动，本轮文档更新不停止运行中的服务。
- 缺少 .next/BUILD_ID：执行 npm run build；开发模式不需要生产 build。
- 迁移备份在数据库旁的 backups 目录；确保目录可写并妥善保护，备份含旧数据库完整数据。
- 项目备份面板导出单作品 JSON；restore 创建副本，单包限制 10 MiB。旧包模板元数据仅兼容保留；v1.3.0 不再有模板 UI、新建/修改处理或活动端点，不删旧表/列。整库迁移备份与作品包用途不同。
- UI/API 无法连接时检查 2527、8787 两个 loopback 服务及端口占用；Provider 连通性失败时检查 endpoint、model、key 和网络。
- 当前没有多用户认证或原生打包；生产公网部署不受支持，见 DEPLOYMENT.md。

v1.3.22 启动时自动迁移至 Alembic head `0013_world_rule_evidence`，需要迁移时先生成 SQLite 一致性快照；作品包为 v11，兼容 v1–v10，ZIP 含 SHA-256 manifest。规则正文证据可在规则详情中手动查看和维护；世界观冲突检查对照所选规则与当前有效正文依据，影响分析展示完整人物来源字段、待核验章节名称命中，并支持作者将核验后的命中整理为章节关联。备份导入校验快照结构、作品内引用及原文位置。自动语义分析、完整剧情/事件领域与审批批量修改仍未完成。
