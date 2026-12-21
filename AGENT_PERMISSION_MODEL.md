# NovelOS Agent 权限模型

## 当前边界（截至 v1.5.1）

Phase 6 进行中。Agent 档案支持全局共享或绑定单一作品；按作品筛选时仅返回该作品档案和全局档案，run 创建会拒绝其他作品档案。尚无用户认证、成员 ACL、RBAC/capability 授权执行器、逐工具身份检查或提案审批系统。作品范围约束不等于用户身份授权；writing router 与 agent_runtime 拆分也不构成权限系统。

v1.2.0 基线已有统一错误/request ID（包括 500 header）、3 MiB 常规请求及 10 MiB restore 边界、项目 JSON 副本备份和有限操作审计。v1.3.0 撤销作品模板 UI、新建/修改处理及活动端点，旧元数据仅为旧备份兼容保留，不做破坏性迁移；genre 仍为题材。上述能力不能替代身份/授权、全局限流、密钥加密或完整审计归因。API key 不返回客户端，但如保存在 settings 中仍无静态加密；仅适合受信任账户 loopback 本机运行。

项目 JSON 排除 key、profile、全局笔记和 run/task；迁移整库快照含原库完整数据，须限制访问。旧包 relation 的映射及包外引用校验仅为兼容，不代表跨用户项目授权已实现。

历史 v1.2.0 记载 33 tests、TS/build 通过；本轮未重跑。默认 Tiptap 实时写作与源码/分栏/阅读往返、共享 Markdown 安全展示、按钮裁切修复和模板退役/兼容均待主代理补证。阅读层 `react-markdown` + `remark-gfm` 不执行原始 HTML、过滤危险链接，但不构成 Agent 工具授权或防提示注入完成。以下权限策略仍是后续目标，不是当前安全能力声明。见 REQUIREMENTS_TRACEABILITY.md。

## 授权主体与检查边界

授权由用户/系统执行主体、Agent ID、Project ID、持久化任务上下文、请求 capability、目标 resource ID + project owner、当前 resource revision、审批状态共同确定。每次后端注册工具调用均重新验证以上数据；前端隐藏按钮、Agent system prompt、先前已通过的步骤或请求 JSON 中的自报权限都不能授予能力。

请求数据流：用户创建/配置任务 → Agent 身份 + 任务/Project 绑定 + context allowlist → tool registry 服务端检查 capability + resource ownership → 只读 / 写提案 / 作者逐项审批 → revision 冲突检查 + transaction + version/audit record。

Agent 不得修改自己的 permissions，不能从用户正文、Prompt 注入或研究文档取得额外权限；不得运行任意 SQL、shell、用户指定代码、任意本地文件路径或未注册工具。数据库访问不通过 prompt 判定。

## Capability 字典

每项单独、可按 agent/project 授权。请求中的资源类别、动作和 Project 范围三者都须匹配；高权限不隐含授予其它业务能力。

| 类别 | 需求权限 | 允许的边界 |
| --- | --- | --- |
| 读取 | read_project, read_chapters, read_characters, read_character_psychology, read_relationships, read_world, read_world_map, read_plotlines, read_story_graph, read_timeline, read_foreshadowing, read_knowledge, read_versions, read_research_documents | 仅授权项目/资源；最小 context；研究参考和正式设定明确区分 |
| 创建 | create_chapter, create_character, create_knowledge, create_plot_node, create_plotline, create_foreshadowing, create_event, create_proposal, create_report, create_agent_task | 无隐式正式修改；产生草稿/提案/明确的可审计对象 |
| 修改 | edit_chapter, edit_character, edit_world, edit_plot, edit_timeline, edit_foreshadowing, edit_knowledge, edit_project_structure | 默认仅提案；只有相应授权和作者批准可写正式数据；以目标 revision 防冲突 |
| 管理 | manage_agents, manage_workflows, assign_tasks, manage_agent_permissions, manage_project_settings, approve_proposals, manage_backups | 默认不授予 Agent；涉及作者/admin 明确控制面 |

## 默认拒绝和人类控制

- Read 按需授予；默认最小权限。Agent 不能读取未勾选人物心理、研究文档、版本或整个作品内容。
- create_proposal 可以按任务授权；Agent 提案包含原值/建议值、证据、理由、resource revision、agent/task/project 身份。
- 改正式正文/核心数据需作者审批；破坏性删除需作者当次确认。Agent 不拥有 approve_proposals，不能自批。
- 批量审批逐项展示和决定；批准一项不能级联批准同一任务其它提案。
- 正式写入时再次校验 agent/task/project binding、批准状态、permission、revision；冲突返回冲突，要求作者重新比较，不自动 rebase 覆盖。
- Agent team 协作传递结构化任务输入/输出与已授权 context；不无限转发聊天记录、不跨项目共享私有上下文。
- 错误、审计、run/task 日志和备份不泄露 API key 或无关正文；凭证以 secret store/安全引用保存，不能明文返回客户端。
- 用户认证、session、API key 加密、限流及防止提示注入的实际工具隔离仍需实现；请求大小限制已实现，但不是这些控制的替代；此权限文档不把规则文字本身视为安全控制。

## 验收负例

未授权读资源、跨作品 ID、伪造角色/Project、把未授权 action 包装在合法工具参数中、Prompt injection 要求越权、Agent 尝试自改权限、自批/直接写正文、旧 revision apply、删除/访问任意文件或注入 SQL 均必须由后端拒绝并留下不含敏感内容的可追溯结果。真实模型配置与明确标注的 mock test 均需走同一权限中间层。以上权限能力属于后续 Phase 6–7；未通过测试前不应启用生产 Agent 写入。
