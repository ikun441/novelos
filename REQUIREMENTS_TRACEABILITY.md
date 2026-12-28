# NovelOS 需求追踪与验收矩阵

## v1.7.12 剧情图视口

- Phase 5 §8.2：scripts/test-plot-graph-viewport.mjs 覆盖倍率限制、无效输入、宽高适应和中心锚点；工作台回归覆盖即时连续点击、视图不写 API 或操作栈、保存禁用、切书复位、空图和缩放后拖动。
- Chromium 隔离生产构建：宽屏适应画布无虚假滚动范围，放大保持可见中心；63% 与 110% 两种倍率下拖动、保存和撤销读回一致，备注保留；切书倍率/滚动归零，空图禁用全部视图控件。390/1440px 无页面横向溢出，控件为 27px，控制台无错误，未调用模型。
- 后端 840 项、2,248 项子测试、前端 297 项、TypeScript、ESLint、独立生产构建及 mypy 141 文件通过；保留一条依赖弃用警告。数据库 0046、作品包 v28 不变。完整图结构撤销、完整 Phase 与真实模型验收仍保留。

## v1.7.11 节点编辑操作撤销

- Phase 5 §8.2：scripts/test-plot-graph-history.mjs 覆盖可写字段快照、四项备注/引用隔离、严格回执、混合逆操作与 50 项上限、刷新图完整性；工作台 hook 回归覆盖混合顺序、最新 revision、双击互斥、已写刷新失败、异常回执保留草稿、409 清历史、卸载/切书竞争、分叉清重做及归属修改清历史。等级回归使用真实下一版回执并验证稳定等级代码。
- Chromium 隔离生产构建：编辑节点及四项备注（含显式清空）、保留引用，自动布局后依次撤销布局/编辑，再重做编辑/布局，全部读回一致。外窗更新分别使布局和节点撤销返回 409，刷新后历史清空；异书/异记录回执保留草稿，延迟保存后切页不回写或通知，返回可读到已提交内容。390/1440px 无页面横向溢出，无模型调用，控制台仅两次预期 409。

- 后端 840 项、2,248 项子测试、前端 291 项、TypeScript、ESLint、独立生产构建及 mypy 141 文件通过；保留一条测试依赖弃用警告。数据库 0046、作品包 v28 不变。当前支持布局和节点编辑，不包含完整图结构操作撤销，完整 Phase 与真实模型验收仍保留。

## v1.7.10 布局并发、回执与切书隔离

- Phase 5 §8.2：scripts/test-plot-layout.mjs 和 scripts/test-plot-node-copy.mjs 覆盖同书/集合/版本/坐标校验、重复点击、自动布局及拖动的撤销重做、冲突刷新互斥与失败禁写、草稿保护、输入区原生快捷键、卸载迟到响应、切书新旧请求竞争及拖动手势清理。
- Chromium 独立生产构建与临时 SQLite：真实布局→撤销→重做、拖动单节点及撤销均持久化，四项备注保留；外窗改稿后撤销返回 409，刷新后旧历史清空。伪造异书布局回执不进入历史或改库；延迟成功后切页不回写或通知，重新进入不继承历史。剧情线草稿/未保存归属阻止布局，390/1440px 无页面横向溢出。无模型调用，控制台仅预期 409。
- 后端 840 项、2,248 项子测试、前端 278 项、TypeScript、ESLint、独立生产构建及 mypy 141 文件通过；保留一条测试依赖弃用警告。数据库 0046、作品包 v28 不变。仅完成布局安全加固，未关闭全图操作撤销或完整 Phase 验收。

## v1.7.9 伏笔直接剧情关联

- Phase 5 §10 / Phase 8 §5.4：backend/test_foreshadow_plot_links.py 覆盖两类目标的 CRUD、同书/错类型/缺失/重复校验、旧 revision、删除保护无半写、显式解除后删除、历史恢复不复活链接、当前名称、蓝图目标改版、报告权限、0045→0046 数据保留和 JSON/ZIP 空库重映射。
- 前端回归覆盖新类型优先级、缺候选类别、同编号跨类型、蓝图字段与总数/长度/重复约束，以及直接/反向节点合并和只关联剧情线不伪造节点。
- Chromium 隔离生产构建：连续保存两个节点和一条剧情线，过滤已选目标，刷新显示新名称；外窗改稿后刷新仍返回 409 并保留草稿；目标删除先返回 409，界面明确解除后两类删除均成功。蓝图预览后目标改版拒绝旧确认，清空勾选后重新确认只新增一次；剧情图联动显示并可定位直接节点。390/1440px 无页面横向溢出，无模型调用。
- 后端 840 项、2,248 项子测试、前端 267 项、TypeScript、ESLint、独立生产构建及 mypy 140 文件通过。保留一条依赖弃用警告。数据库 0046、作品包 v28；完整 Phase 和真实模型验收保留。

## v1.7.8 伏笔编辑并发与草稿保护

- RQ-10：scripts/test-foreshadowing-draft.mjs 覆盖白名单复制、全部可写字段、显示名隔离、回执版本、同类型后续目标、跨类型同编号和百项上限。
- Chromium 独立生产构建：切条目、剧情分区、主菜单、新建、关闭和切书取消确认后草稿保留；外窗更新再刷新后保存返回 409，外窗删除后返回 404，均不误写另一条记录。连续添加三个实体，延迟保存只有一次 PUT，在途禁止切页/新建/刷新且编辑区 inert。伪造异书保存回执保留草稿并报错；390/1440px 无页面横向溢出。本轮无模型调用。
- 后端 831 项、2,239 项子测试、前端 264 项、ESLint、TypeScript、独立生产构建和项目 mypy 140 文件通过。保留一条依赖弃用警告。数据库 0045、作品包 v27 不变，完整 Phase 与真实模型验收不因此关闭。

## v1.7.7 伏笔只读 Agent 审查

- RQ-10 / Phase 6：backend/test_foreshadow_reports.py 覆盖独立默认拒绝、旧档案无隐式权限、章节和同书隔离、最小证据、完成进度、预览冲突、排队/在途撤权、改稿丢弃晚到结果和恶意输出不回收；scripts/test-analysis-reports.mjs 覆盖权限披露与审查重点。
- 独立 Chromium 生产构建与模拟模型：旧档案只见剧情图，独立授权后分别核对 4 条含章节/进度来源和 1 条仅登记来源。确认期间修改作者备注返回 409，保留草稿且未新增报告，重新预览成功。撤权后拒绝旧确认，报告过期明确标记；伏笔仍未回收、实际章为空、作者备注保留。390/1440px 无横向溢出。
- 后端 831 项、2,239 项子测试、前端 258 项、ESLint、TypeScript、独立生产构建、项目 mypy 140 个文件及新增测试文件 mypy通过。保留一条依赖弃用警告。模型为模拟响应。

## v1.7.6 人物移动与地点时间核对

- RQ-09：backend/test_timeline_locations.py 覆盖世界/叙事次序、零与负排序、缺项/多端点、同序与不确定断链、同名人物隔离、同行角色生命边界、只读、关联章节/多线及 JSON/ZIP 恢复重映射。
- 独立 Chromium 生产构建：从界面建立离港移动并填写三种关系与证据；第二次移动的断点可跳转并聚焦事件名称。改正起点后提醒消除，原人物/终点与新起点证据保留。缺起点与同序不同地点提醒显示；390/1440px 无页面横溢。
- 后端 817 项、2,237 项子测试、前端 257 项、ESLint、TypeScript、独立生产构建、项目 mypy 140 个文件及两份相关测试文件 mypy 通过。保留一条依赖弃用警告。模型为模拟响应。

## v1.7.5 人物生命时间校验与可定位冲突

- RQ-09：backend/test_timeline_lifecycle.py 覆盖边界、缺值、多生命事件、精确同书角色关系、只读与隐私、编辑/删除、双格式恢复重映射及 2500 条截断优先级；scripts/test-timeline-audit.mjs 核对关系选项、稳定排序与同书跳转。
- 独立 Chromium 生产构建：展开 14 条检查，定位事件并聚焦输入；390/1440px 无页面横溢。另窗改动后刷新检查再保存返回 409，保留草稿与并发备注；重开修正世界排序后冲突由 7 降为 6，原人物证据与新增地点证据均保留。模拟 503 后明确报错，可刷新恢复；延迟旧书响应不会污染切换后的作品。
- 后端 804 项、2,231 项子测试、前端 257 项、ESLint、TypeScript、独立生产构建、项目 mypy 139 个文件及新增后端测试文件 mypy通过。保留一条依赖弃用警告。模型为模拟响应。

## v1.7.4 正式蓝图章节分配

- RQ-05/25：backend/test_blueprint_assignments.py 覆盖格式、同书唯一目标、额外授权、目标版本、并发、容量和末步失败回滚。backend/test_agent_journey.py 从模拟生成、五批建档、计划出场、节点历史和第三章审稿到 JSON/ZIP 分别空库还原。
- Chromium 独立生产构建：390px 先建章和分配目标，核对确认框中的章名及三类目标。确认期间并发修改事件，返回 409，整批零写入并清空选择；重选后保留并发内容及空章。1440px 人物工作台显示计划出场，未发生横向溢出。
- 后端 793 项、2,223 项子测试、前端 253 项、ESLint、TypeScript、独立生产构建、项目 mypy 138 个文件及三个改动测试文件均通过。保留一条依赖弃用警告。模型为模拟响应。

## v1.7.3 正式蓝图分卷与章节大纲

- RQ-05/25：backend/test_blueprint_chapters.py 等验证归属、顺序、并发、限制和回滚。backend/test_agent_journey.py 使用模拟六阶段生成，保留初始章，建一卷两章，核验伏笔埋设与计划回收章、三章写作和审阅，JSON 与 ZIP 分别还原一卷、三章和八版历史。
- Chromium 独立生产构建：390px 跳过正文，已有章节与缺卷章节禁选。先建卷，逆序选两章及另一空卷；并发修改卷摘要后返回 409，整批零写入，刷新清空选择。重选后保留新卷摘要及原章，两章按蓝图顺序入卷，无横向溢出。1440px 核对编辑器目录与第三章空白版本中的首版摘要。
- 后端 780 项、2,193 项子测试、前端 249 项、ESLint、TypeScript、独立生产构建、项目 mypy 136 个文件及四个改动测试文件均通过。保留一条依赖弃用警告。模型为模拟响应。

## v1.7.2 正式蓝图伏笔建档与关联核对

- RQ-05/10/25：backend/test_blueprint_foreshadowing.py、backend/test_blueprint_entries.py、scripts/test-blueprint-adoption.mjs 覆盖字段边界、同书引用、重名与替换、并发与回滚。backend/test_agent_journey.py 验证改名前后及 JSON、ZIP 各自还原时的三类链接，未选择的真实含义不进入审稿上下文及审计摘要。
- Chromium 独立生产构建：390px 跳过请求直接回收的非法条目，缺关联禁选。勾选两条后并发编辑计划回收章，确认返回 409，零写入且清空勾选，重选成功。1440px 编辑备注至 r2，仍为未回收，两章与三类关联保留，页面无横向溢出。
- 后端 763 项、2,144 项子测试、前端 246 项、ESLint、TypeScript、独立生产构建、项目 mypy 134 个文件及三个改动测试文件均通过。保留一条依赖弃用警告。模型为模拟响应。

## v1.7.1 正式蓝图故事事件与多时间线

- RQ-05/09/25：backend/test_blueprint_timelines.py、backend/test_blueprint_entries.py、scripts/test-blueprint-adoption.mjs 覆盖字段、范围、同书引用、顺序和并发回滚。backend/test_agent_journey.py 模拟生成后分三批建档，检验人物改名、按世界顺序筛选审稿上下文及两种格式还原的 2 个事件、3 个引用、2 条时间线和 4 个成员。
- Chromium 独立生产构建：390px 缺引用禁选，分批建档后在另一窗口改动事件，提交返回 409 且未创建任一时间线，刷新重选成功，无横向溢出。1440px 查看冲突，修改作者时间并重排全局线，核实人物线顺序、闪回与引用不受影响。
- 后端 748 项、2,075 项子测试、前端 243 项、ESLint、TypeScript、独立生产构建、项目 mypy 132 个文件及三个改动测试文件均通过。保留一条依赖弃用警告。模型为模拟响应。

## v1.7.0 正式蓝图剧情连线与分支汇合

- RQ-05/08/25：backend/test_blueprint_edges.py、backend/test_blueprint_entries.py、scripts/test-blueprint-adoption.mjs 覆盖解析、同书校验、去重、过期与整批回滚。backend/test_agent_journey.py 由模拟蓝图分批创建四节点四连线，验证单根、单终点、分支汇合、无环和全图可达；关闭源库后分别从 JSON、ZIP 恢复至空库，核验重映射、外键、历史、正文与决策证据。
- Chromium 独立生产构建：390px 缺节点时禁选，选择四条连线后在另一窗口修改起点，提交返回 409 且未写入，刷新重选后成功，无横向溢出。1440px 在剧情图修改条件说明至 r2，核对 r1 与两端引用。
- 后端 733 项、2,024 项子测试、前端 240 项、ESLint、TypeScript、独立生产构建、项目 mypy 130 个文件及三个改动测试文件均通过。保留一条依赖弃用警告。模型为模拟响应。

## v1.6.20 正式蓝图剧情节点建档

