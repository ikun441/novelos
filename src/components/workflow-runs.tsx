"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Activity, AlertCircle, Check, Pause, Play, RefreshCw, RotateCcw, ScrollText, Square, X } from "lucide-react";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { api } from "@/lib/api";
import "./workflow-runs.css";

type Props = {
  workflow: { id: string; novel_id: string; revision: number };
  onNotify: (message: string) => void;
};

const runLabels = {
  queued: "排队中", running: "运行中", waiting: "待审批", paused: "已暂停", interrupted: "已中断",
  failed: "运行失败", completed: "已完成", cancelled: "已取消", rejected: "已拒绝",
};
const taskLabels = {
  pending: "待执行", running: "执行中", waiting: "待审批", completed: "已完成",
  skipped: "已跳过", failed: "失败", cancelled: "已取消", rejected: "已拒绝",
};
const kindLabels: Record<string, string> = {
  agent: "智能体", approval: "审批", condition: "条件", parallel: "并行", merge: "合并",
  search: "正文检索", knowledge: "设定检索", canon: "正式知识", report: "报告", end: "结束",
};

type WorkflowRunSummary = {
  id: string; novel_id: string; workflow_id: string; workflow_revision: number;
  status: keyof typeof runLabels; created_at: string; updated_at: string;
};
type RunTask = {
  node_id: string; kind: string; title: string; status: keyof typeof taskLabels;
  attempts: number; output: string; error: string; updated_at: string;
};
type WorkflowRun = WorkflowRunSummary & {
  tasks: RunTask[];
  logs: { node_id: string | null; message: string; created_at: string }[];
};
type RunAction = "pause" | "resume" | "cancel" | "retry";
type Command = { action: "start" } | { action: RunAction } | { action: "approve" | "reject"; node_id: string };
const runActions: Record<WorkflowRunSummary["status"], RunAction[]> = {
  queued: ["pause", "cancel"], running: ["pause", "cancel"], waiting: ["pause", "cancel"],
  paused: ["resume", "cancel"], interrupted: ["resume", "cancel"], failed: ["retry"],
  completed: [], cancelled: [], rejected: [],
};
const controls = {
  pause: { label: "暂停", icon: Pause }, resume: { label: "恢复", icon: Play },
  retry: { label: "重试", icon: RotateCcw }, cancel: { label: "取消运行", icon: Square },
};
const notices = {
  start: "已提交工作流运行请求。", pause: "已提交暂停请求，已发出的模型请求不会被打断。",
  resume: "已提交恢复请求。", retry: "已提交重试请求。", cancel: "已提交取消请求。",
  approve: "审批已通过，不会修改正文。", reject: "审批已拒绝，不会修改正文。",
};

async function requestRunData<T>(path: string, signal: AbortSignal, body?: object) {
  const request = new AbortController();
  const abort = () => request.abort();
  signal.addEventListener("abort", abort, { once: true });
  const timer = window.setTimeout(abort, body ? 60000 : 20000);
  try {
    return await api<T>(path, {
      signal: request.signal,
      ...(body && { method: "POST", body: JSON.stringify(body) }),
    });
  } catch (error) {
    if (request.signal.aborted && !signal.aborted) throw new Error("请求超时。");
    throw error;
  } finally {
    window.clearTimeout(timer);
    signal.removeEventListener("abort", abort);
  }
}

function validId(value: string) {
  return typeof value === "string" && !!value.trim() && value !== "." && value !== "..";
}

function checkSummary(item: WorkflowRunSummary, novelId: string, workflowId: string) {
  if (!item || !validId(item.id) || item.novel_id !== novelId || item.workflow_id !== workflowId ||
    !Number.isSafeInteger(item.workflow_revision) || typeof item.status !== "string" || !Object.hasOwn(runLabels, item.status) ||
    typeof item.created_at !== "string" || typeof item.updated_at !== "string") {
    throw new Error("运行记录与当前作品或工作流不符，或格式无效。");
  }
}

