# §14 持久工作流队列

## 调度与上限

FastAPI 的 lifespan 在数据库初始化完成后启动一个 `WorkflowQueue`。启动、通过审批、恢复和重试等操作先在原事务中提交状态，再调用 `schedule_workflow(run_id)` 唤醒扫描。通知可以合并或丢失。唯一的待办来源是 SQLite 中的 `workflow_runs` 和 `workflow_tasks`。

- 启动和通知立即扫描。空闲时每秒检查一次，定时扫描只选至少一秒未更新的记录，通常在两秒内找回漏通知的任务。
- 按 `created_at`、`id` 升序读取空位所需的 ID。进程内只跟踪当前派发的 ID 和协程。默认同时处理 2 个工作流，每个工作流保持原有的 4 个并行节点上限。
- 扫描得到的候选没有执行权。运行时仍须通过 `status = 'queued' AND worker_id IS NULL` 的条件更新取得唯一令牌。节点派发、结果写回和结束处理均检查所有权。模型请求期间不占用数据库事务。
- 单个应用进程独占一个桌面数据库。上限按进程计算。启动清理会把遗留执行者视为已退出，因此同一数据库不适合多个服务进程同时启动或滚动重启。

## 费用与重启

节点发送请求前先提交 `running` 和尝试次数。初始化在原有的 SQLite 写事务中检查遗留状态，随后才开放新派发。

| 持久状态 | 启动后的处理 |
| --- | --- |
| 无持有者且所有节点均为零次尝试的 `pending`，运行状态为 `queued` | 可自动执行首次请求。仍会校验快照、权限和检索来源。 |
| 已认领、没有节点、已有尝试或有非待执行节点的 `queued`，以及所有 `running` | 转为 `interrupted` 并清除持有者。 |
| `paused` 仍有持有者、运行中或失败节点，或待执行节点已有尝试 | 转为 `interrupted`。 |
| 其余暂停、待审批、已中断和终态 | 维持原状态，不自动调用模型。 |

中断保留已完成产物和尝试次数，执行中的节点退回待执行。作者需要提交 `resume` 和 `confirm_retry=true` 才能继续。对失败运行使用 `retry` 和同样的确认。每次恢复都会重新校验快照。外部服务可能已收到请求并计费，本地所有权检查无法保证远端只计费一次。

## 超时、暂停与关闭

- 单节点沿用定义中的 5 至 900 秒超时和 0 至 3 次显式重试。超时写节点日志，耗尽重试后标记失败。迟到产物不入库。
- 每次成功认领的执行时间上限为 3600 秒，包含本次节点重试。排队、等待审批和已释放执行权的暂停不占用名额或计时。整轮超时时保留完成节点，执行中节点和运行标为失败，记录 `workflow_run.timed_out`，后续须由作者确认重试。
- 暂停后停止派发新节点，已发请求可完成。取消会撤销令牌，运行时在下次状态检查时停止在途协程。关闭应用会停止扫描，撤销在途执行权，等待协程清理。未认领的记录保留在数据库。
- 节点取消后允许 0.5 秒清理，再向未退出的协程发送一次取消。Python 协程须配合取消，阻塞事件循环或永久忽略取消的第三方代码无法由 asyncio 强制终止。

## 离线验证

从副本根目录使用项目 Python 环境运行。测试使用临时 SQLite 数据库、假模型与假凭据，无需启动 HTTP 监听器。

```sh
python -m unittest backend.test_workflow_queue backend.test_workflow_api backend.test_workflow_authorization backend.test_workflow_validation
python -m mypy --explicit-package-bases --check-untyped-defs --follow-imports=silent backend/main.py backend/app/workers/workflow_queue.py backend/app/repositories/workflows.py backend/app/services/workflow_runtime.py backend/test_workflow_queue.py
```
