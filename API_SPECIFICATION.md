# NovelOS API 规范与现状

## 本机访问与接口清单

同源 `GET /api/openapi.json` 包含工作区会话和完整业务接口。启用登录保护后，仅所有者可以读取这份清单。FastAPI 原有 `/openapi.json` 在未启用保护的本机模式下仍可用。

| 路径 | 行为 |
| --- | --- |
| GET /api/auth/status | 返回 enabled 和当前 user，无会话时 user 为 null |
| POST /api/auth/login | 传 username、password，JSON 上限 4 KiB。成功后设置 HttpOnly Cookie |
| POST /api/auth/logout | 撤销当前会话并清理 Cookie |
| GET /api/auth/library | 仅只读账号，返回获准作品和章节目录 |
| GET /api/auth/chapter | 仅只读账号，按 novel_id 和 chapter_id 读取获准作品的单章当前正文 |

开启登录后写入必须提供同源 Origin。账号管理只在终端执行。请求受进程内限流，超过限制返回 429 和 Retry-After。认证存储不可用时返回 503，系统密钥库错误使用脱敏的 credentials_unavailable。详见 [认证说明](AUTHENTICATION.md)。

## 人物事件关联与作品包 v31

- `POST /api/characters/{character_id}/story-events/{event_id}/anchor`：传事件 revision 和二选一的 entity_id 或 new_name。人物必须已是事件的直接参与者；复用同书事件设定或新建，再按版本更新事件引用。新建失败或版本冲突不会留下独立孤立条目。
- `GET /api/novels/{novel_id}/backup?format=zip&include_agents=true`：include_agents 仅接受 true（默认）或 false。后者省去协作结构，仍保留其他创作数据。JSON 同样支持。开启时若引用失效、作用域错误或结构中包含可识别的连接信息，会拒绝导出而非替换数据。
- 预览增加 agent_profiles、agent_placeholders、agent_teams、agent_team_members、agent_name_conflicts、workflows、workflow_nodes 计数。确认导入仅生成新书，不启动任务，导入的所有档案需在新书手动复核和启用。

## 人物与世界设定提案

- `GET /api/novels/{novel_id}/proposal-sources?role=world`：作者可选的本书世界观任务，不含复核任务和绑定一次授权的来源。省略 role 时仍返回 writer 任务。
- `POST /api/novels/{novel_id}/entities/{entity_id}/proposals`：沿用章节提案的 task_id、target_revision、title、reason、suggested_content、evidence。说明上限 20000 字，手工证据最多 99 条，首条目标证据由服务端生成。不允许覆盖档案或状态字段。
- `POST /api/runs` 中的 tool_request 也可传 name 为 `create_character_proposal` 或 `create_world_proposal`，用 entity_id 替代 chapter_id，指定 profile_id、profile_revision、target_revision、confirmed: true；团队加 team_revision。可另附 quote_chapters，要求有章节权限。
- 提案详情 target_type 为 chapter、character 或 world，target_title 为当前名称。实体详情额外返回 entity_kind、archived、category_changed。沿用 decision、actions、reanalyses 和 replacement 路径。过期返回 409，重新比较后可另行发起复核，不自动重试审批。

## 工作流节点：正式知识

`kind: "canon"` 需要 `profile_id` 和非空 `keyword`，按标题或正文在本书已确认的非人物设定中作字面匹配。按名称及 ID 排序，最多 8 项，每项输出标题、修订号及最多 600 字正文摘录。来源 ID 仅用于内部版本复核。检索档案与所有下游 Agent 均需 `read_knowledge`，缺少授权返回 403。

## 协作参考：章节历史

`GET /api/novels/{novel_id}/chapters/{chapter_id}/version-options?offset=0&limit=20` 返回当前作品指定章节的旧稿目录。按修订倒序分页（offset 0–100000，limit 1–50），不返回现稿、正文、作者标记或修订说明。

`POST /api/novels/{novel_id}/context-preview` 的 `chapter_versions` 接受至多 8 个同作品历史修订，每项只接受 `id`、`chapter_id`、`revision`。仅选历史时使用 `mode: "selected"` 且不附锚点或现稿 ID；预览只返回资料元数据。创建普通模型协作需要回传 `expected_version_snapshot` 和有效接收档案的 `expected_version_recipients`（档案 ID 到修订的映射）。未选旧稿时省略两者。其他工作流和角色分析不会自动获得历史取材。

## 协作参考：世界地图

`GET /api/novels/{novel_id}/maps/{map_id}/context-objects?revision=1&q=&offset=0&limit=20` 需要当前地图修订。按可见图层中已命名的地点或区域过滤，按名称子串匹配后分页。q 最长 120，offset 为 0–100000，limit 为 1–100。返回 novel_id、map_id、name、revision、width、height、total、offset 和 items。每项含选择用 id 及下述对象信息。

`POST /api/novels/{novel_id}/context-preview` 的请求体示例（创建运行时放入 context）：

```json
{"mode":"selected","world_map":{"map_id":"coast","revision":1,"object_ids":["bay","beacon"]}}
```

每次只选本书一张地图、1–32 个互异对象。只传 world_map 且无锚点时默认 selected，不附带章节。available.map_selection 按选择顺序展示地图名、修订、宽高及 objects；地点含 kind=marker、name、x、y，区域含 kind=polygon、name、bounds（left、top、right、bottom）。左上原点，向右、向下为正，坐标计入平移后保留至多两位小数。模型材料仅为 type=world_map 和上述 content，不含选择 ID、底图、路线、图层、标注、备注或绑定。

`POST /api/runs` 仅普通模型协作可附地图。须回传 preview.map_snapshot 至 expected_map_snapshot、所有有效接收档案的 ID 到修订号映射至 expected_map_recipients；未选地图则省略两者。若也手选剧情，两个摘要覆盖同一份规范化选择与实际材料，但接收名单分别核对。

- 404：地图不属于本书或已删除。409：地图、预览摘要或接收档案修订不符，重新核对后再提交。
- 422：选择无效、对象不可见、缺少确认字段或模式不支持。403：无具备地图权限且模型可用的接收档案。413：提交的材料超出容量。

## 单轮正文提案工具

`POST /api/runs` 可选 `tool_request`。省略或传 null 不启用。正文工具只接受如下单个对象；团队必须另传正整数 `team_revision`，固定角色省略该字段。各版本号为正安全整数，确认值必须为布尔 true。

```json
{
  "name": "create_proposal",
  "profile_id": "writer-profile",
  "profile_revision": 2,
  "chapter_id": "chapter-3",
  "target_revision": 4,
  "quote_chapters": [{"chapter_id": "chapter-2", "revision": 3}],
  "confirmed": true
}
```

固定角色须指定 writer 及匹配的 agent_profile_ids；团队只允许该团队的 writer 成员。档案须有可用模型、read_chapters 和 create_proposal。目标来自本书上下文选项 available.chapters 的 id、revision，且必须实际入选本轮章节材料。不使用本地模式、人物专项或提案复核。无模型配置 400，作用域或权限不足 403，版本变化 409，格式或选项组合错误 422。刷新后请作者重新确认，不自动重发。

quote_chapters 可省略或传空数组，默认不允许附原文证据。每次最多选择 8 个互异章节，只能指定本轮已选章节的 chapter_id 与 revision。若包含目标章，版本须与 target_revision 相同。仅获授权的写作任务收到 tool_target；非空引用范围也会原序出现在 agent_tool 回执中。

允许返回单个 JSON 对象：tool=create_proposal 及非空 title（≤160 字）、reason（≤4000 字）、suggested_content（完整章节，≤200000 字），或 tool=none 及非空 message（≤4000 字）。只有前者可以附 chapter_quotes，例如 `[{"chapter_id":"chapter-2","excerpt":"连续原文"}]`。提供时须有 1–8 条，每条 1–500 字，不得重复或改写，必须逐字匹配实际送达的获准章节正文。未授权、伪造或额外字段导致整份工具回复被拒绝。审批、目标及证据标签不可由模型指定，无需 Provider 原生函数调用。

带授权的 run 返回 agent_tool，包含 name、task_id、chapter_id、target_revision 和 status。requested 仅表示已授权；not_executed 未执行；declined 表示无需修改；unchanged 表示与原文相同；conflict 表示建提案时冲突；created 附 proposal_id。回执不追踪后续审批状态，请通过本书提案详情读取。此类 run 不可续跑或整轮采用。已有作者手动提交和逐项审批接口保持不变。

## Agent 长期记忆

GET /api/agent-studio/agents/{profile_id}/long-term-memory?novel_id=… 仅在主动查看时调用，返回 novel_id、profile_id、profile_revision、shared、content、revision、updated_at、digest。shared 为 true 表示共用此全局档案的作品读取同一份偏好，false 表示档案限本书。无记录返回空文本、revision 0、空时间；无内容时 digest 为 null，否则为绑定作品、档案、档案修订、偏好版本和内容的 64 位小写十六进制摘要。作品不存在或不适用返回 404。

PUT 同一路径只接收 profile_revision、revision、shared（必须与档案范围一致）、content（不超过 2000 个 Unicode 码点，拒绝 NUL，去首尾空白）。不接受启用或自动发送开关。首次保存用 revision 0，清空传空字符串，成功返回新记录，修订自增。版本或共享范围冲突返回 409。两个接口均为 no-store。

POST /api/runs 的 task_memories 条目可附加 long_term: {revision, digest}，不传偏好原文；仅引用长期记忆时省略 content。失效或跨作品摘要返回 409，重读并确认后才能重发。每次均需确认本任务的 recipient_digest，偏好摘要不能代替接收端授权。指定任务的用户参考材料包含 long_term_memory，其他任务不会收到该段或其衍生产物。

## 一次性任务记忆

GET /api/agent-studio/agents/{profile_id}/memory-recipient?novel_id=… 只返回 novel_id、profile_id、profile_revision 与下节定义的 recipient，不读取作品记忆或长期偏好原文。成功响应 no-store；作品不存在或档案不适用于本书返回 404。

POST /api/runs 可选 task_memories，默认为空数组。每条必须有 profile_id、profile_revision（严格正整数）、recipient_digest（核对过的接收端摘要），以及 content（非空，去首尾空白，拒绝 NUL，输入不超过 2000 个 Unicode 码点）和 long_term 中的至少一项。每轮至多 64 项，两种内容去空白后总计不超过 8000 个码点，同一长期偏好按引用次数计算。固定角色另传 role，须与 roles 和 agent_profile_ids 相符；团队另传 team_revision，profile_id 须属于指定团队。一个任务只接受一条，不能同时指定角色和团队版本。

仅支持有可用模型密钥且具备 read_project 的参与档案。请求无可用模型返回 400，接收者未授权返回 403，版本或接收端冲突返回 409，字段或目标不合要求返回 422。拒绝不会部分入队；客户端应保留草稿、刷新并再次请作者确认，不可自动重发。

公开 run 以 task_memory_requested 表示本轮是否附带临时笔记或长期偏好，不证明请求已送达；不返回原文、目标清单或摘要。任务级授权只在进程内随目标任务及本轮重试使用；这类运行不支持中断续跑。模型生成结果可能复述参考，仍按常规保存。

## Agent 作品记忆

GET /api/agent-studio/agents/{profile_id}/project-memory?novel_id=… 仅返回指定作品和适用档案的一条记录：novel_id、profile_id、profile_revision、revision、content、enabled、updated_at、recipient。未填写时返回空文本、false、revision 0、空时间，不新建记录。GET/PUT 成功响应均为 Cache-Control: no-store，档案列表和普通详情不返回笔记。

recipient 是当前接收端 {origin, model, api_format, digest}，地址仅含 HTTP(S) 来源，不含路径、凭据或密钥。digest 为 64 位小写十六进制，绑定当前作品、档案、Provider ID、完整基地址（忽略末尾斜杠）、实际模型和格式。无法安全识别接收端时返回 null，只能保存关闭的笔记。该对象不保证服务可达或已有密钥。

同址 PUT 必填严格整数 profile_revision（≥1）和 revision（首次 0，以后用最新笔记版本）、严格字符串 content（最多 4000 个 Unicode 码点，拒绝 NUL，去首尾空白）、严格布尔 enabled。开启或保持开启时必须另传作者核对过的 recipient_digest，即 GET 的 recipient.digest。关闭时可省略或传 null，不保留绑定。清空请发送空文本和 false，成功版本加一，不重置为 0。