function checkDetail(run: WorkflowRun, novelId: string, workflowId: string, id: string | undefined, revision: number) {
  checkSummary(run, novelId, workflowId);
  if ((id !== undefined && run.id !== id) || run.workflow_revision !== revision ||
    !Array.isArray(run.tasks) || !Array.isArray(run.logs) ||
    run.tasks.some(task => !task || !validId(task.node_id) || typeof task.status !== "string" || !Object.hasOwn(taskLabels, task.status) ||
      !Number.isSafeInteger(task.attempts) || typeof task.kind !== "string" || typeof task.title !== "string" ||
      typeof task.error !== "string" || typeof task.output !== "string" || typeof task.updated_at !== "string") ||
    new Set(run.tasks.map(task => task.node_id)).size !== run.tasks.length ||
    run.logs.some(log => !log || (log.node_id !== null && typeof log.node_id !== "string") ||
      typeof log.message !== "string" || typeof log.created_at !== "string")) {
    throw new Error("运行详情与所选记录不符，或格式无效。");
  }
}

const timeFormat = new Intl.DateTimeFormat("zh-CN", {
  month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
});

function runTime(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "时间未知" : timeFormat.format(date);
}

function errorText(error: unknown) {
  if (error instanceof TypeError) return "连接异常，请检查网络后刷新。";
  return error instanceof Error && error.message ? error.message.slice(0, 300) : "请稍后再试。";
}

export function WorkflowRuns({ workflow, onNotify }: Props) {
  if (!validId(workflow.novel_id) || !validId(workflow.id) || !Number.isSafeInteger(workflow.revision)) {
    return <p className="workflow-runs" role="status">请先保存工作流，再查看运行记录。</p>;
  }
  return <RunMonitor key={JSON.stringify([workflow.novel_id, workflow.id, workflow.revision])} workflow={workflow} onNotify={onNotify} />;
}

