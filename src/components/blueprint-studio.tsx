"use client";

import {
  ArrowRight, BookCheck, Check, CheckCheck, ChevronLeft, ChevronRight, CircleAlert, FileText,
  Pause, Pencil, Play, RefreshCw, RotateCcw, Save, ShieldCheck, Square, Users, Wand2, X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from "react";
import { BlueprintAdoption } from "@/components/blueprint-adoption";
import { AssignmentFields, AssignmentPanel, assignmentSummary } from "@/components/blueprint-assignments";
import { CreateButton } from "@/components/create-button";
import { GlassButton } from "@/components/liquid-glass/glass-button";
import {
  GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogDescription, GlassDialogFooter, GlassDialogTitle,
} from "@/components/liquid-glass/glass-dialog";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { GlassTabs } from "@/components/liquid-glass/glass-tabs";
import { MarkdownContent } from "@/components/markdown-content";
import { api } from "@/lib/api";
import {
  adoptionConfirmation, checkAdoptionResult, prepareAdoption, type AdoptionChange,
} from "@/lib/blueprint-adoption";
import {
  BRIEF_LIMIT, MODULE_LIMIT, NAME_LIMIT, STAGES, assignmentProblem, assignmentUpdateProblem, availableProfiles,
  blankBlueprint, briefFields, briefProblem, checkAssignmentResult, checkBlueprint, editAssignments, editedContent,
  moduleBlocks, outdatedRun, prepareAssignments, prepareChange, publishableStages, rebaseEdit, reviewableStages,
  runActions, runLabels, sameAssignments, shouldPoll, stageLabels,
  type AssignmentEdit, type Blueprint, type BlueprintChange, type BlueprintInput, type Decision, type ModuleEdit,
  type Profile, type Stage,
} from "@/lib/blueprint-draft";
import "./blueprint-studio.css";

type Props = {
  novelId: string;
  novelTitle: string;
  onNotify: (message: string) => void;
  guard?: RefObject<(() => boolean) | null>;
};
type Step = Stage | "author";
type WorkspaceChange = BlueprintChange | AdoptionChange | AssignmentEdit;
type Draft = { kind: "new"; input: BlueprintInput } | ModuleEdit | AssignmentEdit;
type Issue = { message: string; refresh?: boolean; poll?: boolean };
type PanelProps = {
  item: Blueprint;
  locked: boolean;
  change: (operation: BlueprintChange) => void;
};

const pendingDrafts = new Map<string, Draft>();
const decisions: Record<Decision, string> = { pending: "待审阅", accepted: "已接受", rejected: "已拒绝" };
const actions = {
  pause: { name: "暂停", icon: Pause }, resume: { name: "恢复", icon: Play },
  cancel: { name: "取消生成", icon: Square }, retry: { name: "重试", icon: RotateCcw },
};
const hints: Record<Stage, string> = {
  concept: "核对题材、主题、核心冲突、叙事视角、风格与创作约束。",
  world: "核对地理、历史、社会结构、势力与世界运转的规则。用「## 地图｜海湾」单列地图，区域和地点各占一行。",
  characters: "核对人物档案、心理、动机和弧光。用「## 人物关系｜师徒」（也可用 |）单列关系，人物甲、人物乙各写一行。",
  plot: "核对主支线、分支、转折、事件时间、伏笔回收与结局。各条目可单独修订。",
  chapters: "核对分卷、章节摘要、剧情节点、人物出场与事件分配。",
  review: "核对人物、世界观、因果、时间线、伏笔与角色的信息边界。",
};

function hasChanges(draft: Draft | null) {
  if (!draft) return false;
  if (draft.kind === "edit") return editedContent(draft) !== draft.original;
  if (draft.kind === "profiles") return !sameAssignments(draft.profiles, draft.original);
  const { profiles, ...fields } = draft.input;
  return Object.values(fields).some(Boolean) || Object.values(profiles).some(Boolean);
}

function option(text: string) {
  return <span className="bp-choice" title={text}>{text}</span>;
}

function stamp(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "时间未知" : date.toLocaleString("zh-CN", {
    month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false,
  });
}

function stageState(item: Blueprint, stage: Stage) {
  const entry = item.modules[stage];
  if (!entry.content.trim()) return "未填写";
  return entry.stale ? "待复核" : decisions[entry.decision];
}

function confirmation(item: Blueprint, change: WorkspaceChange, profiles: Profile[] | null) {
  const cost = "将调用模型，可能产生费用。生成结果仅作为草稿，不会改动正文或世界库。";
  switch (change.kind) {
    case "adoption": return adoptionConfirmation(change);
    case "profiles": return {
      title: "确认重新分配 Agent？",
      text: "仅保存以下分工，不改动草稿、审阅结果或正式框架，不会自动生成或调用模型。\n" + assignmentSummary(change.profiles, profiles),
      submit: "确认保存分工",
    };
    case "generate": {
      const stage = change.stage;
      const label = stage ? stageLabels[stage] : "全部六个阶段";
      const effect = stage ? "将替换本模块的草稿和审阅结果。" + (stage === "review" ? "" : "后续模块需重新核对。")
        : "将按顺序生成，逐一替换六个模块的草稿和审阅结果，包括手动修订。";
      return { title: "生成" + label + "？", text: effect + cost, submit: "确认生成" };
    }
    case "actions": {
      if (change.action === "pause") return null;
      if (change.action === "cancel") return {
        title: "取消本次生成？", text: "已保存的模块会保留。已发出的模型请求仍可能产生费用。", submit: "确认取消",
      };
      const name = actions[change.action].name;
      const effect = item.run?.status === "paused" && item.run.in_flight
        ? "当前请求仍在执行，恢复时不会重复发送。后续阶段可能调用模型并产生费用。"
        : "将继续执行任务，可能重新发送模型请求并产生费用。";
      return { title: name + "本次生成？", text: effect, submit: "确认" + name };
    }
    case "accept-all": {
      const stages = reviewableStages(item);
      return {
        title: "接受全部 " + stages.length + " 个可审阅模块？",
        text: "跳过空白、已拒绝和待复核模块。接受后仍需另行发布。",
        submit: "全部接受",
      };
    }
    case "publish": {
      const selected = change.stages.map(stage => stageLabels[stage]).join("、");
      const replacement = item.published ? "本次选择将替换原正式框架，未选模块不再保留在正式框架中。" : "将单独保存为正式框架快照。";
      return { title: "发布所选模块？", text: "所选：" + selected + "。" + replacement + "不会改动正文或世界库。", submit: "确认发布" };
    }
    case "modules": {
      const entry = item.modules[change.stage];
      if (!entry.stale && (entry.decision === "rejected") !== (change.decision === "rejected") && change.stage !== "review") {
        return { title: "更改模块的采用状态？", text: "这会改变生成依据，已有的后续模块需重新核对。", submit: "确认更改" };
      }
      if (!entry.stale) return null;
      return { title: "已核对上游变化？", text: "保存后将清除本模块的待复核标记，审阅状态为「" + decisions[change.decision] + "」。", submit: "已核对，保存" };
    }
  }
}

function notice(change: BlueprintChange | AssignmentEdit | null) {
  if (!change) return "已创建蓝图草稿，尚未调用模型。";
  switch (change.kind) {
    case "profiles": return "已保存 Agent 分工，未启动生成。";
    case "actions": return "已提交「" + actions[change.action].name + "」操作。";
    case "generate": return "已提交生成任务，结果将保存为草稿。";
    case "modules": return stageLabels[change.stage] + "已保存 · " + decisions[change.decision];
    case "accept-all": return "已接受全部可审阅模块，尚未发布。";
    case "publish": return "正式框架已保存，正文和世界库未改动。";
  }
}

function workspaceRequest(base: string, current: Blueprint | null, input: BlueprintInput | null,
  change: WorkspaceChange | null, pending: WorkspaceChange | null, profiles: Profile[] | null) {
  if (!change) return { path: base, method: "POST", body: input };
  if (!current) throw new Error("请先选择蓝图。");
  if (change.kind === "adoption") return prepareAdoption(current, change, pending === change);
  const request = change.kind === "profiles" ? prepareAssignments(current, change, profiles, pending === change)
    : prepareChange(current, change);
  return { ...request, path: base + "/" + encodeURIComponent(current.id) + request.path };
}

export function BlueprintStudio(props: Props) {
  if (!props.novelId.trim()) return <p className="bp-empty" role="status">请先关联书籍，再创建整书蓝图。</p>;
  return <BlueprintWorkspace key={props.novelId} {...props} />;
}

function BlueprintWorkspace({ novelId, novelTitle, guard, onNotify }: Props) {
  const base = "/novels/" + encodeURIComponent(novelId) + "/blueprints";
  const [items, setItems] = useState<Blueprint[] | null>(null);
  const [profiles, setProfiles] = useState<Profile[] | null>(null);
  const [draft, setDraft] = useState<Draft | null>(() => pendingDrafts.get(novelId) ?? null);
  const edit = draft?.kind === "edit" ? draft : null;
  const assignment = draft?.kind === "profiles" ? draft : null;
  const boundDraft = edit ?? assignment;
  const [selectedId, setSelectedId] = useState(boundDraft?.id ?? "");
  const [step, setStep] = useState<Step>(edit?.stage ?? "concept");
  const [busy, setBusy] = useState<"load" | "write" | null>("load");
  const [issue, setIssue] = useState<Issue | null>(null);
  const [pending, setPending] = useState<WorkspaceChange | null>(null);
  const [adoptionRefresh, setAdoptionRefresh] = useState(0);
  const reading = useRef<AbortController | null>(null);
  const writing = useRef<AbortController | null>(null);
  const current = items?.find(entry => entry.id === (boundDraft?.id ?? selectedId)) ?? (boundDraft ? null : items?.[0] ?? null);
  const input = draft?.kind === "new" ? draft.input : !boundDraft && !current && items ? blankBlueprint() : null;
  const dirty = hasChanges(draft);
  const locked = !!busy || !!pending || !!issue?.refresh || !!issue?.poll;
  const active = !!current && runActions(current.run).includes("cancel");
  const watching = !input && current && shouldPoll(current.run) && !pending && !busy && !issue?.refresh;
  const dialog = current && pending && confirmation(current, pending, profiles);
  const profileProblem = !profiles ? "Agent 档案加载失败，请刷新。" : current ? assignmentProblem(current.profiles, profiles) : "";

  function remember(next: Draft | null) {
    if (next && hasChanges(next)) pendingDrafts.set(novelId, next);
    else pendingDrafts.delete(novelId);
    setDraft(next);
  }

  const load = useCallback(async (mode: "list" | "select" | "poll", id?: string) => {
    const poll = mode === "poll";
    if (writing.current || (poll && reading.current)) return;
    reading.current?.abort();
    const controller = new AbortController();
    const { signal } = controller;
    reading.current = controller;
    if (!poll) {
      setPending(null);
      setBusy("load");
    }
    try {
      if (mode === "list") {
        const [list, agents] = await Promise.all([
          api<Blueprint[]>(base, { signal }),
          api<Profile[]>("/agent-studio/agents?novel_id=" + encodeURIComponent(novelId), { signal })
            .then(rows => availableProfiles(rows, novelId)).catch(() => null),
        ]);
        if (signal.aborted) return;
        if (!Array.isArray(list)) throw new Error("蓝图列表格式无效。");
        for (const record of list) checkBlueprint(record, novelId);
        if (new Set(list.map(record => record.id)).size !== list.length) throw new Error("蓝图编号重复。");
        setItems(list);
        setAdoptionRefresh(previous => previous + 1);
        setProfiles(agents);
        setSelectedId(previous => list.some(record => record.id === previous) ? previous : list[0]?.id ?? "");
      } else if (id) {
        const next = await api<Blueprint>(base + "/" + encodeURIComponent(id), { signal });
        if (signal.aborted) return;
        checkBlueprint(next, novelId, id);
        setItems(previous => previous?.map(record => record.id === id ? next : record) ?? null);
      }
      setIssue(previous => poll && !previous?.poll ? previous : null);
    } catch (reason) {
      if (signal.aborted) return;
      const message = reason instanceof Error ? reason.message : "请稍后重试。";
      setIssue({ message: (poll ? "状态同步失败，将自动重试。" : "加载失败，请刷新。") + message, refresh: !poll, poll });
    } finally {
      if (!signal.aborted) {
        reading.current = null;
        if (!poll) setBusy(null);
      }
    }
  }, [base, novelId]);

  const reloadBlueprints = useCallback(() => void load("list"), [load]);

  useEffect(() => {
    reloadBlueprints();
    return () => {
      reading.current?.abort();
      writing.current?.abort();
    };
  }, [reloadBlueprints]);

  const currentId = current?.id;
  useEffect(() => {
    if (!watching || !currentId) return;
    const poll = () => { if (!document.hidden) void load("poll", currentId); };
    const timer = window.setInterval(poll, issue?.poll ? 8000 : 2500);
    document.addEventListener("visibilitychange", poll);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", poll);
    };
  }, [watching, currentId, load, issue?.poll]);

  useEffect(() => {
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = true;
    }
    if (guard) guard.current = () => {
      if (writing.current || pending) return false;
      return !dirty || window.confirm("切换书籍？未保存的蓝图修改只暂存在当前页面，刷新或关闭页面后会丢失。");
    };
    if (dirty || busy === "write") window.addEventListener("beforeunload", warn);
    return () => {
      if (guard) guard.current = null;
      window.removeEventListener("beforeunload", warn);
    };
  }, [guard, dirty, busy, pending]);

  function leaveDraft() {
    if (busy || writing.current || pending || (dirty && !window.confirm("放弃尚未保存的蓝图修改？"))) return false;
    remember(null);
    return true;
  }

  function choose(id: string | null) {
    if (!id || (!input && id === currentId) || !leaveDraft()) return;
    setSelectedId(id);
    setStep("concept");
    void load("select", id);
  }

  function navigate(next: Step) {
    if (next !== step && leaveDraft()) setStep(next);
  }

  async function submit(change: WorkspaceChange | null) {
    if (busy || writing.current || issue?.refresh || issue?.poll) return;
    if (change ? !current || input : !input || !profiles || briefProblem(input) || assignmentProblem(input.profiles, profiles)) return;
    if (change?.kind === "modules" && edit && edit.revision !== current?.revision) return;
    if (change?.kind === "profiles" && (pending !== change || assignment !== change || active || reading.current)) return;
    const adopting = change?.kind === "adoption";
    if (adopting && (active || pending !== change)) return;
    let reload = false;
    reading.current?.abort();
    reading.current = null;
    const controller = new AbortController();
    const { signal } = controller;
    writing.current = controller;
    setPending(null);
    setBusy("write");
    setIssue(null);
    try {
      const request = workspaceRequest(base, current, input, change, pending, profiles);
      const response = await fetch("/api" + request.path, {
        method: request.method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(request.body), signal,
      });
      const result = await response.json().catch(() => null);
      if (signal.aborted) return;
      if (!response.ok) {
        const message = result?.error?.message ?? result?.detail;
        const conflict = response.status === 409;
        const refresh = conflict || response.status === 404 || response.status >= 500;
        if (adopting && refresh) {
          reload = true;
          onNotify((conflict ? "建档冲突，正在刷新蓝图和建档列表，请重新核对并勾选。" : "正在刷新，请核对建档结果。") +
            (typeof message === "string" ? message : ""));
          return;
        }
        const hint = conflict && change?.kind === "profiles" ? "分工未保存，版本、分工或任务状态有冲突。已保留本地选择，请刷新并核对。"
          : conflict ? "版本或任务状态冲突，草稿已保留。请刷新后核对。" : refresh ? "请刷新核对操作结果。" : "";
        setIssue({ message: hint + (typeof message === "string" ? message : "提交失败，请检查填写内容。"), refresh });
        return;
      }
      if (adopting) {
        if (!current) return;
        const { created } = checkAdoptionResult(result, current, change);
        const assignments = created.filter(record => record.kind === "章节分配").length;
        const summary = assignments ? " 已处理 " + created.length + " 项，含 " + assignments + " 组章节分配。章节正文未改动。"
          : " 新增 " + created.length + " 项，已有档案未改动。";
        onNotify("正式快照 r" + change.preview.published_revision + summary);
        return;
      }
      if (change?.kind === "profiles") checkAssignmentResult(result, change, response.status);
      else checkBlueprint(result, novelId, change ? current?.id : undefined);
      setItems(previous => [result, ...(previous ?? []).filter(record => record.id !== result.id)]);
      setSelectedId(result.id);
      if (!change || change.kind === "modules" || change.kind === "profiles") remember(null);
      if (!change) setStep("concept");
      onNotify(notice(change));
    } catch {
      if (signal.aborted) return;
      if (adopting) {
        reload = true;
        onNotify("无法确认建档结果，正在刷新。请核对已有档案，避免重复提交。");
      } else setIssue({ message: "无法确认操作结果，已保留草稿。请刷新核对，避免重复提交。", refresh: true });
    } finally {
      if (!signal.aborted) {
        writing.current = null;
        if (reload) reloadBlueprints();
        else {
          if (adopting) setAdoptionRefresh(previous => previous + 1);
          setBusy(null);
        }
      }
    }
  }

  function requestChange(change: WorkspaceChange) {
    if (!current || locked || writing.current || (change.kind === "adoption" && active)) return;
    if (change.kind === "profiles" && (assignment !== change || assignmentUpdateProblem(current, change, profiles))) return;
    if (confirmation(current, change, profiles)) {
      reading.current?.abort();
      reading.current = null;
      setPending(change);
    } else void submit(change);
  }

  const missing = boundDraft && !current;
  return <section className="bp-studio" aria-label="整书蓝图工作台" aria-busy={!!busy}>
    <div className="bp-bar">
      <div className="bp-tools bp-catalog">
        {!!items?.length && <div className="bp-picker">
          <GlassSelect label={<span className="sr-only">切换蓝图</span>} className="novel-glass-select" density="compact"
            value={input || missing ? null : currentId} placeholder={input ? "正在新建蓝图" : "切换蓝图"} disabled={!!busy}
            options={items.map(record => ({ value: record.id, label: option(record.name + " · r" + record.revision) }))} onValueChange={choose} />
        </div>}
        {current && !input && !missing && <small>{stamp(current.updated_at)} 更新</small>}
        <span role="status">{busy === "load" ? "正在加载蓝图…" : busy === "write" ? "正在提交…" : dirty ? "有未保存的修改" : ""}</span>
      </div>
      <div className="bp-tools">
        <button type="button" className="bp-btn" disabled={!!busy || !!pending} onClick={reloadBlueprints}><RefreshCw size={13} />刷新蓝图与档案</button>
        {current && !input && <CreateButton size="sm" disabled={!!busy} onClick={() => {
          if (!leaveDraft()) return;
          reading.current?.abort();
          reading.current = null;
          remember({ kind: "new", input: blankBlueprint() });
        }}>新建蓝图</CreateButton>}
      </div>
    </div>
    {issue && <div className="bp-banner bp-danger" role="alert"><CircleAlert size={15} /><span>{issue.message}</span>
      {issue.refresh && <button className="bp-btn" type="button" disabled={!!busy} onClick={() => void load("list")}>刷新并核对</button>}
    </div>}
    {items && (input ? <CreateForm input={input} profiles={profiles} disabled={!!busy} locked={locked}
      onChange={next => remember({ kind: "new", input: next })} onCreate={() => void submit(null)}
      cancel={items.length ? () => { if (leaveDraft() && currentId) void load("select", currentId); } : undefined} />
      : missing ? <div className="bp-card" role="alert">
        <strong>原蓝图已不存在，请复制保留的本地修改。</strong>
        <textarea className="bp-editor" readOnly aria-label="保留的本地草稿"
          value={boundDraft.kind === "profiles" ? assignmentSummary(boundDraft.profiles, profiles) : editedContent(boundDraft)} />
        <button className="bp-btn" type="button" onClick={leaveDraft}>放弃修改并返回</button>
      </div> : current && <>
        <RunBar item={current} locked={locked} editing={!!boundDraft} profileProblem={profileProblem} change={requestChange}
          reassign={assignment ? null : () => {
            if (!locked && !active && !draft && !writing.current) remember(editAssignments(current));
          }} />
        {assignment && <AssignmentPanel item={current} edit={assignment} profiles={profiles} locked={locked} active={active}
          update={remember} cancel={leaveDraft} onRequest={requestChange} />}
        <div className="bp-layout">
          <StageList item={current} profiles={profiles ?? []} step={step} navigate={navigate} />
          {step === "author" ? <AuthorPanel key={current.id} item={current} change={requestChange} locked={locked || active || !!assignment} navigate={navigate} />
            : <ModulePanel key={current.id + ":" + step} item={current} stage={step} edit={edit} update={remember} cancel={leaveDraft}
              change={requestChange} locked={locked || active || !!assignment} disabled={!!busy || active} canGenerate={!profileProblem} navigate={navigate} />}
        </div>
        <Sources item={current} />
        {current.published && <Snapshot published={current.published} />}
        {current.published && <BlueprintAdoption key={current.id} item={current} locked={locked} active={active}
          refresh={adoptionRefresh} onReload={reloadBlueprints} onRequest={requestChange} />}
      </>)}
    {dialog && pending && current && <GlassDialog alert open onOpenChange={open => { if (!open) setPending(null); }}>
      <GlassDialogContent className="bp-dialog">
        <GlassDialogTitle>{dialog.title}</GlassDialogTitle>
        <GlassDialogDescription tabIndex={pending.kind === "profiles" ? 0 : undefined}>《{novelTitle}》 · {current.name}（r{current.revision}）<br />
          {pending.kind === "adoption" ? <span className="bp-adoption-confirmation" tabIndex={0}>{dialog.text}</span> : dialog.text}
        </GlassDialogDescription>
        <GlassDialogFooter>
          <GlassDialogClose>返回</GlassDialogClose>
          <GlassDialogClose variant={pending.kind === "actions" && pending.action === "cancel" ? "destructive" : "solid"}
            onClick={() => void submit(pending)}>{dialog.submit}</GlassDialogClose>
        </GlassDialogFooter>
      </GlassDialogContent>
    </GlassDialog>}
  </section>;
}