接收端已变、开启时缺少摘要、版本过期或并发首写落败返回 409；作品或档案不存在、跨书 404；格式错误或启用空笔记 422；档案停用或缺少 read_project 时启用返回 403。发生冲突时须重新读取并请作者核对，不可自动改用新摘要重发。停用、撤权、改绑 Provider 或实际接收端变化会关闭受影响的已开启许可并逐条递增记忆版本。仅固定角色和团队模型协作读取，不自动采集，不改变作品包格式。

## Agent 本轮会话参考开关

Agent 档案 POST/PUT 与管理详情新增 session_memory_enabled，仅接受严格 JSON 布尔值；创建默认 true，PUT 省略保留当前值，显式 false 关闭。沿用作品范围、revision 条件更新及原子脱敏审计，422/409/跨书失败不部分写入。普通编辑和启停必须保留显式 false。

固定角色/团队在权限过滤之后应用冻结开关；false 时 previous_agents=[]，session_memory 四项计数均为 0，并增加 disabled=true，不报告被排除产物数量。任务和依赖照常执行，仍使用本轮明确选择且获准的资料，完整成果照常保存；重新开启仍适用全局容量边界。其他蓝图/工作流/报告不走此开关，仍受完整配置快照校验。

旧缺字段或非布尔的活动协作快照拒绝执行/恢复，不以默认值静默补授权；已完成历史可读。迁移 0050_agent_session_memory、作品包 v29 不包含 Agent 档案；不是持久分层记忆或权限开关。

## 协作上游参考容量

固定角色与团队的模型上下文在 previous_agents 之外增加 session_memory：included_count、omitted_count、truncated_count、output_characters。先过滤权限，再按既定顺序取末 8 份，各自最多 min(4000, floor(16000 / 入选数量)) 个输出字符；仅被截断条目增加 truncated=true。数量不包括未获准产物，重试复用同一参考。

完整 tasks.output 不变，不新增公开端点、表或作品包字段；蓝图、工作流、报告不走此协作参考机制。不是跨会话或长期记忆。

## Agent 本地头像

PUT /api/agent-studio/agents/{profile_id}/avatar?novel_id=... 接受必填严格正整数 revision 与必填 avatar_data_url（PNG/JPEG/WebP data URI 或 null 清除），拒绝未知字段和普通档案 POST/PUT 中的 avatar_url。原图最多 2 MiB、1200 万像素，规范化在写事务外执行，裁剪 256×256 WebP 并去除元数据。请求文本上限 280 万字符；数据库只接受有界本地 WebP。

管理详情/列表返回只读 avatar_url；普通配置更新和启停保留头像。专用更新沿用全局/当前作品隔离，过期 revision 返回 409，头像与脱敏审计同事务，成功推进 revision。更换头像因此也会使未完成运行的档案授权失效；客户端结果未知时重新载入核对，不自动重复发送。

头像不作为模型图片，不进入协作、蓝图、工作流或报告快照及请求，不进入审计或作品包。迁移 0049_agent_avatars；作品包仍为 v29。

## Agent 行为字段

Agent 档案 POST/PUT 与详情增加 work_goal（最多 2000 字）、behavior_constraints（最多 4000 字）及 output_format（最多 2000 字），均为非 null 文本，首尾空白会移除；创建默认空字符串。PUT 省略这些字段保留旧值，明确传空字符串清除；保留 revision 冲突检查，不接收 id、created_at、updated_at 等只读字段。

三项行为仅作为模型指令，不启用额外工具、资料权限或 Provider 的结构化输出参数。固定角色/团队、蓝图、工作流及报告在授权快照中绑定这些配置，分析预览与执行使用相同指令及预算；在途改变时拒收结果。旧完成记录仍可读，旧不完整活动快照需核对后新建。

迁移 0048_agent_behavior，作品包仍为 v29，Agent 档案和指令不进入作品包。

## 蓝图与报告配置兼容边界

蓝图生成/继续和报告预览/提交增加完整档案、Provider 的内部配置摘要，不新增公开响应字段。旧活动蓝图缺少摘要时继续/重试返回 409 或运行失败；旧排队报告执行失败而不调用模型，作者核对当前配置后重新生成。旧已完成报告仍可查看，rerun 必须重新预览并提供当前 expected_snapshot。

摘要不包含密钥、不会返回前端或进入作品包。模型收稿复核运行身份和原始输入，蓝图还比较当前阶段材料；来源、配置或执行范围变化拒收，保留已确认成果。迁移 0047/v29 不变。

## 工作流运行授权边界

创建运行时冻结完整档案及 Provider 非敏感配置。运行中派发、重试、收稿、轮询与完成复核配置、密钥可用性和来源；变化使用既有 failed 状态和节点 error/logs 返回，不新增响应字段或 Agent 正式作品写权限。复核与收稿共用写事务，拒收未完成产物并保留已确认成果。

旧活动 run 的 grants_json 缺少完整快照时，继续/重试返回配置冲突或运行失败，需核对后重新创建；不静默转用当前配置。内部快照不通过运行详情返回、不含 API key，也不进入作品包。迁移/作品包仍为 0047/v29。

## 剧情线持久历史前端与删除凭据（v1.8.3）

既有剧情线历史恢复端点新增可选严格字符串 expected_deleted_version_id（1–120 字符），只用于已删除线：同一写事务核对当前最新 delete 版本 ID，过期、不匹配或线已恢复均返回 409，不写元数据、历史或审计。旧客户端不传字段仍保留原契约；节点/连线恢复不接受该字段。活动线仍必须传打开时 expected_revision。

前端选线后可打开「剧情线历史」，展开五项元数据；「已删除」合并原节点/连线和剧情线列表。恢复前明确确认仅恢复元数据/空线，并冻结完整图与版本；已删线发送所选墓碑 ID，不自动采用更新后的删除凭据。严格回执、只读刷新、即时互斥及切书/离页取消共同保护；未知结果或冲突提示重新核对，不自动重发。持久恢复不进入会话混合栈，恢复后清理旧栈。

## 前端剧情线结构命令接入（v1.8.2）

不新增端点。前端新建/删除及其撤销重做调用 line-operations，提交冻结整图修订清单，并严格核对 graph 与 inverse 的线身份、元数据、成员、计数、修订和时间；刷新后完整图一致才保留逆操作。元数据编辑仍使用原 PUT。

写入和刷新共用即时互斥与取消信号；冲突或异常回执保留创建草稿、不抬升基线；已确认写入但刷新失败提示只读核对，结果未知不自动重发。切书/离页忽略迟到回调。持久历史 API 和元数据空线恢复契约不变，前端相应面板尚待下一批。

## 剧情线原子结构命令（v1.8.1）

POST /api/novels/{novel_id}/plot-graph/line-operations 接收 expected（完整 node_revisions、edge_revisions、plot_line_revisions）及 operation。action=create 时发送 value（五项 PlotLineCreate 元数据）；delete 时发送 line_id；restore 时回传服务端 inverse 的 line_id、version_id、deleted_revision、value 和 members。成员项包含 node_id、version_id、created_at，不应手工拼接。

成功返回 graph 与 inverse，可重复删除/恢复同 ID 并单调推进 revision。删除保护时间线/伏笔引用；恢复须匹配本书最新删除版本、完整成员凭据和当前其他归属。只恢复该剧情线与成员关系，保留节点当前内容、备注和其他线关系，以及原关联创建时间。整图过期、占名、归属变化、陈旧或缺失结构凭据 409；跨书或缺目标 404；字段、重复成员及损坏历史 422，末步失败整批回滚。写事务不跨模型请求。

普通 DELETE 和元数据 history/restore 保持原行为，不自动重连；v29 备份剔除会话成员索引，导入副本不能重放此凭据。前端结构撤销通道尚待接入。

## 剧情线元数据历史（v1.8.0）

- GET /api/plot-lines/{id}/history：返回该剧情线持久历史，按 revision 倒序；存在但尚无历史返回空数组，不存在且无历史 404。记录含版本 id、line_id、novel_id、revision、source（update/delete/restore）、五项元数据和归档 created_at。
- GET /api/novels/{novel_id}/plot-lines/deleted-history：仅返回本书无活动记录且最新历史为 delete 的线；结构与版本记录相同，id 是版本 ID，不是 line_id。独立于既有 plot-graph/deleted-history，后者 node/edge 契约不变。
- POST /api/plot-lines/{id}/history/{version_id}/restore：活动线必须发送严格整数 expected_revision，已删线必须省略或发送 null。活动线恢复只改名称、类型、说明、颜色、排序，不改创建时间和当前归属；已删线保留原 ID/创建时间，以最新删除版本 +1 建立空线，不恢复节点归属。
- 历史与路径/作品不匹配、缺记录 404/409；当前版本过期、同名占用或不存在有效墓碑 409；损坏快照/身份/未来版本 422。成功返回 PlotLineRecord 并写 story_plot_line.restored 脱敏审计，metadata_only=true。更新、删除与恢复共用 BEGIN IMMEDIATE，任一故障整批回滚。
- 作品包升级 v29，新增必填 plot_line_versions 及预览计数，旧版只能不含或含空历史。恢复重映射版本、线身份及节点历史中的剧情线 ID；导出遇损坏/跨书记录 409，导入非法包 422，迁移缺失 503。API 不会自动调用模型，前端历史入口和会话结构逆操作继续开发。

## 运行时授权变化（v1.7.20）

不新增端点。固定角色/团队 run 在任务派发、completed 复用、每次重试、错误处理、结果落库与整轮完成前核对当前档案和完整 Provider 非敏感配置；团队复查 revision、负责人、成员职责/位置/依赖。配置必须与冻结快照一致，停用、范围变化、改版、删除、损坏或替换快照均停止整轮，不自动换用最新配置或内置角色。

GET /api/runs/{id} 可读到 failed 状态与脱敏任务 error：提示授权或团队配置变化、在途结果未采用并要求核对后新建。已完成成果不删除；未接收的模型输出不写库、不传给下游，retry/continue 不能绕过，活动兄弟任务取消、未开始任务跳过。新增 run.authorization_revoked 审计只含任务 ID，不含指令、输出、密钥或 Provider 地址。授权检查、结果接收及审计共享 SQLite 写事务。

材料与模型参数仍来自原轮快照，不自动追加新资料；已发送的请求不能撤回或保证不计费。此复核只覆盖协作 runtime，不等于用户身份 ACL、通用逐工具授权或其他 Agent 入口全部验收。无迁移，作品包 v28 不变。

## 团队中断续跑（v1.7.19）

POST /api/runs/{id}/resume 沿用 novel_id 与 confirm_retry，确认仅接受 JSON true，1 或字符串均 422。合格的新建无图团队 run 与固定角色 run 均可显式恢复；历史 recovery_supported=false、带图、带一次性任务记忆、非中断或已续跑记录仍 409。恢复沿用冻结材料与模型配置，不使用当前输入框草稿。

团队恢复额外核对当前本书团队、revision/负责人、成员集合/职责/位置/依赖、档案启用/范围/指令/参数/能力/版本及完整 Provider 冻结元数据；损坏依赖、非法已执行状态或来源变化均 409。待执行模型任务仍须密钥可用。作品互斥与唯一 resumed_from_id 防止重复恢复，失败事务不留下新 run、任务或审计。

成功 202 返回独立 run；原记录保持 interrupted，新 run/task ID 独立并重映射 depends_on_task_ids。completed 成果、continue 失败与 skipped 分支保留，仅 interrupted 重新排队；顺序与最多 4 并行不变。复用成果只传给能力覆盖上游材料的直接依赖角色，不开放正式写入或用户身份授权。数据库 0046、作品包 v28 不变。

## 剧情线编辑逆操作（v1.7.18）

复用 PUT /api/plot-lines/{id}：发送 name、kind、description、color、position 与当前 revision；撤销/重做产生新版本，保留节点内容、备注和归属。客户端仅在同书/同 ID、created_at 不变、精确下一版、节点计数及五项内容匹配时接受回执，整图只读刷新一致才保留最多 50 项混合历史。

创建仍走原 POST，预期 r1 与零节点计数，不进入逆操作。打开草稿冻结原记录与整图基线；409/404、异常或刷新失败不会将编辑自动改成新建或采用新 revision。确认写入而刷新失败提示已保存；未知结果读回失败禁止重发。切书/离页取消等待并丢弃旧回调，不撤销已提交事务。剧情线新建/删除尚未纳入混合历史，无新接口或权限语义。

## 原子节点复制（v1.7.17）

