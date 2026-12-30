"use client";

import {
  ArrowDown, ArrowRight, BookOpen, Bot, CheckCircle2, CircleStop, FileText, GitBranch,
  GitMerge, GitFork, LayoutGrid, Link2, ListTree, Minus, Pencil, Plus, RefreshCw, Save,
  Search, ShieldCheck, Trash2, Unlink, Workflow as WorkflowIcon, X,
} from "lucide-react";
import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type PointerEvent, type ReactNode } from "react";
import { CreateButton } from "@/components/create-button";
import { GlassButton } from "@/components/liquid-glass/glass-button";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { GlassTabs } from "@/components/liquid-glass/glass-tabs";
import { api } from "@/lib/api";
import {
  arrangeWorkflow, BRANCH_LABELS, checkWorkflow, clampPosition, CONDITION_LABELS, connectionProblem,
  createWorkflowNode, MAX_EDGES, MAX_NODES, NODE_HEIGHT, NODE_LABELS, NODE_WIDTH, profileProblem,
  removeWorkflowNode, workflowDraft, workflowPayload,
  type Workflow, type WorkflowDraft, type WorkflowEdge, type WorkflowNode, type WorkflowProfile,
} from "@/lib/workflow-draft";
import "./workflow-designer.css";

type DesignerProps = {
  novelId: string;
  onNotify: (message: string) => void;
  renderRuns?: (workflow: Workflow) => ReactNode;
};
type Edit = { source: Pick<Workflow, "id" | "revision"> | null; data: WorkflowDraft; dirty: boolean };
type Action = "load" | "profiles" | "validate" | "save" | "delete";
type Branch = WorkflowEdge["branch"];
type LinkStart = Pick<WorkflowEdge, "source" | "branch">;
type NodeKind = WorkflowNode["kind"];

const pendingDrafts = new Map<string, Edit>();
const icons = {
  agent: Bot, approval: ShieldCheck, condition: GitBranch, parallel: GitFork, merge: GitMerge,
  search: Search, knowledge: BookOpen, canon: ShieldCheck, report: FileText, end: CircleStop,
};
const hints = {
  agent: "向所选 Agent 提交任务提示词。", approval: "等待人工审批，不会写入正文。",
  condition: "只判断直接上游产物。是、否分支需指向不同节点。", parallel: "将任务分发到至少两个下游。",
  merge: "收集至少两个直接上游的产物。", search: "检索本书正文，需要章节读取权限。",
  canon: "仅检索本书已确认的非人物设定，最多 8 条。检索档案及下游 Agent 均需正式知识读取权限。",
  knowledge: "检索本书非人物设定，需要设定读取权限。", report: "根据上游产物生成报告。", end: "所有路径在此结束，没有下游。",
};

function nodeName(node: WorkflowNode) {
  return node.title.trim() || NODE_LABELS[node.kind];
}

function option(text: string) {
  return <span className="wf-choice" title={text}>{text}</span>;
}

function branches(node: WorkflowNode): Branch[] {
  return node.kind === "end" ? [] : node.kind === "condition" ? ["yes", "no"] : ["always"];
}

async function responseError(response: Response) {
  const body = await response.json().catch(() => null);
  const detail = body?.error?.message ?? body?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const messages = detail.map(item => item?.msg).filter(Boolean).slice(0, 3);
    if (messages.length) return messages.join("；");
  }
  return response.status === 422 ? "工作流校验未通过，请检查节点配置和连线。" : "操作失败，请稍后重试。";
}

export function WorkflowDesigner({ novelId, onNotify, renderRuns }: DesignerProps) {
  if (!novelId.trim()) return <p role="status">选择作品后即可管理工作流。</p>;
  return <WorkflowWorkspace key={novelId} novelId={novelId} onNotify={onNotify} renderRuns={renderRuns} />;
}

