"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from "react";
import { ChevronLeft, ChevronRight, GitBranch, GitFork, GitMerge, History, RefreshCw, Save, Undo2, X } from "lucide-react";
import { CreateButton } from "@/components/create-button";
import { GlassButton } from "@/components/liquid-glass/glass-button";
import {
  GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogDescription, GlassDialogFooter, GlassDialogTitle,
} from "@/components/liquid-glass/glass-dialog";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { GlassTabs } from "@/components/liquid-glass/glass-tabs";
import { api, formatNumber } from "@/lib/api";
import {
  applyBranch, branchActions, branchKey, branchKinds, branchLength, branchPath, branchStates, canApply,
  checkBranchDetail, checkBranchList, checkBranchOptions, checkBranchReceipt, checkBranchVersion, compareItems,
  draftLimits, draftProblem, nameProblem, recoverDrafts, saveBranch, startBranch,
  type BranchAction, type BranchDetail, type BranchItem, type BranchKind, type BranchList, type BranchOptions,
  type BranchRequest, type BranchSummary, type BranchTarget, type BranchVersion,
} from "@/lib/branches";
import { highlightChange, showWhitespace } from "@/lib/decision-log";
import { buildProposalDiff, editProposalText, proposalContext } from "@/lib/proposal-diff";
import "./branch-workspace.css";

type Props = { novelId: string; onNotify: (message: string) => void; guard?: RefObject<(() => boolean) | null>; onMerged?: () => void };
type Session = { detail: BranchDetail; drafts: Map<string, string>; unresolved: Set<string> };
type Form = { source: BranchDetail | null; name: string; selected: Set<string>; descendants: boolean };
type Review = { action: BranchAction; selected: Set<string> };
type View = "edit" | "diff" | "versions" | "apply";
const views = [
  { value: "edit", label: "实验稿" }, { value: "diff", label: "三方差异" },
  { value: "versions", label: "版本对照" }, { value: "apply", label: "合并与更新" },
] as const;
const messages = {
  create: "已创建实验分支。", fork: "已复制分支快照，保留原基线。", save: "实验稿已保存，正式作品未变。",
  merge: "选中条目已合并到正式作品，分支基线已更新。", rebase: "选中条目的基线已更新，正式作品未变。",
};
const stateHints = {
  unchanged: "实验稿与基线一致。", changed: "实验稿已改动，可在「合并与更新」中勾选。",
  upstream: "正式版本已更新。更新基线时，此项实验稿会同步为新的正式内容。",
  identical: "正式内容已与实验稿相同，无需合并，可更新基线。",
  conflict: "正式版本也有改动。请先核对三方差异；更新基线会保留实验稿，不会自动合并正文。",
  missing: "正式目标已不存在。仍可查看实验稿，但不能合并或更新基线。",
};
const errorText = (error: unknown) => error instanceof Error && error.message || "请稍后重试。";
const titleOf = (item: BranchTarget) => item.title || item.target_id;
const labelOf = (item: BranchTarget) => branchKinds[item.kind] + " · " + titleOf(item);
const tally = (value: string) => formatNumber(branchLength(value)) + " 字符";
const stamp = (value: string) => new Date(value).toLocaleString("zh-CN", { dateStyle: "medium", timeStyle: "short" });
const emptyDrafts = () => ({ drafts: new Map<string, string>(), unresolved: new Set<string>() });

function toggle(selected: Set<string>, key: string) {
  const next = new Set(selected);
  if (next.has(key)) next.delete(key);
  else next.add(key);
  return next;
}

function catalogWith(list: BranchSummary[], detail: BranchDetail) {
  const summary: BranchSummary = {
    id: detail.id, novel_id: detail.novel_id, name: detail.name, parent_id: detail.parent_id,
    parent_revision: detail.parent_revision, revision: detail.revision, item_count: detail.item_count,
    created_at: detail.created_at, updated_at: detail.updated_at,
  };
  return list.some(item => item.id === summary.id) ? list.map(item => item.id === summary.id ? summary : item) : [summary, ...list];
}

export function BranchWorkspace(props: Props) {
  if (!props.novelId.trim()) return <p className="planning-footnote" role="status">请先关联书籍，再使用实验分支。</p>;
  return <BookBranches key={props.novelId} {...props} />;
}