POST /api/novels/{novel_id}/plot-graph/node-operations 新增 operation: {action: "duplicate", node_id}，expected 仍为完整三类 ID→revision 清单。不可附带 value、revision 或 plot_line_ids；事务首先校验全部清单，再使用其中源节点的当前版本调用同书复制逻辑。响应 graph 与 inverse: {action: "delete", node_id: 副本ID}。旧 POST duplicate 路由仍按原契约返回 201。

复制保存独立副本的备注、引用、归属，重新生成引用 ID 并避让名称和位置，不复制连线与源历史。撤销后重做通过原副本的精确墓碑恢复，保留 ID 和创建时间、推进 revision，不再次 duplicate。并发旧清单返回 409、零写；任何末步异常回滚副本、引用、归属及审计。

客户端核对完整回执、源内容不变、副本名称/可见不重叠坐标/可写内容/归属和各线计数；确认提交后刷新失败或读到旧图，仅只读重载定位副本。切书/离页取消等待而非撤销服务器提交。

## 节点结构命令（v1.7.16）

POST /api/novels/{novel_id}/plot-graph/node-operations 接收 expected（与 edge-operations 相同的完整三类 ID→revision 清单）和 operation。create 接收白名单 value 与 plot_line_ids；delete 接收 node_id；restore 接收 node_id、version_id、deleted_revision、value、plot_line_ids、edges。edges 为每条关联连线的精确 restore 命令，不接受遗漏、重复、夹带或跨书目标。

BEGIN IMMEDIATE 事务内比对完整清单；删除历史记录本次全部连线的版本 ID。恢复核对当前缺失、最新删除身份、版本和内容，先恢复节点、引用与归属，再恢复全部连线，任一步失败回滚节点、边、审计和历史。伏笔直接引用的节点仍禁止删除。返回 graph 与 inverse（delete 或 restore），创建/恢复保持节点和连线独立递增版本。

前端严格核对节点增减、关联边集合和条件、其他节点内容/备注/归属、线计数及服务端逆操作；只读刷新一致后保留 50 项混合栈。创建表单冻结整图基线，异常/冲突不抬高基线重发；已确认提交但刷新失败关闭草稿并明确提示。会话恢复凭据不进入作品包。

## 连线结构命令（v1.7.15）

POST /api/novels/{novel_id}/plot-graph/edge-operations 接收 expected（node_revisions、edge_revisions、plot_line_revisions 的完整 ID→revision 清单）与 operation。operation.action=create 时接收白名单 value；delete 接收 edge_id；restore 接收 edge_id、version_id、deleted_revision 与白名单 value。请求严格拒绝额外字段、布尔/非整数/越界版本。事务使用 BEGIN IMMEDIATE，清单不符整批 409、零写入。

响应包含完整 graph 和 inverse。创建/恢复的逆操作为 delete；删除的逆操作为 restore，绑定本次删除历史 ID、删除前版本及内容。恢复仅允许同书、当前缺失、最新历史恰为该删除且字段一致的目标；拒绝外窗恢复后再次删除的旧凭据。恢复保留 ID 与 created_at、推进 revision，不创建节点、不修改归属。现有 CRUD、历史接口和权限语义保持不变；会话命令不写入作品包。

客户端核对完整图仅有预期一条边变化、响应逆操作及嵌套条件；只读刷新再匹配才保留最多 50 项混合历史。首次打开创建表单冻结整图基线，冲突或未知回执后不自动用新图重发；取消后才能重新创建。切书/卸载取消等待不等于撤销已提交事务。

## 剧情线归属逆操作（v1.7.14）

复用 PUT /api/plot-nodes/{id}/plot-lines，仅发送当前 revision 与去重排序的 plot_line_ids。撤销/重做是新的版本化写入，不回退修订号或跳过既有同书校验。回执须保持节点其他可写内容与引用不变、精确推进一版且成员集合与请求相符；整图刷新再核对其他节点/边/线的集合和版本，以及各剧情线 node_count 的预期增减。

第一处勾选冻结原始节点版本，刷新不会偷偷采用新 revision；冲突和异常只读刷新、保留勾选，不自动重试。作者显式还原后才重新选择最新数据。确认已写入而刷新失败会明确提示，切书/卸载取消等待且忽略旧回调，不撤销已提交事务。不新增接口或授权；节点/连线新建删除仍未纳入操作栈。

## 连线编辑操作撤销（v1.7.13）

复用 PUT /api/plot-edges/{id}，只发送 source、target、kind、condition、condition_expression 和当前 revision。逆操作仍重新校验同书端点、条件与版本，产生新 revision 和既有历史，不回退服务器版本或重用显示名/时间戳。exists 条件的回执可含 value: null，客户端按无值条件规范化后比较。

回执核验同书同记录、精确下一版及可写内容，刷新后核对全部节点、连线及剧情线版本，仅预期目标变化时保留混合栈。冲突/异常只刷新，不自动重试；未确认回执保留表单，固定草稿 revision 不随刷新抬升。已确认写入但刷新失败明确提示已保存。切书/卸载取消等待并丢弃迟到回调，不撤回服务器已提交事务。新建/删除和归属尚未进入操作栈。

## 剧情图视口（v1.7.12）

缩放、恢复 100% 和适应画布仅修改前端临时视图，不调用写入 API、不改变节点 revision 或审计，也不计入操作栈。缩放后拖动继续转换为原画布坐标，复用既有 positions 接口和并发校验。切书重置视图；保存/拖动时禁止缩放，空图、加载和失败状态不缩放。不新增权限、持久化字段或备份内容。

## 节点编辑操作撤销（v1.7.11）

复用 PUT /api/plot-nodes/{id}；节点编辑撤销/重做发送目标快照的可写字段及当前 revision，不回退服务器版本号、不提交只读引用标签或历史 ID。四项备注完整发送以区分明确清空，关联目标按现有同书规则重新校验；失效引用和并发仍由服务器拒绝。

节点回执验证记录/作品、精确下一版及全部可写内容，随后只读刷新；只有本次目标改动符合预期且其余节点、连线、剧情线集合与版本一致时保留混合历史。409 或未知结果不自动重发；确认成功后刷新失败明确提示已保存。客户端取消不能撤回已提交事务，重新进入以服务端数据为准。

## 布局写入与回执（v1.7.10）

复用 PUT /api/novels/{novel_id}/plot-graph/layout 和 /positions，均携带完整 node_revisions；positions 另携带相同节点集合的坐标。自动布局推进全部节点一版，位置保存仅推进实际移动节点；服务器仍以 409 拒绝过期或不完整清单，事务内拒绝半写。

客户端统一互斥并核对响应作品、节点集合及精确下一版本，位置回执还须与所请求坐标一致。回执不符或写入错误不自动重发，只刷新和清空失效位置历史；刷新失败禁止继续布局。切书/卸载会取消客户端请求并丢弃旧回调，但不能保证撤销服务器已经提交的写入，应重新读取核对。未新增 API、权限或自动恢复语义。

## 伏笔直接剧情关联（v1.7.9）

`POST /api/novels/{novel_id}/foreshadowing` 与 `PUT /api/foreshadowing/{id}` 的 links.target_type 允许 entity、story_event、timeline、plot_node、plot_line。每个 (类型, ID) 唯一，总数最多 100；目标不存在、错类型或跨书返回 422，revision 冲突返回 409。读取 target_name 使用当前目标名称，不改变作者含义或伏笔 revision。

`DELETE /api/plot-nodes/{id}` 和 `DELETE /api/plot-lines/{id}` 在存在本书伏笔直接引用时返回 409，不写入删除历史；作者须先编辑伏笔解除链接。节点历史恢复不会复活已解除链接。只读报告的 plot_node_ids 合并直接和反向引用并去重，plot_line_ids 只列显式剧情线，二者均需额外 read_story_graph，不发送节点私有备注。

作品备份当前 v28，兼容 v1–v27；旧版本包伪装新类型、悬空或跨书目标拒绝恢复。正式蓝图支持「关联剧情节点」「关联剧情线」，分别按 160/120 字名称唯一匹配本书目标，复用 100 项总限额和目标版本绑定；新版本目标须重新预览并确认，不自动回收。

创作类型即题材（genre，如玄幻、言情、都市，支持自定义）。新建、作品设置、书架及编辑器共用 genre，默认玄幻；保留原有作品题材。作品模板已按最新用户指示从需求中撤销。

本规范同步至 v1.7.13。Agent Studio 新增作品级团队配置 API，支持成员职责、负责人、任务依赖和服务端循环校验；团队可按依赖顺序执行或显式并行。此功能不代表 Phase 6 完成。Agent Studio 档案支持全局共享或单作品归属、default-deny 只读能力，以及命名 Provider 绑定；run 创建拒绝跨作品档案，固定角色任务冻结非敏感模型配置、失败策略和能力。协作 run 与编辑器选区 AI 均可临时携带图片；协作图片必须由同一角色同时满足实际模型密钥可用和档案读图授权，后端事务提交前复核，不存在合格角色时以 403 拒绝。图片及原有元数据只进入对应模型请求，不写入作品数据、任务、审计或备份。图片和其中可见文字是提示中的不可信参考材料。v1.5.6 新增受限中断 run 续跑：本版新建且无图片的中断 run 可创建独立子 run，保留原记录与完成产物；恢复前重新检查作品、活动 run、Agent/Provider revision 和密钥，旧 run 默认不具备恢复资格。它不是持久化 DAG、完整任务分配或 Phase 6 完成。决策、实验分支、卷结构、研究资料及引文、剧情历史、节点备注、等级配置与整书蓝图使用 v27 作品备份（兼容 v1–v26）；Agent 档案、团队及 run/task 不进入作品备份。FastAPI 通过 Next.js 同源 `/api` rewrite 提供本机 API（Next 2527，FastAPI 默认 8787）。Phase 0 文档基线以外仍为部分实现、待开发或待验收，不以本规范宣称阶段完成。

## 伏笔编辑并发约定

- PUT /api/foreshadowing/{id} 始终提交打开编辑时的原 ID 与 revision；刷新列表不更新草稿版本。409 或 404 保留本地草稿，不改写列表中的其他记录。
- 客户端保存回执必须匹配当前作品、原记录与预期下一 revision，新建为 r1；未确认结果时提示核对，避免重复创建。请求期间阻止重复提交与离开，卸载后不应用响应。接口和数据模型不变。

## 研究资料协作上下文

- POST /api/novels/{id}/context-preview 的请求体及 POST /api/runs 的 context 可传 research_documents，格式为最多 8 个不重复的 {id, revision}。修订为正整数，拒绝多余字段；只选资料可用 selected 模式。full_book 不会自动纳入研究资料。
- 资料不存在、跨作品、重复或用于提案复核返回 422，修订已变返回 409。预览仅展示来源与容量，创建时超过预算拒绝启动，不截断正文。无获准且模型可用的接收角色时拒绝调度。
- 仅 read_research_documents 接收者获得资料标识、标题、分类、来源、状态、修订及正文，不展开标签、引文、关联或附件。中断续跑重新核对原授权和资料快照。

## 本书节点等级

- GET `/api/novels/{novel_id}/plot-levels` 返回 `{novel_id,revision,levels}`，没有持久配置时返回 r0 默认值。PUT 同路径提交 `{revision,levels}`，按数组顺序从高到低显示。首次成功保存为 r1；已有配置且修订号与内容均相同则不递增。
- 每项为 `{code,name,style}`，S/A/B/C/D 各一次，名称去除首尾空白后 1–16 字、不区分大小写去重；样式为 plain、tinted 或 outline。未知作品 404，冲突或修订耗尽 409，字段不合法 422。条件仍使用稳定的 code。

## 剧情与事件上下文