function WorkflowWorkspace({ novelId, onNotify, renderRuns }: DesignerProps) {
  const base = `/novels/${encodeURIComponent(novelId)}/workflows`;
  const profilePath = `/agent-studio/agents?novel_id=${encodeURIComponent(novelId)}`;
  const [workflows, setWorkflows] = useState<Workflow[] | null>(null);
  const [profiles, setProfiles] = useState<WorkflowProfile[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [edit, setEdit] = useState<Edit | null>(null);
  const [busy, setBusy] = useState<Action | null>("load");
  const [error, setError] = useState("");
  const [profileError, setProfileError] = useState(false);
  const [conflict, setConflict] = useState("");
  const [restored, setRestored] = useState(false);
  const [order, setOrder] = useState<string[] | null>(null);
  const request = useRef<AbortController | null>(null);
  const selected = workflows?.find(item => item.id === selectedId);
  const draft = edit?.data ?? selected;
  const dirty = !!edit?.dirty;
  const check = useMemo(() => draft && checkWorkflow(draft, profiles, novelId), [draft, profiles, novelId]);

  const run = useCallback(async (action: Action, operation: (signal: AbortSignal) => Promise<void>) => {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setBusy(action);
    setError("");
    try {
      await operation(controller.signal);
    } catch (reason) {
      if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "操作失败，请重试。");
    } finally {
      if (!controller.signal.aborted) {
        request.current = null;
        setBusy(null);
      }
    }
  }, []);

  const readProfiles = useCallback(async (signal: AbortSignal) => {
    const agents = await api<WorkflowProfile[]>(profilePath, { signal });
    return agents.filter(item => item.novel_id === null || item.novel_id === novelId);
  }, [novelId, profilePath]);

  const load = useCallback((discard = false) => run("load", async signal => {
    const [items, agents] = await Promise.all([
      api<Workflow[]>(base, { signal }), readProfiles(signal).catch(() => null),
    ]);
    if (signal.aborted) return;
    const list = items.filter(item => item.novel_id === novelId);
    setWorkflows(list);
    setProfiles(agents ?? []);
    setProfileError(!agents);
    if (discard) pendingDrafts.delete(novelId);
    const recovery = pendingDrafts.get(novelId);
    const source = recovery?.source;
    setSelectedId(previous => {
      const id = source?.id ?? previous;
      return list.some(item => item.id === id) ? id : list[0]?.id ?? "";
    });
    setEdit(recovery ?? null);
    setRestored(!!recovery);
    setOrder(null);
    setConflict(source && !list.some(item => item.id === source.id && item.revision === source.revision)
      ? "原工作流已更新或被删除。" : "");
  }), [base, novelId, readProfiles, run]);

  useEffect(() => {
    void load();
    return () => {
      request.current?.abort();
      request.current = null;
    };
  }, [load]);

  useEffect(() => {
    if (!dirty && busy !== "save" && busy !== "delete") return;
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = true;
    }
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty, busy]);

  function select(id: string) {
    pendingDrafts.delete(novelId);
    setSelectedId(id);
    setEdit(null);
    setRestored(false);
    setOrder(null);
    setError("");
    setConflict("");
  }

  function start(item?: Workflow) {
    setEdit({ source: item ? { id: item.id, revision: item.revision } : null, data: workflowDraft(item), dirty: false });
    setError("");
    setOrder(null);
  }

  function change(data: WorkflowDraft, source = edit?.source ?? null) {
    if (!edit || request.current) return;
    const changed = !source || !!conflict || JSON.stringify(data) !== JSON.stringify(workflowDraft(selected));
    const next = { source, data, dirty: changed };
    if (changed) pendingDrafts.set(novelId, next);
    else pendingDrafts.delete(novelId);
    setEdit(next);
    setRestored(false);
    setOrder(null);
    setError("");
  }

  function cancel() {
    if (dirty && !window.confirm("放弃这份工作流草稿的未保存修改？")) return;
    if (conflict) void load(true);
    else select(selectedId);
  }

  function refreshProfiles() {
    void run("profiles", async signal => {
      const agents = await readProfiles(signal);
      if (signal.aborted) return;
      setProfiles(agents);
      setProfileError(false);
      setOrder(null);
      onNotify("已刷新 Agent 档案。");
    });
  }

  function submit(action: "validate" | "save" | "delete") {
    if (!workflows || !draft || !check || request.current) return;
    const deleting = action === "delete";
    const validating = action === "validate";
    const source = edit ? edit.source : selected;
    if (deleting && (!selected || edit || !window.confirm(`确定删除工作流「${selected.name}」？该流程的运行历史与日志也会删除，此操作不可撤销。`))) return;
    if (!deleting && check.issues.length) return;
    if (action === "save" && (!edit || conflict)) return;
    setOrder(null);
    void run(action, async signal => {
      const path = validating ? "/validate" : source ? "/" + encodeURIComponent(source.id) : "";
      const query = deleting && source ? "?revision=" + source.revision : "";
      const response = await fetch(`/api${base}${path}${query}`, {
        method: deleting ? "DELETE" : validating || !source ? "POST" : "PUT",
        headers: { "Content-Type": "application/json" }, signal,
        body: deleting ? undefined : JSON.stringify(workflowPayload(draft, validating ? undefined : source?.revision)),
      });
      if (signal.aborted) return;
      if (!deleting && !validating && source && (response.status === 409 || response.status === 404)) {
        setConflict(response.status === 409 ? "此工作流已在其他窗口更新。" : "原工作流已不存在。");
        return;
      }
      if (!response.ok) throw new Error(await responseError(response));
      if (validating) {
        const result: { order: string[] } = await response.json();
        if (!signal.aborted) setOrder(result.order);
        return;
      }
      const saved: Workflow | null = deleting ? null : await response.json();
      if (signal.aborted) return;
      if (!deleting && (!saved || saved.novel_id !== novelId || (source && saved.id !== source.id))) {
        throw new Error("保存结果与当前作品或工作流不符，请刷新核对。");
      }
      const others = workflows.filter(item => item.id !== source?.id);
      setWorkflows(saved ? [saved, ...others] : others);
      select(saved?.id ?? others[0]?.id ?? "");
      onNotify(deleting ? "工作流已删除。" : source ? "工作流已保存。" : "工作流已创建。");
    });
  }

  const blocked = !!busy || !!conflict;
  const invalid = !!check?.issues.length;
  return <section className="wf-designer" aria-label="工作流设计器" aria-busy={!!busy}>
    {profileError && <div className="wf-banner wf-error" role="alert">
      <span>Agent 档案加载失败。仍可查看流程，涉及档案的节点需刷新后再校验。</span>
      <button type="button" className="wf-btn" disabled={!!busy} onClick={refreshProfiles}>重试加载档案</button>
    </div>}
    {error && <div className="wf-banner wf-error" role="alert">
      <span>{error}</span>
      {!workflows && <button type="button" className="wf-btn" disabled={!!busy} onClick={() => void load()}>重新加载</button>}
    </div>}
    {conflict && <div className="wf-banner wf-error" role="alert">
      <span>{conflict}{edit ? "修改仍在草稿中，未覆盖原版本。" : "请刷新后再操作。"}</span>
      {edit && <button type="button" className="wf-btn" disabled={!!busy} onClick={() => {
        change({ ...edit.data, name: edit.data.name.slice(0, 95) + "（副本）" }, null);
        setConflict("");
      }}>保留为新草稿</button>}
      <button type="button" className="wf-btn" disabled={!!busy} onClick={cancel}>{edit ? "放弃并刷新" : "刷新列表"}</button>
    </div>}
    {restored && <p className="wf-banner" role="status">已恢复本次会话中这部作品的草稿，请手动保存。</p>}
    {busy === "load" && <p role="status">正在加载工作流和 Agent 档案…</p>}
    {workflows && <div className="wf-panel">
      <div className="wf-bar">
        <div className="wf-tools">
          <div className="wf-picker"><GlassSelect density="compact" className="novel-glass-select"
            label={<span className="sr-only">选择工作流</span>} value={edit && !edit.source ? null : selectedId || null}
            placeholder={edit ? "新建工作流" : "暂无工作流"} disabled={blocked || !!edit || !workflows.length}
            options={workflows.map(item => ({ value: item.id, label: option(item.name) }))}
            onValueChange={id => { if (id && !edit) select(id); }} /></div>
          {!edit && <CreateButton size="sm" disabled={blocked} onClick={() => start()}>新建工作流</CreateButton>}
          <button type="button" className="wf-btn" aria-label={edit ? "刷新 Agent 档案" : "刷新工作流和档案"}
            title={edit ? "刷新 Agent 档案" : "刷新工作流和档案"} disabled={!!busy}
            onClick={() => edit ? refreshProfiles() : void load()}><RefreshCw size={14} /></button>
        </div>
        {draft && <div className="wf-tools">
          <small role="status">{dirty ? "未保存" : edit ? "编辑中" : "已保存"}{(edit ? edit.source : selected) && " · 版本 " + (edit?.source ?? selected)?.revision}</small>
          <button type="button" className="wf-btn" disabled={!!busy || invalid} onClick={() => submit("validate")}><CheckCircle2 size={14} />{busy === "validate" ? "校验中…" : "校验流程"}</button>
          {edit ? <>
            <button type="button" className="wf-btn" disabled={!!busy} onClick={cancel}>取消编辑</button>
            <GlassButton size="sm" className="glass-primary" material="tinted" icon={<Save size={14} />}
              disabled={blocked || invalid || !dirty} onClick={() => submit("save")}>{busy === "save" ? "保存中…" : "保存工作流"}</GlassButton>
          </> : <>
            <button type="button" className="wf-btn" disabled={blocked} onClick={() => start(selected)}><Pencil size={13} />编辑工作流</button>
            <button type="button" className="wf-btn wf-danger" disabled={blocked} aria-label="删除工作流" title="删除工作流" onClick={() => submit("delete")}><Trash2 size={14} /></button>
          </>}
        </div>}
      </div>
      {!draft || !check ? <div className="wf-empty"><WorkflowIcon size={28} /><strong>这部作品还没有工作流</strong><p>新建工作流，连接任务、判断和审批节点。</p></div> : <>
        {edit ? <div className="wf-fields">
          <label>工作流名称<input autoFocus required maxLength={100} disabled={!!busy} placeholder="例如：章节一致性检查" value={draft.name}
            onChange={event => change({ ...draft, name: event.target.value })} /></label>
          <label>说明（选填）<textarea rows={1} maxLength={1000} disabled={!!busy} placeholder="描述工作流的用途" value={draft.description}
            onChange={event => change({ ...draft, description: event.target.value })} /></label>
        </div> : draft.description && <p className="wf-copy">{draft.description}</p>}
        <GraphEditor key={edit ? "editing" : "saved:" + selectedId} draft={draft} profiles={profiles} novelId={novelId} locked={!!busy}
          check={check} verified={order} onChange={edit ? change : undefined} />
      </>}
    </div>}
    {selected && !edit && renderRuns && <div key={selected.id}>{renderRuns(selected)}</div>}
  </section>;
}

