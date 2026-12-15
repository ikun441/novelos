# NovelOS

NovelOS 是一款本机运行的小说创作工作站，提供作品书架、长篇章节编辑、人物与世界观资料管理，以及由作者审阅并采用结果的 AI 协作功能。

> 项目目前处于开发阶段，功能与接口仍在持续完善。

## 实现功能

- 作品书架：多作品管理、题材筛选与搜索、字数目标、完结状态、归档与恢复。
- 章节编辑：Markdown 编辑、自动与手动保存、撤销/重做、全文搜索、章节定位与排序、字号、阅读和专注模式。
- 章节版本：完整历史、版本来源与摘要、标记、差异查看；恢复会创建新版本，并通过 revision 检查并发修改。
- 人物工作台：按作品管理人物档案、声音与认知边界、荣格八功能、生辰八字记录和 OCEAN 创作观察，支持历史查看与恢复。
- 人物动态状态：记录剧情时间、行动、目标、心理变量、认知边界、出场和非对称关系；Agent 状态建议由作者审阅采纳，并保留历史。
- 世界观资料库：管理人物、地点、规则等设定，支持标签、范围、关联、结构化规则、有限版本恢复和只读影响分析。
- 世界地图：按作品保存可编辑区域、路径、地标与文字；管理图层、导入基础 SVG 图形 / 图片底图、缩放平移、撤销重做、导出，并关联作品内设定和章节。SVG 导入不支持渐变、旋转、样式表与外链等复杂内容。
- Agent 协作：故事架构师、世界观守护者、文字创作者和文学审校师按选定顺序工作；支持任务状态、历史、取消、上下文选择和成果审阅。
- 灵感与统计：灵感记录、写作统计和日历，以及作品 Markdown、TXT、JSON 和 ZIP 导出。
- 外观与模型：深浅主题、自定义控件配色；OpenAI 兼容服务设置支持 Responses / Chat Completions 和流式开关。
- 本地数据：SQLite 保存作品；Alembic 管理数据库迁移，升级前自动创建本地数据库快照。作品备份保留人物状态、关系、建议、历史和世界地图，恢复时重新关联新副本内的资料。

## 本机部署

需要 Node.js 20.9+ 与 Python 3.12。首次安装在仓库根目录运行：

```sh
npm ci
python3.12 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
npm run build
.venv/bin/python scripts/serve.py
```

浏览器访问 http://127.0.0.1:2527。前端使用 2527 端口，FastAPI 使用 8787 端口，服务绑定本机回环地址。开发模式运行 .venv/bin/python scripts/serve.py --dev；按 Ctrl+C 停止由启动脚本创建的服务。Windows 虚拟环境解释器为 .venv/Scripts/python.exe。

### 模型配置

在应用设置中填写 OpenAI 兼容服务的 Base URL、模型名称和 API Key，选择请求格式与流式选项后测试连接。默认 Base URL 为 https://openminds.one/v1，模型为 gpt-6.1-sol。Base URL 填写到 /v1。也可使用 OPENAI_API_KEY、OPENAI_BASE_URL、OPENAI_MODEL 和 OPENAI_API_FORMAT 环境变量；环境变量优先于界面设置。

API Key 保存在被 Git 忽略的仓库根目录 .env.local，不会写入作品备份。未配置 Key 时使用明确标识的本地分析功能。

### 本地数据

SQLite 数据库默认位于 backend/data/novelos.sqlite3，可通过 NOVELOS_DATABASE 指定其他路径。首次启动会创建示例作品，后续启动不会覆盖已有数据。数据库迁移快照保存在数据库旁的 backups/ 目录；作品备份不包含模型密钥。

项目采用 MIT 协议，详见 LICENSE。