- context-preview 请求体与 POST /api/runs 的 context 接受严格布尔 include_plot_graph。省略时为 true，保留原客户端按线取图行为；新界面显式传 false，勾选附图后才为 true。未选线时预览统一返回 false。改动此选择须使用新的预览摘要。
- read_plotlines 只读手选线的概览；read_timeline 只读时间段内事件；read_story_graph 包含上述两项，并允许所选线的节点与内部连线。每类资料都须有获授权且配有模型密钥的参与档案，允许各类由不同档案接收；两个窄权限不能合成图权限。缺少授权返回 403；团队成员缺密钥或所选档案运行完全无模型时仍按原检查返回 400。
- POST /api/runs 顶层可选 expected_story_recipients，格式为 {"档案ID": 正整数修订号}，1–64 项，修订号不超过 2⁵³−1。仅手选剧情时可传，重复使用同一档案只列一次；当前界面提交实际所选类别的接收档案并集。请求与服务端重新计算的名单或修订不符返回 409，不入队；旧客户端省略时仍由服务端计算并冻结。此字段不确认角色分工、团队修订、模型地址或账户。
- GET /api/novels/{id}/context-options 返回 chapters、entities 及 story（plot_lines 和 ranges.world / ranges.narrative）。目录只含标识、名称、状态等元数据，轴范围为 {min,max} 或 null。作品不存在返回 404。
- POST /api/novels/{id}/context-preview 可选查询参数 character_id，须与创建时的分析人物一致。请求体为上下文选择，plot_line_ids 为最多 30 个本书剧情线 ID，按首次出现去重。time_range 为 null 或 {axis: "world" | "narrative", start: 整数, end: 整数}，两端包含，范围 ±10⁹，起点不大于终点。selected 模式可以只选剧情材料。跨书、空区间或提案复核混入剧情均为 422。
- 响应 available 为目录，preview 列出来源、排除原因、字符数、估算 token 和可运行状态，不返回正文。手选剧情且未超限时返回 preview.story_snapshot。POST /api/runs 在请求顶层原样提交 expected_story_snapshot，context 仍为选择对象；丢失或已变化返回 409，超量为 413。无剧情的旧请求无需该字段。无获授权的可用角色不得调度。

## 实验分支

以 `/api/novels/{novel_id}/branches` 为基址。引用为 `{kind, target_id}`，kind 可取 chapter（正文，20 万字符）、character（档案 ending，2000 字符）、plot_node（摘要，12000 字符）。同一请求不得重复引用，字符串不允许空字符。

- GET /options 列出可选目标，GET 基址列出分支摘要；GET /{id} 返回条目、内部连线和修订记录。GET /{id}/versions/{revision} 返回该版标题、实验稿 draft、基线 base 和 base_revision，不混入当前正式内容。
- POST 基址传 name（去首尾空白后 1–80 字符，书内唯一）、targets（1–100 项）、可选布尔 include_descendants。沿出边复制的下游节点也计入上限。POST /{id}/fork 传 name、revision，按指定的当前版本复制实验稿和原基线。两者均返回 201。
- PUT /{id} 传 revision、changes（1–100 项，每项为引用加 draft），只允许修改分支内目标。详情同时提供 current、current_revision 和状态 unchanged、changed、upstream、conflict、identical、missing。
- POST /{id}/rebase 或 /{id}/merge 传 revision、targets（1–100 项，每项为引用加 current_revision），以及对应的布尔 confirm_rebase 或 confirm_merge，必须为 true。更新基线仅处理 upstream、conflict、identical；其中 upstream 同步正式稿，其余保留实验稿。合并仅处理 changed，正式稿写入新版本后同步对应基线。目标已删除时不可操作。版本或状态冲突返回 409，整批不写入。

## 跨库检索

GET /api/novels/{novel_id}/knowledge/search 支持 q（最多 120 字符）、category（all/official/pending/external）、source（默认 all，可选 entity/research/decision/chapter/plot_node/plot_line）、mode（literal/hybrid/semantic）、limit（默认 20，1–100）、offset（从 0 开始）。空词仅浏览。返回 novel_id、query、实际 mode、semantic_available、engine、total 和 items。每项含 id、type、title、category、status、revision、excerpt（最多 180 字符）及可空 score。分值不代表可信度。字面检索按全部命中分页，语义和混合只返回排名前 100 条。

来源和类别取交集，不相容返回空页。章节搜索标题和正文，节点搜索标题、摘要和类型，剧情线搜索名称、描述和类型。仅已完成的章节与节点归正式，其余可见状态归待确认；剧情线没有确认状态，一律待确认。仅检索当前版本，不搜索历史、已删除对象或实验分支。

已确认实体及有效 accepted/revised 决策归正式；决策只匹配标题和作者决定。草稿、待整理、待确认实体与 pending 研究资料归待确认。外部资料按 external 状态识别，不以标签或自填分类升级。已归档实体、被否决及已被替代的决策不参与。未配置或服务失败时回退 literal。

## 实验分支报告

沿用同书 reports 接口，scope 为 branch，target_id 为实验分支 ID。GET /options 仅在分支目标增加 required_capabilities，标题标明最新保存版本。POST /preview 和报告详情的 sources 首项为 branch，其余为 branch_chapter、branch_character、branch_plot_node 或 branch_plot_edge，revision 均指分支版本。缺任一读取权限返回 403，跨书或未知分支返回 404，空白实验稿返回 422，快照损坏或预览后版本变化返回 409。追踪使用最新已保存版本，需重新预览。

## Agent 分析报告

剧情范围仍需 read_story_graph；仅额外授予 read_foreshadowing 才读取本书伏笔描述、表层/真实含义、作者备注及反向剧情节点 ID。旧档案不获得隐式伏笔权限。额外 read_chapters 只扩展伏笔直接关联的章节正文、段落、顺序和完成进度；未直接关联的最新完成章仅发送进度元数据。sources 中伏笔为 foreshadowing，进度章也列入来源以参与过期检测。预览和模型前后复核内容与授权；缺少有效材料返回 422，已确认快照变更返回 409；模型没有正式回收或写作品的工具。

以下路径相对于 `/api/novels/{novel_id}/reports`。

- GET /options 返回同书目标和可选档案、权限与模型密钥可用标志，不回传密钥。POST /preview 接收 scope、profile_id、可选 focus（最多 1000 字符）与 target_id。volume、chapter、character、branch 必须指定目标，book、plot、world 不指定。预览不调用模型，返回来源、权限、模型、首轮 input_chars、estimated_tokens、parts 及 snapshot。
- POST 根路径在预览参数外必须传 expected_snapshot。POST /{report_id}/rerun 只传 profile_id、expected_snapshot，复用原范围、目标和重点，按新材料生成独立记录，均返回 202。预览变化或同书已有活动报告返回 409。POST /{report_id}/cancel 幂等，返回报告详情。
- GET 根路径支持 scope、target_id、limit（1–100，默认 20）和 offset，返回 total 和 items，活动优先。GET /{report_id} 返回 content、model、sources、previous_id 和 stale，已变更或移除的来源会标为过期。报告不自动进入正式内容或作品包。

## 卷结构与作品包

- `GET /api/novels/{novel_id}/volumes` 返回 novel_id、structure_revision、按卷序排列的 volumes 和按章序排列的 chapters 摘要，不含正文。作品详情的 chapter_volumes 把已分卷章节 ID 映射到卷名。
- `PUT /api/novels/{novel_id}/volumes` 用 structure_revision 和完整 volumes 数组原子替换并返回新目录。每卷提交 title（去首尾空白、不重复，最长 100 字符）、summary（可选，最多 4000 字符）、chapter_ids，已有卷必须带本书 id，新卷省略 id。允许空卷，每书最多 500 卷，每章至多一卷。省略旧卷会解除归属，不改章序、正文或正文修订号。作品不存在返回 404，旧目录返回 409，非法归属或重复项返回 422。
- 章节删除影响和归档中以 chapter_volume 记录原卷。恢复时仅连接仍存在的同书原卷，否则报告 restoration_warnings 并保留未分卷状态。
- v22 起，作品包必须提供 volumes、research_documents 和 research_citations 三个数组。预览返回对应计数。引文保留码点范围、原文、来源版本和失效标记；恢复重映射资料、卷、章节和引文目标。旧 v1–v21 可缺省这些数组或提供空数组，不能夹带非空新数据。Markdown/TXT 仅交换正文，不生成卷或资料。

## 创作决策记录

以下路径相对 `/api/novels/{novel_id}/decisions`，仅读写当前作品。

- GET 根路径：q（最多 120 字）、status、target_type、target_id、limit（1–100，默认 30）、offset。按目标 ID 筛选须同时传类型。GET /targets 返回候选对象；GET /{decision_id} 返回原始设定、建议设定、关联与替代关系。
- POST 根路径（201）：title、reason、author_decision、status 为必填；original_content 和 suggested_content 至少一项非空。status 取 accepted、rejected 或 revised。links 最多 50 个不重复的 {target_type, target_id}，类型为 character、chapter、plot_node 或 proposal。
- POST /{decision_id}/supersede（201）：传入同样的完整新记录及旧 revision，原记录标记 superseded。并发冲突为 409，不提供原位编辑和删除。
- 章节提案审批、取代与决策写入同一事务。已否决的同书同章相同建议必须补充可核验的新章节、设定或灵感摘录，否则创建返回 409。比较忽略空白、部分不可见字符、兼容字形和大小写，非语义推断。每条证据最多 2,000 码点，最多 100 条。
- 协作 context.decision_ids 可手选最多 30 条摘要，要求同一可用角色具备 read_decisions；全书模式不会自动加入。v24 起备份决策但不打包提案原件。

## 研究资料库

路径前缀为 `/api/novels/{novel_id}/research`。资料仅有外部参考 `external` 与待确认 `pending` 两种状态，不自动进入正式设定或模型上下文。

- `GET` 支持 q（最多 120 字符，区分大小写的字面搜索）、category、tag、status、limit（默认 30，1–100）和 offset。返回 novel_id、engine（all/fts5/substring）、total、本书分类和标签集合及 items。列表仅含元数据、最多 180 字符的 excerpt 与 citation_count。
- `POST /extract` 提交 filename、data_base64，返回 format、content，不入库。文件上限 2 MiB，正文上限 20 万 Unicode 码点。支持 UTF-8 Markdown/TXT、带文字层的 PDF（最多 200 页）与 DOCX；无 OCR，不解密，不保留二进制文件。
- `POST` 提交 title、content 及可选 source、category、tags、status、format（note/md/txt/pdf/docx）。标签最多 16 个，各 40 字符。创建返回 201。详情 `GET /{id}` 包含正文及 citations。`PUT /{id}` 全量提交可编辑字段和 revision，不传 format。`DELETE /{id}?revision=n` 同时删除引文。
- `GET /targets` 返回本书 chapter、entity、plot_node 候选。`POST /{id}/citations` 提交 revision、start、end、quote（1–2000 字符）及可选 note 和成对的 target_type、target_id；位置为包含换行的原始 Unicode 码点半开区间 [start,end)。成功返回 201。原文错位或目标丢失时详情标记 stale，保留摘录。`DELETE /{id}/citations/{citation_id}?revision=n` 移除引文。
- 修改资料和增删引文均推进资料 revision。不存在或跨书引用返回 404，过期 revision 返回 409，同版本错位引文返回 422。业务或审计失败一并回滚。

## 创作分析中心

`GET /api/novels/{novel_id}/insights?days=30&utc_offset=480` 只读，返回 `novel_id, as_of, days, utc_offset, writing, characters, plot, chapters, methods`。范围限定为 7、30 或 90 天；偏移为相对 UTC 的固定分钟数（−720 至 840），不推算夏令时。无此作品返回 404，参数越界返回 422。

- 仅新增字数和频率受时间范围影响。按当前章节相邻 revision 字数正差归入保存日，不累计首版、删除章节和缺少前版的增量；上期取相邻等长区间。历史缺口见 `writing.history_gaps`。
- 其余指标是全书快照。实际出场关联章节去重计入覆盖篇幅，关系和状态按现有记录修订次数统计，弧光取档案原文。剧情线停滞以仍有未完成节点且至少 30 天无更新为准。
- 章节返回 ID、标题、排序键、revision、状态和计数，不返回正文。按排序后顺序从 1 展示章号，导出保持原始 `position`。对话和场景切换为文本规则估算，视角和冲突以显式标注或关联为准，详见 `methods`。无模型调用。

## 整书蓝图

路径前缀为 `/api/novels/{novel_id}/blueprints`。阶段按 concept → world → characters → plot → chapters → review 排序，作者审核是第七步。创建之外的写操作均需当前 revision，过期或运行状态冲突返回 409。