type GraphProps = {
  draft: WorkflowDraft;
  profiles: WorkflowProfile[];
  novelId: string;
  locked: boolean;
  check: ReturnType<typeof checkWorkflow>;
  verified: string[] | null;
  onChange?: (data: WorkflowDraft) => void;
};

function GraphEditor({ draft, profiles, novelId, locked, check, verified, onChange }: GraphProps) {
  const { nodes, edges } = draft;
  const [activeId, setActiveId] = useState(nodes[0]?.id);
  const [view, setView] = useState<"canvas" | "dependencies">("canvas");
  const [link, setLink] = useState<LinkStart | null>(null);
  const [warning, setWarning] = useState("");
  const [reveal, setReveal] = useState<string | null>(nodes[0]?.id ?? null);
  const clearReveal = useCallback(() => setReveal(null), []);
  const active = nodes.find(node => node.id === activeId) ?? nodes[0];
  const names = new Map(nodes.map((node, index) => [node.id, (index + 1) + " · " + nodeName(node)]));
  const order = verified ?? check.order;
  const { issues } = check;

  function activate(id: string, scroll = true) {
    setActiveId(id);
    setLink(null);
    setWarning("");
    if (scroll) setReveal(id);
  }

  function connect(edge: WorkflowEdge) {
    const problem = connectionProblem(draft, edge);
    if (problem) {
      setWarning(problem);
      return;
    }
    onChange?.({ ...draft, edges: [...edges, edge] });
    activate(edge.source, false);
  }

  function startLink(start: LinkStart | null) {
    if (start) activate(start.source, false);
    setWarning("");
    setLink(start);
  }

  function add(kind: string | null) {
    if (!kind || !Object.hasOwn(NODE_LABELS, kind) || nodes.length >= MAX_NODES) return;
    const node = createWorkflowNode(nodes, kind as NodeKind);
    onChange?.({ ...draft, nodes: [...nodes, node] });
    activate(node.id);
    setView("canvas");
  }

  function update(node: WorkflowNode) {
    onChange?.({ ...draft, nodes: nodes.map(item => item.id === node.id ? node : item) });
    startLink(null);
  }

  function remove(node: WorkflowNode) {
    if (!window.confirm(`移除「${nodeName(node)}」及其所有连线？`)) return;
    const next = removeWorkflowNode(draft, node.id);
    onChange?.(next);
    activate(next.nodes[0]?.id ?? "");
  }

  return <div className="wf-graph" inert={locked} onKeyDown={event => {
    if (event.key === "Escape" && link) { event.stopPropagation(); startLink(null); }
  }}>
    <div className="wf-bar">
      <div className="wf-tools">
        <GlassTabs<"canvas" | "dependencies"> size="sm" aria-label="流程视图" className="workbench-glass-tabs wf-tabs" highlightClassName="workbench-glass-highlight"
          value={view} onValueChange={next => { setView(next); activate(active?.id ?? ""); }}
          options={[{ value: "canvas", label: "画布", icon: <WorkflowIcon /> }, { value: "dependencies", label: "依赖", icon: <ListTree /> }]} />
        <small>{nodes.length} / {MAX_NODES} 节点 · {edges.length} / {MAX_EDGES} 连线</small>
      </div>
      {onChange && <div className="wf-tools">
        <button type="button" className="wf-btn" disabled={!nodes.length} onClick={() => {
          onChange(arrangeWorkflow(draft)); setView("canvas"); activate(active.id);
        }}><LayoutGrid size={14} />自动排版</button>
        <div className="wf-add"><GlassSelect density="compact" className="novel-glass-select" label={<span className="sr-only">添加节点</span>}
          key={nodes.length} defaultValue={null} disabled={nodes.length >= MAX_NODES} onValueChange={add} placeholder="＋ 添加节点"
          options={Object.entries(NODE_LABELS).map(([kind, label]) => ({ value: kind, label, disabled: kind === "end" && nodes.some(node => node.kind === "end") }))} /></div>
      </div>}
    </div>
    {(link || warning) && <div className="wf-banner" role="status">
      <Link2 size={14} /><span>{link && `从「${names.get(link.source)} · ${BRANCH_LABELS[link.branch]}」连出，请点选目标节点。`}{warning && <strong className="wf-danger">{warning}</strong>}</span>
      <button type="button" className="wf-btn" onClick={() => startLink(null)}><X size={13} />{link ? "取消连线" : "关闭"}</button>
    </div>}
    <div className="wf-layout">
      {view === "canvas" ? <WorkflowCanvas draft={draft} profiles={profiles} activeId={active?.id} link={link}
        reveal={reveal} onRevealed={clearReveal} invalidIds={new Set(issues.map(item => item.nodeId))}
        onChoose={id => link ? connect({ ...link, target: id }) : activate(id, false)} onStart={startLink} onConnect={connect}
        onMove={onChange ? update : undefined} /> :
        <div className="wf-list" aria-label="节点依赖清单">
          {nodes.map(node => {
            const incoming = edges.filter(edge => edge.target === node.id);
            const outgoing = edges.filter(edge => edge.source === node.id);
            return <button type="button" key={node.id} aria-pressed={active.id === node.id} onClick={() => activate(node.id)}>
              <strong>{names.get(node.id)}</strong><small>{NODE_LABELS[node.kind]}</small>
              <span>上游：{incoming.map(edge => names.get(edge.source) + "（" + BRANCH_LABELS[edge.branch] + "）").join("、") || "无 · 起点"}</span>
              <span>下游：{outgoing.map(edge => BRANCH_LABELS[edge.branch] + " → " + names.get(edge.target)).join("、") || (node.kind === "end" ? "无 · 结束" : "待连接")}</span>
            </button>;
          })}
        </div>}
      {active && <NodeInspector key={active.id} node={active} draft={draft} names={names} profiles={profiles} novelId={novelId}
        onSelect={activate} onUpdate={onChange ? update : undefined} onConnect={connect} onRemove={() => remove(active)}
        onUnlink={edge => { onChange?.({ ...draft, edges: edges.filter(item => item !== edge) }); startLink(null); }} />}
    </div>
    {issues.length ? <div className="wf-issues" role="status">
      <strong>{issues.length} 项待完善</strong>
      {issues.map(({ nodeId, message }, index) => nodeId && names.has(nodeId)
        ? <button type="button" key={index} onClick={() => { activate(nodeId); setView("canvas"); }}>{names.get(nodeId)}：{message}</button>
        : <span key={index}>{message}</span>)}
    </div> : <div className="wf-order" role="status">
      <strong><CheckCircle2 size={14} />{verified ? "服务端校验通过" : "本地检查通过"}</strong>
      <span>依赖顺序</span>{order.map((id, index) => <button type="button" key={id} onClick={() => activate(id)}>
        {index > 0 && <ArrowRight size={12} aria-hidden />}{names.get(id) ?? id}</button>)}
    </div>}
  </div>;
}