- RQ-05/08/25：backend/test_blueprint_nodes.py、backend/test_blueprint_entries.py、backend/test_agent_journey.py 和 scripts/test-blueprint-adoption.mjs 覆盖字段与界限、同书归属、跨版本重放、并发与整批回滚、修改及保留原稿。
- Chromium 独立生产构建：390px 下无目标剧情线时禁选四节点，建线后并发修改主线，确认返回 409，整批无写入并清空选择；重新勾选后四节点各按预期归属，页面无横向溢出。在剧情图修改首节点至 r2，核对双线归属和 r1 快照。
- 后端 721 项、1,993 项子测试、前端 237 项、ESLint、TypeScript、生产构建、项目 mypy 129 个文件和三个改动测试文件通过。保留一条依赖弃用警告。使用模拟模型。

## v1.6.19 正式蓝图地图建档

- RQ-05/07/25：backend/test_blueprint_maps.py、backend/test_blueprint_entries.py、backend/test_agent_journey.py 与 scripts/test-blueprint-adoption.mjs 覆盖解析、分批确认、同书绑定、并发过期、整批回滚、历史、导出及 JSON/ZIP 副本 ID 重映射。
- 独立 Chromium 生产构建：390px 下缺少地点禁选，建档后再选地图，另一窗口改动绑定目标使提交返回 409，刷新清空选择，重选成功且无页面横向溢出。进入世界地图编辑渡口备注并保存 r2，核对 r1 历史及两版地点引用。
- 后端 708 项、1,961 项子测试、前端 234 项、ESLint、TypeScript、生产构建、项目 mypy 128 文件及三个相关测试文件均通过。保留一条依赖弃用警告。模型为模拟响应。

## v1.6.18 蓝图备份与重新分工

- RQ-05/22/25：backend/test_backup_blueprints.py、backend/test_blueprint_api.py、backend/test_project_journey.py、scripts/test-blueprint-draft.mjs 覆盖 JSON/ZIP 空库往返、版本兼容、跨域 ID 冲突、事务回滚、无分工禁跑、并发绑定与保留正式快照。
- Chromium 独立生产构建实测 ZIP 预览、恢复、切入副本。390px 下单人分工禁存，六阶段未绑定禁跑。另一窗口修订导致 409，刷新保留本地选择，核对后从 r5 保存至 r6，保留新稿和 r3 正式快照，无自动生成或页面横向溢出。
- 后端 695 项、1,848 项子测试、前端 231 项、ESLint、TypeScript、生产构建、项目 mypy 127 个文件与三个蓝图及旅程测试文件均通过。保留一条依赖弃用警告。未调用真实模型。

## v1.6.17 剧情节点复制

- RQ-08：backend/test_plot_node_copy.py 与 scripts/test-plot-node-copy.mjs 覆盖源版本、同书隔离、引用与多线归属、重名和边界、并发、回滚及界面状态。
- Chromium 独立生产构建与临时 SQLite：改勾剧情线时复制禁用，筛选主线后并发修改源节点，复制返回 409，刷新未增节点。390px 重试返回 201，保留筛选并选中副本，两条线各计两节点，四项备注和引用证据一致，副本无历史，全图仍一条边，页面无横向溢出。
- 隔离全量：后端 677 项、1,659 项子测试、前端 224 项、ESLint、TypeScript、生产构建、项目 mypy 126 个文件与新增测试文件通过。保留一条依赖弃用警告，未调用外部模型。

## v1.6.16 蓝图人物关系建档

- RQ-05/18/25：backend/app/services/blueprint_relationships.py 与 src/components/blueprint-adoption.tsx 接入按对建档；backend/test_blueprint_relationships.py、backend/test_agent_journey.py 和 scripts/test-blueprint-adoption.mjs 验证同书唯一性、双向认知、去重、冲突、回滚与审计。
- Chromium 独立生产构建与临时 SQLite：缺少人物时禁选，误标字段仅跳过该条。先建两人，390px 确认时另一窗口更新人物，实测 409 无写入、清除选择。重新勾选后仅一条隐藏关系，双方认知、两份历史一致，重复建档被阻止。未调用外部模型。
- 后端 671 项、1,652 项子测试、前端 215 项、ESLint、TypeScript、生产构建、项目 mypy 126 个文件及两个改动测试文件均通过。保留一条依赖弃用警告。

## v1.6.15 剧情节点备注

- RQ-08/22：`backend/test_plot_node_notes.py`、`backend/test_migrations.py`、`backend/test_project_journey.py` 和 `scripts/test-plot-node-notes.mjs` 覆盖旧版本、并发冲突、跨书、事务回滚、JSON/ZIP 恢复、模型及导出隔离。
- Chromium 联调独立生产构建和临时 SQLite：4,001 个表情阻止保存，改为多行、清空单项后保存为 r8；下载剧情图 JSON/SVG，验证均未携带备注。恢复 r7 产生 r9，390px 下完整显示 4,000 个字符且页面无水平溢出。
- 后端 659 项、1,613 项子测试、前端 210 项、ESLint、TypeScript、生产构建及项目规定的 mypy（125 个文件）通过。新测试文件亦通过 mypy；扩大到所有旧测试和迁移脚本仍有既有类型诊断。保留一条测试依赖弃用警告。

## v1.6.14 正式蓝图逐项建档

- RQ-05/18/25：backend/test_blueprint_entries.py、backend/test_blueprint_adoption.py、backend/test_agent_journey.py 和 scripts/test-blueprint-adoption.mjs 覆盖预览、字段投影、双版本检查、冲突、回滚、隔离与审稿旅程。
- Chromium 生产构建连接临时 SQLite 和本机模拟 Provider。六阶段生成后接受、发布，在确认时制造同名地点冲突，验证 409 整批未写、原档不变；390px 取消再确认剩余四项，核对人物档案及剧情线筛选。切书后丢弃迟到的预览。未调用外部模型。
- 后端 646 项、1,553 项子测试、前端 202 项、mypy 125 个文件、ESLint、TypeScript 和生产构建通过；保留一条依赖弃用警告。

## v1.6.13 自定义剧情节点等级

- RQ-08/22：backend/test_plot_levels.py、backend/test_migrations.py 和 scripts/test-plot-levels.mjs 覆盖读写、同书冲突、迁移、损坏配置、回滚及旧版兼容。
- Chromium 生产构建联调：重名阻止保存，调整顺序/样式、双窗口修订冲突保留草稿、撤销恢复默认、390px 切书隔离，节点/检查器/选择器一致。JSON、ZIP 各自恢复五级，修改 ZIP 副本后原书与 JSON 副本仍为 r3，ZIP 副本为 r4。
- 临时 SQLite 后端 621 项、1,474 项子测试、前端 193 项、mypy 123 个文件、ESLint、TypeScript 和生产构建通过；保留一条依赖弃用警告。

## v1.6.12 创作决策备份与恢复

- RQ-16/22：backend/test_backup_decisions.py 覆盖恢复两次、批准及否决、前后任、快照、归档目标、跨书、降版、回滚和检索。旧包不补造决策。
- Chromium 通过设置下载 JSON 和 ZIP 并分别恢复至临时库，预览均有 2 条决策和 2 个章节关联。核对原书和两副本的三组独立 ID、双向替代、字面及 FTS5 检索；只在 ZIP 副本替代新令，数量为 3、2、2。
- 后端 609 项、1,403 项子测试、前端 182 项、mypy 123 个文件（含 seed）、ESLint、TypeScript、生产构建通过；保留一条依赖弃用警告。

## v1.6.11 研究资料按轮授权

- RQ-11/12：backend/test_research_context.py 与 scripts/test-research-context.mjs 覆盖字段校验、容量、跨书、权限、团队依赖、恢复、复核和分页选择。
- 生产构建连接临时 SQLite 和本机模拟 Provider。验证未授权 403、跨页勾选 8 份上限、旧修订拒绝与重选成功；只有 planner 接收正文，其他角色未收到正文或受限产物。400px 下无横向溢出，切换作品清除勾选、旧接收者与旧预览。
- 后端 591 项、1,064 项子测试、前端 182 项、mypy 122 个文件、ESLint、TypeScript 与生产构建通过。保留一条依赖弃用警告，未做真实外部模型验收。

## v1.6.10 跨域恢复与第三章审批回归

- RQ-23/25：backend/test_project_journey.py 对两个空库分别恢复并重读；backend/test_agent_journey.py 覆盖五种档案授权、团队、六模块生成和审阅、第三章提案及审计、过期冲突和重新分析。模型经 MockTransport 隔离，不请求外部服务。
- 生产构建连临时 SQLite 与本地模拟 Provider。浏览器选中二、三章发起协作，用 writer 输出创建提案，核对四处差异并切换取舍；批准前正文未变，批准后为 v2，恢复原稿产生 v3。核对 proposal.approve、decision.proposal_recorded、chapter.restored 等事件。
- 全量后端 578 项、1,042 项子测试、前端 174 项、mypy 122 个文件、ESLint、TypeScript 及生产构建通过。保留一条依赖弃用警告。

## v1.6.9 窄屏工作台与编辑器

- RQ-11/19：src/app/workspace-responsive.css、page.tsx、editor.tsx。独立生产构建连接临时 SQLite，检查 320、390、600、768、920、1024、1179、1180、1280、1440、1600、1920 像素下各工作区入口和编辑器四种视图、版本历史，未见文档级横向溢出。
- Chromium 验证导航 Escape 与焦点返回、拉宽退出遮罩、设置快捷键及四个侧栏弹窗互斥、目录与伴侣切换、手动保存及历史焦点。复现蓝图快速缩窄时选择器画布滞后，修复后重复缩放无溢出，320px 可展开选书。
- 后端 575 项、1,027 项子测试、前端 174 项、mypy 122 个文件、ESLint 零警告、TypeScript 和生产构建通过。保留一条测试依赖弃用警告。

## v1.6.8 章节与剧情跨库检索

- RQ-03/12：backend/app/services/knowledge_search.py、knowledge_index.py、0043_story_search.py、src/components/knowledge-search.tsx 等接入六来源。backend/test_knowledge_integration.py 覆盖旧库回填、触发器、无索引回退、归档恢复和新副本隔离。
- RQ-19/23：独立浏览器校验 24 条命中分两页无重复、来源与分类空交集、中文短词回退、超长校验、切书重置、慢响应和模拟 503 后重试。实际修改章节后旧词不再命中，新词显示最新修订和类别。1440/1600/1920 下检索栏无横向溢出；较窄窗口仍有全局最小宽度限制。
- 后端 575 项、1,027 项子测试、前端 174 项、mypy 122 个文件、ESLint 零警告、TypeScript 和生产构建通过。保留一条测试依赖警告。未连接外部向量服务。

## v1.6.7 选择器与协作状态

- RQ-05/19：src/app/page.tsx、src/lib/run-progress.ts 与 scripts/test-run-progress.mjs 覆盖延迟响应、取消、采用和任务进度。隔离浏览器验证图片移除再发送、刷新历史记录与取消活动任务，使用本地模拟模型。
- RQ-18/19：src/components/liquid-glass/glass-select.tsx 修复外层标签重复转发。Chrome/WebKit 首击回归 48/48，通过鼠标、触摸及减少动态效果场景；Firefox 未验证。整包另测相邻角色选择器、地图草稿恢复后保存到版本 2、切书隔离和提案刷新。
- RQ-23：后端 564 项、1,002 项子测试、前端 168 项、mypy 122 个文件、ESLint 零警告、TypeScript 与生产构建通过。测试客户端依赖有一条弃用警告；尚未完成外部模型或全旅程验收。

## v1.6.6 分支备份与恢复

- RQ-17/22：backend/app/services/backup_branches.py、backups.py 与 src/components/backup-panel.tsx 支持 v23；backend/test_backup_branches.py 覆盖旧包、降版、孤立引用、分支历史、跨书和回滚。分支报告不随包导入。
- RQ-23：后端 564 项、1,002 项子测试、前端 164 项、mypy 122 个文件、TypeScript 和生产构建通过。保留一条测试依赖弃用警告。
- 隔离浏览器分别导出 JSON、ZIP 并恢复为新作品，两条分支、四次修订与复制来源一致；刷新可见副本，外键检查无误。缺少历史的包返回 422。未据此认定全域恢复或完整旅程通过。

## v1.6.5 后端类型与写入校验

- RQ-03/21/23：backend/app/repositories/mutations.py、core/database.py 和 services/agent_runtime.py 收紧事务和任务成功条件。见 backend/test_database_mutations.py、test_agent_runtime_profiles.py。
- 后端 552 项、878 项子测试、前端 164 项、TypeScript、生产构建和常规 mypy（120 个文件）通过。保留 1 条测试客户端依赖弃用警告。加查无类型标注函数体仍有 111 项诊断，集中在两份备份服务文件。
- 临时库与本地模拟模型：浏览器提交四角色协作，仅授权角色收到剧情资料；保存成果后重放返回 409。刷新后核对只有一章、一条初始版本与一次采用审计。未将模拟模型计作外部验收。

## v1.6.4 剧情线与时间段上下文

- RQ-05/11/21：backend/app/services/story_context.py、run_context.py、agent_runtime.py 和 src/components/story-context.tsx 接入独立选择、超限阻止、快照冲突与按角色隔离。backend/test_story_context.py、test_agent_runtime_profiles.py 和 scripts/test-story-context.mjs 覆盖边界、跨书、回滚、任务冻结和授权。
- 后端 548 项、875 项子测试、前端 164 项、TypeScript 及生产构建通过，后端有 1 条依赖弃用警告。桌面浏览器用本地模拟模型验证纯剧情选择、区间空洞、修改与取消、失效清理、旧预览 409、重新提交的四角色隔离、重置及切书。390px 视口仍受桌面最小宽度限制。外部模型、全量旅程和 §23.4 静态检查尚未验收。