function BookBranches({ novelId, onNotify, guard, onMerged }: Props) {
  const [branches, setBranches] = useState<BranchSummary[]>([]);
  const [session, setSession] = useState<Session | null>(null);
  const [form, setForm] = useState<Form | null>(null);
  const [review, setReview] = useState<Review | null>(null);
  const [busy, setBusy] = useState("正在读取分支…");
  const [error, setError] = useState("");
  const [verify, setVerify] = useState(false);
  const [generation, setGeneration] = useState(0);
  const reading = useRef<AbortController | null>(null);
  const writing = useRef<AbortController | null>(null);
  const dirty = !!session?.drafts.size || !!(form && (form.name || form.selected.size || form.descendants));
  const detail = session?.detail;
  const options = useMemo(() => branches.map(item => ({ value: item.id,
    label: <span className="bw-clip" title={item.name}>{item.name} · r{item.revision} · {item.item_count} 项</span>,
  })), [branches]);

  const load = useCallback(async (previous?: Session, requested?: string) => {
    if (writing.current) return;
    reading.current?.abort();
    const controller = new AbortController();
    reading.current = controller;
    const signal = controller.signal;
    setBusy("正在核对分支与正式版本…");
    setError("");
    try {
      const catalog = requested ? null : checkBranchList(await api<BranchList>(branchPath(novelId), { signal }), novelId);
      if (signal.aborted) return;
      const id = requested ?? previous?.detail.id ?? catalog?.[0]?.id;
      if (catalog && !previous) setBranches(catalog);
      if (!id) return;
      const result = await api<BranchDetail>(branchPath(novelId, id), { signal });
      if (signal.aborted) return;
      const latest = checkBranchDetail(result, novelId, id);
      const local = previous?.detail.id === id ? recoverDrafts(previous.detail, latest, previous.drafts, previous.unresolved) : emptyDrafts();
      setSession({ detail: latest, ...local });
      setBranches(list => catalogWith(catalog ?? list, latest));
      setVerify(false);
      setGeneration(value => value + 1);
    } catch (failure) {
      if (!signal.aborted) setError(errorText(failure) + (previous?.drafts.size ? " 本地草稿已保留。" : ""));
    } finally {
      if (reading.current === controller) reading.current = null;
      if (!signal.aborted) setBusy("");
    }
  }, [novelId]);

  useEffect(() => {
    void load();
    return () => {
      reading.current?.abort();
      writing.current?.abort();
    };
  }, [load]);

  useEffect(() => {
    function leave() {
      if (writing.current || review) return false;
      return !dirty || window.confirm("离开实验分支？尚未保存的本地修改将丢失。");
    }
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = true;
    }
    if (guard) guard.current = leave;
    if (dirty || writing.current) window.addEventListener("beforeunload", warn);
    return () => {
      if (guard?.current === leave) guard.current = null;
      window.removeEventListener("beforeunload", warn);
    };
  }, [guard, dirty, busy, review]);

  function switchBranch(id: string | null) {
    if (!id || id === detail?.id || !branches.some(item => item.id === id) || busy || form || review) return;
    if (dirty && !window.confirm("切换分支将放弃所有未保存的实验稿，确定切换？")) return;
    void load(session ?? undefined, id);
  }

  function compose(source: BranchDetail | null) {
    if (busy || dirty || review) return;
    setError("");
    setForm({ source, name: "", selected: new Set(), descendants: false });
  }

  async function submit(build: () => BranchRequest) {
    if (writing.current || reading.current) return;
    setReview(null);
    setError("");
    let request: BranchRequest;
    try {
      request = build();
    } catch (failure) {
      setError(errorText(failure));
      return;
    }
    const controller = new AbortController();
    writing.current = controller;
    setBusy(request.type === "merge" ? "正在合并到正式作品…" : "正在保存分支…");
    try {
      const result = await api<BranchDetail>(request.path, {
        method: request.method, body: JSON.stringify(request.body), signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      const latest = checkBranchReceipt(result, novelId, detail ?? null, request);
      setBranches(list => catalogWith(list, latest));
      const remaining = request.type === "save" && session
        ? recoverDrafts(session.detail, latest, session.drafts, session.unresolved) : emptyDrafts();
      setSession({ detail: latest, ...remaining });
      setForm(null);
      setVerify(false);
      setGeneration(value => value + 1);
      onNotify(remaining.drafts.size ? "此项已保存，另有 " + remaining.drafts.size + " 项本地修改待保存。" : messages[request.type]);
      if (request.type === "merge") onMerged?.();
    } catch (failure) {
      if (controller.signal.aborted) return;
      const applying = request.type === "merge" || request.type === "rebase";
      if (applying) setVerify(true);
      setError(errorText(failure) + (applying ? " 未确认操作结果，请先刷新核对。" :
        form ? " 创建信息已保留，请核对后重试。" : " 本地实验稿已保留，可刷新核对后继续。"));
    } finally {
      if (writing.current === controller) writing.current = null;
      if (!controller.signal.aborted) setBusy("");
    }
  }

  return <section className="bw-workspace" aria-label="实验分支">
    {busy && <p role="status">{busy}</p>}
    {error && <p className="bw-warning" role="alert">{error}</p>}
    <div className="bw-stack" inert={!!busy || !!review} aria-busy={!!busy}>
      {form ? <BranchForm novelId={novelId} branches={branches} form={form} change={setForm}
        cancel={() => { if (!dirty || window.confirm("放弃尚未创建的分支信息？")) { setForm(null); setError(""); } }}
        create={choices => void submit(() => startBranch(novelId, branches, form.name, form.source, choices, form.selected, form.descendants))} /> : <>
        <div className="bw-bar">
          <div className="bw-picker">
            <GitBranch size={16} aria-hidden />
            <GlassSelect label={<span className="sr-only">当前实验分支</span>} className="novel-glass-select" density="compact"
              options={options} value={detail?.id ?? null} disabled={!branches.length || !!busy} placeholder={branches.length ? "选择分支" : "暂无实验分支"}
              onValueChange={switchBranch} />
          </div>
          <div className="bw-tools">
            <button className="bw-btn" type="button" onClick={() => void load(session ?? undefined)}><RefreshCw size={13} />刷新核对</button>
            {detail && <button className="bw-btn" type="button" disabled={dirty || verify} onClick={() => compose(detail)}><GitFork size={13} />复制分支</button>}
            <CreateButton size="sm" disabled={dirty} onClick={() => compose(null)}>新建分支</CreateButton>
          </div>
        </div>
        {session ? <BranchDesk key={session.detail.id} session={session} branches={branches} update={setSession} verify={verify}
          generation={generation} review={setReview} save={drafts => void submit(() => saveBranch(novelId, session.detail, drafts))} /> :
          !busy && !error && <div role="status" className="bw-empty">本书还没有实验分支。新建分支后，可独立试写结局、调整人物命运或剧情节点。只有确认合并才会改动正式作品。</div>}
      </>}
    </div>
    {review && session && <ConfirmAction review={review} detail={session.detail} cancel={() => setReview(null)}
      confirm={() => { if (!dirty && !verify) void submit(() => applyBranch(novelId, session.detail, review.action, review.selected, true)); }} />}
  </section>;
}

const kinds = [{ value: "all", label: "全部" }, { value: "chapter", label: "章节" }, { value: "character", label: "人物" }, { value: "plot_node", label: "剧情节点" }] as const;
const pageSize = 12;

function BranchForm({ novelId, branches, form, change, cancel, create }: {
  novelId: string; branches: BranchSummary[]; form: Form; change: (form: Form) => void;
  cancel: () => void; create: (choices: BranchOptions | null) => void;
}) {
  const { source, name, selected, descendants } = form;
  const [choices, setChoices] = useState<BranchOptions | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [kind, setKind] = useState<BranchKind | "all">("all");
  const [query, setQuery] = useState("");
  const [onlyPicked, setOnlyPicked] = useState(false);
  const [page, setPage] = useState(0);
  const problem = nameProblem(name, branches);
  const matches = useMemo(() => {
    const term = query.trim().toLowerCase();
    return choices?.targets.filter(item => (kind === "all" || item.kind === kind) && (!onlyPicked || selected.has(branchKey(item))) &&
      (!term || (item.title + " " + item.target_id).toLowerCase().includes(term))) ?? [];
  }, [choices, selected, query, kind, onlyPicked]);
  const pages = Math.ceil(matches.length / pageSize);
  const index = Math.max(0, Math.min(page, pages - 1));
  const plotSelected = Array.from(selected).some(key => key.startsWith("plot_node:"));
  useEffect(() => {
    if (source) return;
    const controller = new AbortController();
    async function load() {
      try {
        const result = await api<BranchOptions>(branchPath(novelId) + "/options", { signal: controller.signal });
        if (!controller.signal.aborted) setChoices(checkBranchOptions(result, novelId));
      } catch (failure) {
        if (!controller.signal.aborted) setError(errorText(failure));
      }
    }
    void load();
    return () => controller.abort();
  }, [novelId, source, attempt]);

  return <section className="bw-card" aria-label={source ? "复制分支" : "新建分支"}>
    <div className="bw-bar"><h3>{source ? "复制分支快照" : "从正式作品创建分支"}</h3>
      <button type="button" className="bw-btn" onClick={cancel}><X size={13} />取消</button></div>
    <label className="bw-stack bw-field">分支名称
      <input type="text" autoFocus placeholder="本书内唯一，最多 80 个字符" value={name} aria-invalid={!!name && !!problem}
        onChange={event => change({ ...form, name: event.target.value })} />
    </label>
    {name && problem && <small role="alert" className="bw-error">{problem}</small>}
    {source ? <p>复制《{source.name}》r{source.revision} 的 {source.item_count} 项实验稿和基线，不用最新正式内容替换原基线。</p> : <>
      <div className="bw-bar">
        <GlassTabs<BranchKind | "all"> size="sm" aria-label="条目类型" options={kinds} value={kind} onValueChange={value => { setKind(value); setPage(0); }}
          className="workbench-glass-tabs bw-tabs" highlightClassName="workbench-glass-highlight" />
        <input type="search" className="bw-search" placeholder="搜索标题或编号" aria-label="搜索本书条目" value={query}
          onChange={event => { setQuery(event.target.value); setPage(0); }} />
      </div>
      <div className="bw-bar">
        <label className="bw-check"><input type="checkbox" checked={onlyPicked} onChange={event => { setOnlyPicked(event.target.checked); setPage(0); }} />只看已选</label>
        <small role="status">{choices && "匹配 " + formatNumber(matches.length) + " 项 · "}已选 {selected.size} / 100 项</small>
      </div>
      {error ? <div className="bw-bar bw-warning" role="alert">{error}
        <button type="button" className="bw-btn" onClick={() => { setError(""); setAttempt(attempt + 1); }}>重试</button></div> :
        !choices ? <small role="status">正在读取本书条目…</small> : matches.length ? <div className="bw-picks">
          {matches.slice(index * pageSize, (index + 1) * pageSize).map(item => {
            const key = branchKey(item);
            const checked = selected.has(key);
            return <label className="bw-choice" key={key} data-selected={checked}>
              <input type="checkbox" checked={checked} disabled={!checked && selected.size >= 100} onChange={() => {
                const next = toggle(selected, key);
                change({ ...form, selected: next, descendants: descendants && Array.from(next).some(value => value.startsWith("plot_node:")) });
              }} />
              <span><strong>{labelOf(item)}</strong><small>{item.target_id}</small></span>
            </label>;
          })}
        </div> : <p className="bw-empty" role="status">{choices.targets.length ? "没有符合条件的条目。" : "本书尚无可复制的章节、人物或剧情节点。"}</p>}
      {pages > 1 && <Pager index={index} count={pages} go={setPage} label="候选条目" />}
      <label className="bw-check"><input type="checkbox" disabled={!plotSelected} checked={descendants}
        onChange={event => change({ ...form, descendants: event.target.checked })} />沿出边复制所选剧情节点的下游子图</label>
      <small>从本书显式选择 1–100 项。包含下游节点后合计超过 100 项将无法创建。</small>
    </>}
    <div className="bw-bar"><small>实验稿独立保存，不修改正式作品。</small>
      <CreateButton size="sm" disabled={!!problem || (!source && (!choices || !selected.size))} onClick={() => create(choices)}>
        {source ? "确认复制" : "创建分支"}</CreateButton></div>
  </section>;
}

function Pager({ index, count, go, label }: { index: number; count: number; go: (index: number) => void; label: string }) {
  function jump(input: HTMLInputElement) {
    if (input.validity.valid && Number.isInteger(input.valueAsNumber)) go(input.valueAsNumber - 1);
    else input.value = String(index + 1);
  }
  return <nav className="bw-bar" aria-label={label + "分页"}>
    <button type="button" className="bw-btn" disabled={index <= 0} onClick={() => go(index - 1)}><ChevronLeft size={13} />上一{label === "差异" ? "处" : "页"}</button>
    {count > 10 ? <label className="bw-tools">{label}
      <input type="number" className="bw-jump" aria-label={"跳转到" + label} min={1} max={count} key={index} defaultValue={index + 1}
        onKeyDown={event => { if (event.key === "Enter") jump(event.currentTarget); }} onBlur={event => jump(event.currentTarget)} />
      / {count}</label> : <small role="status">{label} {index + 1} / {count}</small>}
    <button type="button" className="bw-btn" disabled={index + 1 >= count} onClick={() => go(index + 1)}>下一{label === "差异" ? "处" : "页"}<ChevronRight size={13} /></button>
  </nav>;
}

function BranchDesk({ session, branches, update, review, save, generation, verify }: {
  session: Session; branches: BranchSummary[]; update: (next: Session) => void; review: (next: Review) => void;
  save: (drafts: Map<string, string>) => void; generation: number; verify: boolean;
}) {
  const { detail, drafts, unresolved } = session;
  const [focus, setFocus] = useState(() => branchKey(detail.items[0]));
  const [view, setView] = useState<View>("edit");
  const [query, setQuery] = useState("");
  const item = detail.items.find(entry => branchKey(entry) === focus) ?? detail.items[0];
  const key = branchKey(item);
  const draft = drafts.get(key) ?? item.draft;
  const parent = branches.find(entry => entry.id === detail.parent_id);
  const local = drafts.has(key);
  const issue = local ? draftProblem(item.kind, draft) : "";
  const pending = detail.items.find(entry => unresolved.has(branchKey(entry)));
  const totals = useMemo(() => ({ merge: detail.items.filter(entry => canApply(entry, "merge")).length,
    rebase: detail.items.filter(entry => canApply(entry, "rebase")).length }), [detail]);
  const annotations = useMemo(() => detail.items.map(entry => {
    const value = branchKey(entry);
    const flag = unresolved.has(value) ? "待取舍" : drafts.has(value) ? "未保存" : "";
    return { value, search: (labelOf(entry) + " " + entry.target_id + " " + branchStates[entry.state] + " " + flag).toLowerCase(),
      "aria-label": [labelOf(entry), branchStates[entry.state], flag, entry.target_id].filter(Boolean).join(" · "),
      label: <span className="bw-row">
        <strong className="bw-clip" title={titleOf(entry)}>{titleOf(entry)}</strong>
        <span className="bw-bar"><small>{branchKinds[entry.kind]} {flag && <b>{flag}</b>}</small><Status item={entry} /></span>
      </span> };
  }), [detail, drafts, unresolved]);
  const rows = useMemo(() => annotations.filter(entry => entry.search.includes(query.trim().toLowerCase())), [annotations, query]);
  const host = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const list = host.current?.querySelector<HTMLElement>(".bw-list");
    const row = list?.querySelector<HTMLElement>('[aria-checked="true"]');
    if (!list || !row) return;
    const top = row.getBoundingClientRect().top - list.getBoundingClientRect().top;
    if (top < 0) list.scrollTop += top - 4;
    else if (top + row.offsetHeight > list.clientHeight) list.scrollTop += top + row.offsetHeight - list.clientHeight + 4;
  }, [key, view, query]);

  function locate(target: string, nextView: View) {
    setQuery("");
    setFocus(target);
    setView(nextView);
  }

  function edit(value: string) {
    const next = new Map(drafts);
    if (item.draft === value) next.delete(key);
    else next.set(key, value);
    const remaining = new Set(unresolved);
    remaining.delete(key);
    update({ detail, drafts: next, unresolved: remaining });
  }

  function discard() {
    if (window.confirm("放弃此条目的本地修改，改用分支已保存的实验稿？")) edit(item.draft);
  }

  return <div className="bw-stack">
    <div className="bw-bar bw-meta">
      <span><strong>{detail.name}</strong> · r{detail.revision} · {detail.parent_id ? "复制自《" + (parent?.name ?? detail.parent_id) + "》r" + detail.parent_revision : "源自正式作品"}</span>
      <time dateTime={detail.updated_at}>{stamp(detail.updated_at)}</time>
    </div>
    <small>在「创作分析中心 → Agent 报告 → 实验分支」选择此分支，可单独分析已保存的 r{detail.revision} 实验稿。</small>
    <div className="bw-bar">
      <GlassTabs<View> aria-label="实验分支分区" value={view} onValueChange={setView} options={views} size="sm"
        className="workbench-glass-tabs bw-tabs" highlightClassName="workbench-glass-highlight" />
      <div className="bw-tools">
        <small role="status">{drafts.size ? drafts.size + " 项未保存 · 刷新会保留草稿" : "实验稿独立保存，不写入正式作品"}</small>
        <GlassButton size="sm" icon={<Save size={13} />} iconPosition="start" disabled={!drafts.size || !!pending || !!issue || verify} onClick={() => save(drafts)}>保存实验稿</GlassButton>
      </div>
    </div>
    {pending && <div className="bw-bar bw-warning" role="alert">另一个窗口修改了分支，{unresolved.size} 项本地草稿待取舍。请逐项核对后保存。
      <button type="button" className="bw-btn" onClick={() => locate(branchKey(pending), "edit")}>定位待取舍项</button></div>}
    {view === "apply" ? <Batch key={generation} detail={detail} dirty={!!drafts.size} verify={verify} review={review} /> :
      <div className="bw-layout">
        <aside className="bw-stack" aria-label="分支条目">
          <div className="bw-bar"><h4>分支条目 · {detail.item_count}</h4><small>可合并 {totals.merge} · 可更新 {totals.rebase}</small></div>
          <input type="search" placeholder="搜索标题、类型、状态或编号" aria-label="搜索分支条目" value={query} onChange={event => setQuery(event.target.value)} />
          <div ref={host}>
            {rows.length ? <GlassTabs<string> size="sm" orientation="vertical" aria-label="选择实验条目" className="workbench-glass-tabs bw-list"
              highlightClassName="workbench-glass-highlight" options={rows} value={rows.some(row => row.value === key) ? key : null} onValueChange={setFocus} /> :
              <p className="bw-empty" role="status">无匹配条目</p>}
          </div>
          {!!detail.edges.length && <Graph detail={detail} jump={value => locate(value, "edit")} />}
        </aside>
        <article className="bw-card" aria-label="当前实验条目">
          <div className="bw-stack bw-field">
            <div className="bw-bar"><h3>{labelOf(item)}</h3><div className="bw-tools">{local && <b>有本地修改</b>}<Status item={item} /></div></div>
            <small>{item.target_id} · 基线 r{item.base_revision} · {item.current_revision === null ? "正式目标缺失" : "正式 r" + item.current_revision}</small>
            <small>{local && "状态以已保存版本为准。"}{stateHints[item.state]}</small>
          </div>
          {view === "edit" && (unresolved.has(key) ? <div className="bw-stack">
            <div className="bw-bar"><strong>比较两份实验稿</strong>
              <div className="bw-tools"><button className="bw-btn" type="button" onClick={discard}>采用已存稿</button>
                <button className="bw-btn" type="button" onClick={() => edit(draft)}>保留本地，继续编辑</button></div></div>
            <TextDiff key={key} left={item.draft} right={draft} from="最新已存稿" to="本地草稿" />
          </div> : <>
            <label className="bw-stack bw-field">
              <span className="bw-bar"><strong>{item.kind === "chapter" ? "实验正文 / 替代结局" : item.kind === "character" ? "人物档案 · 命运结局" : "剧情节点 · 摘要"}</strong>
                <span>{formatNumber(branchLength(draft))} / {formatNumber(draftLimits[item.kind])} 字符</span></span>
              <textarea key={key} rows={item.kind === "chapter" ? 15 : 9} value={draft.replace(/\r\n?/g, "\n")} aria-invalid={!!issue} placeholder="在这里试写，内容只保存在实验分支中。"
                onChange={event => edit(editProposalText(draft, event.target.value))} />
            </label>
            {issue && <p className="bw-error" role="alert">{issue}</p>}
            <div className="bw-bar">
              <small>{!draft.trim() && item.current ? "注意：合并空白稿会清空正式内容。" : "可切换条目继续编辑，保存会一次提交所有本地修改。"}</small>
              <div className="bw-tools">
                {local && drafts.size > 1 && <button className="bw-btn" type="button" disabled={!!issue || verify || !!pending}
                  onClick={() => save(new Map([[key, draft]]))}><Save size={13} />仅保存此项</button>}
                <button className="bw-btn" type="button" disabled={!local} onClick={discard}><Undo2 size={13} />撤销此项修改</button>
              </div>
            </div>
          </>)}
          {view === "diff" && <ThreeWay key={key} item={item} draft={draft} local={local} />}
          {view === "versions" && <Versions key={generation} detail={detail} item={item} branches={branches} draft={draft} local={local}
            jump={value => locate(value, "versions")} />}
        </article>
      </div>}
  </div>;
}