const PAD = 32;
const portX = (branch: Branch) => NODE_WIDTH * (branch === "yes" ? 0.25 : branch === "no" ? 0.75 : 0.5);

type Point = Pick<WorkflowNode, "x" | "y">;
type Gesture = { pointer: number; origin: Point } & (
  | { type: "move"; node: WorkflowNode }
  | { type: "link"; start: LinkStart }
  | { type: "pan"; offset: Point }
);

function edgePath(from: WorkflowNode, to: Point, branch: Branch, nodes: WorkflowNode[] = []) {
  const start = from.x + portX(branch);
  const bottom = from.y + NODE_HEIGHT;
  const gap = to.y - bottom;
  const obstacles = nodes.filter(node => node.y > bottom && node.y + NODE_HEIGHT < to.y
    && node.x < Math.max(start, to.x) + 12 && node.x + NODE_WIDTH > Math.min(start, to.x) - 12);
  if (gap >= 42 && !obstacles.length) {
    const middle = bottom + gap / 2;
    return `M${start} ${bottom} C${start} ${middle + 12} ${to.x} ${middle - 12} ${to.x} ${to.y}`;
  }
  const right = obstacles.length ? branch !== "yes" : to.x >= from.x + NODE_WIDTH / 2;
  const side = right ? Math.max(from.x, ...obstacles.map(node => node.x)) + NODE_WIDTH + 22
    : Math.min(from.x, ...obstacles.map(node => node.x)) - 22;
  const exit = bottom + 23;
  const entry = to.y - 20;
  const direction = right ? 1 : -1;
  const toward = to.x > side ? 1 : -1;
  const bend = Math.min(9, Math.abs(entry - exit) / 2, Math.abs(to.x - side) / 2);
  const vertical = Math.sign(entry - exit) * bend;
  return `M${start} ${bottom} V${exit - bend} q0 ${bend} ${direction * bend} ${bend}
    H${side - direction * bend} q${direction * bend} 0 ${direction * bend} ${vertical}
    V${entry - vertical} q0 ${vertical} ${toward * bend} ${vertical}
    H${to.x - toward * bend} q${toward * bend} 0 ${toward * bend} ${bend} V${to.y}`;
}

