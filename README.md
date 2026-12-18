# NovelOS

项目正在开发中，部分工作台功能仍在完善。

## 功能

- 作品书架与章节编辑：管理多部作品，编辑 Markdown 章节，自动保存、撤销重做、搜索、排序，并查看、比较和恢复章节版本。
- 人物与世界观：管理人物档案、动态状态、认知、出场、关系和世界设定；查看记录历史并恢复版本。世界规则可关联章节原文并标注支持、反例或例外，规则变化后会提示证据过期。影响分析可按真实引用类型筛选，查看来源记录字段、正文和地图对象；章节名称命中作为待核验候选展示，作者可检查后整理为显式章节关联。
- 世界地图：按作品编辑区域、路径、地标和文字，管理图层、导入底图与受限 SVG、缩放平移、撤销重做、导出地图，并关联同作品设定和章节。地图支持服务器版本历史、版本查看和恢复；恢复会生成新 revision。
- AI 协作：使用 OpenAI 兼容服务进行写作辅助和固定角色协作；选区世界观冲突检查可对照所选规则及其当前有效的正文依据，作者审阅后决定是否采用建议。
- 剧情工作台：支持剧情节点与连线的图形化查看和编辑，显示起点、终点、孤立节点、循环和缺少条件文本的检查结果；节点可关联人物/设定、章节、故事事件、时间线和伏笔，连线支持嵌套 `AND / OR / NOT` 声明式条件、已有连线编辑和跨域一致性报告；后端通过 revision 防止并发覆盖。故事事件、多时间线和伏笔 API 及伏笔工作台支持事件关联、时间排序、伏笔状态与回收计划。
- 灵感与数据：记录灵感、查看写作统计和日历，导出作品；v17 JSON/ZIP 作品备份纳入剧情节点关联、声明式条件，以及地图历史、规则正文证据、故事事件、多时间线和伏笔，并在导入时校验跨域目标、条件结构、重映射新副本 ID。
- 外观与设置：深浅主题、自定义控件配色，以及 Responses / Chat Completions 格式和流式请求配置。

## 部署

需要 Node.js 20.9+ 与 Python 3.12。在项目根目录运行：

```sh
npm ci
python3.12 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
npm run build
.venv/bin/python scripts/serve.py
```

浏览器访问 `http://127.0.0.1:2527`。前端使用 2527 端口，FastAPI 使用 8787 端口，服务绑定本机回环地址。开发模式运行 `.venv/bin/python scripts/serve.py --dev`；按 Ctrl+C 停止服务。Windows 虚拟环境解释器为 `.venv/Scripts/python.exe`。

在应用设置中填写 OpenAI 兼容服务的 Base URL、模型名称和 API Key，并选择请求格式与流式选项；环境变量 `OPENAI_API_KEY`、`OPENAI_BASE_URL`、`OPENAI_MODEL` 和 `OPENAI_API_FORMAT` 可覆盖对应设置。API Key 保存在仓库根目录 `.env.local`，不会写入作品备份。

SQLite 数据库默认位于 `backend/data/novelos.sqlite3`，可通过 `NOVELOS_DATABASE` 指定路径。首次启动会创建示例作品；数据库迁移前会在数据库旁的 `backups/` 目录保存快照。
