# NovelOS 本地安装

## 适用范围

目标版本 v1.3.0（计划中），基线为 v1.2.0。NovelOS 仅支持本机桌面浏览器，不是原生 macOS/Windows 安装包。服务绑定 loopback：Next.js 2525、FastAPI 8787。以下是安装参考，不代表本轮已验证；现有实例保持在线，不为本次文档更新停服/重启。请从仓库根目录操作。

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

浏览器打开 http://127.0.0.1:2525。首次应用启动自动将 SQLite 数据库升级至 Alembic head；旧库会在需要迁移时先创建 SQLite 快照，位于数据库同目录 backups 子目录。不要手动删除迁移备份。

开发模式：

    .venv/bin/python scripts/serve.py --dev

--dev 使用 Uvicorn reload，并以 .next-dev 存放 Next 开发产物；生产 build/start 使用 .next。可在开发进程运行时执行 npm run build，二者构建目录隔离。serve 脚本要求 2525/8787 端口空闲并同时启动两个服务，Ctrl+C 会停止它们。

Windows venv 解释器为 .venv/Scripts/python.exe；上述 shell 命令需替换为 Windows 对应路径。

## 环境变量和数据

仓库根目录 .env.example 是参考模板，scripts/serve.py 不会自动读取 .env。通过当前 shell、IDE 或进程管理器显式注入变量后再启动：NOVELOS_DATABASE 默认 backend/data/novelos.sqlite3；OPENAI_API_KEY、OPENAI_BASE_URL、OPENAI_MODEL 为可选 Provider 配置。避免在共享 shell 历史或公开文件中暴露密钥。空 key 时的 local analysis 是本地逻辑，不是真实模型响应。

## 数据和排错

- 端口已占用时沿用既有 NovelOS 实例；仅首次安装或用户授权的维护窗口才按上述步骤启动，本轮文档更新不停止运行中的服务。
- 缺少 .next/BUILD_ID：执行 npm run build；开发模式不需要生产 build。
- 迁移备份在数据库旁的 backups 目录；确保目录可写并妥善保护，备份含旧数据库完整数据。
- 项目备份面板导出单作品 JSON；restore 创建副本，单包限制 10 MiB。旧包模板元数据仅兼容保留；v1.3.0 不再有模板 UI、新建/修改处理或活动端点，不删旧表/列。整库迁移备份与作品包用途不同。
- UI/API 无法连接时检查 2525、8787 两个 loopback 服务及端口占用；Provider 连通性失败时检查 endpoint、model、key 和网络。
- 当前没有多用户认证或原生打包；生产公网部署不受支持，见 DEPLOYMENT.md。

v1.3.0 验证待主代理补证：默认 Tiptap 实时写作、Markdown 源码/分栏/阅读切换及源文本往返，共享阅读组件安全，Agent“启动协作”按钮裁切修复，模板退役/题材/旧备份兼容及 TS/build。历史测试不代表本轮通过；完整 DOCX 来源需求仍未完成。