function Status({ item }: { item: BranchItem }) {
  return <span className="bw-badge" data-state={item.state}>{branchStates[item.state]}</span>;
}

function Graph({ detail, jump }: { detail: BranchDetail; jump: (key: string) => void }) {
  const [open, setOpen] = useState(false);
  const nodes = useMemo(() => new Map(detail.items.filter(item => item.kind === "plot_node").map(item => [item.target_id, titleOf(item)])), [detail]);
  const node = (id: string) => <button className="bw-link" type="button" title={id} onClick={() => jump(branchKey({ kind: "plot_node", target_id: id }))}>{nodes.get(id)}</button>;
  return <details className="bw-inset" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>剧情连线快照 · {detail.edges.length}</summary>
    {open && <ol className="bw-scroll" tabIndex={0} aria-label="只读剧情连线">
      {detail.edges.map(edge => <li key={edge.id}>{node(edge.source)} → {node(edge.target)}
        <small className="bw-pre">{edge.kind}{edge.condition && " · " + edge.condition}</small></li>)}
    </ol>}
  </details>;
}

function ReadPane({ title, value }: { title: string; value: string | null }) {
  return <section className="bw-stack bw-field">
    <h4>{title}</h4>
    <div className="bw-text" tabIndex={0} role="region" aria-label={title}>
      {value === null ? <small>正式目标不存在</small> : value || <small>内容为空</small>}
    </div>
  </section>;
}