function CreateForm({ input, profiles, disabled, locked, onChange, onCreate, cancel }: {
  input: BlueprintInput;
  profiles: Profile[] | null;
  disabled: boolean;
  locked: boolean;
  onChange: (input: BlueprintInput) => void;
  onCreate: () => void;
  cancel?: () => void;
}) {
  const briefError = briefProblem(input);
  const error = profiles ? assignmentProblem(input.profiles, profiles) : "档案加载失败，请刷新蓝图与档案。";
  const invalid = locked || !!briefError || !!error;
  return <form className="bp-create bp-card" onSubmit={event => { event.preventDefault(); if (!invalid) onCreate(); }}>
    <div className="bp-bar">
      <h3><FileText size={16} />新建蓝图</h3>
      <small>创建只保存创意与分工，生成时才会调用模型。</small>
    </div>
    <div className="bp-form-grid">
      <div className="bp-fields">
        <label className="bp-wide">
          <span className="bp-bar">蓝图名称 · 必填<small>{Array.from(input.name).length} / {NAME_LIMIT}</small></span>
          <input required disabled={disabled} value={input.name} placeholder="为这份规划命名" aria-invalid={Array.from(input.name).length > NAME_LIMIT}
            onChange={event => onChange({ ...input, name: event.target.value })} />
        </label>
        {briefFields.map(([field, label, placeholder]) => {
          const length = Array.from(input[field]).length;
          return <label key={field} className={field === "idea" ? "bp-wide" : ""}>
            <span className="bp-bar">{label}{field === "idea" ? " · 必填" : ""}
              <small className={length > BRIEF_LIMIT ? "bp-danger" : ""}>{length} / {BRIEF_LIMIT}</small>
            </span>
            <textarea disabled={disabled} required={field === "idea"} value={input[field]} rows={field === "idea" ? 4 : 3}
              placeholder={placeholder} aria-invalid={length > BRIEF_LIMIT}
              onChange={event => onChange({ ...input, [field]: event.target.value })} />
          </label>;
        })}
      </div>
      <AssignmentFields values={input.profiles} profiles={profiles} disabled={disabled}
        onChange={values => onChange({ ...input, profiles: values })}
        hint={error || "主编负责创意分析，各阶段会依次使用此前可用的草稿。"} />
    </div>
    <div className="bp-rule bp-bar">
      <small>{briefError || "仅使用你填写的材料和前序可用模块，不会自动读取作品。"}</small>
      <div className="bp-tools">
        {cancel && <button type="button" className="bp-btn" disabled={disabled} onClick={cancel}>取消</button>}
        <CreateButton size="sm" type="submit" disabled={invalid}>创建蓝图草稿</CreateButton>
      </div>
    </div>
  </form>;
}