## v1.6.3 实验分支独立分析

- RQ-11/15/17：backend/app/services/branch_report_sources.py、api/reports.py、src/components/analysis-reports.tsx 和 Agent Studio 支持按保存版本授权、报告生成与追踪。0041 升级到 0042 保留报告关系与审计。
- 隔离回归：后端 535 项、844 项子测试和 1 条依赖弃用警告，前端 153 项、TypeScript 和构建通过。浏览器用本地模拟模型检查混合类型授权、六项来源、正式稿更改不使报告过期、分支变动后追踪和逐处对照、旧预览返回 409 且不创建新记录、重新预览和切书。未验收外部模型或全域作品包。

## v1.6.2 分支、版本和显式合并

- RQ-03/17/18：backend/app/api/branches.py、repositories/branches.py、services/branch_sources.py 与 src/components/branch-workspace.tsx 提供三种目标的隔离编辑、复制、版本差异和作者确认。独立分析与作品包往返尚未覆盖。
- 分支专项后端 27 项、3 项子测试，前端 14 项。隔离全量后端 514 项、813 项子测试、1 条依赖警告，前端 144 项、TypeScript 和生产构建通过。浏览器覆盖下游复制、保留草稿、旧版与其他分支对照、正式稿并发修改、更新基线、只合并一章、核实未选人物及父分支未改、切书隔离和 320–1440 像素布局。Python 静态检查仍有存量问题，未完成 Phase 10。

## v1.6.1 跨库检索与向量接口

- RQ-03/12/18：backend/app/api/knowledge.py、services/knowledge_index.py、knowledge_search.py、semantic_retrieval.py 与 src/components/knowledge-search.tsx 实现来源分区、全文检索、授权候选过滤、向量接口及回退。没有启用外部向量服务。
- 检索及迁移专项后端 55 项、149 项子测试，前端 12 项。隔离全量：后端 487 项、810 项子测试、1 条警告，前端 130 项，类型检查和生产构建通过。真实路由覆盖 0039 升级、替代决定、状态变更和恢复副本。浏览器验证 24 条命中、三类筛选、第二页、FTS5 与两字回退、切书保留分区但清空条件、取消离开后保留草稿，860/1024/1440 宽度检索区无横向溢出。

## v1.6.0 Agent 报告与追踪

- RQ-15/18：backend/app/api/reports.py、services/report_{access,sources,prompts,runtime}.py、repositories/reports.py 与 src/components/analysis-reports.tsx 支持六类来源、只读预览、历史存档、差异和追踪。过期预览必须重新核对，取消与中断不能被迟到结果覆盖。
- 隔离专项：报告后端 38 项，前端 16 项。全量：后端 444 项、661 项子测试、1 条警告，前端 118 项，类型检查及生产构建通过。浏览器以本地模拟流式模型验证两条来源的卷预览、生成、来源过期、跟踪、前序导航、逐处差异、跨书隔离、取消、409 保留草稿及 32,502 字长文三片汇总。外部模型与完整 Phase 9 仍待验收。

## v1.5.20 章节分卷与作品包 v22

- RQ-03/12/15/18/22：backend/app/api/volumes.py、repositories/volumes.py、services/backup_research_volumes.py、src/components/volume-planner.tsx、editor.tsx 与 backup-panel.tsx 提供目录版本保护、分卷、章节归属、删除归档及研究资料和引文的备份往返。
- 隔离全量：后端 406 项、643 项子测试，前端 102 项，类型检查和生产构建通过。浏览器验证分配与重排、未保存保护、冲突合并、切书、编辑器卷名、ZIP 下载与预览。恢复新副本后核对卷摘要、正文关联、Unicode 引文及全文检索。未将此视为全域清库验收。

## v1.5.19 创作决策记录与提案历史

- RQ-03/13/16/18：backend/app/api/decisions.py、repositories/decisions.py、services/rejected_suggestions.py、services/run_context.py、src/components/decision-log.tsx、proposal-evidence-picker.tsx 和 decision-context.tsx 接入追加式决策、跨域关联、提案留档、否决拦截与授权摘要。
- 隔离全量：后端 380 项、544 项子测试，前端 87 项，类型检查及生产构建通过。浏览器验证替代、双向追踪、草稿、切书、模拟 Provider 授权协作和提案拒绝、重复冲突、新原文重提。未验证外部模型，不等同完整阶段验收。

## v1.5.18 研究资料库与原文引用

- RQ-03/12/18：见 backend/app/api/research.py、services/research_extract.py、services/research_search.py 和 src/components/research-workspace.tsx。测试覆盖四类文件、损坏与超限输入、Unicode 位置、跨书隔离、索引回填和同步、并发写入、审计回滚、关联失效和删除级联。浏览器验证搜索、导入和草稿恢复。研究资料不进入正式知识、模型上下文或 v21 作品包。

## v1.5.17 创作分析中心

- RQ-15/18：作品统计、人物实际与计划出场、剧情线进度和逐章叙事指标已接入。见 backend/app/repositories/insights.py、insight_domains.py、src/components/insights-workspace.tsx。弧光展示档案原文，不推断进度；§15.5 报告见 v1.6.0，完整 Phase 9 验收仍待完成。
- 隔离验证：后端 307 项、281 项子测试，前端 60 项，类型检查、生产构建通过。浏览器验证 14 章作品的日期范围、分页、章节检索、证据展开、导出和切书；修正从 0 起或跳号的排序键显示。剧情节点引用响应和跨作品边界已补回归。

## v1.5.16 整书蓝图

- RQ-05/14/18：作品级蓝图、六阶段任务游标、作者逐项确认、按标题修订、重生成与选择发布已接入。实现见 backend/app/api/blueprints.py、backend/app/models/blueprints.py、backend/app/services/blueprint_runtime.py、src/components/blueprint-studio.tsx。
- 后端 295 项、281 项子测试，前端 48 项、类型检查、生产构建通过。临时库和模拟模型已验证创建、暂停恢复、人物分段修订、选择性发布、刷新和作品切换。尚未验证真实模型、结构化跨域采用或蓝图备份往返。

## v1.5.15 持久化 Agent 工作流

- RQ-14：作品级工作流真实持久化 `workflows`、`workflow_runs`、`workflow_tasks`、`workflow_logs`，支持 DAG 校验、Agent/审批/条件/并行/汇合/检索/报告/结束节点、依赖传播、来源 revision、防越权、超时重试、暂停/恢复/取消、人工审批和审计日志。
- 运行调度限制为最多 4 项并行；服务重启会将未完成运行标记为 `interrupted`，保留已完成任务，恢复必须由作者显式确认并重新检查权限、Provider revision 和检索来源。运行结果不会写入正文或世界库。
- 验证：后端 284 项、275 项子测试，前端 37 项、TypeScript 检查、生产构建和 Playwright 临时库流程通过。该切片不代表 Phase 6、Phase 7 或 Phase 10 已全部完成。

## v1.5.14 团队并行与章节提案复核

- 工作室由 `agent-team-manager.tsx` 和 `agent_runtime.py` 处理配置与并行依赖，仍限制直接前序成果。
- RQ-13：`proposal-review.tsx`、`proposal-comparison.tsx`、`proposal_reanalysis.py`、`ProposalReanalysis`、`novel-audit.tsx` 接入按作品分页、逐段对照、复核替代和操作摘要。章节审批仍逐项，不代表所有资源均已覆盖。
- 验证：隔离暂存副本后端 254 项、183 项子测试，前端 28 项、类型检查与生产构建通过。临时库模拟模型桌面路径见 CHANGELOG；不视为真实模型或全流程验收。

## v1.5.13 提案收件箱持久化基础

- RQ-13：提案现在真实持久化 agent/task/章节目标、修改类型、原因、前后正文、证据、revision、时间和状态；支持逐项 approve/revise/partial/reject/reanalyse，并将批准写入新的章节版本和 audit。
- 创建和批准均校验作品归属、完成的模型 `writer` 任务、证据来源与目标章节 revision；旧 revision 变更后提案标记过期并拒绝写入，前端锁定过期正文编辑。
- 提案收件箱支持状态筛选、待处理计数、来源任务创建、差异编辑、拒绝原因和处理说明。重新分析当前只持久化请求与计数，不自动调度 Agent；批量审批、持久化 DAG、工作流节点和 Phase 7 阶段验收仍未完成。
- 实现证据：`backend/migrations/versions/0031_proposals.py`、`backend/app/models/proposals.py`、`backend/app/repositories/proposals.py`、`backend/app/api/proposals.py`、`backend/test_proposals.py`、`src/components/planning-pages.tsx`。

## v1.5.12 Agent 团队图片输入

- RQ-05/RQ-21：图片附件收件人按当前选择的 Agent 团队或固定角色计算。团队模式不再因固定角色权限列表不匹配而拒绝附件；非团队模式不会将未选团队成员误作收件人。
- 验证：`npm run test:agent-image-access`（2 项）、类型检查、生产构建、后端全量测试与 diff 检查；图片仍只用于本次请求。

## v1.5.11 Agent 剧情图最小授权

- RQ-05/RQ-21：`read_story_graph` 可独立授权，只暴露手选人物上下文中的出场记录/关联剧情节点；不再隐式附带人物档案、认知边界或心理状态。`read_character_psychology` 仍依赖 `read_characters`。
- 实现与测试：`backend/app/services/agent_capabilities.py`、`backend/test_agent_capabilities.py`、`backend/test_agent_profiles.py`、`src/components/planning-pages.tsx`、`AGENT_PERMISSION_MODEL.md`；后端全量 214 项、Agent capability/profile/runtime/team 专项 21 项、生产构建、TypeScript 检查、进度回归 2 项、剧情布局 5 项、差异检查及 2527/8787 健康检查通过。
- 此为运行上下文 capability 边界改进，不代表用户身份/资源 ACL、通用工具授权、写入审批或完整 Phase 6 安全验收。

## v1.5.10 Agent 团队任务进度

- RQ-05/RQ-23：团队任务监视器把 `completed`、`failed`、`skipped`、`cancelled` 与非终态分别汇总，跳过的依赖分支不再让进度条停滞；状态仍逐任务可见。
- 实现与测试：`src/lib/run-progress.ts`、`scripts/test-run-progress.mjs`、`src/app/page.tsx`；后端全量 213 项、Agent 团队专项 7 项、生产构建、TypeScript 检查、进度专项 2 项、剧情布局 5 项及 `git diff --check` 通过。2527/8787 均报告 v1.5.10。
- 此切片仅改进反馈，不代表 Phase 6/7 或最终用户旅程验收完成。

## v1.5.9 Agent 团队顺序调度与选区 AI 图片输入

- RQ-05/RQ-21：Agent 工作台可选择当前作品团队；run 冻结团队 revision 与成员配置，按依赖拓扑顺序执行，仅传递 capability 允许的直接依赖产物；continue 失败策略会跳过依赖失效的后续成员而继续独立成员。尚无团队并行、团队 run 续跑、身份/ACL、通用逐工具授权或持久化 DAG。
- RQ-05/RQ-11：选区 AI 辅助支持在补充要求框或附件区粘贴图片，以及将图片拖入附件区；拖放提示保持紧凑，关闭时清理临时交互状态。
- 实现证据：团队运行时见 `backend/app/repositories/system.py`、`backend/app/services/agent_runtime.py`、`backend/test_agent_teams.py`；图片输入见 `src/components/editor.tsx`、`src/app/globals.css`。图片只进入当前模型请求，不写入作品、数据库、任务、审计或备份。
- 验证证据：后端全量 213 项、Agent 团队/Provider/图片专项 27 项、TypeScript 检查、生产构建、剧情布局 5 项、2527/8787 健康检查和 `git diff --check` 均通过。本轮不据此关闭 Phase 6 或其他未完成 Phase。

## v1.5.8 Agent 协作图片输入体验

- RQ-05/RQ-21：Agent 协作图片现可通过文件选择、剪贴板粘贴或拖放附加；混合文件拖放时非图片不会挤占图片数量限制。继续沿用 PNG/JPEG/WebP、最多 3 张、单张 2 MiB、总量 6 MiB、2000 万像素、可用 Provider 密钥和同一 Agent 的 `read_images` 授权边界。
- 实现证据：`src/app/page.tsx` 与 `src/app/globals.css`。后端接口/存储边界不变；图片不进入持久化 run/task。测试及运行版本以本次实测和 `CHANGELOG.md` 为准。

## v1.5.7 Agent 团队配置增量

- RQ-05 / Phase 6：新增作品级 Agent 团队 CRUD、成员职责和有向任务依赖定义；服务端拒绝跨作品档案、重复成员、团队外/自身依赖、依赖环，并使用 revision 乐观锁和事务审计。此增量尚未实现任务执行、并行调度、成员身份/ACL、团队记忆或持久化 DAG，不能据此关闭 Phase 6。
- 实现证据：backend/app/api/agent_teams.py、backend/app/repositories/agent_teams.py、backend/migrations/versions/0030_agent_teams.py、backend/test_agent_teams.py。测试和发布结果以本轮实测及 CHANGELOG.md 为准。

## v1.5.6 受限中断 run 续跑