type Pair = "all" | "draft" | "current" | "result";
function ThreeWay({ item, draft, local }: { item: BranchItem; draft: string; local: boolean }) {
  const [pair, setPair] = useState<Pair>("all");
  const base = "基线 r" + item.base_revision;
  const current = item.current_revision === null ? "正式" : "正式 r" + item.current_revision;
  const experiment = local ? "本地实验稿" : "已存实验稿";
  const options = [
    { value: "all", label: "三方全文" }, { value: "draft", label: "基线 → 实验稿" },
    { value: "current", label: "基线 → 正式", disabled: item.current === null },
    { value: "result", label: "正式 → 实验稿", disabled: item.current === null },
  ];
  return <div className="bw-stack">
    <GlassSelect className="novel-glass-select" density="compact" label={<span className="sr-only">三方对照方式</span>}
      options={options} value={pair} onValueChange={value => { if (value) setPair(value as Pair); }} />
    {pair === "all" || (pair !== "draft" && item.current === null) ? <div className="bw-columns bw-trio">
      <ReadPane title={base} value={item.base} /><ReadPane title={current} value={item.current} /><ReadPane title={experiment} value={draft} />
    </div> : <TextDiff key={pair} left={pair === "result" ? item.current! : item.base} right={pair === "current" ? item.current! : draft}
      from={pair === "result" ? current : base} to={pair === "current" ? current : experiment} />}
  </div>;
}