| 方法与路径 | 行为 |
| --- | --- |
| GET 集合、GET /{blueprint_id} | 读取当前作品列表或详情，含模块、审阅状态、复核标记、最新运行与正式框架。 |
| POST 集合 | name、idea、可选 synopsis/world/characters/requirements 和 profiles（各阶段映射到档案 ID，至少两名启用的可用 Agent）。201 创建草稿，不调用模型。 |
| PUT /{blueprint_id}/profiles | 提交 revision、六阶段 profiles、confirm_update=true。至少两名不同且启用的本书或全局 Agent。成功返回 200 及完整蓝图，版本加一，不改动草稿、正式框架和任务，不调用模型。分工未变、版本冲突、档案停用或任务活动中返回 409，跨书或档案不存在返回 404。 |
| POST /{blueprint_id}/generate | 需 confirm_run=true；省略 stage 顺序生成六阶段，指定 stage 仅重生成该模块。202 后轮询详情。 |
| POST /{blueprint_id}/actions | run_id、action（pause/resume/cancel/retry）；中断恢复和失败重试另需 confirm_retry=true。取消后丢弃在途结果。 |
| PUT /{blueprint_id}/modules/{stage} | 非空 content（最多 32,000 字符）与 decision（pending/accepted/rejected）。上游内容或拒绝状态变化将下游已有非拒绝稿标记为待复核。 |
| POST /{blueprint_id}/accept-all | 仅接受有内容、未过期的待审模块；无可接受模块返回 409，不逆转拒绝。 |
| POST /{blueprint_id}/publish | 需 confirm_publish=true 与非空、不重复的 stages，只允许已接受且无需复核的模块。替换正式框架快照，不写入章节、地图或设定库。 |
| GET /{blueprint_id}/adoption | 预览当前正式快照。返回 novel_id、blueprint_id、revision、published_revision、items（key/stage/kind/name/content/fields/blocked）与 warnings。未发布时 published_revision 为 null，条目为空。 |
| POST /{blueprint_id}/adoption | 提交当前 revision、published_revision、1–50 个互不重复的 keys 和 confirm_create=true。选中章节分配时还须 confirm_assignments=true，未选分配时不得传 true。成功返回两种修订号、作品与蓝图 ID 及 created（key/id/kind/name）；不增加蓝图修订号。版本过期、生成中或被禁选的条目返回 409，未知 key 或无效请求返回 422，整批回滚。 |

建档仅解析正式 world、characters、plot、chapters 模块中的 Markdown 二级标题（如 `## 地点｜南门`，兼容半角竖线）。前三个模块省略分类时分别按设定、角色、支线处理。章节规划必须显式分类。预览会标记跳过的内容及同名冲突。角色正文中的身份、职业、核心目标、恐惧和人物弧光写入基础档案，荣格八维及大五人格建议仅写入各自 notes。知识条目和角色初始为待确认，剧情线无状态。已建档记录作为作品数据独立保存，不随蓝图再发布同步。

世界观模块使用 `## 地图｜海湾`。每行一个 `区域：北岸｜礁石密布` 或 `地点：渡口｜渡船值守｜绑定地点：雾港`，说明和绑定均可省略。单图合计 1–50 项且不重名，名称最多 80 字，说明最多 1000 字，只支持纯文本，不接收 SVG 或链接。地点置于最近的区域内，无区域时独立排列。预览 kind 为地图，fields 返回字符串型区域数、地点数、绑定数。绑定须唯一匹配本书已有地点，缺失时先建地点再重新预览。同名地图不可选，过期 key 返回 409。确认后可用返回的 id 读取 `/api/maps/{id}`。

人物模块使用 `## 人物关系｜师徒`，每行一个字段。必填人物甲、人物乙，可选甲方认知、乙方认知、关系强度（0–100，默认 50）、是否公开（是/否，默认否）、开始时间、变化原因。双方须分别唯一匹配本书的已有角色。关系按无序人物对与关系类型去重，按原顺序保存认知。预览 key 不透明，过期返回 409，须重新获取并勾选。已有同类型当前关系时不重复建档。

剧情模块使用 `## 剧情节点｜灯塔熄灭`，名称最多 160 字。每行一个字段，必填 `节点类型：转折`、`等级：A`、`说明：船队失去航向。`，可选 `剧情线：寻找灯塔、失踪之谜`。类型为开端、转折、冲突、揭示、高潮、伏笔、回收、结局、线索或自定义，等级为 S/A/B/C/D，说明最多 12000 字。线名用顿号、中英文逗号分隔，最多 100 条且不重复，逐一匹配本书已有剧情线。缺失或重名时禁选，先建线再刷新。过期 key 返回 409。确认后为草稿 r1，初始归属不生成额外历史或连线。

剧情模块还支持 `## 剧情连线｜条件`，类型为普通、条件、互斥、平行或自定义。每行一个字段：必填 `起点：灯塔熄灭` 和 `终点：探索航道`（各最多 160 字），可选 `条件说明：船队选择沿岸前进`（最多 4000 字，仅作为文字，不生成 `condition_expression`）。先建节点，再确认连线。两端须唯一匹配本书不同节点，按有向起点、终点和类型去重，允许反向、异型、分支及汇合。端点版本变更或连线状态过期返回 409，整批不写入。

剧情模块支持 `## 故事事件｜灯灭`（名称最多 160 字）。每行一个字段，必填 `世界时间：初冬`、`顺序：-3`（±10000000 以内整数）、`说明：港口灯塔突然熄灭`（最多 12000 字）。选填 `人物：叶舟、陈星`、`地点：雾港`（合计最多 200 个同书唯一目标）、`叙事时间：第二章`、`叙事顺序：1`（0–10000000）、`作者时间：初稿`、`叙事模式：闪回`（默认线性，也支持预叙、时间跳跃、平行叙事）。时间标签最多 200 字。剧情节点由节点侧关联。

`## 时间线｜归港`（名称最多 120 字）必填 `类型：人物` 和 `事件：起航、灯灭`。按列出顺序关联最多 10000 个已建事件，跨线可重复使用。人物、地点、剧情线或事件类型须填写一个同书唯一 `范围：叶舟`，全局、平行不填范围。可选 `说明：叶舟的归港经历`（最多 4000 字）。先建引用目标再预览；事件、范围或成员过期返回 409，整批回滚。

剧情模块使用 `## 伏笔｜半枚蓝印`（标题最多 160 字），必填 `描述：灯座上留有半枚蓝印。`（最多 12000 字）。每行一个字段，可选 `表层含义：旧票印记`、`真实含义：失踪者的暗号`（各最多 4000 字）、`重要程度：4`（1–5，默认 3）、`埋设章节：入港`、`计划回收章节：退潮`（各一章，章名最多 120 字）。`关联人物：叶舟、陈星`、`关联事件：熄灯`、`关联时间线：归航`、`关联剧情节点：揭晓`、`关联剧情线：归港` 用顿号分隔，合计最多 100 项，均须唯一匹配本书已建目标。缺失、重名或重复标题不可选；预览失效时整批返回 409。只创建 `open` 记录，不接收实际回收章节、状态、埋设段落或备注。

章节规划支持 `## 分卷｜潮汐`（卷名最多 100 字）和 `## 章节｜第二章 夜航`（章名最多 120 字）。每行一个字段。卷可填 `摘要：寻找失踪的船队。`（最多 4000 字），无摘要时以原标题行作为预览 content。章必填 `摘要：叶舟起航后发现灯塔熄灭。`（最多 500 字），可填 `所属卷：潮汐`，须唯一匹配已建分卷。卷、章各自按名称去重，每书最多 500 卷、10000 章。按正式蓝图顺序追加，不接收正文。章节摘要写入首版历史。目录或目标变化时返回 409，须刷新预览并重新勾选。

章节规划另支持 `## 章节分配｜第二章 夜航`，单章仅一组，至少填 `剧情节点：偏航`、`人物出场：叶舟、陈星`、`故事事件：熄灯` 中的一类。每行一个字段，同类用顿号分隔，三类合计最多 50 项。章名最多 120 字，节点与事件名称最多 160 字，人物名称最多 80 字。章节与各目标须唯一匹配同书已建数据，已归档人物禁选。不能同批隐式创建缺失目标。确认追加「计划章节」引用，节点和事件各自只更新一次版本，节点保留修改前历史；人物新增 planned 出场。分配回执 created.id 为原章 ID。已有计划或实际出场、已有章节引用、容量冲突、目标改动或重建使旧 key 失效；409 整批回滚，刷新后需重新勾选。额外授权缺失或与勾选不符返回 422。

生成前后及恢复时复核档案与模型配置；拒绝和待复核稿件不进入下游上下文。暂停不撤回已发出的请求。恢复的蓝图仍可审阅、发布与建档。未重新分配 Agent 时生成返回 409，不创建任务。

## 通用错误与请求限制

错误响应包含 error 对象，字段 code、message、request_id；detail 保留兼容，验证错误的 detail 为去敏字段位置。每个应用错误均有 X-Request-ID，包括 500；request limit 413 也返回该头。验证失败 422 validation_error，SQLite integrity 409 database_conflict，SQLite error 503 database_unavailable，内部错误 500 internal_error，HTTPException 使用 http_<status>。错误体不暴露原始异常。

常规请求上限 3 MiB；POST `/api/backups/preview`、`/api/backups/restore`、`/api/runs` 与 `/api/chapters/{id}/assist` 上限 10 MiB（选区 assist 仅用于容纳受限图片附件）。超限 413。尚无全局 rate limiter、用户认证或完整文件上传扫描。

## 作品模板端点退役

v1.3.0 撤下整个 `/api/project-types` 活动接口族：集合 GET/POST、资源 PUT/PATCH/DELETE，以及 `/references` 查询。它们不再作为支持接口或后续计划；后端测试确认这些路由不在活动路由/OpenAPI 中。

新建和 PATCH 作品不再处理模板绑定、`type_revision` 或 `custom_fields`，前端不再提交这些字段。遗留表/列仅用于旧备份兼容，不提供新的模板管理能力，不做破坏性迁移。见 DATABASE_SCHEMA.md。

## 项目备份

| 方法与路径 | 行为 |
| --- | --- |
| GET `/api/novels/{novel_id}/backup?format=json` 或 `format=zip` | 当前 v27 JSON 或安全 ZIP attachment，最大 10 MiB；ZIP 含 project.json、章节 Markdown、SHA-256 manifest |
| POST /api/backups/preview | 校验 JSON/ZIP/Markdown/TXT 并返回作品/章节/章节归档/版本/设定/地图（含地图历史与规则正文证据）/故事事件/时间线/剧情节点/连线/笔记数量与同名冲突预览；含整书蓝图（blueprints）、决策、决策关联、实验分支、分支修订、分卷、研究资料、引文及剧情节点/连线历史数量，不写入数据 |
| POST /api/backups/restore | JSON/ZIP/Markdown/TXT raw body，最大 10 MiB；成功 201 恢复为新副本，不覆盖已有作品；验证失败 422，超限 413 |

JSON 格式当前为 `novelos-project-backup` v27，包含 `plot_node_versions`、`plot_edge_versions`，保留已删除节点/连线的身份与快照；兼容 v1–v26，旧包缺少历史字段时按空列表处理，不补造历史。历史项含 `id`、`node_id` 或 `edge_id`、`novel_id`、`revision`、`snapshot_json`、`source`、`created_at`。导入验证快照身份/归属/revision 与外层一致、修订号唯一、位置有效、连线端点可由活动或历史节点解释、已知关联类型匹配；活动记录的历史 revision 必须小于当前 revision。验证失败返回 422；历史迁移未就绪时恢复返回 503。导出同样校验完整性，损坏或错误跨作品关联返回 409。

恢复始终创建新作品，重映射剧情线、活动及已删除节点/连线、历史项和快照内 ID、节点跨域目标、多线归属，以及活动/历史条件树中 `reference.target_id` 的 `equals` 字符串值；不对自由文本进行 ID 替换。历史目标已删除时生成副本独立的归档引用，不创建目标对象、不复用源作品 ID，后续历史恢复仍需目标存在且归属正确。章节归档仍包含正文、快照、版本和引用；章节恢复尽可能重建有效关联，缺失或冲突以 `restoration_warnings` 返回。作品包排除 API key/settings、author profile、Agent 档案、团队、提案原件、工作流、蓝图分工、分析报告、全局笔记、runs/tasks 及尚未实现的未来领域/媒体附件。

### 整书蓝图（v27 起）

v27 必须有 `blueprints` 数组；旧包不可声明非空蓝图。每条保留 id、novel_id、revision、name、idea、synopsis、world、characters、requirements、六阶段 modules（content、decision、stale）、published（可空，含 revision、created_at、已发布模块）以及 created_at 和 updated_at。正式快照可早于草稿；同版本时须匹配已接受的草稿和更新时间。跨书、重复 ID、非法状态、夹带凭证或执行字段时拒绝导入。副本分配新 ID，六阶段 profiles 均为空串，run 为 null。

### 剧情节点备注（v26 起）

