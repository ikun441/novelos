# NovelOS 本地安装

## 适用范围

v1.2.0 是运行在本机浏览器中的桌面优先创作工作台，不是原生 macOS/Windows 安装包。服务绑定 loopback：Next.js 2525、FastAPI 8787。请从仓库根目录操作。

## 依赖

- Node.js/npm，使用 npm lockfile。
- Python 3.12 与 venv/pip。
- Python requirements 含 FastAPI、Uvicorn、httpx、Pillow、SQLAlchemy 2.x 与 Alembic 1.x。

## 安装和启动

    npm ci
    python3.12 -m venv .venv
    .venv/bin/python -m pip install -r backend/requirements.txt
    npm run build
    .venv/bin/python scripts/serve.py

浏览器打开 http://127.0.0.1:2525。首次应用启动自动将 SQLite 数据库升级至 Alembic head；旧库会在需要迁移时先创建 SQLite 快照，位于数据库同目录 backups 子目录。不要手动删除迁移备份。

开发模式：

    .venv/bin/python scripts/serve.py --dev

--dev 使用 Uvicorn reload，并以 .next-dev 存放 Next 开发产物；生产 build/start 使用 .next。可在开发进程运行时执行 npm run build，二者构建目录隔离。serve 脚本要求 2525/8787 端口空闲并同时启动两个服务，Ctrl+C 会停止它们。

Windows venv 解释器为 .venv/Scripts/python.exe；上述 shell 命令需替换为 Windows 对应路径。

## 环境变量和数据

仓库根目录 .env.example 是参考模板，scripts/serve.py 不会自动读取 .env。通过当前 shell、IDE 或进程管理器显式注入变量后再启动：NOVELOS_DATABASE 默认 backend/data/novelos.sqlite3；OPENAI_API_KEY、OPENAI_BASE_URL、OPENAI_MODEL 为可选 Provider 配置。避免在共享 shell 历史或公开文件中暴露密钥。空 key 时的 local analysis 是本地逻辑，不是真实模型响应。

## 数据和排错

- 启动失败提示端口占用：先停止既有 NovelOS 进程。
- 缺少 .next/BUILD_ID：执行 npm run build；开发模式不需要生产 build。
- 迁移备份在数据库旁的 backups 目录；确保目录可写并妥善保护，备份含旧数据库完整数据。
- 项目备份面板导出单作品 JSON；restore 选择 JSON 文件并创建副本，单包限制 10 MiB。整库迁移备份与作品包用途不同。
- UI/API 无法连接时检查 2525、8787 两个 loopback 服务及端口占用；Provider 连通性失败时检查 endpoint、model、key 和网络。
- 当前没有多用户认证或原生打包；生产公网部署不受支持，见 DEPLOYMENT.md。