- Phase 6 增量：`POST /api/runs/{id}/resume` 仅接受本版本新建、符合恢复标记、无瞬时图片且未续跑的中断 run；要求作者明确确认重试，并保留原 run/task。恢复创建独立 run/task，复用冻结上下文和非敏感模型配置，继承已完成成果，只重排可续跑任务。
- 续跑入口复核作品归属、同作品活动 run、Agent/Provider 状态及 revision、剩余任务当前密钥；原 run 与续跑任务隔离，防止迟到的旧 worker 写入。迁移 `0029_run_recovery` 将既有记录设为不支持恢复。它不是完整 DAG/调度恢复、Proposal 审批或 Phase 6 完成。
- 实现证据：`backend/migrations/versions/0029_run_recovery.py`、`backend/app/repositories/system.py`、`backend/app/services/agent_runtime.py`、`backend/main.py`、`backend/test_run_recovery.py`、`backend/test_recovery_capabilities.py`、`src/app/page.tsx`。实际测试数量、构建、迁移和端口健康结果以本轮实测后更新的 `CHANGELOG.md` 为准。
- 本轮不改变作品备份 v21；图片继续只用于当前请求，包含图片的历史 run 不续跑。上游请求可能已计费，重试可能再次计费。

## v1.5.5 同角色密钥与图片授权

- `/api/runs` 在事务内基于已冻结的角色配置检查：至少一个同一参与角色同时具备实际 Provider/工作区密钥与 `read_images` 授权；只有权限角色和密钥角色彼此不同的请求返回 403，不创建 run。
- 正向 Provider 角色读图、跨角色错配拒绝与回滚用例已加入 `backend/test_agent_images.py`；后端全量 188 项、类型检查、生产构建、剧情布局 5 项、Python compileall 和 diff 检查通过。2527/8787 返回 v1.5.5，差异密钥扫描无 key-like 值。

## v1.5.4 Provider-aware 协作图片输入

- 修复协作图片输入只检查工作区 `settings.has_key` 的 UI 逻辑；改为按选中角色实际绑定 Provider 的密钥状态判断。只有模型密钥可用且 Agent 档案获准 `read_images` 的角色列为图片接收方；无有效接收方时禁用图片选择。
- 页脚展示当前选中角色实际可用模型；后端 `/api/runs` 密钥与 capability 校验仍为最终边界，图片仍只用于当前请求。
- 涉及 `src/app/page.tsx`；验证待本轮执行，未发布前不标为完成。

## v1.5.3 命名 Provider（已发布）

- RQ-05：命名 Provider CRUD、连接测试、独立模型格式/流式选项、write-only API key、密钥清除和被档案引用时的删除保护。Provider 密钥只在本机权限 0600 的 `.env.local`，不入数据库、不经 API 回显。
- Agent 档案可绑定 Provider；run 快照保存非敏感设置和密钥引用，运行时从本机读取密钥；新增 `0028_agent_providers`。这不是用户认证、静态密钥加密或通用工具授权。
- 已发布版本验证：后端全量 186 项、Provider/secret 专项 25 项、TypeScript、生产构建、剧情布局 5 项、Python compileall 和 diff 检查通过。

## v1.5.2 Agent capability 与选区 AI 图片输入

- Phase 6 增量：Agent 档案能力默认拒绝，任务快照冻结配置；运行时将档案 capability 与本次手选上下文相交，过滤源数据和不能安全传递的前序产物。该能力不是用户身份/团队授权或写入审批。
- 用户新增范围：编辑器选区 AI 可显式附带 PNG/JPEG/WebP 参考图，最多 3 张、每张 2 MiB、总量 6 MiB、像素不超过 2000 万；前端预览/移除，服务端再次验证，仅当前模型请求使用，不写作品、数据库、任务、审计、日志或备份；原图及元数据发送给当前配置的 Provider，图片内容和可见文字按不可信输入处理。
- 此选区 AI 图片能力属于 Phase 2 编辑器辅助功能扩展，不表示原始 DOCX 已要求视觉输入，也不替代 Phase 2 作品附件/导出和 Phase 9 研究文档上传。上游 Provider 的图片留存行为不由本地应用控制。

## v1.5.1 Agent 档案作品范围（本轮）

- RQ-05：新增 `0026_agent_profile_novel_scope`；档案可全局共享或绑定作品，按作品查询时合并全局档案，创建 run 时拒绝跨作品档案。
- 旧档案迁移后保持全局范围。作品档案尚未纳入作品包，用户身份、RBAC/capability、Provider 密钥引用仍未实现。
- 验证：全量后端 171 项通过；TypeScript 检查、Next.js 生产构建、剧情布局 5 项、Python `compileall` 和 `git diff --check` 通过。

## v1.5.0 Agent 协作图片上下文

- RQ-05/RQ-21 增量：`RunCreate.images` 仅接受 PNG/JPEG/WebP，最多 3 张、单张 2 MiB、总量 6 MiB，校验真实文件类型和像素尺寸；协作页支持添加、预览与移除。未配置模型服务时拒绝发送。
- 图片只通过当前 `/api/runs` 任务的内存参数进入 Responses 或 Chat Completions 请求，不写入 `runs`、`tasks`、审计和作品备份；run response 不回显图片。请求总上限调整为 10 MiB。
- 实现证据：`src/app/page.tsx`、`src/app/globals.css`、`backend/app/schemas/writing.py`、`backend/app/services/agent_runtime.py`、`backend/app/services/model_provider.py`、`backend/app/core/request_limits.py`、`backend/main.py`。后端全量 168 项、类型检查、生产构建、剧情布局 5 项、Python 编译和差异检查通过。
- 这是 Phase 6 的单轮多模态上下文增量；不替代 Phase 2 作品附件导入导出或 Phase 9 研究库上传，不代表任何产品 Phase 完成。

## v1.4.20 剧情图历史版本（已发布）

- RQ-08/RQ-20：`0025_plot_graph_history`、两类版本模型、plot repository/API 与工作台加入节点/连线历史、已删除记录及恢复；现有对象恢复校验 `expected_revision`，已删除对象使用全部历史最大 revision 加一。节点恢复不自动恢复相连连线，不等同全图操作级撤销栈。
- RQ-22：作品备份 v21 纳入 `plot_node_versions`、`plot_edge_versions` 和历史计数，兼容 v1–v20；副本恢复重映射活动/已删除对象、历史快照、关联/剧情线/端点及 `reference.target_id` 等值条件。缺失历史目标仅生成副本独立归档引用，不创建目标、不复连源作品。
- 实现证据：`backend/migrations/versions/0025_plot_graph_history.py`、`backend/app/models/plot.py`、`backend/app/repositories/plot.py`、`backend/app/schemas/plot.py`、`backend/app/api/plot.py`、`backend/app/services/backups.py`、`src/components/plot-graph-workspace.tsx` 和 `src/components/backup-panel.tsx`。本轮全量测试、迁移、构建与交互结果由主代理实际执行后补充，不填写未验证数量。
- 此前全局 Agent 档案 CRUD、固定角色运行快照及部分成功成果采用已存在；v1.5.1 补充作品范围和 run 跨作品校验，v1.5.2 增加只读上下文 capability。下一步继续 Phase 6 身份/所有者、Provider 密钥引用及通用逐工具授权，再推进 Phase 7 逐项提案审批与持久化工作流。Phase 0 文档基线之外仍部分实现、待开发或待验收，不宣称阶段完成。
- 应用版本按 `1.4.19 → 1.4.20 → 1.5.0` 推进，后续如 `1.5.20 → 1.6.0`；与独立备份格式 v21 无关。

下方版本段落保留当时实现和验证记录；其中“未实现”仅描述当时状态，不替代文末当前矩阵，也不作为本轮测试证据。

## v1.4.19 部分成功协作成果采用（2026-12-20）

- RQ-05/RQ-14 增量：`continue` 策略允许保留失败任务并采用至少一个成功产物；采用接口过滤失败和跳过任务，避免将错误文本伪装为成果。
- 没有成功产物时仍拒绝采用；run/task 仍是进程内执行，不代表 Proposal 审批或可恢复工作流完成。

## v1.4.18 Agent 档案接入协作运行（2026-12-20）

- RQ-05 增量：协作页允许为参与角色选取启用档案；新 run 校验档案后冻结 system prompt、model、model_params、failure_policy 及档案 revision，执行与后续档案编辑隔离。
- Responses 与 Chat Completions 请求应用档案模型覆盖、temperature、top_p、reasoning effort 和 max output tokens；提供 stop、最多三次 retry、失败后 continue 策略。运行详情只返回非敏感档案摘要，内部执行快照不进入普通 API 响应，audit 不记录 prompt。
- `0024_run_agent_profiles` 为既有任务快照配置；全局 Provider/API key 仍共用，尚无认证、RBAC/capability、作品/团队归属、Provider 引用、依赖并行、记忆或持久恢复。Phase 6/7 未完成。

## v1.4.17 Agent Studio 配置档案（2026-12-20）

- RQ-05 增量：新增 `agent_profiles` 数据表及迁移，后端提供校验、CRUD、revision 冲突保护和不含提示词的有限审计；Agent Studio 页面连通读取/新增/编辑/启停/删除。模型参数白名单限制数值范围，API 拒绝未知字段和密钥字段。
- 验证边界：Agent 档案是全局配置，未绑定作品、团队或 Provider 密钥；固定角色 pipeline 尚未读取档案。无用户认证、RBAC/capability、团队职责/依赖/并行、分层记忆或任务恢复。此切片不代表 Phase 6 已完成。
- 证据：本版本 `backend/test_agent_profiles.py` 与 `backend/test_migrations.py` 定向测试通过；全量后端测试、前端类型检查和生产构建在发布前执行。

## v1.4.16 剧情线时间线范围关联（2026-12-20）

`plotline` 类型时间线现使用独立剧情线 ID，并校验同作品归属；前端范围选择器加载作品剧情线。旧备份中该类型误用设定实体 ID 的范围仍可导入和编辑。备份校验/副本恢复会识别并重映射剧情线 ID；被时间线引用时拒绝删除剧情线。专项测试覆盖正常创建、跨作品拒绝、旧设定范围兼容、删除保护及备份往返。完整测试与最终 Phase 验收仍需持续完成。

## v1.4.15 独立剧情线与节点多线归属（2026-12-20）

新增 `0022_story_plot_lines`，建立作品隔离的剧情线与同作品节点多对多归属。工作台支持创建、编辑、删除、筛选剧情线，为节点保存多线归属并在节点卡片显示线条色标；冲突检查使用 revision，删线会清理归属并推进受影响节点 revision。备份升至 v20，兼容 v1–v19，校验剧情线/节点/归属关系并在恢复副本时重映射 ID。剧情线与备份定向测试 30 项通过；完整测试与最终浏览器验收本轮继续执行。节点/连线内容完整撤销、人物/地点状态一致性、Agent 建议和完整 Phase 5/10 验收仍未完成。

## v1.4.14 剧情图布局撤销与重做（2026-12-20）

拖动和自动布局现支持会话内最多 50 步位置撤销/重做及快捷键；批量位置恢复验证完整节点 revision 清单和位置键集合，拒绝跨作品、缺失节点或过期 revision，写入与审计原子提交，无变化节点不增加 revision。重新加载、冲突和节点/连线编辑清空布局历史。后端全量 129 项、类型检查、生产构建及 Python 编译通过。仅位置历史已实现，节点/连线增删改的完整撤销仍待后续实现，Phase 5/10 仍未完成；备份格式保持 v19。

## v1.4.13 伏笔网络与章节时间线（2026-12-19）

伏笔工作台新增基于共享关联目标的关系网，以及按作品目录排列的埋设/计划回收/实际回收时间线；节点可定位到详情。剧情页已标记为真实作品数据并移除无效原型提示。未增加后端端点、迁移或备份版本。后端全量测试 123 项、前端类型检查/生产构建、Python `compileall`、差异检查及浏览器空状态切换通过；示例作品无伏笔数据，非空关系网仍需实际数据复核。Phase 5 和完整 Phase 10 验收未完成。

## v1.4.12 章节删除归档（2026-12-19）

章节删除影响预览、revision/作品目录/影响摘要并发确认、关联解除、章节/快照/完整版本历史归档及章节恢复 API 已实现。人物认知、出场和状态记录的归档 ID 在新副本恢复时映射到副本内记录；作品备份升至 v19，兼容 v1–v18。后端全量测试 123 项与 72 个子测试、前端类型检查和生产构建通过；全量 Phase 10 旅程与完整阶段验收仍未完成。Phase 5 其余能力仍未完成。

## v1.4.11 时间语义与时间线冲突分析（2026-12-19）

已实现故事事件 `author_time`、`narrative_mode`、`world_time_order`、`narrative_order`、迁移 `0020_story_event_time_semantics` 和只读 `GET /api/novels/{novel_id}/timeline-conflicts`。报告区分时间线成员顺序、章节叙事顺序、重复秩序值和缺失结构化字段，保留事件/章节定位、当前值和建议字段；备份升至 v18 并兼容 v1–v17。定向回归测试覆盖旧客户端更新保留新增字段、缺失顺序值边界和 v17 默认值恢复；Phase 5 仍未整体完成。

## v1.4.10 剧情条件只读评估（2026-12-18）

新增剧情条件评估 API，对已保存白名单条件执行只读 `AND / OR / NOT` 判断，并让剧情画布连线显示满足、未满足或待判断状态色；文本条件不自动执行。类型检查、生产构建、Python 编译和差异检查通过；未执行完整测试与浏览器验收。

## v1.4.9 剧情图时间线与伏笔可视化联动（2026-12-18）

剧情工作台侧栏新增时间线与伏笔联动视图，展示事件数量、伏笔回收状态和关联剧情节点；点击条目可定位到对应节点。类型检查、生产构建、Python 编译和差异检查通过；未执行完整测试与浏览器验收。

## v1.4.8 剧情条件组合与跨域一致性报告（2026-12-18）