type CanvasProps = {
  draft: WorkflowDraft;
  profiles: WorkflowProfile[];
  activeId: string;
  invalidIds: Set<string | undefined>;
  link: LinkStart | null;
  reveal: string | null;
  onRevealed: () => void;
  onChoose: (id: string) => void;
  onStart: (start: LinkStart | null) => void;
  onConnect: (edge: WorkflowEdge) => void;
  onMove?: (node: WorkflowNode) => void;
};

function WorkflowCanvas({ draft, profiles, activeId, invalidIds, link, reveal, onRevealed, onChoose, onStart, onConnect, onMove }: CanvasProps) {
  const [zoom, setZoom] = useState(1);
  const previousZoom = useRef<number | null>(null);
  const [preview, setPreview] = useState<WorkflowNode | null>(null);
  const [wire, setWire] = useState<(LinkStart & Point) | null>(null);
  const gesture = useRef<Gesture | null>(null);
  const viewport = useRef<HTMLDivElement>(null);
  const plane = useRef<HTMLDivElement>(null);
  const marker = useId();
  const { nodes, edges } = draft;
  const width = Math.max(preview?.x ?? 0, ...nodes.map(node => node.x)) + NODE_WIDTH + PAD * 2;
  const height = Math.max(preview?.y ?? 0, ...nodes.map(node => node.y)) + NODE_HEIGHT + PAD * 2;
  const visible = nodes.map(node => node.id === preview?.id ? preview : node);
  const byId = new Map(visible.map(node => [node.id, node]));

  const centerTarget = byId.get(reveal || activeId);
  const center = useCallback(() => {
    const board = viewport.current;
    if (board && centerTarget) board.scrollTo({
      left: (PAD + centerTarget.x + NODE_WIDTH / 2) * zoom - board.clientWidth / 2,
      top: (PAD + centerTarget.y + NODE_HEIGHT / 2) * zoom - board.clientHeight / 2,
    });
  }, [centerTarget, zoom]);

  useLayoutEffect(() => {
    if (reveal || previousZoom.current !== zoom) center();
    previousZoom.current = zoom;
    if (reveal) onRevealed();
  }, [center, onRevealed, reveal, zoom]);

  function begin(event: PointerEvent<HTMLElement>, target?: WorkflowNode, branch?: Branch) {
    if (!event.isPrimary || event.button !== 0 || gesture.current) return;
    if (target && !branch && (!onMove || link)) return;
    const pointer = event.pointerId;
    const origin = { x: event.clientX, y: event.clientY };
    if (!target) {
      const board = event.currentTarget;
      gesture.current = { type: "pan", pointer, origin, offset: { x: board.scrollLeft, y: board.scrollTop } };
    } else if (branch) {
      gesture.current = { type: "link", pointer, origin, start: { source: target.id, branch } };
    } else {
      gesture.current = { type: "move", pointer, origin, node: target };
      onChoose(target.id);
    }
    event.currentTarget.setPointerCapture(pointer);
  }

  function drag(event: PointerEvent<HTMLDivElement>) {
    const current = gesture.current;
    if (!current || event.pointerId !== current.pointer) return;
    const dx = event.clientX - current.origin.x;
    const dy = event.clientY - current.origin.y;
    if (current.type === "pan") {
      event.currentTarget.scrollTo(current.offset.x - dx, current.offset.y - dy);
    } else if (current.type === "move") {
      const node = current.node;
      setPreview({ ...node, x: clampPosition(node.x + dx / zoom), y: clampPosition(node.y + dy / zoom) });
    } else if (plane.current && Math.hypot(dx, dy) > 4) {
      const rect = plane.current.getBoundingClientRect();
      setWire({ ...current.start, x: (event.clientX - rect.left) / zoom - PAD, y: (event.clientY - rect.top) / zoom - PAD });
    }
  }

  function finish(event: PointerEvent<HTMLDivElement>) {
    const current = gesture.current;
    if (!current || current.pointer !== event.pointerId) return;
    gesture.current = null;
    setPreview(null);
    setWire(null);
    if (event.type !== "pointerup") return;
    const dx = event.clientX - current.origin.x;
    const dy = event.clientY - current.origin.y;
    if (current.type === "move" && Math.hypot(dx, dy) > 2) {
      const node = current.node;
      onMove?.({ ...node, x: clampPosition(node.x + dx / zoom), y: clampPosition(node.y + dy / zoom) });
    }
    if (current.type === "link") {
      const element = document.elementFromPoint(event.clientX, event.clientY)?.closest<HTMLElement>("[data-wf-node]");
      const target = element?.dataset.wfNode;
      if (element && target && plane.current?.contains(element) && target !== current.start.source) onConnect({ ...current.start, target });
      else onStart(link?.source === current.start.source && link?.branch === current.start.branch ? null : current.start);
    }
  }

  return <div className="wf-board">
    <div ref={viewport} tabIndex={0} role="region" aria-label="工作流画布" className="wf-viewport"
      onPointerDown={event => { if (!(event.target as Element).closest("button")) begin(event); }}
      onPointerMove={drag} onPointerUp={finish} onPointerCancel={finish} onLostPointerCapture={finish}>
      <div className="wf-stage" style={{ width: width * zoom, height: height * zoom }}>
        <div ref={plane} className="wf-plane" style={{ width, height, transform: `scale(${zoom})` }}>
          <svg className="wf-lines" width={width} height={height} aria-hidden="true">
            <defs>{Object.keys(BRANCH_LABELS).map(branch => <marker id={marker + branch} key={branch} orient="auto" refX="8" refY="4" markerWidth="9" markerHeight="8" markerUnits="userSpaceOnUse">
              <path className={"wf-" + branch} d="M0,0 L8,4 L0,8 Z" fill="currentColor" />
            </marker>)}</defs>
            <g transform={`translate(${PAD},${PAD})`}>
              {edges.map(({ source, target, branch }) => {
                const from = byId.get(source);
                const to = byId.get(target);
                if (!from || !to) return null;
                return <path key={source + ":" + target + ":" + branch} className={"wf-line wf-" + branch} data-active={source === activeId || target === activeId}
                  d={edgePath(from, { x: to.x + NODE_WIDTH / 2, y: to.y - 5 }, branch, visible)} markerEnd={`url(#${marker + branch})`} />;
              })}
              {wire && byId.has(wire.source) && <path className="wf-line wf-preview" d={edgePath(byId.get(wire.source)!, wire, wire.branch)} />}
            </g>
          </svg>
          {visible.map((node, index) => {
            const { id, kind } = node;
            const Icon = icons[kind];
            const input = edges.filter(edge => edge.target === id).length;
            const output = edges.filter(edge => edge.source === id).length;
            const label = nodeName(node);
            const detail = kind === "condition" ? (node.condition ? CONDITION_LABELS[node.condition] : "待配置") + " " + node.keyword
              : kind === "agent" ? profiles.find(item => item.id === node.profile_id)?.name ?? "待选档案"
              : node.keyword || (input ? input + " 个上游" : "起点") + " · " + output + " 个下游";
            return <div key={id} className="wf-node" data-wf-node={id} data-kind={kind} data-invalid={invalidIds.has(id)}
              data-selected={activeId === id} data-moving={preview?.id === id} data-editable={!!onMove} data-target={!!link && id !== link.source}
              style={{ left: node.x + PAD, top: node.y + PAD, width: NODE_WIDTH, height: NODE_HEIGHT }}>
              <button type="button" className="wf-card" title={label + " · " + detail} aria-pressed={id === activeId}
                aria-label={`${index + 1} · ${label}，${NODE_LABELS[kind]}，${input} 个上游，${output} 个下游`}
                onPointerDown={event => begin(event, node)} onClick={() => onChoose(id)}
                onKeyDown={event => {
                  if (!onMove || link) return;
                  const step = event.shiftKey ? 32 : 8;
                  const horizontal = event.key === "ArrowLeft" ? -step : event.key === "ArrowRight" ? step : 0;
                  const vertical = event.key === "ArrowUp" ? -step : event.key === "ArrowDown" ? step : 0;
                  if (!horizontal && !vertical) return;
                  event.preventDefault();
                  onChoose(id);
                  onMove({ ...node, x: clampPosition(node.x + horizontal), y: clampPosition(node.y + vertical) });
                }}>
                <span><Icon size={14} />{NODE_LABELS[kind]}<small>{String(index + 1).padStart(2, "0")}</small></span>
                <strong>{label}</strong><small>{detail}</small>
              </button>
              {branches(node).map(branch => {
                const connected = edges.some(edge => edge.source === id && edge.branch === branch);
                const text = branch === "always" ? "连接下游" : BRANCH_LABELS[branch];
                return <button type="button" key={branch} className={"wf-port wf-" + branch} style={{ left: portX(branch) }}
                  disabled={!onMove || (connected && kind === "condition") || edges.length >= MAX_EDGES}
                  aria-pressed={link?.source === id && link.branch === branch} title={text} aria-label={label + " · " + text}
                  onPointerDown={event => begin(event, node, branch)} onClick={event => {
                    if (!event.detail) onStart({ source: id, branch });
                  }}>{branch === "always" ? <Plus size={12} /> : text}</button>;
              })}
            </div>;
          })}
        </div>
      </div>
      {!nodes.length && <p className="wf-empty">添加节点后即可开始连线。</p>}
    </div>
    <div className="wf-bar wf-zoom">
      <small>{onMove ? "拖动或用方向键移动节点；拖出端口，或点端口再点目标。" : "选择节点查看上下游和配置。"}</small>
      <div className="wf-tools">
        <button type="button" className="wf-btn" disabled={zoom <= 0.5} aria-label="缩小画布" onClick={() => setZoom(zoom - 0.25)}><Minus size={13} /></button>
        <button type="button" className="wf-btn" title="重置缩放" onClick={() => setZoom(1)}>{zoom * 100}%</button>
        <button type="button" className="wf-btn" disabled={zoom >= 1.5} aria-label="放大画布" onClick={() => setZoom(zoom + 0.25)}><Plus size={13} /></button>
        <button type="button" className="wf-btn" disabled={!nodes.length} onClick={center}>定位</button>
      </div>
    </div>
  </div>;
}