节点及剧情图读取返回 `author_notes`、`agent_notes`、`plot_logic`、`creative_intent`。每项为最多 4,000 个 Unicode 码点的字符串，保留空白，拒绝 NUL。创建省略时为空串，更新省略时保留原值，显式传空串清空。历史摘要不含备注，恢复会恢复四项。

v26 起作品包的活动节点要求四项齐全；历史快照允许四项均缺的旧记录，不允许部分缺失。旧包不能携带非空备注。模型取材和单独下载的剧情图 JSON/SVG 不含备注。

### 剧情等级（v25 起）

v25 起必须提供 `plot_levels`，未配置时为 null，否则为 `{novel_id,revision,levels,updated_at}`，要求本书归属、正修订号与五项有效配置。预览计数为 0 或 5。恢复时替换作品 ID，独立保留顺序、名称、样式与修订号。v1–v24 不得携带非空配置。

### 创作决策（v24 起）

- JSON 和 ZIP 内的 project.json 必须包含 decision_records 和 decision_links，预览提供同名计数。v1–v23 可省略或使用空数组，不允许非空降版。正文格式不携带决策。
- 包含原稿、建议、原因、作者决定、原始及当前状态、双向替代关系、证据摘录和关联。拒绝跨书、重复关联、来源矛盾、修订不符、断链与循环。原提案、任务及无法恢复的目标仅保留按类型隔离的归档引用。
- 新副本为记录、历史身份与证据来源分配新 ID。写入、检索索引更新与恢复审计同事务，不创建任务或重新审批。

### 实验分支（v23 起）

- JSON 和 ZIP 内的 project.json 必须包含 `story_branches` 与 `story_branch_versions` 两个数组，无分支时传空数组。预览返回同名计数。v1–v22 可省略或传空数组，不能降版携带非空分支。
- 分支保存名称、来源分支与源修订、条目数、内部连线及当前修订。修订按分支从 1 连续编号，保留动作、时间、变更目标、基线和实验稿。拒绝缺失、重复、跨作品、复制来源成环或与来源版本不一致的数据。
- 恢复仅在新副本重建分支与修订；丢失的目标保留独立身份，绝不按同名对象猜测关联。ZIP 内章节 Markdown 只包含正式稿。

## 章节删除与归档

| 方法与路径 | 行为 |
| --- | --- |
| GET `/api/chapters/{chapter_id}/deletion-impact` | 只读返回章节 revision、作品 `structure_revision`、引用类型/数量/最多 50 个关联 ID、汇总及 `impact_token`。损坏的关联 JSON 返回 409。 |
| DELETE `/api/chapters/{chapter_id}?revision=N&structure_revision=N&confirmed=true&policy=unlink_archive&impact_token=...` | 仅在章节、目录与影响摘要仍匹配时删除；归档正文、快照、完整版本历史和引用证据，再解除活动引用。遗漏确认返回 428，revision 或影响已变化返回 409。 |
| GET `/api/novels/{novel_id}/chapter-archives`；GET `/api/chapter-archives/{archive_id}` | 列出归档或读取归档详情；详情提供引用检查和 `restorable` 状态。 |
| POST `/api/chapter-archives/{archive_id}/restore?confirmed=true&structure_revision=N` | 将章节作为新章节放回作品并尽可能恢复仍有效的引用；目录 revision 冲突返回 409，恢复结果包含 `restoration_warnings`。 |

删除影响预览涵盖故事事件、剧情节点、世界规则证据、人物认知/出场/状态、伏笔、世界设定、人物状态建议、地图绑定和 Agent 执行上下文。归档保留历史证据；无法安全恢复的目标会明确提示，不会把关联指向其他作品。

## 故事事件与多时间线

| 方法与路径 | 行为 |
| --- | --- |
| GET/POST `/api/novels/{novel_id}/story-events` | 列出/创建作品事件；事件含标题、说明、`world_time`、`narrative_time`、`author_time`、`narrative_mode`、`world_time_order`、`narrative_order` 及可选实体/章节引用。 |
| GET/PUT/DELETE `/api/story-events/{event_id}` | 读取、revision 保护更新或删除事件；PUT 提交 revision，DELETE 使用 `?revision=`。 |
| GET `/api/novels/{novel_id}/timeline-conflicts` | 只读分析时间线成员顺序与事件世界时间顺序、章节目录/叙事顺序与事件叙事顺序、重复秩序值及缺失结构化时间字段；返回冲突类别、严重程度、涉及对象、当前值和建议字段。接口不自动修改、猜测或重排数据。 |
| GET/POST `/api/novels/{novel_id}/timelines` | 列出/创建作品时间线；类型为 `global`、`character`、`location`、`plotline`、`event`、`parallel`。全局/平行线的 `scope_id` 必须为空；人物、地点和事件须传同作品目标 ID；新建剧情线范围绑定 `/plot-lines` 返回的剧情线 ID，并校验作品归属。历史备份中剧情线类型误用设定实体 ID 的记录仍可导入和编辑。 |
| GET/PUT/DELETE `/api/timelines/{timeline_id}` | 读取、revision 保护更新或删除时间线；DELETE 使用 `?revision=`。 |
| PUT `/api/timelines/{timeline_id}/events` | 以 `revision` 和有序 `event_ids` 整体替换该线的事件顺序；同一事件可加入多条时间线。 |

事件字段长度上限、目标类型、作品归属和重复引用由请求校验及 repository 检查。事件/时间线更新和顺序替换使用 revision 冲突保护，写入有限审计。人物、地点、剧情线和事件范围会校验同作品目标及适用类型；有时间线范围引用的剧情线不可删除，须先解除或删除时间线。历史旧设定范围删除仍受保护。实体删除入口保护已知事件引用和时间线范围，事件/时间线/伏笔删除会清理剧情节点关联。章节删除采用影响预览、并发摘要确认、解除关联并归档；恢复时重新校验有效目标。实体/章节引用目标与时间线 `scope_id` 仍主要由业务校验，未全部建立数据库外键。时间冲突报告只读，不自动重排内容；完整人物/地点时间约束和 Phase 5 验收仍未完成。

事件实体引用中精确使用「出生人物」「死亡人物」「参与人物」且目标为同书「角色」时，报告按 world_time_order 检查死亡早于出生、出生前或死亡后参与。多出生/死亡记录仅提醒该边界不唯一；缺排序、同序生命或参与边界需作者核对。自由时间文字、人物档案生日、通用关联与 planned 出场不作为确定依据，闪回也按世界时间核对。新增 code 为 character_death_before_birth、character_event_before_birth/after_death（error），ambiguous_character_birth/death、character_life_time_missing、character_life_same_order、character_life_boundary_order、character_participation_time_missing（warning）。附同书 event_ids、chapter_ids、timeline_ids，证据只用标题和排序，不复制私有引用证据。结果按严重度稳定排序，最多 2500 项，溢出 truncated=true，summary 只计返回项。新增精确关系「移动人物」「出发地点」「到达地点」「发生地点」；移动人物也视为参与角色。movement_actor_missing、movement_origin_missing/ambiguous、movement_destination_missing/ambiguous、movement_time_missing、character_movement_same_order、character_movement_gap、character_location_same_order、character_event_locations_ambiguous 均为 warning。缺排序或缺/多端点不会被任选边界或当作零；存在不确定移动时，不推断该人物链条断点。同序多移动要求人工明确先后，断点只提示漏记、地点层级或分支，不判定无法到达；单事件多地点不分配给所有人物。自由时间文字、叙事顺序、档案当前位置、距离和速度不参与推算。完整时空推理与阶段验收仍未完成。

## 剧情图（v1.4.20 发布准备）

| 方法与路径 | 行为 |
| --- | --- |
| GET `/api/novels/{novel_id}/plot-graph` | 返回作品剧情图及节点、连线；连线记录同时返回 `source_title` 与 `target_title`。 |
| GET `/api/novels/{novel_id}/plot-graph/deleted-history` | 返回本作品当前仍已删除的节点/连线最新删除快照摘要，包含 `kind`、原记录 `id`、`version_id`、`revision`、`source=delete` 和时间；已恢复的活动记录不列出。 |
| GET/POST `/api/novels/{novel_id}/plot-lines` | 列出/创建作品剧情线；字段为 `name`、`kind`、`description`、`color`、`position`，创建返回 201。 |
| PUT/DELETE `/api/plot-lines/{plot_line_id}` | revision 保护更新或删除剧情线；DELETE 使用 `?revision=`。删除会解除节点归属并递增受影响节点 revision。 |
| PUT `/api/plot-nodes/{node_id}/plot-lines` | 以节点 `revision` 和 `plot_line_ids` 整体替换多线归属；拒绝重复或跨作品剧情线，冲突返回 409。 |
| PUT `/api/novels/{novel_id}/plot-graph/layout` | 提交 `algorithm: layered` 与完整 `node_revisions`，整批保存分层自动布局；清单或 revision 变化返回 409。 |
| PUT `/api/novels/{novel_id}/plot-graph/positions` | 提交完整 `node_revisions` 与 `positions: {nodeId: {x, y}}`；两表键集合须一致（否则 422），且须匹配当前作品全部节点和版本（否则 409）。仅改变位置，不修改节点内容或连线；只有位置变化的节点增加 revision，写入与审计原子提交。 |
| GET `/api/novels/{novel_id}/plot-graph/analysis` | 分析起点、终点、从起点不可达节点、循环节点，以及缺少条件文本的条件连线；返回 `invalid_condition_edge_ids` 保留未来坏数据诊断字段。 |
| GET `/api/novels/{novel_id}/plot-graph/consistency` | 只读检查节点关联目标、连线端点与条件、故事事件引用、时间线范围/成员和伏笔章节/关联目标；返回按 error、warning、info 分类的问题摘要与明细。 |
| GET `/api/novels/{novel_id}/plot-graph/evaluation` | 只读执行已保存的声明式条件；`node.*` 读取连线起点，`reference.*` 读取起点节点关联，`story_event.*` 读取起点节点关联事件的时间字段，返回每条连线的 `satisfied` 与原因。文本条件返回未自动执行状态。 |
| GET/POST `/api/novels/{novel_id}/plot-nodes` | 列出/创建节点；字段为 `title`、`summary`、`kind`、`level`、`position: {x, y}`、`status`、`references` 和四项可选备注，创建返回 201。 |
| POST `/api/novels/{novel_id}/plot-nodes/{node_id}/duplicate` | 只接受 `{revision}`。同书复制源节点已保存字段、四项备注、引用及剧情线归属；生成不重名的副本标题与错开的位置，返回新节点（201、revision 1）。不复制历史和连线。跨作品或不存在返回 404，版本过期返回 409。 |
| GET/PUT/DELETE `/api/plot-nodes/{node_id}` | 读取/更新/删除节点；PUT 需提交当前 `revision` 和完整 `references`，DELETE 通过 `?revision=` 提交。删除节点会级联移除相连边和节点关联。 |
| GET `/api/plot-nodes/{node_id}/history` | 按 revision 倒序返回节点历史摘要，包含历史 ID、作品/节点 ID、revision、归档操作 source、标题/摘要/类型/等级/状态及归档时间；已删除节点的历史仍可查询。 |
| POST `/api/plot-nodes/{node_id}/history/{version_id}/restore` | 恢复现有节点请求体须含当前 `expected_revision`；恢复已删除节点提交 `{}`。重新校验跨域关联和剧情线，成功返回新的节点记录，不自动恢复相连连线。 |
| GET/POST `/api/novels/{novel_id}/plot-edges` | 列出/创建连线；字段为 `source`、`target`、`kind`、`condition` 和可选 `condition_expression`，创建返回 201。 |
| GET/PUT/DELETE `/api/plot-edges/{edge_id}` | 读取/更新/删除连线；PUT 需提交当前 `revision`，DELETE 通过 `?revision=` 提交。工作台支持嵌套声明式条件树的编辑。 |
| GET `/api/plot-edges/{edge_id}/history` | 按 revision 倒序返回连线历史摘要，含历史/作品/连线 ID、revision、归档操作 source、`source_node`、`target_node`、类型、条件文本及归档时间；端点字段与归档 source 区分。 |
| POST `/api/plot-edges/{edge_id}/history/{version_id}/restore` | 恢复现有连线请求体须含当前 `expected_revision`；恢复已删除连线提交 `{}`。恢复前校验同作品端点、自环及声明式条件；端点已删除时须先恢复节点。 |