剧情连线工作台已支持嵌套 `AND`、`OR`、`NOT` 条件树的新增、编辑和保存，旧文本条件继续兼容；新增只读一致性报告接口，检查节点关联、连线端点与条件、故事事件引用、时间线范围/成员和伏笔章节/关联目标，并在剧情工作台侧栏显示摘要与明细。类型检查和 Python 编译通过；完整测试、接口验收和浏览器验收仍未执行。条件执行、时间冲突推理、自动布局、撤销/重做和伏笔/时间线可视化仍属于后续工作。

## v1.4.7 剧情节点时间线与伏笔关联（2026-12-18）

Alembic `0019_plot_reference_targets`、模型、repository、API、工作台与 v17 备份已将剧情节点关联扩展到同作品时间线和伏笔。迁移重建关联表并恢复实体、章节、故事事件、时间线、伏笔五类删除清理触发器；工作台选择器加载两类新目标，导入恢复重映射关联 ID。隔离 SQLite head 迁移、五类触发器、关联写入/删除清理和备份解析通过；未运行完整测试或浏览器验收。跨域一致性报告、条件执行、自动布局和撤销/重做仍属于后续工作。

## v1.4.6 剧情连线声明式条件（2026-12-18）

Alembic `0018_plot_condition_expressions`、SQLAlchemy 模型、repository、API 与剧情图工作台已实现连线 `condition_json` 的受限声明式结构。叶子条件仅允许固定字段与 `equals`、`contains`、`exists`，组合条件支持 `all`、`any`、`not`；旧文本条件继续兼容，服务端只校验和保存，不执行任意表达式。项目备份升至 v16，导出、导入和新副本恢复重新校验条件树。生产构建、Python 编译和隔离 SQLite head 迁移通过；未运行完整测试或浏览器验收。条件执行、时间线/伏笔联动、自动布局和撤销/重做仍属于后续工作。

## v1.4.5 剧情节点跨域关联（2026-12-18）

Alembic `0017_plot_node_references`、SQLAlchemy 模型、repository、API 与剧情图工作台已实现剧情节点到同作品人物/设定、章节和故事事件的关联，保存关系说明与证据，校验作品归属、重复目标和 revision；节点或目标删除时清理关联。项目备份升至 v15，导出、严格校验、导入和新副本恢复支持节点关联及 ID 重映射。生产构建、Python 编译、隔离 SQLite head 迁移和 diff 检查通过；未运行完整测试或浏览器验收。安全条件表达式、自动布局、撤销/重做及伏笔图/时间线可视化仍属于后续工作。

## v1.4.4 剧情图结构分析（2026-12-18）

新增只读剧情图结构分析 API 和工作台状态提示，检测起点、终点、不可达节点、循环节点及缺少条件文本的条件连线。生产构建、Python 编译和 diff 检查通过；未运行测试或完整接口/浏览器验收。条件表达式、跨域节点关联、自动布局、导出和撤销/重做仍未实现。

## v1.4.3 剧情图基础纵切（2026-12-18）

Alembic `0016_story_plot_graph`、SQLAlchemy 模型、repository、API 与剧情图工作台已实现作品内有向节点/连线基础纵切。支持节点类型、等级、状态、位置、连线类型和条件文本，节点位置拖动保存，revision 并发保护，禁止自环；项目备份升至 v14，导入校验剧情图归属和端点并重映射节点/连线 ID。生产构建、Python 编译、Alembic head 和 diff 检查通过；未运行测试或完整接口/浏览器验收。高级条件表达式、跨域关联、图分析、自动布局、导出和撤销/重做仍属于后续工作。

## v1.4.2 伏笔纵切（2026-12-18）

Alembic `0015_foreshadowings`、SQLAlchemy 模型、repository、API 与前端伏笔工作台已实现独立伏笔记录。支持埋设/计划回收/实际回收章节和段落、表层/真实含义、`open`/`partial`/`resolved`/`abandoned` 状态、重要度、作者备注，以及人物/地点/设定、故事事件和时间线关联；列表支持搜索、状态筛选、编辑、删除和计划回收超期提示。项目备份已升至 v13，并在导入时重映射伏笔及关联目标 ID。生产构建、Python 编译、Alembic head 和 diff 检查通过；未运行测试或完整接口/浏览器验收。伏笔图/时间线可视化、Agent 建议和正式回收审批仍属于后续工作。

## v1.4.0 剧情事件与多时间线后端基础（2026-12-17）

Alembic `0014_story_events_timelines` 与 SQLAlchemy 模型/repository/API 已实现事件、同作品实体/章节引用、六类时间线以及有序多线成员；事件记录世界时间和叙事时间，CRUD/排序检查 revision，事件和时间线变更有有限审计。作品备份 v12 导出并恢复这些数据，兼容 v1–v11。生产构建、Python 编译和 diff 检查通过；未运行测试或完整接口/浏览器验收。Phase 5 仍未完成；见 RQ-08、RQ-09。

本轮补充：事件引用已进入世界设定影响分析，实体删除入口保护事件引用和时间线范围，事件删除清理时间线成员；`npm run build`、后端 Python `compileall` 和 `git diff --check` 已通过，未运行测试或完整接口/浏览器验收。

## v1.3.22 Phase 4 引用来源细节

影响分析详情补充人物动态状态、认知、出场、关系的记录字段，并显示规则证据类型、出处章节和作者备注；来源 ID、字段和 revision 作为定位信息保留。无数据库迁移；构建和 Python 语法检查通过，按要求未运行测试或完整浏览器验收。

## v1.3.21 Phase 4 影响候选作者确认

章节正文名称命中可查看上下文并进入世界设定编辑表单，预填章节关联、关系说明和引用证据；表单呈现目标及证据，作者显式保存后才建立结构化关联。分析候选仍只读。生产构建通过；按要求未运行测试或完整浏览器验收。

## v1.3.20 Phase 4 Agent 世界规则核对

选区世界观冲突检查要求作者至少选择一条当前作品世界规则，并将该规则当前未过期的作者正文依据限制数量后加入模型上下文；提示词明确要求逐条核对条件/范围/例外、引用原句且不得将过期/未选择规则当成已检查。建议仅供作者审阅，不修改原文。无数据库迁移；构建与 Python 语法检查通过，按要求未运行测试或浏览器验收。

## v1.3.19 Phase 4 章节正文候选引用

影响分析按当前设定名称精确匹配本作品章节正文，逐章显示首次命中上下文、命中次数、记录 ID 和 revision，并以 `candidate_count` 区分待核验候选。该能力不推断语义关系，不修改正文；原有显式引用与来源追踪保留。生产构建通过；按要求未运行测试或完整浏览器验收。Phase 4 不关闭。

## v1.3.18 Phase 4 显式引用追踪

影响分析响应为每条普通引用和地图绑定补充来源类型、记录 ID、字段及 revision；界面按实际引用类别筛选并显示数量和方向，使用紧凑纵向玻璃镜片。引用详情展示关联条目或章节内容、地图对象和图层信息，条目可直接定位。切换作品及分析对象取消旧请求，防止迟到结果覆盖当前选择。

`npm run build` 通过；按要求未运行测试或完整浏览器验收。此增量只追踪现有领域的显式引用；完整跨域影响图、自动语义判定和审批批量修改仍保留，Phase 4 不关闭。

## v1.3.17 Phase 4 规则证据前端接入

世界知识库规则详情接入正文依据 API，可查看、添加和移除作者标注的章节原文，选择支持/反例/例外类型并添加偏移和备注；显示过期原因，影响分析同时展示正文引用。列表和编辑表单使用紧凑主题玻璃样式。备份导入校验规则快照结构、作品内实体/章节归属和引用原文，恢复时重映射快照中的规则及章节关联；缺少类型标记的既有 v11 快照默认识别为世界规则。

`npm run build` 通过，包含 Next.js 编译和类型检查；未运行测试或完整浏览器验收。自动语义一致性分析、完整剧情/事件领域、跨域影响图和作者审批后的批量修改仍缺，Phase 4 不关闭。

## v1.3.16 Phase 4 世界规则正文证据（未验收）

新增 Alembic `0013_world_rule_evidence`、`WorldRuleEvidence` 模型和 repository API：作者可将规则关联到同作品章节中的连续原文，标注支持、反例或例外，并保存规则快照及规则/章节 revision。创建时校验当前版本和引用文字；`quote_start` 可区分重复原文。规则正文/适用范围/结构条款或章节 revision 改变后，查询及影响分析标示证据过期；普通条目编辑不推进规则专属版本，分类变更后仍可读取旧证据。规则证据进入 v11 作品备份，导入核对所引用章节版本及原文并重映射引用 ID，兼容 v1–v10。

本轮没有运行测试、构建或 OpenAPI/浏览器验收；API 尚未接入前端，证据为作者手动标注，不提供自动语义一致性分析。前端在 v1.3.17 接入。剧情/事件模型、跨域影响图和审批批量修改仍缺，Phase 4 未完成。

## v1.3.15 Phase 4 地图历史增量（阶段继续进行）

在 v1.3.14 地图 CRUD、作品内绑定、受限可编辑 SVG、地图影响引用和 v9 备份基础上，Alembic `0012_world_map_versions` 新建空的 `world_map_versions` 表，不回填迁移前地图状态或伪造历史。地图 update/restore 前保存被替换的当前状态；当前 revision 不列入历史。历史记录的 `source` 表示触发归档的操作，`restored_from_revision` 表示该次恢复的目标 revision。恢复生成新 revision，历史归档、当前状态和审计在同一事务中提交。

地图历史接口支持列表分页、版本详情和按当前 revision 恢复。地图/版本不存在或版本不属于该地图返回 404；revision 过期返回 409；绑定目标缺失或跨作品返回 422。当前地图绑定必须有效；历史快照允许引用已删除目标。

作品备份升为 v10，含 `world_map_versions` 并预览历史数量，兼容 v1–v9。导入时同一地图的 layer/object ID 在当前文档与各历史版本间稳定映射；历史缺失目标保留为按 entity/chapter 类型区分、实际不存在的 archived 引用，不连接源作品或旧项目。恢复含无效历史绑定的地图时仍经校验并返回 422。

Phase 4 继续推进，完整剧情/事件领域、世界规则一致性证据及审批后批量修改仍待完成，不宣告阶段完成。本轮 18 项地图 API、并发/回滚、历史恢复、备份往返、旧包兼容及迁移测试通过；TypeScript、生产构建、Python 编译和 OpenAPI 检查通过。隔离浏览器验证地图保存、只读历史预览、草稿保护、取消/确认恢复与历史刷新，并检查 1440px/1100px 窗口截图。全量后端 111 项中 110 项通过；1 项人物建议夹具错误已在未修改的 v1.3.14 源码中复现，未作为本轮地图回归引入。

## v1.3.13 人物领域已实现范围

人物动态状态、自定义变量、认知边界、实际/计划出场、双方独立认知的关系、领域历史与恢复、人物分析报告和持久化状态建议已实现。Agent 建议由作者采纳或忽略，基于旧 revision 的建议不能直接采纳；结构化记录执行作品隔离并进入项目备份。下方旧版本记录仅作历史状态，不再据此把上述基础记录标记为未实现；完整跨域剧情链路、批量审批和最终全旅程验收仍保留。

## v1.3.12 Phase 2 代码交付

历史 v1.3.12：章节版本、编辑器选区 AI、上下文选择/容量预览、目录排序/搜索和 v5 JSON/ZIP/Markdown/TXT 导入导出已实现并推送。用户要求跳过验收，因此当轮验证状态未确认，不能以推送代替验收；人物基础领域已在后续 v1.3.13 落地，地图历史与 v10 备份增量见上方。

## v1.3.11 当前增量

Agent 生命周期及成果采用已接入 backend/app/repositories/system.py 和 UnitOfWork；原子状态/采用更新保护并发、取消与审计事务一致性。77 项后端测试、TypeScript 检查和生产构建通过，包含 10 项新增并发/回滚/中断/结构化上下文测试。2527 服务保持可用，当前健康版本为 v1.3.11。固定角色协作不等于可配置 Agent、权限、提案审批或持久恢复工作流；备份/初始化和完整安全要求仍待推进，Phase 1 不关闭。下方旧版本记录仅作历史证据。

## v1.3.10 当前增量

RQ-03/RQ-21/RQ-23：新增系统数据仓储（backend/app/repositories/system.py），作者资料、模型设置、初始化/统计与审计查询接入 UnitOfWork。原子条件更新保护作者资料并发，业务和审计共同回滚；设置审计不含密钥或配置内容。67 项后端测试、TypeScript 检查和生产构建通过，2527 同源健康检查为 v1.3.10。Agent 生命周期、备份、初始化及完整权限尚未全部迁移或完成，Phase 1 保持进行中；后文旧版本记录为历史证据。

## v1.3.9 当前增量

前端开发、生产与双服务启动入口统一为 2527，后端保持 8787；健康检查与 OpenAPI 版本共用后端版本标识。59 项后端测试、TypeScript 检查和生产构建通过，既有前端进程保持运行。当前 README 保留开发中标识；下方 v1.3.5 记录为历史证据。Phase 1 继续推进剩余领域仓储、事务与完整安全能力，不关闭阶段。


## v1.3.5 范围与验证状态

本轮版本 v1.3.5，2026-12-14。在 v1.3.4 人物档案基础上，增加 OCEAN 五维记录、章节证据、人格历史及独立恢复；Alembic 增量迁移并将作品备份升至 v4，兼容 v1–v3。按 2026-12-13 用户指示撤销 DOCX 中的作品模板功能：全部模板 UI、新建/修改处理及活动 `/api/project-types` 端点退役；既有元数据仅供旧备份兼容保留，不做破坏性迁移。原 36 步编号不重排，第 2 步标记撤销，其余 35 步保留。

