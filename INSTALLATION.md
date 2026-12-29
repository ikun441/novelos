# NovelOS 本地安装

## 适用范围

NovelOS 仅支持本机桌面浏览器，不是原生 macOS/Windows 安装包。服务绑定 loopback：Next.js 2527、FastAPI 默认 8787。请从仓库根目录操作。

## 依赖

- Node.js 20.9+、npm。使用仓库锁文件安装，避免前端依赖漂移。
- Python 3.12 与 venv/pip。
- 后端运行依赖见 `backend/requirements.txt`；开发检查使用 `backend/requirements-dev.txt`，其中已包含运行依赖。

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

## 开发检查

在独立检出目录中安装开发依赖，不复制现有数据库或本地模型密钥。先完成 `npm ci`，然后执行：

    .venv/bin/python -m pip install -r backend/requirements-dev.txt
    .venv/bin/python -m mypy backend/app backend/main.py backend/seed.py
    .venv/bin/python -m pytest -q backend
    node --test scripts/test-*.mjs
    npm run lint
    npm run typecheck
    npm run build

`npm run lint` 使用 Next.js 规则检查 src、scripts 和前端构建配置，禁用内联豁免，警告也会使检查失败。后端测试包含数据库迁移、API 集成和临时 SQLite 持久化检查。使用本地模拟模型的结果不能替代外部模型验收。

## 离线 API 验收

安装开发依赖后，可运行 `.venv/bin/python -m backend.acceptance --list` 查看登记范围，再运行 `.venv/bin/python -m backend.acceptance`。它使用临时库与离线模型，不启动端口或读取本机密钥配置；可通过 `--check` 选择子集、`--json-output` 保存到新文件，拒绝覆盖。

报告会明确保留真实模型、浏览器与完整 Phase 未验收标志，不代替上述全量检查。范围、隔离边界、状态码与排错见 [ACCEPTANCE.md](ACCEPTANCE.md)。

## 模型与数据

双协议、流式完成标志、不完整结果拒收与离线排错见 [模型响应说明](MODEL_PROVIDERS.md)。

设置页可选择 Responses/Chat Completions 请求格式和流式开关。API Key 保存到仓库根目录 `.env.local`，程序将文件限制为当前用户可读写（0600）；不要提交或分享此文件。也可从 shell、IDE 或进程管理器注入 `OPENAI_API_KEY`、`OPENAI_BASE_URL`、`OPENAI_MODEL`、`OPENAI_API_FORMAT`，环境变量优先。`.env.example` 只提供默认项参考，scripts/serve.py 不会加载它。`NOVELOS_DATABASE` 默认 backend/data/novelos.sqlite3。空 Key 时的 local analysis 是本地逻辑，不是真实模型响应。

## 数据和排错

- 端口已占用时先确认是否为既有 NovelOS 实例。请不要同时启动第二套指向同一数据库的服务。
- 生产启动器会核对 .next/BUILD_ID 与 package.json 版本。首次启动、旧版无标记或版本不匹配时会先执行 npm run build，失败时不启动服务。同版本修改源码后仍需手动构建，或使用 --dev。
- 脚本优先选择项目 .venv 中的解释器，否则使用调用脚本的 Python。若缺少 uvicorn，请用此解释器按上述步骤安装后端依赖。任一服务意外退出会停止另一端，脚本以非零状态退出。
- 迁移备份在数据库旁的 backups 目录；确保目录可写并妥善保护，备份含旧数据库完整数据。
- 备份面板支持单作品 JSON 和带 SHA-256 清单的 ZIP，导入先预览、再创建副本，不覆盖原作。导入文件和项目 JSON 上限均为 10 MiB，ZIP 解压总量上限 50 MiB；Markdown/TXT 只交换正文。
- UI/API 无法连接时检查 2527、8787 两个 loopback 服务及端口占用；Provider 连通性失败时检查 endpoint、model、key 和网络。
- 当前没有多用户认证或原生打包；生产公网部署不受支持，见 DEPLOYMENT.md。

在仓库根目录查看实际迁移版本与当前作品包兼容范围：`DATABASE_SCHEMA.md`。作品备份不包含模型凭证或服务配置，不能代替整库迁移快照。