节点类型为 `开端`、`转折`、`冲突`、`揭示`、`高潮`、`伏笔`、`回收`、`结局`、`线索`、`自定义`；等级为 S/A/B/C/D；状态为 `草稿`、`计划中`、`进行中`、`已完成`、`搁置`。连线类型为 `普通`、`条件`、`互斥`、`平行`、`自定义`。剧情线类型为 `主线`、`人物线`、`感情线`、`阵营线`、`悬疑线`、`支线`、`隐藏线`、`自定义`；名称在作品内唯一，节点可属于零条或多条剧情线。节点多线归属以 `revision` 乐观锁整体替换，归属目标必须属于当前作品；删除剧情线会清理归属并推进所关联节点 revision。节点 `references` 的目标类型为 `entity`、`chapter`、`story_event`、`timeline`、`foreshadowing`，每个节点不能重复关联同一目标，目标必须属于当前作品，关系和证据随节点保存。更新使用 revision 乐观锁；跨作品/不存在端点与自环会拒绝，节点和连线均校验作品归属。`condition_expression` 是可选声明式树：叶子为 `equals`、`contains`、`exists`，字段只能是 `node.status`、`node.kind`、`node.level`、`reference.exists`、`reference.target_type`、`reference.target_id`、`story_event.world_time`、`story_event.narrative_time`；组合节点为 `all`、`any`、`not`，最多 20 个子条件。工作台支持剧情线筛选与节点多线归属、条件树新增/嵌套/移除和已有连线编辑，并在侧栏按时间线事件数量、伏笔回收状态和节点关系展示可点击联动视图。服务端保存白名单条件，并通过只读评估接口执行；文本条件不自动执行。一致性报告和可视化联动只读，不修改作品数据。自动布局、会话内位置撤销/重做（最多 50 步）与持久化节点/连线版本恢复并存；输入框保留原生撤销，重新加载、冲突或节点/连线变更后清空会话位置历史。对象版本恢复不等于全图操作级撤销栈。作品备份当前 v21，包含图数据、剧情线、多线归属、节点关联、条件表达式及节点/连线历史（含已删除记录）。

### 剧情历史恢复契约

`0025_plot_graph_history` 只建立空的节点/连线历史表，不回填迁移前状态。修改节点、连线、节点多线归属、删除剧情线导致的节点归属变化，以及自动布局/批量位置修改前，保存被替换状态；删除节点前同时归档节点和相连连线。历史 `source` 仅为 `update`、`delete`、`restore`，表示导致归档的操作，不表示快照最初的创建来源。历史列表返回摘要而非完整 `snapshot_json`，目前没有独立的完整快照详情端点。

恢复现有对象须提交 `{"expected_revision": N}`，缺少当前 revision 返回 422，过期返回 409；恢复已删除对象提交 `{}`，携带非空 `expected_revision` 返回 409。目标历史不存在或不属于该对象返回 404。恢复前重新校验同作品关联、节点剧情线及连线端点；失效/跨作品目标、无效端点或自环返回 422，历史剧情线已不存在返回 409。

现有对象恢复会先归档当前状态，再写入当前 revision 加一；已删除对象恢复使用该对象全部历史中的最大 revision 加一，而非所选旧版本加一。`deleted-history` 只列每个已删除对象最新的删除记录，恢复后不再将该活动对象列为已删除。节点恢复不会自动恢复相连连线；先恢复两端节点，再单独恢复连线。快照、当前数据和有限审计在同一 UnitOfWork 事务提交，校验或审计失败回滚，不留下部分恢复。

## 伏笔

| 方法与路径 | 行为 |
| --- | --- |
| GET/POST `/api/novels/{novel_id}/foreshadowing` | 列出/创建作品伏笔；字段包括标题、描述、埋设章节/段落、表层含义、真实含义、计划/实际回收章节、状态、重要度、备注和关联目标。 |
| PUT/DELETE `/api/foreshadowing/{item_id}` | revision 保护更新或删除；DELETE 使用 `?revision=`。 |

关联目标类型为 `entity`、`story_event`、`timeline`，均校验属于同一作品；状态为 `open`、`partial`、`resolved` 或 `abandoned`。读取会根据计划回收章节与最近完成章节返回 `is_overdue` 及原因。正式状态只能由作者通过工作台保存，当前没有 Agent 自动确认回收。

## Markdown 内容契约

章节、笔记/设定和 Agent 输出继续传递及保存 Markdown 源文本；共享 `react-markdown` + `remark-gfm` 渲染在前端阅读/预览层进行，基础格式工具栏编辑源文本。不将渲染 HTML 回存，不执行原始 HTML，并过滤危险链接协议。章节阅读、编辑器分栏、笔记/设定阅读和 Agent 输出均须验证，渲染安全不代表 Agent 工具授权已经实现。

## 有限审计查询

GET /api/audit-events?novel_id=...&limit=50&before=...&before_id=...。limit 为 1–200；同时间戳按 ID 续页，before_id 必须同时提供 before。指定作品时仅返回归属可验证的操作摘要；旧接口仍可按时间查询，details 仅包含许可元数据。操作记录页支持导出已显示的摘要；不含完整 actor 身份、防篡改和全量覆盖。

## 既有端点

| 方法/路径 | 用途 |
| --- | --- |
| GET /api/health | 状态及实际运行版本 |
| GET /api/bootstrap?utc_offset=… | 工作台初始化数据 |
| GET/PUT /api/profile | 作者资料；PUT revision 冲突保护 |
| POST /api/novels | 创建作品，支持 genre；v1.3.0 移除模板绑定与字段处理 |
| GET/PATCH /api/novels/{id} | 作品读取/更新；PATCH 支持 genre 修改已有作品题材，不再处理模板字段，不自动重写旧题材 |
| POST /api/novels/{id}/chapters；PATCH /api/chapters/{id} | 章节创建/乐观 revision 保存并追加完整版本 |
| PUT /api/novels/{id}/chapters/order；GET /api/novels/{id}/search?q=… | revision 保护章节排序；作品内章节全文搜索 |
| GET /api/chapters/{id}/history；PUT /api/chapters/{id}/versions/{version_id}/mark；POST /api/chapters/{id}/versions/{version_id}/restore | 完整章节版本记录、标记及以新 revision 恢复 |
| GET /api/novels/{id}/context-options | 仅作品目录与事件排序值范围，不提供正文 |
| POST /api/novels/{id}/context-preview | 根据选择返回上下文来源、token/字符估算、排除项及容量校验 |
| POST /api/chapters/{id}/assist | 对选中文字生成 AI 编辑建议；校验章节 revision 和作品内引用。可附带 `images`（默认空列表），最多 3 项 PNG/JPEG/WebP `data_url`，单张不超过 2 MiB、合计不超过 6 MiB、像素上限 2000 万；应用校验真实格式后仅在当前请求中传给已配置模型，不落库、不回显。模型或格式拒绝图片时返回清晰错误。`action=world` 必须选择至少一条本作品世界规则；当前未过期的作者正文依据最多带入 4 条/规则、每条截取 800 字符；过期依据不加入模型上下文。模型仍仅返回作者审阅的 `analysis` 与 `suggestion`，不会直接修改章节 |
| POST /api/notes；PUT/DELETE /api/notes/{id} | 笔记 CRUD |
| POST /api/novels/{id}/entities；PUT/DELETE /api/entities/{id} | 作品内角色/地点/世界设定 CRUD；设定字段包括状态、标签、适用范围、关联、备注与结构化规则。更新可传 `revision` 做并发冲突保护 |
| GET /api/entities/{id}/versions | 返回该设定最近 50 个先前版本及其快照 |
| POST /api/entities/{id}/versions/{version_id}/restore | 接收当前 `revision`，恢复指定快照并创建新版本 |
| GET /api/entities/{id}/rule-evidence | 列出世界规则正文证据、原文位置、规则快照及依据的 revision；规则或章节 revision 不匹配时返回 `is_stale=true` 和原因 |
| POST /api/entities/{id}/rule-evidence | 创建正文证据。请求含 `chapter_id`、`rule_revision`、`chapter_revision`、连续原文 `excerpt`、`evidence_type`（`supports`/`contradicts`/`exception`）、可选 `quote_start` 与备注。两种 revision 必须为当前值；提供偏移时要求该位置原文完全匹配，省略时定位首次匹配。跨作品章节或不匹配原文返回 422，版本过期返回 409 |
| DELETE /api/entities/{id}/rule-evidence/{evidence_id} | 删除该规则下的证据并记录有限审计；证据或归属不匹配返回 404 |
| GET /api/novels/{novel_id}/maps；POST /api/novels/{novel_id}/maps | 列出/创建本作品地图；创建时校验结构与地图对象引用的实体、章节均属于该作品 |
| GET/PUT/DELETE /api/maps/{map_id} | 读取/更新/删除地图；更新、删除要求匹配 `revision`，冲突返回 409；名称在作品内唯一 |
| GET /api/maps/{map_id}/versions?limit=20&before_revision=N | 按 revision 倒序列出地图历史；`limit` 默认为 20、范围 1–100，`before_revision` 返回更早 revision；当前地图版本不出现在列表中 |
| GET /api/maps/{map_id}/versions/{version_id} | 读取该地图的指定历史版本及完整文档；地图或版本不存在、或版本不属于该地图时返回 404 |
| POST /api/maps/{map_id}/versions/{version_id}/restore `{"revision": N}` | 以当前 revision 做并发保护；归档被替换的当前状态并恢复目标为新 revision，审计和状态修改在同一事务中；revision 过期返回 409，恢复文档绑定目标缺失或跨作品返回 422 |
| GET /api/maps/{map_id}/svg | 将地图安全导出为 SVG 附件 |
| GET /api/entities/{id}/impact | 只读返回 `entry`、`references`、`map_references`、`count`、`candidate_count`、`mutates_data`；每条普通引用与地图引用均包含 `source_type`、`source_id`、`source_field`、`source_revision`，人物动态状态/认知/出场/关系及规则证据另含紧凑 `source_details`。章节正文中的精确实体名称命中按章节返回首次命中上下文、`mention_count` 和 `source_type=chapter_text`，并计入 `candidate_count`；该类候选须人工核验。地图引用同时含 `map_id`、`map_name`、`object_id`、`object_name`、`relation`、`evidence`。`count` 包含普通引用和地图引用，分析不修改数据 |
| GET /api/characters/{id}/workspace；GET/PUT /api/characters/{id}/state | 读取人物工作区/状态；状态更新使用 revision 并记录历史 |
| POST /api/characters/{id}/state-suggestions/{suggestion_id}/accept、/dismiss | 采纳或忽略结构化 Agent 状态建议；过期 revision 不可直接采纳 |
| GET/POST /api/characters/{id}/knowledge、/appearances；GET/POST /api/novels/{id}/character-relationships；PUT/DELETE 对应记录路径 | 人物认知、出场、关系 CRUD；提供 revision 保护和历史记录/恢复端点 |
| PUT /api/settings；POST /api/settings/test | 模型设置及连通性测试；设置包括 `base_url`、`model`、`api_format`、`streaming`、`daily_goal`，API Key 单独保存 |
| POST /api/runs；GET /api/runs/{id}；POST /api/runs/{id}/cancel、/apply、/resume | 创建、查询、取消、采用角色任务；不含图片和任务记忆的合格中断 run 可由作者显式确认后续跑为独立 run，旧记录默认不可恢复。请求 `agent_profile_ids` 是固定角色名到已启用档案 ID 的映射；可选 `images` 最多 3 项，每项为 PNG/JPEG/WebP 的 `data_url`，单张 2 MiB、总量 6 MiB，且需配置模型 API。图片只随本次模型调用传递，不落库、不回显且不进入备份。返回任务只含档案 ID/name/role/revision，完整 prompt/model 参数仅保存在任务快照并供服务执行；团队传 team_id，不传 roles 和 agent_profile_ids；仅团队可传严格布尔 team_parallel，默认 false、开启后最多 4 项并发。
| GET /api/novels/{id}/proposal-sources；GET /api/novels/{id}/proposals；POST /api/novels/{id}/chapters/{chapter_id}/proposals；GET /api/proposals/{id} | 列出当前作品可作为提案来源的已完成模型 `writer` 任务；创建/读取逐项章节提案。创建校验任务、证据和目标章节归属及 `target_revision`，保留原正文快照与建议正文。
| GET /api/novels/{id}/proposal-inbox；GET /api/novels/{id}/proposals/{proposal_id} | 收件箱按 status、offset、limit（1–100）读取摘要和计数；详情带正文、当前稿和最新复核状态。 |
| POST /api/proposals/{id}/reanalyses；POST /api/proposals/{id}/reanalyses/{run_id}/replacement | 提交 novel_id、target_revision，启动时可附 reason；来源 writer 重新分析返回 202，可按运行 ID 取消、显式恢复中断任务。仅最新完成结果且章节版本一致可创建替代提案（201），原提案转为 superseded，正文不变。 |
| POST /api/proposals/{id}/decision | 逐项提交 `approve`、`revise` 或 `partial`；必须提交当前 `target_revision`，修改后批准/部分接受必须提交非空最终正文。成功沿用章节版本服务生成新 revision，并记录 Proposal 与章节审计。
| POST /api/proposals/{id}/actions | 逐项提交 `reject`、`reanalyse`、`cancel` 或 `supersede`；拒绝/取消/取代必须填写原因。`reanalyse` 只记录请求次数与说明，当前不自动启动 Agent。
| GET /api/novels/{id}/export | Markdown 正文导出，不是备份 |