function TextDiff({ left, right, from, to }: { left: string; right: string; from: string; to: string }) {
  const [mode, setMode] = useState<"diff" | "full">("diff");
  const [index, setIndex] = useState(0);
  const changes = useMemo(() => buildProposalDiff(left, right), [left, right]);
  const count = changes.changes.length;
  const position = Math.min(index, count - 1);
  const change = mode === "diff" ? changes.changes[position] : undefined;
  const parts = useMemo(() => change && highlightChange(change.original, change.suggested), [change]);
  const spaces = parts?.every(part => !part.change.trim());
  const context = change && proposalContext(changes, position);
  const container = useRef<HTMLDivElement>(null);
  useEffect(() => {
    for (const region of container.current?.querySelectorAll<HTMLElement>(".bw-text") ?? []) {
      const mark = region.querySelector("mark");
      region.scrollTop = mark ? Math.max(0, mark.offsetTop - 40) : 0;
    }
  }, [change, mode]);
  return <section className="bw-stack" aria-label={from + "与" + to + "对照"}>
    <div className="bw-bar">
      <GlassTabs<"diff" | "full"> size="sm" aria-label="显示方式" value={mode} onValueChange={setMode}
        options={[{ value: "diff", label: "逐处差异" }, { value: "full", label: "并排全文" }]}
        className="workbench-glass-tabs bw-tabs" highlightClassName="workbench-glass-highlight" />
      <small role="status">{count ? "新增 " + changes.counts.add + " · 删除 " + changes.counts.remove + " · 修改 " + changes.counts.replace : from + "与" + to + "文本相同"}</small>
    </div>
    {change && <Pager label="差异" index={position} count={count} go={setIndex} />}
    {spaces && <small>此处只有空白符变化，已显示空格和换行标记。</small>}
    {context?.before && <small className="bw-pre">前文：{context.before}</small>}
    {(mode === "full" || change) && <div className="bw-columns" ref={container}>
      {[from, to].map((title, side) => {
        const part = parts?.[side];
        if (!change || !part) return <ReadPane key={side} title={title} value={side ? right : left} />;
        const value = side ? change.suggested : change.original;
        return <section className="bw-stack bw-field" key={side}>
          <h4>{title}{value && " · 第 " + (side ? change.suggestedLine : change.originalLine) + " 行"}</h4>
          <div className="bw-text" tabIndex={0} role="region" aria-label={title}>
            {value ? <>{part.prefix}<mark>{spaces ? showWhitespace(part.change) : part.change}</mark>{part.suffix}</> : <small>此处无文本</small>}
          </div>
        </section>;
      })}
    </div>}
    {context?.after && <small className="bw-pre">后文：{context.after}</small>}
  </section>;
}