function RunBar({ item, locked, change, editing, profileProblem, reassign }: PanelProps & {
  editing: boolean; profileProblem: string; reassign: (() => void) | null;
}) {
  const { run } = item;
  const commands = runActions(run);
  const active = commands.includes("cancel");
  const outdated = outdatedRun(item);
  const filled = STAGES.filter(stage => item.modules[stage].content.trim()).length;
  const stage = run?.stage ?? run?.requested_stage;
  return <div className="bp-card bp-run">
    <div className="bp-bar">
      <div className="bp-tools" role="status">
        <strong className="bp-state" data-tone={run?.status}>{run ? runLabels[run.status] : "未生成"}</strong>
        {stage && <strong>{stageLabels[stage]}</strong>}
        <small>已有内容 {filled} / 6 · 已接受 {publishableStages(item).length} / 6</small>
        {run && shouldPoll(run) && <small>自动刷新中</small>}
      </div>
      <div className="bp-tools">
        {reassign && <button type="button" className="bp-btn" disabled={locked || active || editing} onClick={reassign}>
          <Users size={14} />重新分配 Agent
        </button>}
        {commands.map(action => {
          const { name, icon: Icon } = actions[action];
          const invokesModel = action === "resume" || action === "retry";
          return <button key={action} type="button" className={"bp-btn" + (action === "cancel" ? " bp-danger" : "")}
            disabled={locked || (invokesModel && (outdated || !!profileProblem || editing))}
            onClick={() => change({ kind: "actions", action })}><Icon size={13} />{name}</button>;
        })}
        {!active && <GlassButton className="glass-primary" size="sm" material="tinted" icon={<Wand2 size={14} />} iconPosition="start"
          disabled={locked || editing || !!profileProblem} onClick={() => change({ kind: "generate" })}>
          {filled ? "重新生成全部" : "生成全部阶段"}
        </GlassButton>}
      </div>
    </div>
    {run?.status === "paused" && run.in_flight && <p className="bp-banner">当前请求仍在执行。可以现在恢复，不会重复发送这次请求。</p>}
    {run?.error && <p className={run.status === "cancelled" ? "bp-muted" : "bp-danger"} role="status">{run.error}</p>}
    {outdated && <p className="bp-warning">任务基于 r{run?.blueprint_revision}，草稿已变为 r{item.revision}。{active ? "请取消当前任务后重新生成。" : "不能重试旧任务，请重新生成。"}</p>}
    {active && <small>生成任务结束或取消后才能调整分工。</small>}
    {!active && editing && reassign && <small>请先保存或取消模块修订，再调整分工。</small>}
    {profileProblem && reassign && <p className="bp-warning" role="status">{profileProblem} 可通过「重新分配 Agent」修改分工，不影响手动审阅、发布和逐项建档。</p>}
    <small>生成只使用创作材料和此前未拒绝、无需复核的模块，不自动读取原作品。模型调用可能产生费用。</small>
  </div>;
}

