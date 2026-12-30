# 离线验收检查

这是一条可重复执行的 API/SQLite 回归入口，不是全部文档或 Phase 的完成证明。模型使用测试替身，正式服务保持运行，不需要提供模型密钥。

## 使用

在安装开发依赖的仓库根目录运行：

    .venv/bin/python -m backend.acceptance --list
    .venv/bin/python -m backend.acceptance

默认运行全部已登记检查。只运行部分检查：

    .venv/bin/python -m backend.acceptance --check project-roundtrip --check agent-author-review

报告以 JSON 输出到标准输出。可额外保存到已有目录中的新路径：

    .venv/bin/python -m backend.acceptance --json-output /tmp/novelos-acceptance.json

新文件权限为 0600；不会覆盖已有文件或符号链接，也不会自动创建父目录。失败的报告写入返回 2，不能将未保存的报告当作已交付。Windows 使用 .venv/Scripts/python.exe。

## 登记范围

| 检查 | 执行内容 | 不代表 |
| --- | --- | --- |
| account-access | 本机登录、读者权限、撤权、来源和限流 | 远程多用户部署 |
| workflow-queue | 任务认领、超时、并发限制、恢复及重复计费保护 | 跨进程任务集群或真实供应商计费 |
| project-roundtrip | 空库建书、作者跨域编辑、章节/人物/地图/剧情/时间线/伏笔及 JSON/ZIP 分别空库恢复 | 全域附件或实例配置备份 |
| agent-author-review | 六阶段离线蓝图、作者分批建档、不同权限团队、地图和时段取材、手动及授权工具两条第三章提案路径、逐字引文、审批冲突、正文版本恢复和双格式空库重映射 | 真实模型表现或浏览器逐步操作 |
| plot-line-history | 剧情线元数据历史、已删空线、并发、审计回滚、旧包兼容与当前作品包恢复 | 前端混合撤销栈的交互验收 |
| session-preferences | 严格布尔配置、保存/迁移/并发、关闭与重开、依赖/重试/续跑、快照变更拒收及其他模型入口边界 | 完整分层或长期记忆 |
| project-memory | 按书按档案保存、旧授权迁移、当前与冻结接收端校验、并发撤权、环境配置、重试/续跑、在途变更与跨档案结果隔离 | 浏览器交互、真实模型或跨书长期记忆 |
| task-memory | 一次性记忆的输入约束、同档案不同角色、团队依赖、重试/在途/取消、接收端变更、原文不落库与不可续跑 | 模型不会复述材料，或外部服务不留存请求 |
| long-term-memory | 长期偏好迁移、共享范围、并发、审计回滚、明确引用、总量约束、同档案多任务及在途变更 | 自动学习、用户身份隔离或模型端不留存 |
| agent-proposal-tool | 固定角色和团队单次授权、目标及引用章版本、逐字引文、拒绝伪造证据、在途复核、取消与审计回滚、待审提案和独立审批 | 通用工具权限、实际服务回复质量或用户身份验证 |
| agent-story-access | 剧情概览、节点连线、时段事件分开取材；档案版本、密钥可用性、并行依赖、重试、在途撤权及中断恢复 | 身份认证、模型账户绑定或全量剧情报告验收 |
| agent-map-access | 地图可见对象搜索与分页、手选范围、模型实收字段、档案及地图修订、依赖隔离、重试、在途变更和续跑 | 地图编辑交互、完整图像理解或用户身份隔离 |
| character-workspace | 扩展档案、心理资料、关系与出场历史、事件关联及备份 | 全部交互或心理测评 |
| agent-portability | 团队及工作流移植、换 ID、导入停用、凭据排除、双格式回滚 | 本机身份或模型迁移 |
| legacy-integrity | 早期数据库结构差异、团队外键、地图绑定保护、历史保留、冲突回滚 | 任意无法辨认的损坏库恢复 |
| entity-proposal-review | 迁移保留复核关系、人物与设定的单次授权、修改审批、复核、并发、事务和双格式恢复 | 修改任意结构化字段或直接采纳模型结果 |
| agent-version-access | 章节旧稿的独立授权、过期判定和作品隔离 | 历史稿任意读取或恢复授权 |
| workflow-canon | 正式知识过滤、检索档案和下游节点授权 | 其他工作流类型的完整验收 |

检查目录只加载指定测试类，不递归运行本命令自身的测试。清单变化后的实际数量以本次报告为准；不要引用旧版本数量作为新执行证据。

## 隔离与隐私

- 外层使用临时目录与临时数据库路径，重定向本地密钥文件并清空当前环境中的 OPENAI_ 与 NOVELOS_PROVIDER_KEY_ 配置；退出时恢复环境、全局引用及网络钩子。各测试再创建自己的隔离数据库，成功退出后清理。
- Python socket 的 IPv4/IPv6 连接、监听、绑定、发送及 DNS 查询被拒绝；ASGI TestClient 与离线 HTTP MockTransport 无需真实端口。不会启动、停止或连接现有 2527/8787 服务。
- 这些是受控测试的保护措施，不是针对恶意代码、原生扩展或子进程的安全沙箱。不要向检查目录加入未知脚本，也不要在验收中使用真实密钥或生产数据。
- 报告只含应用版本、时间、固定检查名/测试目标、结果计数、耗时与验收限制；不保存断言正文、异常消息/堆栈、测试子项参数、数据库路径、材料、提示词或凭证。详细排错请在隔离环境中单独运行报告中的测试目标，并自行保护日志。

## 桌面浏览器验收

另见 [独立 Chromium 流程](scripts/BROWSER_ACCEPTANCE.md)。以本机空库实际操作 Next.js、FastAPI 与 SQLite，分别验证 JSON 和 ZIP 恢复，不使用正式服务或远端模型。

## 判定口径

退出码 0 仅表示本次选择的检查全部通过；失败、加载错误、未执行完、跳过、expectedFailure 或 unexpectedSuccess 不会当作验证通过。退出码 1 表示所选检查未全部通过，2 表示命令参数或报告保存错误；中断则不产生完成报告。

报告 selected_checks_passed 只评价本次选择；all_catalog_checks_selected 表示是否选择全部登记项，不表示功能全面。real_model_verified、browser_verified、phase_10_complete 与 document_acceptance_complete 始终为 false，模型模式明确为 offline_mock。

完整后端测试、前端测试、TypeScript、ESLint、构建、浏览器、性能、迁移兼容、部署和真实模型验收仍须分别执行并记录。身份/所有者 ACL、通用逐工具授权、完整分层记忆及长期 worker 等未实现项继续见 REQUIREMENTS_TRACEABILITY.md，不能通过此命令豁免。