function Versions({ detail, branches, item, draft, local, jump }: {
  detail: BranchDetail; branches: BranchSummary[]; item: BranchItem; draft: string; local: boolean; jump: (key: string) => void;
}) {
  const [choice, setChoice] = useState<string | null>(null);
  const targets = useMemo(() => new Map(detail.items.map(entry => [branchKey(entry), labelOf(entry)])), [detail]);
  const history = useMemo(() => [...detail.history].sort((first, second) => second.revision - first.revision), [detail]);
  const options = useMemo(() => {
    const versions = history.map(entry => ({ value: "history:" + entry.revision, id: detail.id, version: entry.revision,
      name: "本分支 r" + entry.revision + " · " + branchActions[entry.action] + " · " + stamp(entry.created_at) }));
    if (detail.parent_id && detail.parent_revision) {
      versions.push({ value: "parent", id: detail.parent_id, version: detail.parent_revision, name: "复制时的父分支 r" + detail.parent_revision });
    }
    for (const branch of branches) {
      if (branch.id !== detail.id) versions.push({ value: "other:" + branch.id, id: branch.id, version: branch.revision, name: "《" + branch.name + "》r" + branch.revision });
    }
    return versions.map(entry => ({ ...entry, label: <span className="bw-clip" title={entry.name}>{entry.name}</span> }));
  }, [detail, branches, history]);
  const selected = options.find(entry => entry.value === choice);
  return <div className="bw-stack">
    <GlassSelect className="novel-glass-select" density="compact" label="对照来源" options={options} value={choice}
      onValueChange={setChoice} placeholder="选择本分支历史或本书其他分支" />
    {selected && <Snapshot key={selected.value} detail={detail} selection={selected} item={item} draft={draft} local={local} jump={jump} />}
    <details className="bw-inset" open={!selected}>
      <summary><History aria-hidden size={13} /> 分支历史 · {history.length}</summary>
      <ol className="bw-scroll" tabIndex={0} aria-label="分支修订记录">
        {history.map(entry => <li key={entry.revision}>
          <div className="bw-bar"><strong>r{entry.revision} · {branchActions[entry.action]} · {entry.targets.length} 项</strong>
            <button className="bw-btn" type="button" onClick={() => setChoice("history:" + entry.revision)}>对照此版</button></div>
          <small>{stamp(entry.created_at)}</small>
          <small>{entry.targets.map(target => targets.get(branchKey(target)) ?? labelOf({ ...target, title: "" })).join("、")}</small>
        </li>)}
      </ol>
    </details>
  </div>;
}