function StageList({ item, step, profiles, navigate }: {
  item: Blueprint; step: Step; profiles: Profile[]; navigate: (step: Step) => void;
}) {
  const stages: Step[] = [...STAGES, "author"];
  return <nav className="bp-card bp-nav" aria-label="蓝图阶段">
    <GlassTabs<Step> className="workbench-glass-tabs bp-steps" highlightClassName="workbench-glass-highlight"
      size="sm" orientation="vertical" aria-label="生成与审阅阶段" value={step} onValueChange={navigate}
      options={stages.map((stage, index) => {
        const author = stage === "author";
        const title = author ? "作者确认" : stageLabels[stage];
        const agent = author ? "" : !item.profiles[stage] ? "未分配 Agent"
          : profiles.find(profile => profile.id === item.profiles[stage])?.name ?? "档案不可用";
        const running = !author && item.run?.stage === stage && shouldPoll(item.run);
        const state = author ? (item.published ? "已发布 r" + item.published.revision : "未发布") : stageState(item, stage);
        const caption = author ? "选择发布模块" : (stage === "concept" ? "主编 · " : "") + agent;
        const tone = author ? "author" : item.modules[stage].stale ? "stale" : item.modules[stage].decision;
        return {
          value: stage, "aria-label": [title, state, caption, running ? "当前任务" : ""].filter(Boolean).join("，"),
          label: <span className="bp-step" data-tone={tone} data-running={running || undefined}>
            <span className="bp-index">{author ? <BookCheck size={15} /> : "0" + (index + 1)}</span>
            <span><strong>{title}</strong><small title={caption}>{caption}</small></span>
            <span className="bp-status">{state}</span>
          </span>,
        };
      })} />
  </nav>;
}