type InspectorProps = {
  node: WorkflowNode;
  draft: WorkflowDraft;
  profiles: WorkflowProfile[];
  novelId: string;
  names: Map<string, string>;
  onSelect: (id: string) => void;
  onUpdate?: (node: WorkflowNode) => void;
  onConnect: (edge: WorkflowEdge) => void;
  onUnlink: (edge: WorkflowEdge) => void;
  onRemove: () => void;
};

function NodeInspector({ node, draft, profiles, novelId, names, onSelect, onUpdate, onConnect, onUnlink, onRemove }: InspectorProps) {
  const { id, kind, profile_id, condition } = node;
  const Icon = icons[kind];
  const incoming = draft.edges.filter(edge => edge.target === id);
  const outgoing = draft.edges.filter(edge => edge.source === id);
  const needsProfile = kind === "agent" || kind === "search" || kind === "knowledge" || kind === "canon";
  const needsKeyword = kind === "search" || kind === "knowledge" || kind === "canon" || (kind === "condition" && condition !== "nonempty");
  const selected = profiles.find(profile => profile.id === profile_id);
  const available = profiles.filter(profile => !profileProblem(kind, profile, novelId));
  const problem = needsProfile ? profileProblem(kind, selected, novelId) : "";
  const update = (patch: Partial<WorkflowNode>) => onUpdate?.({ ...node, ...patch });

  function relation(edge: WorkflowEdge, upstream: boolean) {
    const peer = upstream ? edge.source : edge.target;
    return <div className="wf-relation" key={peer + ":" + edge.branch}>
      <button type="button" onClick={() => onSelect(peer)} title={names.get(peer)}>
        {upstream && <span>{names.get(peer)}</span>}
        {!upstream && <strong className={"wf-" + edge.branch}>{BRANCH_LABELS[edge.branch]}</strong>}
        <ArrowRight size={12} aria-hidden />
        {upstream ? <strong className={"wf-" + edge.branch}>{BRANCH_LABELS[edge.branch]}</strong> : <span>{names.get(peer)}</span>}
      </button>
      {onUpdate && <button type="button" className="wf-btn" onClick={() => onUnlink(edge)} title="断开连线"
        aria-label={`断开 ${names.get(edge.source)} 到 ${names.get(edge.target)}`}><Unlink size={13} /></button>}
    </div>;
  }

  return <aside className="wf-inspector" aria-label="节点配置">
    <div className="wf-bar">
      <strong><Icon size={15} />{NODE_LABELS[kind]}</strong>
      {onUpdate && <button type="button" className="wf-btn wf-danger" onClick={onRemove}><Trash2 size={13} />移除节点</button>}
    </div>
    <GlassSelect density="compact" className="novel-glass-select" label="当前节点" value={id}
      options={draft.nodes.map(item => ({ value: item.id, label: option(names.get(item.id)!) }))}
      onValueChange={value => { if (value) onSelect(value); }} />
    <small>{hints[kind]}</small>
    {onUpdate && <label>节点标题<input required maxLength={100} value={node.title} onChange={event => update({ title: event.target.value })} /></label>}
    {needsProfile && <>
      {onUpdate ? <GlassSelect density="compact" className="novel-glass-select" label={kind === "agent" ? "执行档案" : "授权档案"}
        value={problem ? null : profile_id} disabled={!available.length} placeholder={available.length ? "选择 Agent 档案" : "暂无可用档案"}
        options={available.map(profile => ({ value: profile.id, label: option(profile.name + (profile.novel_id ? " · 本书" : " · 全局")) }))}
        onValueChange={value => update({ profile_id: value })} /> : <p>档案：{selected?.name ?? "不可用"}</p>}
      {problem && (profile_id || !available.length) && <small className="wf-danger">{selected && selected.name + " · "}{problem}。请检查档案并刷新。</small>}
    </>}
    {kind === "condition" && (onUpdate ? <GlassSelect density="compact" className="novel-glass-select" label="判断方式" value={condition}
      options={Object.entries(CONDITION_LABELS).map(([value, label]) => ({ value, label }))}
      onValueChange={value => { if (value) update({ condition: value as WorkflowNode["condition"], keyword: value === "nonempty" ? "" : node.keyword }); }} />
      : <p>判断方式：{condition && CONDITION_LABELS[condition]}</p>)}
    {needsKeyword && (onUpdate ? <label>关键词<input required maxLength={200} value={node.keyword} onChange={event => update({ keyword: event.target.value })} /></label>
      : <p>关键词：{node.keyword}</p>)}
    {(kind === "agent" || node.prompt) && (onUpdate ? <label>任务提示词<textarea rows={3} maxLength={4000} required={kind === "agent"} value={node.prompt}
      onChange={event => update({ prompt: event.target.value })} /></label> : <p className="wf-copy">{node.prompt}</p>)}
    {onUpdate ? <div className="wf-fields">
      <label>超时（秒）<input type="number" min={5} max={900} step={1} value={Number.isNaN(node.timeout_seconds) ? "" : node.timeout_seconds}
        onChange={event => update({ timeout_seconds: event.target.valueAsNumber })} /></label>
      {kind === "agent" && <GlassSelect density="compact" className="novel-glass-select" label="失败重试" value={String(node.retries)}
        options={[0, 1, 2, 3].map(count => ({ value: String(count), label: count ? count + " 次" : "不重试" }))}
        onValueChange={value => { if (value !== null) update({ retries: Number(value) }); }} />}
    </div> : <small>超时 {node.timeout_seconds} 秒{kind === "agent" && " · 重试 " + node.retries + " 次"}</small>}
    <div className="wf-links">
      <strong><ArrowDown size={13} />直接上游 · {incoming.length}</strong>
      {incoming.length ? incoming.map(edge => relation(edge, true)) : <small>无上游 · 起点</small>}
      <strong><ArrowDown size={13} />直接下游 · {outgoing.length}</strong>
      {outgoing.length ? outgoing.map(edge => relation(edge, false)) : <small>{kind === "end" ? "流程结束" : "尚未连接"}</small>}
      {onUpdate && branches(node).map(branch => {
        if (kind === "condition" && outgoing.some(edge => edge.branch === branch)) return null;
        const targets = draft.nodes.filter(item => !connectionProblem(draft, { source: id, target: item.id, branch }));
        const title = branch === "always" ? "连接下游" : "连接「" + BRANCH_LABELS[branch] + "」分支";
        return <GlassSelect key={id + branch + outgoing.length} className="novel-glass-select" density="compact" label={title} defaultValue={null}
          placeholder={targets.length ? "选择目标节点" : "暂无可连接节点"} disabled={!targets.length}
          options={targets.map(item => ({ value: item.id, label: option(names.get(item.id)!) }))}
          onValueChange={target => { if (target) onConnect({ source: id, target, branch }); }} />;
      })}
    </div>
  </aside>;
}