## Agent Studio 档案与团队配置（v1.5.7）

| 方法与路径 | 行为 |
| --- | --- |
| GET `/api/agent-studio/agents?novel_id=...` | 按作品列出该作品档案和全局档案；省略参数时列出所有档案。 |
| POST `/api/agent-studio/agents` | 创建档案并返回 201；要求 `name`、`role`、`system_prompt`，可选 `novel_id`（省略/null 为全局共享）、`description`、`model`、`provider_id`、受限 `model_params`、`failure_policy` 和 `enabled`。 |
| GET `/api/agent-studio/agents/{profile_id}?novel_id=...` | 读取全局档案或该作品档案；指定其他作品时返回 404。 |
| PUT `/api/agent-studio/agents/{profile_id}?novel_id=...` | 替换档案字段并提交当前 `revision`；作品范围不可变，成功递增 revision，过期 revision 返回 409。 |
| DELETE `/api/agent-studio/agents/{profile_id}?revision=N&novel_id=...` | 仅按当前 revision 删除；指定其他作品时返回 404，过期 revision 返回 409。 |

`model_params` 仅接受 `temperature` 0–2、`top_p` 0–1、`max_output_tokens` 1–64000 和列举的 `reasoning_effort`；Responses 将推理强度发为 `reasoning.effort`，Chat Completions 发为 `reasoning_effort`。未知字段（包括 `api_key`）拒绝；数据库审计只记录作品 ID、角色与 revision，不记录系统指令。创建 run 前，`agent_profile_ids` 仅可指向本次 `roles` 中的角色，所选档案必须存在、已启用且为全局共享或属于当前作品；档案名、固定角色及 revision 随任务返回，完整快照仅供内部执行读取。作品范围在创建后不可变；删作品会级联删除其档案。只读 context capability 随任务快照冻结，并在 runtime 与作者本次选择的上下文求交集；带图请求须由同一角色同时具备有效模型密钥和 `read_images` 权限，否则事务回滚并返回 403。当前仍无身份认证、成员 ACL 或通用逐工具授权；Provider 密钥引用现已支持，但作品范围校验不构成用户级授权。失败策略 `stop` 终止后续任务，`retry` 最多执行三次，`continue` 记录失败并继续；至少一个任务产出内容后 run 才能完成。

## Agent 团队配置（v1.5.7）

| 方法与路径 | 行为 |
| --- | --- |
| GET /api/agent-studio/teams?novel_id=... | 必须提供作品 ID，只返回该作品的团队。 |
| POST /api/agent-studio/teams | 创建作品级团队；请求包括作品 ID、名称、说明、可选负责人及至少一名成员。 |
| GET /api/agent-studio/teams/{team_id}?novel_id=... | 按作品读取团队；跨作品或不存在时返回 404。 |
| PUT /api/agent-studio/teams/{team_id}?novel_id=... | 提交完整团队配置与当前 revision；作品归属不可变，成功递增 revision，过期 revision 返回 409。 |
| DELETE /api/agent-studio/teams/{team_id}?novel_id=...&revision=N | 仅按当前 revision 删除；过期 revision 返回 409。 |

每名成员可设置职责和 depends_on Agent ID 列表；团队最多 64 名唯一成员。成员必须为全局档案或属于该作品；负责人必须是团队成员，依赖只能指向其他团队成员且不能形成环。运行冻结成员快照，依赖失败按策略跳过分支或停止；不含成员身份/ACL 或作品包备份。

## 命名模型 Provider

| 方法与路径 | 行为 |
| --- | --- |
| GET `/api/agent-studio/providers` | 列出 Provider 基础配置和 `has_api_key` 布尔状态，不返回密钥。 |
| POST `/api/agent-studio/providers` | 创建 Provider：`name`、`base_url`、`model`、`api_format`（`responses` / `chat_completions`）和 `streaming`。Base URL 仅接受无凭据、查询和片段的 HTTP(S) URL。 |
| GET `/api/agent-studio/providers/{provider_id}` | 读取单项基础配置和密钥是否存在。 |
| PUT `/api/agent-studio/providers/{provider_id}` | 按 `revision` 乐观锁替换基础配置。 |
| PUT `/api/agent-studio/providers/{provider_id}/secret` | 写入 `api_key`；响应仅返回 `has_api_key`，不会回显密钥。 |
| DELETE `/api/agent-studio/providers/{provider_id}/secret` | 清除本机密钥引用对应的密钥。 |
| POST `/api/agent-studio/providers/{provider_id}/test` | 使用已保存配置发送连接测试请求；不把密钥或上游异常正文返回客户端。 |
| DELETE `/api/agent-studio/providers/{provider_id}?revision=N` | 按 revision 删除未被 Agent 档案引用的 Provider；正在使用时返回 409。 |

Provider 密钥保存于仓库根 `.env.local` 的派生环境变量名下，文件权限限制为 0600；任务快照保存 Provider ID/revision、地址、模型、协议、流式开关和密钥引用，不保存明文密钥。密钥引用不是静态加密，适用于受信任的本机 loopback 部署。

## 中断协作续跑

| 方法与路径 | 行为 |
| --- | --- |
| POST `/api/runs/{run_id}/resume` | 请求体为 `{ "novel_id": "…", "confirm_retry": true }`；仅恢复同作品中符合条件的中断 run，成功返回 202 和新 run。 |

协作详情通过 `can_resume`、`images_requested`、`resumed_from_id` 和 `resumed_as_id` 暴露恢复状态。续跑保留原 run 不变，复制其任务快照、冻结上下文与模型非敏感参数；已完成任务输出沿用，只有 interrupted 任务重新排队，原失败策略为 `continue` 的失败任务保留为失败而不重试。作品更新锁及 `resumed_from_id` 唯一约束阻止并发重复续跑；已有 queued/running run、作品/档案/Provider revision 变化、缺少剩余任务密钥或不安全任务状态返回 409，并回滚新 run 与审计。不存在或不属于作品的 run 返回 404。

迁移前记录默认不可续跑；含图片或任务记忆的 run 不可续跑，因为图片、临时笔记或长期偏好的本轮授权只存在于运行时内存中。续跑不保存密钥，执行时从当前本机密钥存储读取；当前编辑器输入不加入恢复请求。UI 需提示原请求可能已由上游计费、重试可能再次计费，并要求作者确认。

v1.4.19 已支持部分成功成果采用：只保存已完成且非空的任务输出，失败/跳过任务不混入笔记或章节草稿；没有成功产物时拒绝采用。v1.5.13 增加逐项 Proposal 审批基础；v1.5.14 接入真实复核与可选团队并行；v1.5.15 接入作品级持久化 DAG、条件/并行/审批节点、运行日志、暂停/恢复/取消、重试和重启中断恢复。

## 地图编辑与 SVG 导入边界

地图前端已交付对象绘制/编辑、图层、缩放/平移、会话内撤销重做、底图导入和 SVG 导出。受限可编辑 SVG 导入支持 `polygon`、`polyline`、`path`、无圆角 `rect`、`line`、圆、20px 起点对齐文字及 `translate` 平移分组；支持十六进制颜色、black、white、none，以及一张位于图形前的内嵌 PNG/JPEG/WEBP 底图。不支持渐变、蒙版、旋转、缩放、样式表、脚本、外链或其他复杂样式，不承诺任意 SVG 保真导入；不支持的内容拒绝导入并保留当前地图。文件上限 2 MiB、5000 元素、32 层嵌套；viewBox 从 0 0 开始，画布宽高为 100–10000 整数。导入在前端转换为可编辑地图对象，替换操作经确认且可撤销；保存沿用地图 JSON 文档、revision 和作品归属校验，后端严格校验路径语法与边界，不新增 SVG 上传 API。服务端历史记录在每次 update/restore 前保存被替换的当前状态，不回填迁移前无法证实的历史，也不把当前版本列为历史；`source` 表示归档操作（`update` 或 `restore`），`restored_from_revision` 表示恢复目标 revision。列表支持按 revision 分页，恢复通过当前 revision 冲突保护并产生新 revision。

## 人物档案

人物档案使用既有实体创建/更新和历史 API，kind 必须为“角色”。可空对象 character_profile（身份、弧光、目标、冲突、声音、已知/未知）、jung（八功能强度 0–100 或 null、证据、偏好、备注）、bazi（日期、时间、历法、时区、四柱、五行、备注）和 ocean（五维创作观察及备注）分别持久化。每个 OCEAN 维度含 0–100 整数或 null 的 score、description、behavior、evidence、可空 chapter_id；关联章节须属于当前作品，且填写章节前必须有证据文本。省略对象的更新保留已存值，改为其他分类时清除人物专属字段。旧实体返回 null，前端显示未填写状态。公历日期及 HH:MM 时间格式须有效；农历记录不自动换算。更新可传 revision，冲突返回 409；历史恢复写入新 revision。人物页可通过同一更新 API 仅恢复 OCEAN 对象。

## 模型设置

`PUT /api/settings` 接受 `api_format`=`responses` 或 `chat_completions`，以及布尔 `streaming`。Responses 格式请求 `/responses` 并读取 `output_text` 或消息输出；Chat Completions 格式请求 `/chat/completions` 并读取首个 choice。两种格式都支持 SSE 流式与 JSON 非流式响应。省略新字段时分别默认为 `responses` 和 `true`。

连接测试和 Agent 生成共用当前保存的 Provider 设置。`OPENAI_API_KEY`、`OPENAI_BASE_URL`、`OPENAI_MODEL`、`OPENAI_API_FORMAT` 环境变量可覆盖工作区默认配置；命名 Provider 的密钥使用各自的 `NOVELOS_PROVIDER_KEY_<digest>` 环境变量名和本机 `.env.local` 项。未通过 API 返回密钥；默认配置的旧 SQLite 密钥会在初始化时迁移。

FastAPI `/docs` 和 `/openapi.json` 提供当前接口发现。当前已有人物状态/认知/出场/关系及领域历史、地图 CRUD/历史、世界规则正文证据与引用来源追踪、故事事件/多时间线及只读时间冲突报告、伏笔列表/网络/章节时间线、剧情线/节点多线归属、条件只读评估、结构/一致性报告、自动布局/会话位置撤销，以及 Agent 档案/运行快照/部分成功成果采用。v1.4.20 增量为剧情节点/连线持久历史与已删恢复、v21 备份及副本 ID 重映射；本轮集成和测试结果由主代理补充。

上述只读报告、正文候选和规则证据不构成自动语义一致性判定。全图操作级撤销、人物/地点完整时间约束、Agent 伏笔建议、跨域影响图与审批批量修改仍未完成。v1.7.19 已补齐合格新建无图团队 run 的受限独立续跑；Phase 6 身份/所有者边界、通用逐工具授权、长期 worker，以及 Phase 7 跨域审批和完整验收仍待推进。应用版本按 `1.5.20 → 1.6.0` 推进，不与备份格式版本混用。

## v1.3.11 事务与协作状态


资料、设置、初始化读取/统计、审计查询与固定角色协作均由仓储和 UnitOfWork 处理。资料支持并发创建/修改 revision 冲突；设置审计只记录字段名。同作品并发启动和重复采用返回 409；取消后完成/失败结果不再回写。采用认领、新草稿/灵感与审计在同一事务提交，失败可重新采用；超长灵感产物返回 409 并保留原始任务输出。工作进程取消记录 interrupted；不提供 DAG 自动恢复。协作创建、启动、完成、失败、取消、中断与采用写入有限审计，不包含完整提示词、模型输出或密钥。接口路径与前端响应字段保持兼容。