function Snapshot({ detail, selection, item, draft, local, jump }: {
  detail: BranchDetail; selection: { id: string; version: number; name: string }; item: BranchItem; draft: string;
  local: boolean; jump: (key: string) => void;
}) {
  const [snapshot, setSnapshot] = useState<BranchVersion | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [error, setError] = useState("");
  const { id, version, name } = selection;
  const novelId = detail.novel_id;
  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const result = await api<BranchVersion>(branchPath(novelId, id, version), { signal: controller.signal });
        if (!controller.signal.aborted) setSnapshot(checkBranchVersion(result, novelId, id, version));
      } catch (failure) {
        if (!controller.signal.aborted) setError(errorText(failure));
      }
    }
    void load();
    return () => controller.abort();
  }, [id, novelId, version, attempt]);
  const comparison = useMemo(() => snapshot && compareItems(detail, snapshot), [snapshot, detail]);
  if (error) return <div className="bw-bar bw-warning" role="alert">{error}
    <button className="bw-btn" type="button" onClick={() => { setError(""); setAttempt(attempt + 1); }}>重试对照</button></div>;
  if (!comparison) return <small role="status">正在读取对照快照…</small>;
  const key = branchKey(item);
  const other = comparison.counterpart.get(key);
  return <div className="bw-stack">
    <strong>{name}</strong>
    <details className="bw-inset">
      <summary>共有 {comparison.shared} 项 · 仅本分支 {comparison.currentOnly} 项 · 仅对照版 {comparison.otherOnly.length} 项</summary>
      <ul className="bw-scroll" tabIndex={0} aria-label="对照条目范围">
        {detail.items.map(entry => <li key={branchKey(entry)}>
          {comparison.counterpart.has(branchKey(entry)) ? "共有" : "仅本分支"} · <button type="button" className="bw-link" onClick={() => jump(branchKey(entry))}>{labelOf(entry)}</button>
        </li>)}
        {comparison.otherOnly.map(entry => <li key={branchKey(entry)}>仅对照版 · {labelOf(entry)}</li>)}
      </ul>
    </details>
    {other ? <>
      <small>{labelOf(other)} · 对照版基线 r{other.base_revision} · {other.base === item.base ? "基线文本相同" : "基线文本不同"}</small>
      <TextDiff key={key} left={other.draft} right={draft} from={"对照稿 r" + version} to={local ? "本地实验稿" : "当前实验稿 r" + detail.revision} />
    </> : <p className="bw-empty" role="status">对照版没有同类型、同编号的条目。请在共有条目中选择，不按同名匹配。</p>}
  </div>;
}

const operations = [{ value: "merge", label: "合并到正式" }, { value: "rebase", label: "更新基线" }] as const;