function Sources({ item }: { item: Blueprint }) {
  return <details className="bp-card bp-fold">
    <summary>创作材料 · {item.name}</summary>
    <div className="bp-source">
      {briefFields.map(([field, label]) => item[field].trim() && <div key={field}>
        <strong>{label}</strong><p className="bp-plain" tabIndex={0}>{item[field]}</p>
      </div>)}
    </div>
  </details>;
}

function Snapshot({ published }: { published: NonNullable<Blueprint["published"]> }) {
  const stages = STAGES.filter(stage => published.modules[stage] !== undefined);
  return <details className="bp-card bp-fold">
    <summary>正式框架 · r{published.revision} · {stages.length} 个模块 <small>{stamp(published.created_at)} 发布</small></summary>
    <div className="bp-source">
      <small>这是上次发布的只读快照。编辑和生成草稿不会改变此版本。</small>
      {stages.map(stage => <details className="bp-fold" key={stage}>
        <summary>{stageLabels[stage]}</summary>
        <Preview text={published.modules[stage] ?? ""} label={"正式框架 · " + stageLabels[stage]} />
      </details>)}
    </div>
  </details>;
}

function Preview({ text, label }: { text: string; label: string }) {
  return <div className="bp-preview" role="region" tabIndex={0} aria-label={label}>
    <MarkdownContent content={text} interactive={false} />
  </div>;
}