本轮后端 59 项测试与 `npm run typecheck` 已通过；`npm run build` 和本轮人物 UI 浏览器验收待完成。v1.3.4 的浏览器抽查结果保留为历史证据，不替代本轮验收。全量浅深主题与所有控件键鼠验收仍未完成。此前的真实 OpenMinds 流式调用作为 v1.3.2 阶段证据。动态心理/关系模型、地图/SVG 及全需求 journey 未完成；Phase 1 和 Phase 3 不关闭。

## 基线与状态规则

当前矩阵按 v1.4.20 工作区准备；需求源 work/development-spec.txt，追踪 27 部分、原 36 步最终验收和 24 项交付物。完整 DOCX 来源需求仍未完成，明确撤销的作品模板需求除外；Phase 0 文档基线已建立，其他阶段按实际代码和验收状态保留缺口。

历史版本的测试数量、构建或浏览器结果仅是对应版本证据。本轮全量测试、迁移兼容、类型检查、生产构建及交互验收由主代理集成后补充；文档中的实现范围不等于测试已通过，亦不覆盖尚缺的权限、审批、完整领域或 DOCX journey。

“部分”表示有实际功能但未满足整项验收；“未实现”表示无对应实现；“待验收”不得当作通过。桌面用户优先，desktop only；移动端不列为交付项。历史模板 schema 是受控 typed 定义列表，不是通用 JSON Schema；最新用户指示明确撤销模板范围，其旧数据只为兼容。其它 DOCX 范围不因分期删除。

## 27 部分逐项追踪

| ID / 源章节 | 必须保留的验收范围 | 当前现状 / 缺口 | 阶段 / 验收方式 |
| --- | --- | --- | --- |
| RQ-01 / §1 产品定位 | 作品、人物心理、世界地理、分支剧情、故事时间、伏笔正文、Agent 团队/工作流、审批、版本、研究/知识与分析须有真实跨域连接；桌面/本地优先、作者决策、Schema 扩展、重要变化可追溯，不得用静态页冒充。 | 已有作品/人物/世界/地图/事件/时间线/伏笔及剧情图持久化连接、白名单条件只读评估、结构/一致性报告、历史恢复和 v21 备份；Agent 档案/固定运行已连接。团队权限、提案/工作流、研究、完整跨域约束与 journey 仍缺。 | Phase 0–10；完整 journey 与跨域 FK/导航验证。 |
| RQ-02 / §2 开发前检查 | 目录、依赖、前后端/API/数据/配置/Git 审计；保留视觉和技术栈，文档/恢复/测试/diff 留证。 | Phase 0 十份文档与需求矩阵已建立；v1.2.0 按实际代码和工具验证更新，不以文档替代产品验收。 | Phase 0 文档完成；所有工程阶段继续遵守审计与验证要求。 |
| RQ-03 / §3 技术与架构 | 延续 Next/React/TS/Tailwind、FastAPI/Pydantic；SQLAlchemy/Alembic、SQLite 默认、未来 PostgreSQL；本地文件/备份、Provider adapter、FTS5/向量接口、SSE、后端分层。 | 写作、人物/世界、地图/规则证据、事件/时间线/伏笔/剧情图及 Agent 档案已有 ORM/repository/UnitOfWork；迁移 head 为 `0045_plot_node_notes`，新增卷、章节归属、报告表、跨库索引和实验分支，并发 SQLite 升级使用 `BEGIN IMMEDIATE`；备份与部分路径保留 raw SQL。Provider 支持 Responses/Chat Completions、流式/非流式和命名密钥引用；实体、决策、研究资料、章节、剧情节点与剧情线支持 FTS5 和向量接口；实际向量服务、完整持久任务、完整分层和 PostgreSQL 验证仍缺。 | Phase 1 进行中；后续 Phase 6 扩展 provider/workflow，Phase 9 search；继续迁移剩余仓储并补领域模型。 |
| RQ-04 / §4 作品管理 | 保留作品字段/生命周期、归档/复制/导入导出/备份；作品题材 genre。**作品模板、内置/自定义模板、typed fields、图标/默认模块/章节及 Agent/workflow 模板均按 2026-12-13 最新用户指示撤销，覆盖 DOCX 中相应要求。** | v1.2.0 曾有模板 CRUD 与字段验证；v1.3.0 不再提供模板 UI、作品请求处理或活动 `/api/project-types` 端点。旧表/列和值保留供旧备份兼容，不执行删表/删列/清空迁移；兼容恢复待后端实现及验证。genre 仍支持玄幻、言情、都市和自定义。 | 旧模板功能撤销；v1.3.0 验证模板入口/请求/路由/OpenAPI 已退役、旧库/旧包数据完整。Phase 2 只保留作品生命周期、编辑器和完整数据交换，不扩展模板。 |
| RQ-05 / §5 Agent Studio | 无限量自定义 Agent/Provider/密钥引用/模型参数、行为与分层记忆/能力；每次工具检查 RBAC+capability；Agent 团队职责/依赖/并行/失败策略；结构化上下文任务；七阶段 Book Blueprint、分块审批/重生成/拒绝/保存、任务持久化中断恢复。 | 全局/作品级 Agent 档案 CRUD、作品筛选、运行时跨作品档案拒绝、固定角色运行快照、受限模型参数与 stop/retry/continue 已实现；Provider/命名密钥引用、只读上下文 capability、合格无图 run 的独立续跑、团队顺序依赖调度和 `read_story_graph` 独立于人物读取已实现。团队成员只收到可访问的直接依赖产物，continue 失败策略跳过失效依赖分支并保留独立成员；团队可有限并行；工作流 DAG、六阶段生成与第七步作者确认支持持久化与中断恢复。正式快照可按条新建世界观、地图、角色、人物关系、剧情线、剧情节点、连线、故事事件、时间线、伏笔、分卷和章节大纲，并单独确认节点、计划出场与事件的章节分配。 | Phase 6–8 部分实现；身份/团队 ACL、逐工具授权、分层记忆、团队恢复、其余跨域采用与完整验收仍缺。 |
| RQ-06 / §6 人物 | 可扩展基础档案；14 区域人物详情工作台；荣格八功能含证据且不宣称科学测量；分离 OCEAN 数值/证据/历史与独立八字历法时区模块；自定义动态心理状态/快照/原因；实时位置/时间/阵营/行动/目标/心理/知道与不知道/关系/事件/下次出场；交互且允许双方认知不同的关系图/历史。 | v1.3.13 已实现状态/自定义变量、认知、出场、双方认知关系、领域历史恢复、分析报告、持久化状态建议及作者采纳/忽略，支持 revision、作品隔离和备份。已有档案/荣格/八字/OCEAN 保留；八字不自动排盘。完整剧情事件跨域联动及全工作台最终验收仍保留。 | 基础人物领域已有代码；后续按真实交互、归属、历史和备份往返验收，不将静态文档更新视为验收证据。 |
| RQ-07 / §7 世界观 | 分类/状态/范围/关联/版本知识；可编辑矢量地图 SVG/底图导入、绘制/编辑/缩放/平移/图层/撤销重做/导出；独立特征及地理/行政/政治/文化/历史/剧情/自定义图层；区域实体绑定；结构化世界规则；变更影响列出相关对象但作者批准后才更新。 | 蓝图初始地图建档、地图 CRUD/绑定/历史恢复、受限 SVG、规则正文证据及过期界面、引用来源追踪和正文候选作者确认已有实现；事件引用/剧情节点已有基础跨域连接，v21 备份继续保留地图历史及规则证据。自动语义一致性、完整跨域影响图、审批批量修改及最终验收仍缺。 | Phase 4 继续进行；代码增量已交付，完整阶段验收仍保留。 |
| RQ-08 / §8 剧情 | 有向图、多前驱汇合、多剧情线归属；完整节点字段/类型/等级、自定义级别；连接/分支合并/条件/互斥/平行线/多结局/布局/导出/撤销重做；安全声明式 AND/OR/NOT；一致性报告提供节点证据。 | 已有蓝图节点与有向连线建档、剧情线管理/节点多线归属、图 CRUD/跨域关联、条件白名单只读评估、结构/一致性分析、自动布局、JSON/SVG 导出及会话位置撤销。0025 增加节点/连线持久历史、expected_revision 恢复及已删恢复，v21 备份含历史与 ID 重映射；不等同全图操作级撤销栈。已支持按作品自定义五级名称、排序和样式、四项节点备注与节点复制。完整人物/地点约束及 Phase 5 验收仍缺。 | Phase 5 进行中；按图编辑、多线关联/筛选、合流分支、恢复/并发和安全条件验收。 |
| RQ-09 / §9 故事时间线 | 分开故事世界时间、读者叙事次序、作者创作时间；全局/人物/地点/剧情/事件/平行线、闪回/预叙/跳跃；事件可属多线；能检测冲突且出生/死亡/移动/事件参与一致。 | v1.4.16 修复剧情线时间线使用独立 `StoryPlotLine` ID，并在备份导入时校验及重映射；旧实体 ID 范围保持可读/可编辑，受时间线引用的剧情线受删除保护。正式蓝图的事件与多线建档、时间语义字段和只读 `timeline-conflicts` 已实现；已覆盖显式人物出生/死亡/参与关系的世界排序只读检查；多边界、缺值和同序保留人工核对。已覆盖显式移动链及地点歧义提醒，不推断未记录行程；完整时空推理与阶段验收仍缺。 | Phase 5 部分实现；仍需完整时空场景、前端时间线与阶段验收。 |
| RQ-10 / §10 伏笔 | 独立记录标题/描述/埋设和回收章节段落/表层和真实含义/人物剧情关联/状态/重要度；列表、图、时间线、超期提示和 Agent 建议；正式回收不可由 Agent 自行确认。 | 正式蓝图未回收伏笔建档、`foreshadowings` 模型/CRUD、章节段落和实体/事件/时间线关联、搜索/筛选/编辑/删除/超期提示、伏笔关系网和章节时间线已有实现，纳入 v21 备份及副本 ID 重映射。Agent 建议未实现，正式回收须作者保存，不能以 Agent 输出代替确认。 | Phase 5 部分实现；验证全字段关联、超期报告有证据、后续 Agent 建议不改变正式状态。 |
| RQ-11 / §11 编辑器 | 保留现有 editor；Markdown/富文本、自动和手动保存、统计、目录/段落定位/全文 search/hotkey/fullscreen/multiview/reorder/diff/history/restore；选中文字 AI 辅助并接受/部分接受/拒绝/编辑/重生成；正式保存记录来源；乐观锁及恢复新版本；用户选择上下文并看来源/长度/token estimate/排除项。 | v1.3.12 已有章节版本/标记/差异/恢复、排序/搜索、选区 AI 审阅和上下文容量预览；v1.5.2 按用户新增要求支持选区 AI 临时图片输入与作者审核。§11.4 已接入显式剧情线、时间段和按修订勾选的研究资料、来源预览、容量及版本校验。全量交互和 Phase 2 作品资产往返验收仍需后续核对。 | Phase 2 已推送功能持续扩展；细项验收状态以本轮测试与后续文档清单为准。 |
| RQ-12 / §12 知识与研究 | 作品内部知识与外部研究分区；支持 Markdown/TXT/PDF/DOCX、标签/分类/引用/关联；SQLite FTS5 与向量 provider/interface 演进；正式/待确认/外部资料区分，引用不自动成为 canon。 | 作品隔离的研究库已支持四种文件导入、分类、标签、摘录定位、关联与失效标记。章节、剧情线、剧情节点、知识实体、研究资料与决策支持来源和类别交叉筛选，跨库 FTS5 和字面检索可用，支持注入向量、混合检索与重排实现。协作只向有权限且模型可用的角色发送作者勾选的资料，外部与待确认资料不会自动转为正式设定。 | Phase 2 项目知识基础；Phase 9 研究库/检索。上传、隔离、索引及 v22 资料恢复已测试；未配置实际向量服务，历史稿和实验分支不进入当前检索。 |
| RQ-13 / §13 提案审批 | 提案含 agent/task/目标/修改类型/原因/前后内容/证据/时间/状态；支持 approve/reject/revise/partial/reanalyse；apply 校验 revision；批量逐项审批，不能任务级隐式全批。 | 章节提案已持久化，支持最多 3 份建议对照、逐段取舍、逐项审批、冲突锁定、模型复核、替代再审、原文证据、否决去重、决策留档和有限审计。 | Phase 7 进行中；其他资源与完整阶段验收尚缺。 |
| RQ-14 / §14 工作流 | 持久化任务分配/依赖/顺序/并行/条件/失败重试/取消/暂停/恢复/超时/日志；Agent Task、User Approval、Condition、Parallel、Merge、Search、Retrieval、Report、End 节点；可视化编辑、校验、拒绝环依赖/越权节点，重启可恢复。 | 作品级 DAG 定义、画布、运行/任务/日志、授权与依赖校验、审批及暂停恢复已实现；蓝图独立保存阶段结果并支持重试。 | Phase 7–8 部分实现，仍需通用授权、跨域审批与系统验收。 |
| RQ-15 / §15 分析中心 | 写作目标/字数/频率/章节；人物出场/篇幅/关系/弧光/状态；剧情线/节点/转折/分支/伏笔/停滞；节奏/冲突密度/视角/对话比例/场景切换；依据可解释，Agent 报告可存档比较追踪。 | 已按作品提供四类真实指标、统计方法、章节依据、快照导出和卷结构管理；弧光仅展示原文，未自动推断进度。 | Phase 9 部分实现；七范围报告已支持存档、比较和追踪，待外部模型验收。 |
| RQ-16 / §16 决策记录 | Decision Log 记录原始/修订设定、原因/作者决定/人物章节节点提案关联及 Accepted/Rejected/Revised/Superseded；Agent 可查历史，不能无新证据重复推翻否决。 | 同书决策检索、历史替代链、四类关联、审批留档、授权摘要与作品包决策往返可用。否决拦截按规范化文本和原文证据判定，不推断语义。 | Phase 9；已测重复建议和新证据例外，跨资源审批仍缺。 |
| RQ-17 / §17 平行世界 | Branch/Fork/Merge、替代命运结局、隔离比较和独立 Agent 分析；实验变更不进入正式世界，合并前作者显式选择/审核。 | 已支持同书隔离快照、复制下游剧情、人物命运与结局试写、三方及跨分支比较、逐条确认更新基线与合并。独立 Agent 分析只取最新实验稿和内部连线，按分支修订追踪。 | Phase 9 部分实现。已测同书与跨书隔离、冲突、并发、拒绝未确认合并及事务回滚。 |
| RQ-18 / §18 工作台/导航 | 全局 dashboard/Agent/workflow/研究；项目全部领域导航与活动/审批/冲突/失败/伏笔汇总；系统模型/权限/工具/存储/备份/审计/外观设置。 | 人物、世界/地图、剧情/时间线/伏笔与 Agent 档案已有实际 API 界面，剧情页新增对象历史和已删除入口；提案和操作记录已接入；工作流、整书蓝图与人物关系建档、创作分析与分卷、研究资料库与创作决策已接入，完整活动汇总、审计管理和跨域 dashboard 未完成。规划页共享书籍选择器默认选系统第一本书。 | Phase 1–9 分期验收；本轮历史/恢复交互由主代理验证，其余原型不得当作持久化功能完成。 |
| RQ-19 / §19 视觉/交互 | 延续沉浸、克制的现有风格，局部 Liquid Glass，编辑可读，动效适度/尊重 reduced motion；桌面目标 Mac/Windows 大屏 1440/1600/1920；控件、菜单、表单、加载/空/错状态行为真实。按用户指示 desktop only，不要求手机 UX。 | 保留桌面风格和紧凑玻璃控件，工作台与编辑器已验证 320–1920px 的 12 档窗口宽度、导航焦点、抽屉切换和历史面板；未逐页证明所有按钮可用、无障碍/键盘/reduced-motion 或所有页面状态达标。 | 每个 UI 阶段；用真实桌面尺寸与键鼠流程检验，不以手机布局取代桌面交互。 |
| RQ-20 / §20 数据模型 | 保留完整 User/Project/Member、ChapterVersion、人物心理/状态/关系、知识、世界地图、剧情时间线、Agent/权限/团队/DAG、提案/审计/决策、研究/备份/event 模型要求，FK/版本/删除/迁移规则可验证；遗留模板元数据仅为旧备份兼容。 | 0001–0028 已建人物领域、地图/规则证据、事件/时间线、伏笔、剧情图/多线归属/历史、章节删除归档、Agent 档案/Provider/运行快照和有限只读上下文能力；历史迁移不补造旧状态。已补团队/DAG、章节审批、研究、决策、分卷、报告、检索与实验分支。成员身份、通用工具授权及完整多态约束仍缺。 | Phase 1 与后续阶段按保留范围持续验收；本轮迁移/隔离/往返结果待主代理补充。 |
| RQ-21 / §21 安全可靠 | 认证/项目隔离/Agent 权限/密钥/参数/尺寸/限流/上传/路径/日志/事务/并发/恢复/备份/审计及 prompt injection 边界。 | error/request ID、3 MiB/10 MiB 限制、类型 revision、备份结构/关系/副本事务、有限 audit 已实现。无认证/ACL、key 静态加密、通用逐工具授权；Agent context capability 仅作局部运行过滤；全局限流、完整上传与日志审计、DAG 恢复。整库迁移备份含敏感原库数据。 | Phase 1 仍进行中；Phase 6–7 工具授权和审批；Phase 10 全面安全验收，不因局部已测而删除剩余要求。 |
| RQ-22 / §22 导入/导出 | JSON/Markdown/TXT/ZIP 完整包含 manifest、各领域对象、versions/assets；校验 schema/完整性/重复 ID/冲突预览与显式处理，无默认覆盖。 | 作品包 v27 兼容 v1–v26，纳入整书蓝图草稿及正式快照、节点备注、剧情等级、决策历史、证据与关联、实验分支与修订、卷、资料和引文，保留节点/连线历史及已删除身份；导出/导入校验快照与外层身份/归属/revision、位置、端点、关联类型。新副本重映射活动/已删除对象、历史/关联/剧情线/端点和等值条件目标；缺失历史目标为独立归档引用，旧包不补造历史。排除全局 Agent 档案、凭证及 runs/tasks；未来领域、附件和完整往返验收仍缺。 | 已建模范围按版本持续交付；已验证兼容、损坏包拒绝、事务回滚和 ID 隔离。 |
| RQ-23 / §23 测试质量 | 后端/前端/集成/API/db/provider/授权/审批/版本/audit 全矩阵；TS/lint/build/migration、真实场景验证，mock 不冒充生产。 | 剧情历史专项、迁移、备份与既有回归代码随实现更新；本轮 Python 类型检查、后端和前端测试、ESLint、TypeScript、生产构建及模拟模型联调已通过，完整外部模型验收尚待完成。既有版本测试数量不作为本轮证据，未验证项不标通过。 | 每阶段补真实证据；Phase 10 完整矩阵及原 36 步编号（其中第 2 步撤销）。 |
| RQ-24 / §24 分期交付 | Phase0审计；1架构/DB/错误/备份/项目；2编辑/交换；3人物；4世界地图；5剧情时间线；6Agent权限；7审批工作流；8Blueprint；9高级功能；10全验收，逐阶段留证。 | Phase0文档完成；Phase1迁移/错误/备份/有限审计有 v1.2.0 历史交付记录，但 ORM/完整安全与阶段验收未完；作品模板范围已依最新指示撤销。Phase2–10 其余保留范围继续追踪。 | Phase1仍进行中；不能以版本1.2.0或历史33 tests关闭整阶段。 |
| RQ-25 / §25 最终场景 | 原 36 步：自定义作品模板（原第 2 步，**按最新用户指示撤销**）、权限团队、Blueprint、人物心理/关系/地图/剧情/时间线/伏笔、提案diff/批准/新版本/审计/恢复，完整导出后在空测试库重导入验证。 | 类型模板创建/使用不再是验收目标。已验证手工跨域建档、JSON/ZIP 分别空库恢复和模拟模型的六阶段蓝图、分批创建地图、人物关系、多线节点与分支汇合、事件与双线、分卷与章节、伏笔、章节分配、第三章审稿审批和双格式空库恢复旅程；完整领域/审批/整书链路未实现，不能判定整旅程通过。模板旧库/备份兼容是单独新增的 v1.3.0 验证项。 | Phase10保留步骤编号 1–36，第2步标记“已撤销/不适用”，逐项实际执行其余35步及新增兼容验收。 |
| RQ-26 / §26 交付物 | 保留24项源码/模型/迁移/Agent权限/workflow/各域UI/交换/测试/OpenAPI/文档/环境模板及可选Docker。 | 已有工作台、API、SQLAlchemy连接、Alembic迁移、类型/备份、局部测试与文档；完整域、ORM、权限/工作流、全量交换/测试矩阵未完成。 | Phase10逐项文件与真实行为验收，Docker按适用性决定。 |
| RQ-27 / §27 工程边界 | 不删功能/改定位/静态冒充（**最新用户明确撤销的作品模板除外**）、不绕权限审批、revision不可忽略；困难记录方案；测试失败不声称完成。 | v1.3.0 文档范围遵循本次明确撤销指示；完整 DOCX 来源需求其余部分持续保留。代码行为、旧备份兼容及新增 UI 待验收。 | 全阶段核对实际 diff、负例、并发、测试与完成状态。 |