function RunMonitor({ workflow, onNotify }: Props) {
  const { id: workflowId, novel_id: novelId, revision } = workflow;
  const base = `/novels/${encodeURIComponent(novelId)}/workflows/${encodeURIComponent(workflowId)}/runs`;
  const [history, setHistory] = useState<WorkflowRunSummary[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [detail, setDetail] = useState<WorkflowRun | null>(null);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [unconfirmed, setUnconfirmed] = useState<Command["action"] | null>(null);
  const reading = useRef<AbortController | null>(null);
  const writing = useRef<AbortController | null>(null);
  const run = detail?.id === selectedId ? detail : null;
  const selected = history.find(item => item.id === selectedId);
  const locked = loading || submitting || !!error || !!unconfirmed;
  const active = history.some(item => runActions[item.status].includes("cancel"));

  const showRun = useCallback((next: WorkflowRun, created = false) => {
    const summary: WorkflowRunSummary = {
      id: next.id, novel_id: next.novel_id, workflow_id: next.workflow_id, workflow_revision: next.workflow_revision,
      status: next.status, created_at: next.created_at, updated_at: next.updated_at,
    };
    setDetail(next);
    setSelectedId(next.id);
    setHistory(items => created
      ? [summary, ...items.filter(item => item.id !== next.id)].slice(0, 30)
      : items.map(item => item.id === next.id ? summary : item));
  }, []);

  const load = useCallback(async (mode: "history" | "select" | "poll", target?: WorkflowRunSummary) => {
    if (writing.current || (mode === "poll" && reading.current)) return;
    reading.current?.abort();
    const controller = new AbortController();
    const { signal } = controller;
    reading.current = controller;
    if (mode !== "poll") {
      setLoading(true);
      setError("");
    }
    let item = target;
    try {
      if (mode === "history") {
        const items = await requestRunData<WorkflowRunSummary[]>(base, signal);
        if (signal.aborted) return;
        if (!Array.isArray(items)) throw new Error("运行列表格式无效。");
        for (const entry of items) checkSummary(entry, novelId, workflowId);
        if (new Set(items.map(entry => entry.id)).size !== items.length) throw new Error("运行记录编号重复。");
        setHistory(items);
        item = items.find(entry => entry.id === target?.id) ?? items[0];
      }
      if (mode !== "poll") {
        setSelectedId(item?.id ?? "");
        setDetail(previous => previous?.id === item?.id ? previous : null);
      }
      if (item) {
        const next = await requestRunData<WorkflowRun>(`${base}/${encodeURIComponent(item.id)}`, signal);
        if (signal.aborted) return;
        checkDetail(next, novelId, workflowId, item.id, item.workflow_revision);
        showRun(next);
      }
      setError("");
      setUnconfirmed(null);
    } catch (caught) {
      if (!signal.aborted) setError(`刷新失败，运行状态可能已过期。${errorText(caught)}`);
    } finally {
      if (!signal.aborted) {
        reading.current = null;
        setLoading(false);
      }
    }
  }, [base, novelId, workflowId, showRun]);

  useEffect(() => {
    void load("history");
    return () => {
      reading.current?.abort();
      writing.current?.abort();
    };
  }, [load]);

  const watching = selected && (runActions[selected.status].includes("pause") ||
    (selected.status === "paused" && run?.tasks.some(task => task.status === "running")));
  useEffect(() => {
    if (!watching || !selected || unconfirmed || loading || submitting) return;
    const poll = () => { if (!document.hidden) void load("poll", selected); };
    const timer = window.setInterval(poll, error ? 10000 : selected.status === "waiting" ? 5000 : 2500);
    document.addEventListener("visibilitychange", poll);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", poll);
    };
  }, [watching, selected, unconfirmed, loading, submitting, load, error]);

  async function submit(command: Command) {
    if (writing.current || locked) return;
    const { action } = command;
    let path = base;
    let body: object;
    let confirmation = "";
    if (command.action === "start") {
      confirmation = `确定启动已保存的工作流 r${revision}？真实模型请求可能产生费用，不会修改正文。`;
      body = { revision, confirm_run: true };
    } else {
      if (!run) return;
      path = `${base}/${encodeURIComponent(run.id)}/actions`;
      const label = `运行 ${run.id}（r${run.workflow_revision}）`;
      if ("node_id" in command) {
        const task = run.tasks.find(entry => entry.node_id === command.node_id);
        if (run.status !== "waiting" || task?.status !== "waiting") return;
        confirmation = action === "approve"
          ? `确定通过${label}的「${task.title}」（${task.node_id}）？后续模型请求可能产生费用，审批不会修改正文。`
          : `确定拒绝${label}的「${task.title}」（${task.node_id}）？本次运行将终止，不会修改正文。`;
        body = command;
      } else {
        if (!runActions[run.status].includes(command.action)) return;
        const retry = action === "retry" || (action === "resume" && run.status === "interrupted");
        if (retry) confirmation = `确定${action === "retry" ? "重试" : "恢复已中断的"}${label}？可能重新发起模型请求并产生费用，不会修改正文。`;
        if (action === "cancel") confirmation = `确定取消${label}？已发出的模型请求可能仍会产生费用。`;
        body = retry ? { action, confirm_retry: true } : { action };
      }
    }
    if (confirmation && !window.confirm(confirmation)) return;
    reading.current?.abort();
    reading.current = null;
    const controller = new AbortController();
    const { signal } = controller;
    writing.current = controller;
    setSubmitting(true);
    try {
      const next = await requestRunData<WorkflowRun>(path, signal, body);
      if (signal.aborted) return;
      const target = action === "start" ? null : run;
      checkDetail(next, novelId, workflowId, target?.id, target?.workflow_revision ?? revision);
      showRun(next, action === "start");
    } catch (caught) {
      if (!signal.aborted) {
        setUnconfirmed(action);
        setError(`未能确认操作结果，请先刷新核对，避免重复提交。${errorText(caught)}`);
        onNotify("未能确认操作结果，请刷新运行记录后核对。");
      }
      return;
    } finally {
      if (!signal.aborted) {
        writing.current = null;
        setSubmitting(false);
      }
    }
    onNotify(notices[action]);
  }

  return <section className="workflow-runs" aria-label="工作流运行监控">
    <div className="wr-bar">
      <h3><Activity size={15} aria-hidden />运行监控</h3>
      <div className="wr-actions">
        <button type="button" className="planning-secondary" disabled={loading || submitting} onClick={() => void load("history", unconfirmed === "start" ? undefined : selected)}>
          <RefreshCw size={13} aria-hidden />刷新
        </button>
        <button type="button" className="planning-primary" disabled={locked || active} title={active ? "请先处理或取消活动中的运行。" : undefined} onClick={() => void submit({ action: "start" })}>
          <Play size={13} aria-hidden />启动运行 · r{revision}
        </button>
      </div>
    </div>
    <p className="wr-note">真实模型请求可能产生费用。运行和审批均不会修改正文。</p>
    {history.length > 0 && <div className="wr-history"><GlassSelect label={`最近运行（${history.length} 条）`} density="compact" className="novel-glass-select"
      value={selectedId || null} disabled={submitting || !!unconfirmed}
      options={history.map(item => ({ value: item.id, label: `${runTime(item.created_at)} · r${item.workflow_revision} · ${runLabels[item.status]} · ${item.id.slice(-8)}` }))}
      onValueChange={id => {
        const item = history.find(entry => entry.id === id);
        if (item && id !== selectedId && !unconfirmed) void load("select", item);
      }} /></div>}
    {error && <div className="wr-error" role="alert"><AlertCircle size={14} aria-hidden />{error}</div>}
    {(loading || submitting) && <p className="wr-note" role="status">{submitting ? "正在提交操作…" : "正在刷新运行记录…"}</p>}
    {!loading && !submitting && !error && !history.length && <p className="wr-empty">暂无运行记录。启动后可在这里查看节点和日志。</p>}
    {run && <>
      <div className="wr-bar">
        <div className="wr-meta" role="status">
          <span className="wr-state" data-state={run.status}>{runLabels[run.status]}</span>
          <span title={run.id}>r{run.workflow_revision}{run.workflow_revision !== revision && "（历史版本）"}</span>
          <span>{runTime(run.updated_at)} 更新</span>
          {watching && !unconfirmed && <span>{error ? "稍后自动刷新" : "自动刷新中"}</span>}
        </div>
        <div className="wr-actions">
          {runActions[run.status].map(action => {
            const { icon: Icon, label } = controls[action];
            return <button type="button" key={action} className="planning-secondary" disabled={locked} onClick={() => void submit({ action })}>
              <Icon size={12} aria-hidden />{label}
            </button>;
          })}
        </div>
      </div>
      {(runActions[run.status].includes("pause") || run.status === "paused") && <p className="wr-note">暂停不会打断已发出的模型请求。</p>}
      <RunDetails key={run.id} run={run} locked={locked} submit={submit} />
    </>}
  </section>;
}