function impact(item: BranchItem, action: BranchAction) {
  if (action === "merge") return !item.draft.trim() && item.current ? "将清空正式内容" : "正式内容替换为实验稿";
  if (item.state === "upstream") return "实验稿同步为最新正式内容";
  return item.state === "conflict" ? "保留实验稿，接受新版作为基线" : "内容相同，仅推进基线";
}

function Batch({ detail, dirty, verify, review }: {
  detail: BranchDetail; dirty: boolean; verify: boolean; review: (review: Review) => void;
}) {
  const [action, setAction] = useState<BranchAction>("merge");
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [preview, setPreview] = useState<string | null>(null);
  const merge = action === "merge";
  const eligible = detail.items.filter(item => canApply(item, action));
  const blocked = dirty || verify;
  return <section className="bw-card" aria-label="选择操作条目">
    <div className="bw-bar">
      <GlassTabs<BranchAction> size="sm" aria-label="选择操作" value={action} options={operations}
        className="workbench-glass-tabs bw-tabs" highlightClassName="workbench-glass-highlight"
        onValueChange={next => { setAction(next); setSelected(new Set()); setPreview(null); }} />
      <small role="status">已选 {selected.size} 项 · 共 {eligible.length} 项可{merge ? "合并" : "更新"}</small>
    </div>
    {blocked ? <p className="bw-warning" role="status">{verify ? "上次操作结果尚未核实，请先刷新核对。" : "请先保存或撤销所有本地修改，再核对已存实验稿。"}</p> : <>
      <p className={merge ? "bw-warning" : "bw-inset"}>{merge
        ? "只允许已改动且正式版本未变的条目。确认后用实验稿整项替换正式内容，同时推进基线；任一冲突则整批不写入。"
        : "仅更新分支，不改正式作品。正式已更新且实验未改动的条目会同步新内容；冲突项仍保留实验稿，后续合并前请手动整合。"}</p>
      <div className="bw-batch">
        {detail.items.map(item => {
          const key = branchKey(item);
          const checked = selected.has(key);
          const allowed = canApply(item, action);
          return <div key={key} className="bw-stack bw-entry" data-selected={checked}>
            <div className="bw-bar">
              <label className="bw-choice">
                <input type="checkbox" disabled={!allowed} checked={checked} onChange={() => setSelected(toggle(selected, key))} />
                <span><strong>{labelOf(item)}</strong><small>{item.target_id} · 基线 r{item.base_revision}{item.current_revision !== null && " → 正式 r" + item.current_revision}</small>
                  {allowed && <small className={merge && !item.draft.trim() ? "bw-error" : ""}>{impact(item, action)}</small>}
                </span>
              </label>
              <div className="bw-tools">
                <Status item={item} />
                <button type="button" className="bw-btn" aria-expanded={preview === key} aria-label={"核对差异：" + labelOf(item)}
                  onClick={() => setPreview(preview === key ? null : key)}>{preview === key ? "收起" : "核对差异"}</button>
              </div>
            </div>
            {preview === key && <ThreeWay item={item} draft={item.draft} local={false} />}
          </div>;
        })}
      </div>
      <div className="bw-bar">
        <small>只处理明确勾选的条目。切换操作或离开本区会清除选择。</small>
        <GlassButton size="sm" icon={merge ? <GitMerge size={13} /> : <RefreshCw size={13} />} iconPosition="start" disabled={!selected.size}
          onClick={() => review({ action, selected: new Set(selected) })}>{merge ? "核对合并" : "核对更新"} · {selected.size} 项</GlassButton>
      </div>
    </>}
  </section>;
}

function ConfirmAction({ review, detail, cancel, confirm }: { review: Review; detail: BranchDetail; cancel: () => void; confirm: () => void }) {
  const { action, selected } = review;
  const merge = action === "merge";
  const items = detail.items.filter(item => selected.has(branchKey(item)));
  return <GlassDialog alert open onOpenChange={open => { if (!open) cancel(); }}>
    <GlassDialogContent className="bw-dialog">
      <GlassDialogTitle>{merge ? "确认写入正式作品？" : "确认更新分支基线？"}</GlassDialogTitle>
      <GlassDialogDescription>《{detail.name}》r{detail.revision} · 已选 {items.length} 项。{merge
        ? "实验稿会替换以下正式内容，并更新分支基线。请核对目标与正式版本。"
        : "以当前正式版本为新基线。冲突项保留实验稿，未改动项同步正式内容，不修改正式作品。"}</GlassDialogDescription>
      <ol className="bw-scroll" aria-label="待确认条目" tabIndex={0}>
        {items.map(item => <li key={branchKey(item)}><strong>{labelOf(item)}</strong>
          <small>{item.target_id} · 基线 r{item.base_revision} → 正式 r{item.current_revision}</small>
          <small>正式 {tally(item.current ?? "")} · 实验稿 {tally(item.draft)}</small>
          <strong className={merge && !item.draft.trim() ? "bw-error" : ""}>{impact(item, action)}</strong>
        </li>)}
      </ol>
      <GlassDialogFooter>
        <GlassDialogClose>取消</GlassDialogClose>
        <GlassDialogClose variant={merge ? "destructive" : "solid"} onClick={confirm}>{merge ? "确认合并" : "确认更新"}</GlassDialogClose>
      </GlassDialogFooter>
    </GlassDialogContent>
  </GlassDialog>;
}