## 最终验收场景 36 步

以下步骤均为 Phase 10 必验项目。状态表示审计时的功能覆盖估计，不等同测试执行结果；部分实现步骤仍须验证真实数据库操作及场景链路。

| 步骤 | 可验收动作 | 审计状态 / 证据或缺口 |
| --- | --- | --- |
| 1 | 创建新的小说作品 | 两条 API 旅程均在空库创建自定义题材作品；不恢复已撤销的模板。 |
| 2 | 使用自定义作品模板 | **按 2026-12-13 最新用户指示撤销，不再适用。** v1.2.0 曾有相关 CRUD/测试记录，仅为历史，不作为 v1.3.0 目标或验证。旧备份中的模板元数据兼容另行验收。 |
| 3 | 输入一句话故事创意 | 蓝图支持创意、梗概、世界资料、人物草案与自定义要求，创建草稿不调用模型。 |
| 4 | 创建主编 Agent | test_agent_journey.py 创建主编档案，作为审稿团队负责人并负责蓝图创意与审查。 |
| 5 | 创建人物分析 Agent | 旅程创建人物分析档案，单独接收授权的心理资料；独立分析端点另行验收。 |
| 6 | 创建世界观 Agent | 旅程创建世界观档案，验证其只接收选定设定，不读取章节或未授予的资料。 |
| 7 | 创建剧情架构 Agent | 旅程绑定规划档案生成剧情与章节草稿，验证团队任务仅取得指定事件。 |
| 8 | 为每个 Agent 分配不同权限 | 部分：Agent Studio 可配置受限只读上下文 capability，运行时按快照和本次手选内容过滤；未实现用户/团队隔离、资源身份校验或通用逐工具授权。 |
| 9 | 创建 Agent 团队 | 已部分实现：团队 CRUD、职责/依赖配置与无环校验可用；v1.5.9 工作台可选团队并按依赖顺序运行，冻结团队配置，限制直接依赖产物，continue 失败时跳过依赖分支。v1.5.14 增加团队管理与有限并行；身份/ACL、团队恢复、完整 DAG 和安全验收仍待补。 |
| 10 | 启动整书框架生成任务 | 经作者确认后执行六阶段任务。测试覆盖模型 HTTP 模拟响应及阶段保存，不代表真实外部模型质量。 |
| 11 | Agent 建立初始世界观 | 已验证模拟生成地点、发布、按条确认入库和重复阻止；不自动建地图。 |
| 12 | Agent 建立人物档案 | 已验证模拟生成角色、预览字段、作者勾选并确认后写入待确认档案。 |
| 13 | 生成荣格八维、大五人格分析建议 | 部分：正式蓝图的荣格/OCEAN 建议可随人物写入备注，不自动评分；观察与证据可保存，人物分析报告及持久化状态建议已有实现；通用逐字段审批尚未实现。 |
| 14 | 创建人物关系网络 | 部分：正式蓝图先建双方再确认关系，双方独立认知、关系界面及历史恢复已实现；完整跨域关系联动仍待验收。 |
| 15 | 生成世界地图初始数据 | 部分：模拟模型从世界观模块生成区域、地点与绑定，作者确认后可创建分层地图；外部模型及完整场景待验收。 |
| 16 | 创建主线和多条支线 | 部分：正式蓝图支持勾选新增主线和支线，模拟旅程已验证一主两支。已有节点多线归属和按线筛选；多结局生成流程与完整验收仍未实现。 |
| 17 | 生成多分支剧情图 | 部分：模拟蓝图已建四节点、四连线及多线归属，验证单根分支汇合、无环及全图可达。已有有向节点/连线、允许多条入边、拖动/自动布局、结构分析、跨域关联、受限条件编辑/只读评估、JSON/SVG 导出、会话位置撤销，以及节点/连线历史和已删恢复；v21 备份含历史与重映射。已支持按书自定义等级、四项节点备注和节点复制；全图操作级撤销和完整验收仍缺。 |
| 18 | 建立故事时间线 | 部分：已验证模拟蓝图建立两事件及全局、人物双线；事件与六类时间线的 CRUD、范围/有序多线成员、关联目标和前端编辑/重排已实现；v1.4.11 增加作者时间、叙事模式、世界/叙事顺序及只读冲突报告，v19 备份兼容。已验证显式出生/死亡/参与关系检查、可定位冲突、JSON/ZIP 恢复重算及并发草稿保护。已验证显式移动起终点与同序地点提醒；完整时空场景与阶段验收仍未完成。 |
| 19 | 建立伏笔记录 | 部分实现：已验证模拟蓝图新建未回收伏笔、人物改名和三类关联；已有模型、CRUD、章节/段落、关联目标、状态/重要度、超期提示、工作台和 v13+ 备份；v1.4.13 增加共享关联目标关系网与章节埋设/回收时间线。Agent 自动审查、作者审批建议和完整验收仍未完成。 |
| 20 | 生成章节大纲 | 部分：蓝图卷章可生成、审阅、发布与分批建档，保留初始章及新章首版摘要；可单独确认节点、事件关联和人物计划出场。完整整书验收待完成。 |
| 21 | 作者审核初始框架 | 可单项或批量接受、拒绝、按段修订、重生成和选择发布；逐项建档独立确认，不覆盖正式数据。 |
| 22 | 作者修改一名人物 | 部分：档案/荣格/八字/OCEAN、动态状态、认知、出场、关系及建议已持久化，支持 revision、历史恢复与备份；test_agent_journey.py 已在建档后修订一名人物并保留心理备注，完整场景链路待验收。 |
| 23 | 人物关系网络同步显示相关变化 | test_agent_journey.py 验证改名后两端均返回新姓名，test_project_journey.py 核对恢复副本中的关联；图形交互与实时刷新仍需独立验收。 |
| 24 | 作者打开地图编辑区域 | 部分：已在 Chromium 打开蓝图新建的地图，编辑保存并核对历史；模拟旅程还验证了区域备注修改及恢复后的地点绑定。地图对象绘制/编辑、图层、缩放/平移、会话内撤销重做、底图与受限可编辑 SVG 导入、导出、持久化及服务器版本历史/恢复已交付；规则正文依据前端已接入，影响分析支持实际引用类型筛选、来源追踪和地图对象详情；完整剧情/事件关联、自动一致性分析、审批批量修改与最终场景验收仍待完成。 |
| 25 | 作者修改一个剧情节点 | 部分：Chromium 与模拟旅程均已修改蓝图节点并核对历史及多线归属。支持节点创建/编辑/拖动、多剧情线归属、人物/设定/章节/事件/时间线/伏笔关联、白名单条件与只读评估、联动视图及历史恢复；revision/expected_revision 防并发覆盖。完整跨域证据旅程仍待验收，不再将条件与时间线联动标未实现。 |
| 26 | Agent 对第三章进行连续性审查 | 五角色团队以二、三章审查道具矛盾，检查逐角色取材、上游隔离与越权拒绝；仅模拟模型 HTTP 响应。 |
| 27 | Agent 提交正文修改提案 | 从已完成的 writer 任务显式创建第三章提案，校验任务角色和证据；无自动提交或隐式写入。 |
| 28 | 作者比较修改前后文本 | API 旅程验证修订差异；浏览器核对四处修改，保留原文和采用建议会同步更新最终稿。 |
| 29 | 作者批准提案 | 浏览器逐项批准；API 旅程验证过期冲突与复核生成新提案，复核不直接更新正文。 |
| 30 | 系统创建新的正文版本 | 隔离 API 和浏览器联调均验证批准后第三章生成第 2 版，来源 Agent。 |
| 31 | 审计日志记录操作 | 部分：audit_events 记录有限保存/提案/资料/备份事件，可按作品翻页与导出脱敏摘要；无完整actor/审批链/防篡改。 |
| 32 | 作者恢复之前的版本 | 隔离 API 与浏览器均验证将第 1 版恢复为第 3 版，原文一致，旧版不删除。 |
| 33 | 系统保留全部版本历史 | 章节完整版本、已建模领域历史与章节删除归档已存在；0025 不回填迁移前剧情历史。尚未覆盖未来所有领域，完整保留/迁移旅程仍待验证。 |
| 34 | 导出完整作品 | 模拟蓝图旅程已导出 v27 JSON/ZIP，含蓝图草稿和正式快照、节点备注、剧情等级、决策历史、证据与关联、实验分支与修订、卷、研究资料、引文、剧情历史和已删除记录、SHA-256 manifest；凭证/全局档案/run 排除，未来领域、附件及全量往返仍待实现/验收。 |
| 35 | 清空测试环境后重新导入 | 手工和模拟蓝图旅程均将 JSON 和 ZIP 分别导入独立空库，验证预览不写入、全新 ID、蓝图清空分工、外键与历史恢复；不清除真实工作区。 |
| 36 | 验证人物、剧情、地图和正文数据完整 | test_project_journey.py 验证两种格式的蓝图草稿与发布内容、正文历史、人物心理与关系、地图绑定、剧情图、时间线及伏笔；test_agent_journey.py 另验证分支汇合、双向关系、地图绑定、事件引用及双线成员、伏笔和三类关联、节点历史、决策证据、一卷三章八版历史、三项计划出场及节点和事件章节引用、第三章三版非空正文。尚非全领域自动生成与恢复。 |

