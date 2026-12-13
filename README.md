# NovelOS

一个面向桌面端的小说创作工作站。React 19、Next.js 15、Tailwind CSS 4、FastAPI 和 SQLite。项目采用 MIT 协议。

## 运行

需要 Node.js 20.9+ 和 Python 3.12+。首次安装：

```sh
npm ci
python3.12 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
npm run build
.venv/bin/python scripts/serve.py
```

打开 http://127.0.0.1:2525 。FastAPI 在 127.0.0.1:8787，Next.js 通过同源代理访问 API。`Ctrl+C` 同时停止两个服务。

开发模式：`.venv/bin/python scripts/serve.py --dev`。支持 macOS、Linux 和 Windows；Windows 使用 `.venv/Scripts/python`。

## 已实现

- 多小说书架、类型筛选、搜索、目标字数、完结状态、归档和恢复。
- 章节新建、标题与正文编辑、900ms 自动保存、手动保存、撤销重做、字号、阅读模式、专注模式。
- 最多 25 个章节历史版本，可预览和恢复；乐观锁避免多窗口静默覆盖。
- 世界观资料库：角色、地点、规则的创建、编辑、搜索与删除。
- 灵感卡片：标签、色彩、完整内容阅读与修改。
- 四个 Agent：故事架构师、世界观守护者、文字创作者、文学审校师。可选择角色、按序传递产物、查看状态和输出、取消任务、查看历史、采用成果。
- Markdown 整书导出；统计实际字数、写作日历与连续创作天数。
- 深色默认、浅色可切换，主题保存在本机浏览器。遵循系统减少动态效果设置。

## 模型

在设置中填写 OpenAI 兼容 API Base URL、模型名称与 Key，保存后测试连接。后端也支持 `OPENAI_API_KEY`、`OPENAI_BASE_URL`、`OPENAI_MODEL` 环境变量；环境变量优先于界面设置。Base URL 填到 `/v1`，服务会调用 `/chat/completions`。

未设置 Key 时使用明确标记的本地分析模式：结构模板、设定提及次数、创作接续卡、实际文本统计。本地模式不冒充大模型生成。接入模型后，每位 Agent 会读取当前作品、章节、世界观和之前 Agent 的产物。

模型生成结果须由作者主动采用。文字创作者的产物保存为新草稿章节，不覆盖原稿；本地分析或仅审校的产物保存为灵感记录。一次成果只能采用一次。连接失败会记录原因并跳过后续任务。服务重启后将未完成任务标记为中断，已完成产物仍可查看。

当前模型功能的验证使用可控的 OpenAI 兼容接口替身，覆盖上下文传递、生成草稿、错误与取消。真实供应商调用需要用户配置自己的 Key。

## 视觉与性能

Liquid Glass UI 从官方 shadcn 注册表安装，固定使用 `shadcn@4.24.1`；`src/components/liquid-glass/` 保留官方原始文件。已阅读官方 `llms-full.txt`、AI Agent 指南、布局规范和官方 skill。

侧栏使用官方纵向 `GlassTabs`，由 `GlassLens` 提供折射、拖动与弹性镜片。按钮、操作按钮、弹窗和通知使用官方实现，不重写 Shader。内容面板和编辑区域保持实色。组件在缺少 WebGL2 时使用官方 CSS 降级；渲染器在静止时停止，减少动态效果时尊重系统偏好。通知关闭整页扭曲，页面过渡只动画化透明度和位移。

支持浏览器 View Transitions 时，内容区平滑切换，侧栏保持实时渲染；快速切换会终止上一个过渡。浏览器支持 CSS、但未开放 View Transitions API 时，内容区使用淡入位移动画兜底。按产品范围仅维护桌面端，建议视口宽度不低于 1180px。

弹窗保留底层页面轮廓，使用低透明度遮罩与 16px 背景模糊，玻璃面板本身使用官方 `blur`、`tint` 参数控制折射与雾度。关闭按钮、取消按钮、Escape 和点击外部先播放官方收起动画，动画完成后卸载弹窗。编辑器转场容器覆盖完整视口，避免固定布局被零高度快照裁切。

## 数据

默认数据库：`backend/data/novelos.sqlite3`。可用 `NOVELOS_DATABASE` 指定其他路径。首次运行会加载三部可编辑的示例作品；启动不会覆盖已有数据。

API Key 仅保存在后端环境变量或本机 SQLite 中，不返回到前端、不进入导出文件和 Git。备份时保存数据库；停止服务后复制数据库即可。当前为单人本地应用，服务默认只监听回环地址。

## 检查

```sh
npm run typecheck
npm run build
.venv/bin/python -m unittest backend.test_workflows -v
```

后端测试使用临时数据库，不改动实际作品。覆盖创作持久化、版本冲突与历史、世界观与灵感、归档恢复、Key 保留、本地分析、模型顺序协作、取消与错误处理、草稿采用和防重复采用。

## 协议

项目：MIT，详见 `LICENSE`。Liquid Glass UI 的 MIT 声明保留在 `THIRD_PARTY_NOTICES.md`。