function RunDetails({ run, locked, submit }: { run: WorkflowRun; locked: boolean; submit: (command: Command) => void }) {
  const completed = run.tasks.filter(task => task.status === "completed").length;
  const skipped = run.tasks.filter(task => task.status === "skipped").length;
  const approvals = run.status === "waiting" ? run.tasks.filter(task => task.status === "waiting") : [];
  return <>
    <div className="wr-bar">
      <h4>节点进度</h4>
      <span className="wr-note">共 {run.tasks.length} 个 · 完成 {completed} · 跳过 {skipped}</span>
    </div>
    {approvals.length > 0 && <p className="wr-note">待审批 {approvals.length} 个，请先核对相关节点的输出。</p>}
    {run.tasks.length ? <ol className="wr-tasks" aria-label="运行节点" tabIndex={0}>
      {run.tasks.map(task => <li key={task.node_id} data-approval={run.status === "waiting" && task.status === "waiting"}>
        <div className="wr-bar">
          <strong>{task.title}</strong>
          <span className="wr-state" data-state={task.status}>{taskLabels[task.status]}</span>
        </div>
        <div className="wr-meta">
          <span>{Object.hasOwn(kindLabels, task.kind) ? kindLabels[task.kind] : task.kind} · {task.node_id}</span>
          <span>尝试 {task.attempts} 次</span><span>{runTime(task.updated_at)}</span>
        </div>
        {task.error && <pre className="wr-error" tabIndex={0}>{task.error}</pre>}
        {task.output && <details><summary>查看输出</summary><pre tabIndex={0}>{task.output}</pre></details>}
        {run.status === "waiting" && task.status === "waiting" && <div className="wr-actions">
          <button type="button" className="planning-primary" disabled={locked} aria-label={`通过审批：${task.title}`} onClick={() => submit({ action: "approve", node_id: task.node_id })}><Check size={13} aria-hidden />通过审批</button>
          <button type="button" className="planning-secondary" disabled={locked} aria-label={`拒绝审批：${task.title}`} onClick={() => submit({ action: "reject", node_id: task.node_id })}><X size={13} aria-hidden />拒绝</button>
        </div>}
      </li>)}
    </ol> : <p className="wr-note">暂无节点记录。</p>}
    <div className="wr-bar"><h4><ScrollText size={14} aria-hidden />运行日志</h4><span className="wr-note">{run.logs.length} 条</span></div>
    {run.logs.length ? <ol className="wr-logs" aria-label="运行日志" tabIndex={0}>
      {run.logs.slice().reverse().map((log, index) => <li key={run.logs.length - 1 - index}>
        <div className="wr-meta"><time dateTime={log.created_at}>{runTime(log.created_at)}</time><span>{log.node_id ?? "工作流"}</span></div>
        <p>{log.message}</p>
      </li>)}
    </ol> : <p className="wr-note">暂无日志。</p>}
  </>;
}