## 24 项最终交付物清单

| # | 交付物 | 当前状态 |
| --- | --- | --- |
| 1 | 完整前端源码 | 工作台、章节、人物、世界观、地图、剧情、提案、蓝图、研究等界面和原型已存在；多个领域交互未接持久化后端，完整键鼠/无障碍验收未完成。 |
| 2 | 完整后端源码 | 有 FastAPI 基线；全领域 API/service/权限未完成。 |
| 3 | 数据库模型 | 当前表已有 SQLAlchemy 映射；写作 CRUD 用 ORM 仓储/UnitOfWork，其余 API 部分使用 raw SQL；完整领域模型未实现。 |
| 4 | 数据库迁移 | Alembic 0001–0045 已落盘，head 为 `0045_plot_node_notes`，已接入章节提案、复核运行、持久工作流、蓝图、授权快照、研究资料、创作决策、卷结构、分析报告、跨库索引、实验分支与分支报告；含 Agent 档案/Provider/运行快照、剧情历史、档案作品归属、default-deny 上下文 capability 及 run 恢复元数据。迁移前 run 的图片/恢复标志均为 false，因此历史 run 默认不可续跑。Phase 10 升级/数据保留旅程仍需完整验收。 |
| 5 | Agent 系统 | 全局/作品级档案 CRUD、固定角色绑定/运行快照、受限模型参数/失败策略、上下文 capability 过滤及部分成功成果采用已有实现；命名 Provider/密钥引用已实现；身份/团队边界、通用逐工具授权、分层记忆与恢复仍缺。 |
| 6 | 权限系统 | Agent run 已实现受限只读上下文 capability 过滤；用户身份认证、团队/资源授权和通用逐工具检查未实现；见 AGENT_PERMISSION_MODEL.md。 |
| 7 | 工作流系统 | 已支持顺序与并行团队运行、可视化 DAG、人工审批、日志与中断恢复；完整授权和验收仍待完成。 |
| 8 | 地图编辑器 | 蓝图生成分层初始地图、地图 CRUD、绑定及服务器历史/恢复已交付；本轮专项测试及隔离浏览器保存、预览、草稿保护、恢复流程通过，完整领域验收保留。 |
| 9 | 剧情图编辑器 | 已有蓝图节点与连线建档、独立剧情线/多线归属、节点/连线编辑、跨域关联、条件编辑/只读评估、结构/一致性报告、自动布局、JSON/SVG 导出、会话位置撤销及持久历史/已删恢复；已支持按书自定义等级、四项节点备注和节点复制；全图操作级撤销及完整验收仍缺。 |
| 10 | 人物管理系统 | 档案/荣格/八字/OCEAN、动态状态/变量、认知、出场、关系、领域历史、分析报告及状态建议已实现并支持备份；完整剧情/事件联动及最终验收仍保留。 |
| 11 | 小说编辑器 | 已有 Markdown 编辑器；完整需求见 RQ-11。 |
| 12 | 数据导入导出 | 当前已建模作品 JSON/ZIP/Markdown/TXT 及新副本恢复；v28 纳入伏笔直接剧情关联、整书蓝图、节点备注、剧情等级、决策与关联、实验分支与修订、卷、研究资料和引文，兼容 v1–v27；其他领域/附件及全量往返尚未完成。 |
| 13 | 自动化测试 | v1.7.9 隔离验证：后端 840 项、2,248 项子测试、前端 267 项、ESLint、TypeScript、生产构建和 mypy（含未标注函数体，140 个文件）通过。完整需求矩阵尚未验收。 |
| 14 | OpenAPI 文档 | FastAPI 可生成 /docs、/openapi.json；内容限现有 endpoints，完整 API 未实现。 |
| 15 | README.md | 仅保留当前功能与部署说明。 |
| 16 | INSTALLATION.md | 已记录 2527/8787 本机运行、自动迁移、迁移前数据库快照与作品备份兼容；包含开发依赖、ESLint、类型检查和自动化测试步骤。 |
| 17 | DEPLOYMENT.md | 记录 loopback 限制及本机部署；公网部署不支持。 |
| 18 | API_SPECIFICATION.md | 已同步 v1.5.4 Provider-aware 图片可用性、v1.5.3 命名 Provider routes/密钥边界、Agent capability、临时图片请求和历史恢复端点。 |
| 19 | DATABASE_SCHEMA.md | 已同步至 0046，包括伏笔剧情关联、节点备注、剧情等级、创作来源索引、Agent Provider 表/外键、运行快照、默认空 capability、图片请求不落库和 v27 副本映射。 |
| 20 | AGENT_PERMISSION_MODEL.md | 记录已实现的 runtime 上下文过滤，以及仍未实现的身份、团队、工具级与写入审批边界。 |
| 21 | SYSTEM_ARCHITECTURE.md | 已同步 0028 Provider 数据路径、密钥引用边界、Agent 能力与 Phase 6/7 缺口。 |
| 22 | CHANGELOG.md | 记录 v1.5.4 Provider-aware 图片修复、v1.5.3 Provider 功能及发布前验证；保留补丁号 20 后提升次版本的规则。 |
| 23 | .env.example | 包含 Provider 默认值；真实 Key 不写入示例文件或仓库。 |
| 24 | Docker 配置（如适用） | 仓库未发现 Dockerfile/compose；属于待决可选交付，未实现。 |

## Phase 完成判据

| Phase | 源计划范围 | 状态 |
| --- | --- | --- |
| 0 | 仓库检查、前后端/DB 审计、架构文档、实施计划 | 文档基线已建立并随 v1.5.4 更新；v1.5.4 UI 验证待执行，文档覆盖不代表其他 Phase 已完成。 |
| 1 | 后端基础、SQLAlchemy/Alembic 迁移、统一 API/错误、本地存储/安全备份与作品基础 | 进行中：迁移/错误/备份/有限审计有 v1.2.0 历史交付记录；作品模板不再属于交付范围，旧元数据兼容待验证。ORM/完整安全及本轮验收未完。 |
| 2 | 编辑器、自动保存/版本、导入导出；v1.3.1 Markdown 阅读/预览 | v1.3.12 代码已推送；按用户指示跳过验收，阶段验证未确认。未来领域/附件扩展及完整往返仍未完成。作品模板范围撤销。 |
| 3 | 人物/心理/动态状态/关系/认知/时间线 | v1.3.13 已交付状态/变量、认知、出场、关系、领域历史恢复、分析报告与持久化状态建议，保留档案/荣格/八字/OCEAN；完整剧情/事件联动及最终工作台验收仍未完成。 |
| 4 | 知识/规则/地图/SVG/绑定/影响分析 | 部分：地图 CRUD/历史/受限 SVG、规则证据/过期展示、引用来源与地图对象详情、正文候选作者确认及 Agent 显式规则核对已有实现；事件引用/剧情节点有基础跨域关联。自动语义一致性、完整跨域影响图、审批批量修改和最终验收仍缺。 |
| 5 | 剧情线/图/条件/时间线/伏笔/分析 | 部分：蓝图创建节点、初始归属、有向连线、事件、时间线与伏笔，事件/时间线 CRUD、三类时间语义与只读冲突、剧情线/多线归属、图条件评估/分析/布局/导出/会话位置撤销、伏笔列表/网络/章节视图及章节删除归档已存在。v1.4.20 增加 0025 节点/连线历史、expected_revision 和已删恢复、v21 备份/重映射；已支持按书自定义等级、四项节点备注和节点复制；已补齐显式人物生命/移动地点核对、伏笔直接剧情关联和只读 Agent 审查；全图操作级撤销、完整跨域时间约束和最终验收仍缺。 |
| 6 | Provider、Agent、工具、权限、任务、团队 | 部分：双协议/流式 Provider、全局及作品级 Agent 档案 CRUD、固定角色档案快照/受限模型参数/失败策略、部分成功成果采用、只读上下文 capability 过滤和仅当前 run 使用的图片上下文已有实现；run 对图片、决策或手选剧情没有可用且获授权的接收角色时拒绝。下一步身份/所有者、通用逐工具授权；团队配置与依赖环校验、顺序和并行执行已接入；分层记忆、作品包导入导出和持久恢复仍缺。 |
| 7 | 提案审批/diff/冲突/audit/Agent workflows | 部分：章节提案支持多稿对照、逐项审批、revision 冲突、模型复核与作品审计摘要。持久 DAG 和中断恢复已接入；通用资源提案与完整验收未完成。 |
| 8 | Blueprint 与多 Agent 整书生成/一致性/作者审批 | 六阶段生成、分块审核、单模块重生成、独立正式框架、暂停/恢复已接入。已支持世界观、地图、角色、人物关系、剧情线、剧情节点、连线、故事事件、时间线、伏笔、分卷和章节大纲的逐条建档，可单独确认节点、事件及人物计划出场的章节分配；蓝图支持备份与重新分工。真实模型联调与完整整书验收待完成。 |
| 9 | 分析/研究/搜索/决策/平行分支 | 部分：按作品提供写作、人物、剧情、叙事指标和章节证据，研究资料库、原文引文、FTS5 与可替换检索接口已接入。决策记录与否决历史、分卷和研究资料均已接入备份。Agent 报告的历史比较与追踪、语义检索接口、隔离分支与合并已接入。已支持分支独立分析和含复制来源的完整分支历史备份；待真实模型和全量验收。 |
| 10 | 全量联调/安全/备份恢复/36 步 journey/安装部署验收 | 部分：已验证模拟生成至分支汇合、事件与双线、分卷与章节、伏笔、章节分配、第三章审批、正文恢复和双格式空库还原；35 个有效步骤、真实模型及安装部署尚未全部验收。 |

矩阵须随每次实际代码交付更新：记录 endpoint/model/UI 所在文件及实际运行测试结果；如果未验收，保留“未实现/待验收”状态。阶段计划见 IMPLEMENTATION_PLAN.md。