type ModulePanelProps = PanelProps & {
  stage: Stage;
  edit: ModuleEdit | null;
  update: (edit: ModuleEdit) => void;
  cancel: () => boolean;
  disabled: boolean;
  canGenerate: boolean;
  navigate: (step: Step) => void;
};

function ModulePanel({ item, stage, change, locked, edit, update, cancel, disabled, canGenerate, navigate }: ModulePanelProps) {
  const entry = item.modules[stage];
  const { content, stale, decision } = entry;
  const blocks = useMemo(() => moduleBlocks(content), [content]);
  const [selected, setSelected] = useState<number | null>(null);
  const [preview, setPreview] = useState(false);
  const [compare, setCompare] = useState(false);
  const index = STAGES.indexOf(stage);
  const next = STAGES[index + 1];
  const filled = !!content.trim();
  const block = selected === null ? null : blocks[selected] ?? null;
  const displayed = block ? content.slice(block.start, block.end) : content;
  const fullText = edit ? editedContent(edit) : content;
  const size = Array.from(fullText).length;
  const invalid = !fullText.trim() || size > MODULE_LIMIT;
  const conflict = !!edit && (edit.revision !== item.revision || edit.original !== content);
  const title = stageLabels[stage];
  const group = stage === "characters" ? "人物或关系" : stage === "plot" ? "剧情条目" : stage === "world" ? "设定或地图" : stage === "chapters" ? "分卷或章节" : "段落";
  const downstream = STAGES.slice(index + 1).filter(key => item.modules[key].content.trim());

  function begin() {
    setPreview(false);
    setCompare(false);
    update({ kind: "edit", id: item.id, revision: item.revision, stage, original: content, block, text: displayed });
  }

  function save(result: Decision) {
    if (invalid || conflict || locked) return;
    change({ kind: "modules", stage, content: fullText, decision: result });
  }

  return <section className="bp-card bp-module" aria-label={title + "草稿"}>
    <div className="bp-bar">
      <div className="bp-tools">
        <h3>{title}</h3>
        <span className="bp-state" data-tone={stale ? "stale" : decision}>{stageState(item, stage)}</span>
        <small className={size > MODULE_LIMIT ? "bp-danger" : ""}>{size} / {MODULE_LIMIT} 字</small>
      </div>
      {!edit && <button type="button" className="bp-btn" disabled={locked || !canGenerate} onClick={() => change({ kind: "generate", stage })}>
        <Wand2 size={13} />{filled ? "重新生成此模块" : "只生成此模块"}
      </button>}
    </div>
    <small>{hints[stage]}</small>
    {stage === "plot" && edit && !preview && <details className="bp-fold">
      <summary>剧情节点与连线格式示例</summary>
      <p className="bp-plain">{"## 主线｜寻找灯塔\n船队寻找回港的航路。\n\n## 剧情节点｜灯塔熄灭\n节点类型：转折\n等级：A\n说明：船队失去航向。\n剧情线：寻找灯塔\n\n## 剧情节点｜探索航道\n节点类型：线索\n等级：B\n说明：发现水面反光。\n剧情线：寻找灯塔\n\n## 剧情连线｜条件\n起点：灯塔熄灭\n终点：探索航道\n条件说明：船队选择沿岸前进"}</p>
      <small>节点类型、等级（S、A、B、C、D）、说明各占一行。剧情线选填，多条线名用顿号分隔。</small>
      <small>连线类型为普通、条件、互斥、平行或自定义。起点与终点分别写节点名，条件说明选填。多条连线可共用起点或终点。</small>
    </details>}
    {stage === "plot" && edit && !preview && <details className="bp-fold">
      <summary>故事事件与时间线格式示例</summary>
      <p className="bp-plain">{"## 故事事件｜起航\n世界时间：初冬\n顺序：1\n说明：船队离开雾港。\n人物：叶舟\n地点：雾港\n叙事模式：闪回\n叙事时间：第二章\n叙事顺序：2\n作者时间：初稿\n\n## 故事事件｜熄灯\n世界时间：冬至\n顺序：2\n说明：远处的灯塔熄灭。\n人物：叶舟\n\n## 时间线｜归航\n类型：人物\n范围：叶舟\n事件：起航、熄灯"}</p>
      <small>事件必填世界时间、整数顺序和说明。叙事模式可选线性、闪回、预叙、时间跳跃或平行叙事。人物和地点须先建档。</small>
      <small>全局、平行时间线不填范围，人物、地点、剧情线、事件时间线各指定一个范围。按展示顺序列出事件名，同一事件可属于多条线。</small>
    </details>}
    {stage === "plot" && edit && !preview && <details className="bp-fold">
      <summary>伏笔格式示例</summary>
      <p className="bp-plain">{"## 伏笔｜半枚蓝印\n描述：灯座上留有半枚蓝印。\n表层含义：旧船票印记\n真实含义：失踪者留下的暗号\n重要程度：4\n关联人物：叶舟、陈星\n关联事件：熄灯\n关联时间线：归航\n埋设章节：入港\n计划回收章节：退潮"}</p>
      <small>只需填写标题和描述。重要程度为 1 至 5，默认 3。多项关联用顿号分隔，章节写本书完整章名，未定可省略。</small>
      <small>新伏笔默认为未回收。实际回收章节、状态和作者备注请在「伏笔追踪」中编辑。</small>
    </details>}
    {stage === "chapters" && edit && !preview && <details className="bp-fold">
      <summary>分卷与章节格式示例</summary>
      <p className="bp-plain">{"## 分卷｜潮汐\n摘要：寻找失踪的船队。\n\n## 章节｜第二章 夜航\n所属卷：潮汐\n摘要：叶舟起航后发现灯塔熄灭。"}</p>
      <small>卷摘要可省略，章摘要必填，最多 500 字。每行一个字段，未分卷的章节不写所属卷。先确认分卷，再确认章节。</small>
      <small>新章按蓝图顺序追加为空白草稿，摘要可在章节历史首版查看。不会覆盖初始章或已有正文。</small>
    </details>}
    {stage === "chapters" && edit && !preview && <details className="bp-fold">
      <summary>章节分配格式示例</summary>
      <p className="bp-plain">{"## 章节分配｜第二章 夜航\n剧情节点：偏航\n人物出场：叶舟、陈星\n故事事件：熄灯"}</p>
      <small>每章单列一组分配，至少填写一类，同类名称用顿号分隔，合计最多 50 项。先建立本书章节和目标，再刷新列表确认分配。</small>
      <small>节点和事件会追加「计划章节」关联，保留原有关联。人物只记计划出场，不改正文。</small>
    </details>}
    {stage === "world" && edit && !preview && <details className="bp-fold">
      <summary>地图格式示例</summary>
      <p className="bp-plain">{"## 地点｜雾港\n退潮时通航。\n\n## 地图｜海湾\n区域：北岸｜礁石密布\n地点：渡口｜摆渡人值守｜绑定地点：雾港\n地点：灯塔"}</p>
      <small>地点写在所属区域下方，每图合计 1 至 50 项，名称不可重复。说明与绑定可省略，绑定须对应本书的唯一地点。</small>
    </details>}
    {stale && <div className="bp-banner bp-warning" role="status">上游已有变化。请核对全文后单独接受、修订或重新生成。待复核内容不能批量接受或发布。</div>}
    {edit ? <>
      {(conflict || compare) && <div className="bp-compare">
        <strong className="bp-warning" role="alert">{conflict ? "版本已变化，本地修改仍保留。请与最新版本比对。" : "请合并所需内容，保存将替换最新模块全文。"}</strong>
        <label>服务器全文 · r{item.revision}<textarea readOnly rows={6} value={content} /></label>
        {conflict && <button type="button" className="bp-btn" disabled={locked} onClick={() => {
          update(rebaseEdit(edit, item));
          setSelected(null);
          setPreview(false);
          setCompare(true);
        }}>保留修改，转为全文核对</button>}
      </div>}
      <div className="bp-bar">
        <strong>{edit.block ? "单段修订 · " + group : "全文修订"} · r{edit.revision}</strong>
        <GlassTabs<"edit" | "preview"> aria-label="修订视图" size="sm" value={preview ? "preview" : "edit"}
          className="workbench-glass-tabs bp-tabs" highlightClassName="workbench-glass-highlight"
          options={[{ value: "edit", label: "编辑" }, { value: "preview", label: "全文预览" }]}
          onValueChange={value => setPreview(value === "preview")} />
      </div>
      {preview ? <Preview text={fullText} label={title + "修订预览"} /> : <textarea autoFocus className="bp-editor" rows={14}
        aria-label={title + (edit.block ? "单段修订" : "全文修订")} value={edit.text} readOnly={disabled} aria-invalid={invalid}
        placeholder={stage === "characters" ? "用 ## 姓名 分隔人物档案" : stage === "plot" ? "用 ## 分类｜名称 分隔剧情条目"
          : stage === "chapters" ? "用 ## 分卷｜卷名、## 章节｜章名、## 章节分配｜章名 分隔规划" : "填写模块内容，支持 Markdown"}
        onChange={event => update({ ...edit, text: event.target.value })} />}
      <small className={invalid ? "bp-danger" : ""} role="status">
        {invalid ? "模块全文须为 1 至 32000 字。" : (edit.block ? "仅替换选中段落。" : "") + "保存后本模块转为待审阅。"}
        {!!downstream.length && "修改内容后，" + downstream.map(key => stageLabels[key]).join("、") + "需复核。"}
      </small>
      <div className="bp-tools bp-end">
        <button type="button" className="bp-btn" onClick={cancel}>取消修订</button>
        <GlassButton size="sm" material="tinted" className="glass-primary" icon={<Save size={13} />} iconPosition="start"
          disabled={locked || invalid || conflict || fullText === content} onClick={() => save("pending")}>保存修订</GlassButton>
      </div>
    </> : <>
      <div className="bp-bar">
        {blocks.length > 1 && <div className="bp-tools bp-locate">
          <div className="bp-picker">
            <GlassSelect density="compact" className="novel-glass-select" label={<span className="sr-only">定位{group}</span>}
              value={block ? String(selected) : "all"} onValueChange={value => setSelected(value && value !== "all" ? Number(value) : null)}
              options={[{ value: "all", label: "全文 · " + blocks.length + " 段" }, ...blocks.map((part, position) => {
                const name = content.slice(part.start, part.end).split("\n", 1)[0].replace(/^\s*#+\s*/, "").trim().slice(0, 70);
                return { value: String(position), label: option((position + 1) + " · " + name) };
              })]} />
          </div>
          {block && selected !== null && <>
            <button className="bp-btn" type="button" aria-label="上一段" disabled={selected === 0} onClick={() => setSelected(selected - 1)}><ChevronLeft size={14} /></button>
            <button className="bp-btn" type="button" aria-label="下一段" disabled={selected === blocks.length - 1} onClick={() => setSelected(selected + 1)}><ChevronRight size={14} /></button>
          </>}
        </div>}
        <button className="bp-btn" type="button" disabled={locked} onClick={begin}><Pencil size={13} />{!filled ? "手动填写" : block ? "修订此段" : "修订全文"}</button>
      </div>
      {filled ? <Preview key={block ? block.start + ":" + block.end : "all"} text={displayed} label={title + "草稿预览"} />
        : <div className="bp-empty"><FileText size={24} /><strong>尚无{title}草稿</strong><span>可以手动填写，或使用指定的 Agent 生成。</span></div>}
      {filled && (block ? <div className="bp-bar">
        <small>接受或拒绝针对整个模块，请先返回全文。</small>
        <button className="bp-btn" type="button" onClick={() => setSelected(null)}>返回全文</button>
      </div> : <div className="bp-tools bp-end">
        {decision !== "pending" && !stale && <button className="bp-btn" type="button" disabled={locked} onClick={() => save("pending")}>撤回决定</button>}
        <button className="bp-btn bp-danger" type="button" disabled={locked || (decision === "rejected" && !stale)} onClick={() => save("rejected")}><X size={13} />拒绝</button>
        <GlassButton className="glass-primary" material="tinted" size="sm" icon={<Check size={13} />} iconPosition="start"
          disabled={locked || (decision === "accepted" && !stale)} onClick={() => save("accepted")}>
          {stale ? "核对后接受" : decision === "accepted" ? "已接受" : "接受此模块"}
        </GlassButton>
      </div>)}
      <div className="bp-rule bp-bar">
        <button type="button" className="bp-btn" disabled={!index || disabled && !locked} onClick={() => navigate(STAGES[index - 1])}><ChevronLeft size={14} />上一阶段</button>
        <button type="button" className="bp-btn" onClick={() => navigate(next ?? "author")}>{next ? "下一阶段 · " + stageLabels[next] : "作者确认"}<ArrowRight size={14} /></button>
      </div>
    </>}
  </section>;
}

function AuthorPanel({ item, locked, change, navigate }: PanelProps & { navigate: (step: Step) => void }) {
  const [selection, setSelection] = useState<Stage[]>([]);
  const eligible = publishableStages(item);
  const selected = eligible.filter(stage => selection.includes(stage));
  const canAccept = reviewableStages(item).some(stage => item.modules[stage].decision === "pending");
  const omitted = STAGES.filter(stage => item.published?.modules[stage] !== undefined && !selected.includes(stage));
  return <section className="bp-card bp-author" aria-label="作者确认与发布">
    <div className="bp-bar">
      <h3><ShieldCheck size={16} />作者确认</h3>
      <button className="bp-btn" type="button" disabled={locked || !canAccept} onClick={() => change({ kind: "accept-all" })}>
        <CheckCheck size={14} />接受全部可审阅模块
      </button>
    </div>
    <small>批量接受将跳过空白、已拒绝和待复核模块。只有已接受且无需复核的模块可以发布。</small>
    <div className="bp-review">
      {STAGES.map(stage => {
        const entry = item.modules[stage];
        const available = eligible.includes(stage);
        return <div className="bp-review-row" key={stage}>
          <label>
            <input type="checkbox" disabled={locked || !available} checked={selected.includes(stage)} aria-label={"发布" + stageLabels[stage]}
              onChange={event => setSelection(event.target.checked ? [...selected, stage] : selected.filter(key => key !== stage))} />
            <strong>{stageLabels[stage]}</strong>
          </label>
          <span className="bp-status" data-tone={entry.stale ? "stale" : entry.decision}>{stageState(item, stage)}</span>
          <button type="button" className="bp-link" aria-label={"查看" + stageLabels[stage]} onClick={() => navigate(stage)}>查看<ChevronRight size={13} /></button>
          {entry.content.trim() && <p>{entry.content.slice(0, 160)}</p>}
        </div>;
      })}
    </div>
    <div className="bp-bar">
      <div className="bp-tools">
        <button type="button" className="bp-btn" disabled={locked || !eligible.length}
          onClick={() => setSelection(selected.length === eligible.length ? [] : eligible)}>{eligible.length && selected.length === eligible.length ? "清空选择" : "全选可发布"}</button>
        <small>已选 {selected.length} / {eligible.length}</small>
      </div>
      <GlassButton className="glass-primary" size="sm" material="tinted" disabled={locked || !selected.length}
        icon={<BookCheck size={14} />} iconPosition="start" onClick={() => change({ kind: "publish", stages: selected })}>发布为正式框架</GlassButton>
    </div>
    {item.published && <p className="bp-warning">再次发布将替换 r{item.published.revision} 的正式框架。
      {!!selected.length && !!omitted.length && "本次将移除：" + omitted.map(stage => stageLabels[stage]).join("、") + "。"}</p>}
    <small>发布独立保存所选模块的快照，不会改动正文或世界库。</small>
  </section>;
}
