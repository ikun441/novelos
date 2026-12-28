"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from "react";
import { ArrowLeft, ArrowRight, ChevronLeft, ChevronRight, FileDiff, History, RefreshCw, Sparkles, X } from "lucide-react";
import { CreateButton } from "@/components/create-button";
import { GlassButton } from "@/components/liquid-glass/glass-button";
import {
  GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogDescription, GlassDialogFooter, GlassDialogTitle,
} from "@/components/liquid-glass/glass-dialog";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { GlassTabs } from "@/components/liquid-glass/glass-tabs";
import { api, formatNumber } from "@/lib/api";
import {
  allReports, checkReportCreated, checkReportDetail, checkReportOptions, checkReportPage, checkReportPreview, checkReportTrace,
  compareProblem, eligibleProfiles, focusLength, focusLimit, foreshadowingReviewFocus, isActive, needsTarget, profileAccess, reportBase,
  reportCancelPath, reportChanged, reportLastOffset, reportLink, reportPageSize, reportPath, reportProblem, reportQuery,
  reportRelation, reportRequest, reportStatuses, sameSubject, scopeLabels, sourceChanges,
  type ReportDetail, type ReportDraft, type ReportFilters, type ReportLink, type ReportOptions, type ReportPage,
  type ReportPreview, type ReportScope, type ReportSource, type ReportSummary, type ReportTarget,
} from "@/lib/analysis-reports";
import { highlightChange, showWhitespace } from "@/lib/decision-log";
import { buildProposalDiff } from "@/lib/proposal-diff";
import "./analysis-reports.css";

type Props = { novelId: string; onNotify: (message: string) => void; guard?: RefObject<(() => boolean) | null> };
type Catalog = { filters: ReportFilters; offset: number; page: ReportPage | null; error: string };
type Selection = { id: string; expected?: ReportLink; trail: ReportLink[] };
type Panel = { selection: Selection; item: ReportDetail | null; error: string };
type Form = { previous: ReportSummary | null; initial: ReportDraft; draft: ReportDraft };
type Action = { type: "run"; form: Form } | { type: "cancel"; item: ReportSummary };
const scopes = Object.entries(scopeLabels).map(([value, label]) => ({ value: value as ReportScope, label }));
const filters = [{ value: "all", label: "全部" }, ...scopes.map(item => item.value === "branch" ? { ...item, label: "分支" } : item)] as const;
const errorText = (error: unknown) => error instanceof Error && error.message || "请稍后重试。";
const selectReport = (item: ReportSummary): Selection => ({ id: item.id, expected: reportLink(item), trail: [] });
const reportFilter = ({ scope, target_id }: ReportSummary) => ({ scope, target_id });
const reportName = (item: ReportSummary) => item.title || scopeLabels[item.scope] + "分析";

function showTime(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString("zh-CN", { dateStyle: "medium", timeStyle: "short" });
}

function newerProgress(latest: ReportDetail | null, item: ReportSummary) {
  if (latest?.id !== item.id || !isActive(item)) return null;
  return !isActive(latest) || (item.status === "queued" && latest.status === "running") ? latest : null;
}

async function fetchReport(novelId: string, expected: string | ReportLink, signal: AbortSignal) {
  const id = typeof expected === "string" ? expected : expected.id;
  const result = await api<ReportDetail>(reportPath(novelId, id), { signal });
  return checkReportDetail(result, novelId, expected);
}

function useReportHistory(novelId: string, sending: boolean) {
  const base = reportBase(novelId);
  const [options, setOptions] = useState<ReportOptions | null>(null);
  const [optionsError, setOptionsError] = useState("");
  const [catalog, setCatalog] = useState<Catalog>({ filters: allReports, offset: 0, page: null, error: "" });
  const [panel, setPanel] = useState<Panel | null>(null);
  const [active, setActive] = useState<ReportSummary | null>(null);
  const [pollError, setPollError] = useState("");
  const [comparing, setComparing] = useState(false);
  const choices = useRef<AbortController | null>(null);
  const listing = useRef<AbortController | null>(null);
  const reading = useRef<AbortController | null>(null);
  const latest = useRef<ReportDetail | null>(null);
  const autoOpen = useRef(false);

  const loadOptions = useCallback(async () => {
    choices.current?.abort();
    const controller = new AbortController();
    choices.current = controller;
    setOptions(null);
    setOptionsError("");
    try {
      const result = await api<ReportOptions>(base + "/options", { signal: controller.signal });
      if (!controller.signal.aborted) setOptions(checkReportOptions(result, novelId));
    } catch (error) {
      if (!controller.signal.aborted) setOptionsError(errorText(error));
    }
  }, [base, novelId]);

  const observe = useCallback((result: ReportDetail, tracked: boolean) => {
    const item = newerProgress(latest.current, result) ?? result;
    if (tracked || isActive(item) || latest.current?.id === item.id) {
      latest.current = item;
      setPollError("");
    }
    setActive(previous => isActive(item) ? item : previous?.id === item.id ? null : previous);
    setCatalog(previous => {
      const page = previous.page;
      const summary = page?.items.find(entry => entry.id === item.id);
      if (!page || !summary) return previous;
      const { status, updated_at, source_count, error } = item;
      if (summary.status === status && summary.updated_at === updated_at && summary.source_count === source_count && summary.error === error) return previous;
      const items = page.items.map(entry => entry === summary ? { ...entry, status, updated_at, source_count, error } : entry);
      return { ...previous, page: { ...page, items } };
    });
    setPanel(previous => previous?.selection.id === item.id && previous.item ? { ...previous, item } : previous);
    return item;
  }, []);

  const read = useCallback(async (selection: Selection) => {
    autoOpen.current = false;
    reading.current?.abort();
    const controller = new AbortController();
    reading.current = controller;
    setComparing(false);
    setPanel({ selection, item: null, error: "" });
    try {
      const result = await fetchReport(novelId, selection.expected ?? selection.id, controller.signal);
      if (controller.signal.aborted) return;
      checkReportTrace(result, selection.trail);
      const item = observe(result, false);
      setPanel({ selection, item, error: "" });
    } catch (error) {
      if (!controller.signal.aborted) setPanel({ selection, item: null, error: errorText(error) });
    }
  }, [novelId, observe]);

  const browse = useCallback(async (next: ReportFilters, start = 0, openFirst = true) => {
    listing.current?.abort();
    const controller = new AbortController();
    listing.current = controller;
    autoOpen.current = openFirst;
    if (openFirst) {
      reading.current?.abort();
      setComparing(false);
      setPanel(null);
    }
    setCatalog({ filters: next, offset: start, page: null, error: "" });
    try {
      let offset = start;
      let page: ReportPage;
      do {
        const result = await api<ReportPage>(base + reportQuery(next, offset), { signal: controller.signal });
        if (controller.signal.aborted) return;
        page = checkReportPage(result, novelId, next);
        if (offset <= reportLastOffset(page.total)) break;
        offset = reportLastOffset(page.total);
      } while (true);
      const items = page.items.map(item => newerProgress(latest.current, item) ?? item);
      setCatalog({ filters: next, offset, page: { ...page, items }, error: "" });
      const task = items.find(isActive);
      if (task) setActive(task);
      if (autoOpen.current && items.length) void read(selectReport(items[0]));
    } catch (error) {
      if (!controller.signal.aborted) setCatalog({ filters: next, offset: start, page: null, error: errorText(error) });
    }
  }, [base, novelId, read]);

  useEffect(() => {
    void loadOptions();
    void browse(allReports);
    return () => {
      choices.current?.abort();
      listing.current?.abort();
      reading.current?.abort();
    };
  }, [loadOptions, browse]);

  useEffect(() => {
    if (!active || sending) return;
    const expected = reportLink(active);
    const controller = new AbortController();
    let timer = 0;
    let checking = false;
    async function poll() {
      window.clearTimeout(timer);
      if (checking || controller.signal.aborted || document.hidden) return;
      checking = true;
      try {
        const item = await fetchReport(novelId, expected, controller.signal);
        if (controller.signal.aborted || !isActive(observe(item, true))) return;
        timer = window.setTimeout(poll, 2500);
      } catch (error) {
        if (!controller.signal.aborted) {
          setPollError("状态同步失败，将自动重试。" + errorText(error));
          timer = window.setTimeout(poll, 8000);
        }
      } finally {
        checking = false;
      }
    }
    timer = window.setTimeout(poll, 2500);
    document.addEventListener("visibilitychange", poll);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", poll);
    };
  }, [active, novelId, sending, observe]);

  function refresh() {
    void loadOptions();
    void browse(catalog.filters, catalog.offset, !panel);
    if (panel) void read(panel.selection);
  }

  function created(item: ReportDetail) {
    reading.current?.abort();
    setComparing(false);
    observe(item, true);
    setPanel({ selection: selectReport(item), item, error: "" });
    void browse(allReports, 0, false);
  }

  return { catalog, options, optionsError, panel, active, pollError, comparing, setComparing, read, browse, refresh, loadOptions, created, observe };
}

export function AnalysisReports(props: Props) {
  if (!props.novelId.trim()) return <p className="planning-footnote" role="status">请先关联书籍，再查看分析报告。</p>;
  return <BookReports key={props.novelId} {...props} />;
}

function BookReports({ novelId, guard, onNotify }: Props) {
  const [form, setForm] = useState<Form | null>(null);
  const [pending, setPending] = useState<Action | null>(null);
  const [sending, setSending] = useState(false);
  const [issue, setIssue] = useState("");
  const [baseline, setBaseline] = useState<ReportSummary | null>(null);
  const writing = useRef<AbortController | null>(null);
  const history = useReportHistory(novelId, sending);
  const { options, optionsError, catalog, active, panel, read, browse } = history;
  const current = panel?.item;
  const dirty = !!form && reportChanged(form.initial, form.draft);
  const locked = sending || !!pending;
  const comparing = history.comparing && !!baseline && !!current;
  const compareIssue = baseline && current ? compareProblem(baseline, current) : "请选择另一份同范围、同目标的已完成报告。";
  const problem = !form || !options ? "" : reportProblem(novelId, options, form.draft, form.previous);

  useEffect(() => () => writing.current?.abort(), []);
  useEffect(() => {
    function leave() {
      if (writing.current || pending) return false;
      return !dirty || window.confirm("离开分析报告？尚未提交的分析设置和重点将丢失。");
    }
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = true;
    }
    if (guard) guard.current = leave;
    if (dirty || sending) window.addEventListener("beforeunload", warn);
    return () => {
      if (guard?.current === leave) guard.current = null;
      window.removeEventListener("beforeunload", warn);
    };
  }, [guard, dirty, sending, pending]);

  function edit(previous: ReportSummary | null) {
    if (locked || (dirty && !window.confirm("放弃未提交的分析草稿？"))) return;
    const scope = previous?.scope ?? (catalog.filters.scope || "chapter");
    const target_id = previous ? previous.target_id : catalog.filters.target_id;
    const profile_id = previous && options && eligibleProfiles(options, scope, target_id).some(profile => profile.id === previous.profile_id) ? previous.profile_id : "";
    if (previous?.scope === "branch") void history.loadOptions();
    const draft = { scope, target_id, profile_id, focus: previous?.focus ?? "" };
    setForm({ previous, draft, initial: draft });
    setIssue("");
  }

  function closeForm() {
    if (!locked && (!dirty || window.confirm("放弃未提交的分析草稿？"))) {
      setForm(null);
      setIssue("");
    }
  }

  async function submit(action: Action, preview?: ReportPreview) {
    if (writing.current) return;
    setPending(null);
    if (action.type === "cancel" && active?.id !== action.item.id) {
      setIssue("报告已不在运行，无需取消。");
      return;
    }
    if (action.type === "run" && (active || !options || !catalog.page || !preview)) {
      setIssue("请先核对本书的活动任务与可用选项。");
      return;
    }
    const controller = new AbortController();
    writing.current = controller;
    setSending(true);
    setIssue("");
    const post = { method: "POST", signal: controller.signal };
    try {
      if (action.type === "cancel") {
        const response = await api<ReportDetail>(reportCancelPath(novelId, action.item), post);
        if (controller.signal.aborted) return;
        const item = checkReportDetail(response, novelId, reportLink(action.item));
        history.observe(item, true);
        onNotify(`报告状态：${reportStatuses[item.status]}。`);
      } else if (options && preview) {
        const { draft, previous } = action.form;
        const request = reportRequest(novelId, options, draft, previous, preview);
        const response = await api<ReportDetail>(request.path, { ...post, body: JSON.stringify(request.body) });
        if (controller.signal.aborted) return;
        const item = checkReportCreated(response, novelId, draft, previous, preview);
        history.created(item);
        setForm(null);
        onNotify(previous ? "已提交追踪分析，原报告保留。" : "分析已提交，报告将自动存档。");
      }
    } catch (error) {
      if (controller.signal.aborted) return;
      setIssue((action.type === "cancel" ? "未确认取消结果。" : "未确认提交结果，草稿已保留，请先核对历史，避免重复计费。") + errorText(error));
      if (action.type === "run" && action.form.draft.scope === "branch") void history.loadOptions();
      void browse(allReports, 0, !panel);
    } finally {
      if (writing.current === controller) writing.current = null;
      if (!controller.signal.aborted) setSending(false);
    }
  }

  function pin(item: ReportSummary) {
    setBaseline(item);
    if (catalog.filters.scope !== item.scope || catalog.filters.target_id !== item.target_id) void browse(reportFilter(item), 0, false);
  }

  return <section className="ar-workspace" aria-label="分析报告">
    <div className="ar-stack" inert={locked} aria-busy={sending}>
      <div className="ar-bar">
        <GlassTabs<ReportScope | "all"> aria-label="历史范围" value={catalog.filters.scope || "all"} options={filters}
          onValueChange={scope => void browse({ scope: scope === "all" ? "" : scope, target_id: null })}
          className="workbench-glass-tabs ar-tabs ar-scopes" highlightClassName="workbench-glass-highlight" size="sm" />
        <div className="ar-tools">
          <button type="button" className="ar-btn" onClick={() => { setIssue(""); history.refresh(); }}><RefreshCw size={13} />刷新</button>
          {!form && <CreateButton size="sm" disabled={!!active || !options} onClick={() => edit(null)}>新建报告</CreateButton>}
        </div>
      </div>
      {catalog.filters.scope && needsTarget(catalog.filters.scope) && <TargetSelect scope={catalog.filters.scope} targets={options?.targets ?? []}
        history value={catalog.filters.target_id} change={target_id => void browse({ ...catalog.filters, target_id })} />}
      {optionsError ? <div className="ar-warning" role="alert">无法读取本书分析选项。{optionsError} 请刷新后再提交。</div>
        : !options && <small role="status">正在读取本书分析选项…</small>}
      {active && <div className="ar-inset ar-stack">
        <div className="ar-bar">
          <span className="ar-tools" role="status"><Status item={active} />{reportName(active)} · {active.profile_name}</span>
          <div className="ar-tools">
            {current?.id !== active.id && <button type="button" className="ar-btn" onClick={() => void read(selectReport(active))}>查看进度</button>}
            <button type="button" className="ar-btn ar-danger" onClick={() => setPending({ type: "cancel", item: active })}>取消任务</button>
          </div>
        </div>
        <small>本书同时只能运行一份报告。{history.pollError || "切换历史不会中止分析。"}</small>
      </div>}
      {sending && <small role="status">正在提交请求…</small>}
      {issue && <div className="ar-warning" role="alert">{issue}</div>}
      {form && <Composer form={form} options={options} problem={problem} disabled={!!active || !catalog.page || !options}
        change={draft => setForm({ ...form, draft })} close={closeForm} run={() => setPending({ type: "run", form })} />}
      {baseline && <div className="ar-inset ar-stack">
        <div className="ar-bar">
          <div className="ar-tools"><FileDiff size={14} /><strong>对照基准 · {reportName(baseline)}</strong><small>{showTime(baseline.created_at)} · {baseline.profile_name}</small></div>
          <div className="ar-tools">
            {!comparing && <button type="button" className="ar-btn" onClick={() => void browse(reportFilter(baseline))}>仅看同目标</button>}
            <GlassButton size="sm" disabled={!comparing && !!compareIssue} onClick={() => history.setComparing(!comparing)}>{comparing ? "返回详情" : "对照两份"}</GlassButton>
            <button type="button" className="ar-btn" onClick={() => { setBaseline(null); history.setComparing(false); }}><X size={13} />取消基准</button>
          </div>
        </div>
        {!comparing && <small role="status">{compareIssue || "可对照这两份报告的内容与依据。"}</small>}
      </div>}
      <div className="ar-layout">
        <Archive catalog={catalog} selected={panel?.selection.id} pinned={baseline?.id} select={item => void read(selectReport(item))}
          go={offset => void browse(catalog.filters, offset)} />
        {comparing && current && baseline ? <Comparison key={JSON.stringify([baseline.id, current.id])} baseline={baseline} current={current} />
          : panel ? <Reader panel={panel} read={read} rerun={edit} busy={!!active || !options} pin={baseline ? undefined : pin}
              sameTarget={item => void browse(reportFilter(item), 0, false)} />
          : <div className="ar-empty" role="status">{!catalog.page && !catalog.error ? "正在加载报告历史…" : "选择报告查看分析内容、来源和追踪记录。"}</div>}
      </div>
    </div>
    {pending && <Confirm novelId={novelId} action={pending} options={options} close={() => setPending(null)} submit={preview => void submit(pending, preview)} />}
  </section>;
}

function TargetSelect({ scope, targets, value, change, history = false }: {
  scope: ReportScope; targets: ReportTarget[]; value: string | null; change: (value: string | null) => void; history?: boolean;
}) {
  const matches = useMemo(() => targets.filter(target => target.scope === scope), [targets, scope]);
  const options = useMemo(() => {
    const titles = new Set<string>();
    const duplicates = new Set<string>();
    for (const { title } of matches) {
      if (titles.has(title)) duplicates.add(title);
      titles.add(title);
    }
    const list = matches.map(target => {
      const text = !target.title ? target.target_id! : duplicates.has(target.title) ? target.title + " · " + target.target_id : target.title;
      return { value: "id:" + target.target_id, label: <span className="ar-ellipsis" title={text}>{text}</span> };
    });
    if (history) {
      list.unshift({ value: "all", label: <span>全部目标</span> });
      if (value && !matches.some(target => target.target_id === value)) {
        list.push({ value: "id:" + value, label: <span className="ar-ellipsis" title={value}>历史目标 · {value}</span> });
      }
    }
    return list;
  }, [matches, history, value]);
  const selected = value && options.some(item => item.value === "id:" + value) ? "id:" + value : history ? "all" : null;
  const label = scope === "branch" ? "实验分支" : "目标";
  return <GlassSelect className="novel-glass-select" density="compact" label={history ? <span className="sr-only">历史{label}</span> : scope === "branch" ? "分支 · 最新已保存版本" : "分析目标"}
    disabled={!options.length} options={options} value={selected} placeholder={options.length ? "请选择" + label : "暂无可分析" + label}
    onValueChange={next => { if (next) change(next === "all" ? null : next.slice(3)); }} />;
}

function Composer({ form, options, problem, disabled, change, close, run }: {
  form: Form; options: ReportOptions | null; problem: string; disabled: boolean;
  change: (draft: ReportDraft) => void; close: () => void; run: () => void;
}) {
  const { previous, draft } = form;
  const { scope, focus, profile_id } = draft;
  const profiles = options ? eligibleProfiles(options, scope, draft.target_id) : [];
  const profile = profiles.find(item => item.id === profile_id);
  const target = options?.targets.find(item => sameSubject(item, draft));
  const length = focusLength(focus);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { heading.current?.focus(); }, [previous?.id]);
  function changeSubject(next: ReportScope, target_id: string | null) {
    const keep = options && eligibleProfiles(options, next, target_id).some(item => item.id === profile_id);
    change({ ...draft, scope: next, target_id, profile_id: keep ? profile_id : "" });
  }
  return <section className="ar-card" aria-label="分析设置">
    <div className="ar-bar">
      <h3 ref={heading} tabIndex={-1}>{previous ? "追踪分析" : "新建分析报告"}</h3>
      <button type="button" className="ar-btn" onClick={close}><X size={13} />关闭草稿</button>
    </div>
    {previous && <small>沿用《{reportName(previous)}》的范围、目标和重点，{scope === "branch" ? "重新预览该分支最新已保存版本，不复用旧快照" : "按本书当前资料另建报告"}。前序 ID：{previous.id}</small>}
    <div className="ar-fields">
      <GlassSelect className="novel-glass-select" density="compact" label="分析范围" value={scope} disabled={!!previous} options={scopes}
        onValueChange={next => {
          const choice = scopes.find(item => item.value === next);
          if (!choice || choice.value === scope) return;
          changeSubject(choice.value, null);
        }} />
      {!previous && needsTarget(scope) ? <TargetSelect scope={scope} value={draft.target_id} targets={options?.targets ?? []}
        change={target_id => changeSubject(scope, target_id)} /> : <div className="ar-field">
          <small>分析目标</small><span className="ar-readonly">{target?.title || draft.target_id || scopeLabels[scope]}</span>
        </div>}
      <GlassSelect className="novel-glass-select" density="compact" label="分析档案" value={profile?.id ?? null}
        disabled={!profiles.length} placeholder={scope === "branch" && !target ? "请先选择分支" : profiles.length ? "选择分析档案" : "暂无授权档案"}
        options={profiles.map(item => ({ value: item.id, label: <span className="ar-ellipsis" title={item.name}>{item.name || item.id}</span> }))}
        onValueChange={value => change({ ...draft, profile_id: value ?? "" })} />
    </div>
    {previous ? <div className="ar-field"><small>沿用分析重点</small><p className="ar-focus">{focus || "未指定"}</p></div>
      : <label className="ar-field"><span className="ar-bar">分析重点 · 可选<small>{formatNumber(length)} / 1,000</small></span>
        <textarea aria-label="分析重点" rows={2} value={focus} aria-invalid={length > focusLimit || focus.includes("\0")}
          placeholder="例如：第二幕的转折是否有足够铺垫？" onChange={event => change({ ...draft, focus: event.target.value })} />
      </label>}
    <div className="ar-bar">
      <div className="ar-field ar-help">
        {scope === "branch" ? <>
          <small>仅分析分支已保存的实验稿和内部连线，不读取正式作品、分支基线或未保存的编辑。</small>
          <small>同一档案须具备全部权限：{profileAccess(scope, profile, target)}。</small>
        </> : <small>{profile ? "档案可读" : "所需权限"}：{profileAccess(scope, profile)}。仅使用本书授权资料，报告自动存档。</small>}
        {scope === "plot" && <small>{!profile?.capabilities.includes("read_foreshadowing")
          ? "当前未授权伏笔登记，不读取伏笔。审查伏笔需在档案中额外授予只读伏笔权限。"
          : <>伏笔审查只提出建议，正式回收须作者在伏笔档案确认。{!profile.capabilities.includes("read_chapters") && "当前未授权章节正文，不能核实实际回收。"}</>}</small>}
        {problem && <small role="status" className={length > focusLimit || previous && !target ? "ar-danger" : ""}>{problem}</small>}
      </div>
      {!previous && scope === "plot" && <button type="button" className="ar-btn" disabled={!profile?.capabilities.includes("read_foreshadowing")} onClick={() => {
        if (!focus.trim() || window.confirm("用伏笔审查重点替换当前输入？")) change({ ...draft, focus: foreshadowingReviewFocus });
      }}>填入伏笔审查重点</button>}
      <CreateButton size="sm" icon={<Sparkles size={14} />} disabled={disabled || !!problem} onClick={run}>
        {previous ? "提交追踪" : "开始分析"}
      </CreateButton>
    </div>
  </section>;
}

function Confirm({ novelId, action, options, close, submit }: {
  novelId: string; action: Action; options: ReportOptions | null; close: () => void; submit: (preview?: ReportPreview) => void;
}) {
  const form = action.type === "run" ? action.form : null;
  const [preview, setPreview] = useState<ReportPreview | null>(null);
  const [error, setError] = useState("");
  const profile = options?.profiles.find(item => item.id === form?.draft.profile_id);
  const target = form ? options?.targets.find(item => sameSubject(item, form.draft)) : undefined;
  const branch = form?.draft.scope === "branch";
  useEffect(() => {
    if (!form || !options) return;
    setPreview(null);
    setError("");
    const controller = new AbortController();
    const { signal } = controller;
    const { draft } = form;
    async function loadPreview(choices: ReportOptions) {
      try {
        const { body } = reportRequest(novelId, choices, draft);
        const result = await api<ReportPreview>(reportBase(novelId) + "/preview", { method: "POST", body: JSON.stringify(body), signal });
        if (!signal.aborted) setPreview(checkReportPreview(result, novelId, draft, target));
      } catch (reason) {
        if (!signal.aborted) setError(errorText(reason));
      }
    }
    void loadPreview(options);
    return () => controller.abort();
  }, [form, novelId, options, target]);
  return <GlassDialog open alert onOpenChange={open => { if (!open) close(); }}>
    <GlassDialogContent className="ar-dialog">
      <GlassDialogTitle>{form ? form.previous ? "确认追踪分析？" : "确认开始分析？" : "取消本次分析？"}</GlassDialogTitle>
      <div className="ar-dialog-scroll">
      <GlassDialogDescription>{action.type === "cancel" ? <>《{reportName(action.item)}》将请求停止。已发生的模型费用可能仍会计入。</> :
        <>{scopeLabels[action.form.draft.scope]} · {target?.title || action.form.draft.target_id || "本书"}<br />
          将由「{preview?.profile_name || profile?.name || action.form.draft.profile_id}」调用模型，可能产生费用。
          {branch ? <>只发送指定分支已保存的实验稿、快照内部连线及所填重点。不发送分支基线、正式作品、未保存的编辑或其他关系。分支更新后须重新预览。</>
            : <>仅使用本书授权范围内的{profileAccess(action.form.draft.scope, preview ?? profile)}及所填重点。</>}
          {form?.previous && "原报告和追踪关系将保留。"}报告仅供参考，不修改作品。</>}</GlassDialogDescription>
      {form && <div className="ar-preview">
        {error ? <div role="alert">预览失败，未调用模型。{error}</div> : !preview ? <div role="status">正在本地核对输入…</div> : <>
          {branch && <><strong>已保存的分支快照：{preview.sources[0].title}</strong>
            <div>已核对权限：{profileAccess("branch", preview, target)}。</div></>}
          <strong>{preview.model} · 首轮 {formatNumber(preview.input_chars)} 字符，约 {formatNumber(preview.estimated_tokens)} tokens</strong>
          <div>{preview.parts === 1 ? "单次请求。" : `首轮分 ${preview.parts} 次请求，之后还需另行计费的汇总请求。`}不发送其他作品、研究资料或历史报告。</div>
          <details><summary>核对 {formatNumber(preview.sources.length)} 条来源</summary><SourceList sources={preview.sources} /></details>
        </>}
      </div>}
      </div>
      <GlassDialogFooter><GlassDialogClose>返回</GlassDialogClose>
        <GlassDialogClose disabled={!!form && !preview} variant={form ? "solid" : "destructive"} onClick={() => submit(preview ?? undefined)}>{form ? "确认提交" : "确认取消"}</GlassDialogClose>
      </GlassDialogFooter>
    </GlassDialogContent>
  </GlassDialog>;
}

function Status({ item }: { item: ReportSummary }) {
  return <span className="ar-badge" data-state={item.status}>{reportStatuses[item.status]}</span>;
}

function Archive({ catalog, selected, pinned, select, go }: {
  catalog: Catalog; selected?: string; pinned?: string; select: (item: ReportSummary) => void; go: (offset: number) => void;
}) {
  const { page, offset, error } = catalog;
  const pages = page ? Math.ceil(page.total / reportPageSize) : 0;
  const list = useRef<HTMLElement>(null);
  const rows = useMemo(() => page?.items.map(item => {
    const title = reportName(item);
    const stamp = showTime(item.created_at);
    return {
      value: item.id, "aria-label": `${scopeLabels[item.scope]} · ${title} · ${reportStatuses[item.status]} · ${stamp} · ${item.id}`,
      label: <span className="ar-row">
        <span className="ar-row-title"><strong className="ar-ellipsis" title={title}>{title}</strong><Status item={item} /></span>
        <span className="ar-ellipsis">{scopeLabels[item.scope]} · {item.profile_name}{item.id === pinned && " · 对照基准"}{item.previous_id && " · 追踪"}</span>
        <span className="ar-row-title"><time dateTime={item.created_at}>{stamp}</time><span>{formatNumber(item.source_count)} 项依据</span></span>
      </span>,
    };
  }) ?? [], [page, pinned]);
  useEffect(() => {
    const host = list.current?.querySelector<HTMLElement>(".ar-list");
    const row = host?.querySelector<HTMLElement>('[aria-checked="true"]');
    if (!host || !row) return;
    const top = row.getBoundingClientRect().top - host.getBoundingClientRect().top;
    if (top < 0) host.scrollTop += top - 4;
    else if (top + row.offsetHeight > host.clientHeight) host.scrollTop += top + row.offsetHeight - host.clientHeight + 4;
  }, [selected, offset]);
  return <aside className="ar-archive" aria-label="报告历史" ref={list}>
    <div className="ar-bar"><h4><History size={14} />报告历史</h4><small>{page ? `共 ${formatNumber(page.total)} 份` : error ? "读取失败" : "正在读取…"}</small></div>
    {error ? <div className="ar-empty" role="alert">{error}<button className="ar-btn" type="button" onClick={() => go(offset)}>重试加载</button></div>
      : !!page && (rows.length ? <GlassTabs<string> aria-label="报告列表" size="sm" orientation="vertical" options={rows}
          value={rows.some(row => row.value === selected) ? selected ?? null : null}
          onValueChange={id => { const item = page.items.find(entry => entry.id === id); if (item) select(item); }}
          className="workbench-glass-tabs ar-list" highlightClassName="workbench-glass-highlight" />
        : <div className="ar-empty" role="status">{catalog.filters.scope ? "此范围暂无报告。" : "暂无报告，点击「新建报告」开始分析。"}</div>)}
    {pages > 1 && <nav className="ar-bar ar-pager" aria-label="报告分页">
      <button type="button" className="ar-btn" disabled={!offset} onClick={() => go(offset - reportPageSize)}><ChevronLeft size={13} />上一页</button>
      <small role="status">第 {offset / reportPageSize + 1} / {pages} 页</small>
      <button type="button" className="ar-btn" disabled={offset / reportPageSize + 1 >= pages} onClick={() => go(offset + reportPageSize)}>下一页<ChevronRight size={13} /></button>
    </nav>}
  </aside>;
}

function Reader({ panel, read, rerun, busy, pin, sameTarget }: {
  panel: Panel; read: (selection: Selection) => void; rerun: (item: ReportSummary) => void; busy: boolean;
  pin?: (item: ReportSummary) => void; sameTarget: (item: ReportSummary) => void;
}) {
  const { selection, item, error } = panel;
  const { trail } = selection;
  const next = trail[trail.length - 1];
  const forward = next && <button type="button" className="ar-btn" onClick={() => read({ id: next.id, expected: next, trail: trail.slice(0, -1) })}>
    返回后续<ArrowRight size={13} /></button>;
  if (!item) return <div className="ar-empty" role={error ? "alert" : "status"}>
    {error || "正在读取报告…"}{error && <div className="ar-tools"><button type="button" className="ar-btn" onClick={() => read(selection)}>重试详情</button>{forward}</div>}
  </div>;
  return <article className="ar-card" aria-label="报告详情">
    <div className="ar-bar"><h3>{reportName(item)}</h3><Status item={item} /></div>
    <div className="ar-tools">
      {!isActive(item) && <GlassButton size="sm" icon={<RefreshCw size={13} />} iconPosition="start" disabled={busy} onClick={() => rerun(item)}>重新分析</GlassButton>}
      {pin && item.status === "completed" && <button type="button" className="ar-btn" onClick={() => pin(item)}><FileDiff size={13} />设为基准</button>}
      <button type="button" className="ar-btn" onClick={() => sameTarget(item)}>同目标历史</button>
      {item.previous_id && <button type="button" className="ar-btn" onClick={() => read({ id: item.previous_id!, trail: [...trail, reportLink(item)] })}>
        <ArrowLeft size={13} />查看前序</button>}
      {forward}
    </div>
    <Metadata item={item} />
    {item.error && <div className="ar-warning" role="alert">{item.error}</div>}
    {isActive(item) && <small role="status">{item.status === "queued" ? "报告正在排队。" : "正在分析授权资料。"}完成后会自动更新。</small>}
    {item.content ? <ReportBody key={item.id} item={item} /> : !isActive(item) && <p className="ar-empty">{item.status === "completed" ? "这份报告没有分析内容。" : "本次分析未完成，可重新分析并保留此记录。"}</p>}
  </article>;
}

const sourceTypes: Record<string, string> = {
  novel: "作品", book: "全书", volume: "卷", chapter: "章节", character: "人物", character_psychology: "心理档案",
  character_domain: "人物记录", relationship: "人物关系", plot: "剧情", plot_node: "剧情节点", plot_line: "剧情线",
  plot_edge: "剧情连线", foreshadowing: "伏笔登记", world: "世界观", entity: "设定",
  branch: "分支快照", branch_chapter: "分支章节稿", branch_character: "分支人物命运",
  branch_plot_node: "分支剧情节点", branch_plot_edge: "分支内部连线",
};

function SourceList({ sources }: { sources: ReportSource[] }) {
  if (!sources.length) return <small>暂无来源条目，不作为事实依据。</small>;
  return <ol className="ar-sources" tabIndex={0} aria-label="来源条目">
    {sources.map((source, index) => <li key={index}>
      <div className="ar-bar"><strong>{index + 1}. {source.title || "未命名来源"}</strong>
        <span>{source.type === "branch" ? "已保存" : source.revision === null ? "未记录修订号" : `r${source.revision}`}</span></div>
      <small>{Object.hasOwn(sourceTypes, source.type) ? sourceTypes[source.type] : source.type} · {source.id}</small>
    </li>)}
  </ol>;
}

function Metadata({ item }: { item: ReportDetail }) {
  return <div className="ar-meta">
    <div className="ar-tools"><strong>{scopeLabels[item.scope]}</strong><span>{item.profile_name || item.profile_id}</span>
      <span>模型：{item.model || "未记录"}</span><time dateTime={item.created_at}>{showTime(item.created_at)}</time></div>
    <p className="ar-focus">重点：{item.focus || "未指定"}</p>
    {item.scope === "branch" && <p>已保存的分支快照：{item.sources[0].title}。正式作品的变化不影响此报告。</p>}
    {item.stale && <div className="ar-warning" role="status">{item.scope === "branch"
      ? "分支快照已过期或不可用。重新分析时会核对该分支最新已保存版本。"
      : "依据已过期，来源或目标可能已变化。请核对后再使用，不代表本书当前情况。"}</div>}
    <details>
      <summary>分析依据（{formatNumber(item.source_count)} 项）· 追踪信息</summary>
      <div className="ar-field">
        <small>报告 ID：{item.id} · 更新于 {showTime(item.updated_at)}</small>
        <small>{item.target_id && `目标 ID：${item.target_id} · `}{item.previous_id ? `前序 ID：${item.previous_id}` : "无前序报告"}</small>
        <SourceList sources={item.sources} />
      </div>
    </details>
  </div>;
}

function ReportBody({ item }: { item: ReportDetail }) {
  const [expanded, setExpanded] = useState(false);
  return <section className="ar-stack">
    <div className="ar-bar">
      <small>模型建议仅供参考，不是客观评分或正式设定。</small>
      <button type="button" className="ar-btn" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>{expanded ? "收起全文" : "展开全文"}</button>
    </div>
    <div className="ar-text" role="region" aria-label="报告内容" tabIndex={0} data-expanded={expanded}>{item.content}</div>
  </section>;
}

function Comparison({ baseline, current }: { baseline: ReportSummary; current: ReportSummary }) {
  const [pair, setPair] = useState<[ReportDetail, ReportDetail] | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const [left, right] = await Promise.all([baseline, current].map(item =>
          fetchReport(item.novel_id, reportLink(item), controller.signal)));
        if (controller.signal.aborted) return;
        const problem = compareProblem(left, right);
        if (problem) throw new Error(problem);
        setPair([left, right]);
      } catch (error) {
        if (!controller.signal.aborted) {
          controller.abort();
          setError(errorText(error));
        }
      }
    }
    void load();
    return () => controller.abort();
  }, [baseline, current, attempt]);
  if (error) return <div className="ar-empty" role="alert">{error}
    <button type="button" className="ar-btn" onClick={() => { setError(""); setAttempt(attempt + 1); }}>重试对照</button></div>;
  return pair ? <ReportPair pair={pair} /> : <div className="ar-empty" role="status">正在核对两份报告与来源…</div>;
}

const modes = [{ value: "full", label: "并排全文" }, { value: "diff", label: "逐处差异" }] as const;

function ReportPair({ pair }: { pair: [ReportDetail, ReportDetail] }) {
  const [left, right] = pair;
  const [mode, setMode] = useState<"full" | "diff">("full");
  const [index, setIndex] = useState(0);
  const diff = useMemo(() => buildProposalDiff(left.content, right.content), [left, right]);
  const evidence = useMemo(() => sourceChanges(left.sources, right.sources), [left, right]);
  const change = mode === "diff" ? diff.changes[index] : undefined;
  const parts = useMemo(() => change && highlightChange(change.original, change.suggested), [change]);
  const whitespace = parts?.every(part => !part.change.trim());
  const display = (text: string) => whitespace ? showWhitespace(text) : text;
  const columns = useRef<HTMLDivElement>(null);
  useEffect(() => {
    for (const region of columns.current?.querySelectorAll<HTMLElement>(".ar-text") ?? []) {
      const mark = region.querySelector("mark");
      region.scrollTop = mark ? Math.max(0, mark.offsetTop - 48) : 0;
    }
  }, [change, mode]);
  return <section className="ar-card" aria-label="报告对照">
    <div className="ar-bar"><h3>报告对照</h3>
      <GlassTabs<"full" | "diff"> aria-label="对照方式" options={modes} size="sm" className="workbench-glass-tabs ar-tabs"
        highlightClassName="workbench-glass-highlight" value={mode} onValueChange={setMode} />
    </div>
    <small>{reportRelation(left, right)}。模型建议仅供参考，不是客观评分。</small>
    {left.scope === "branch" && <small>来源统一标注分支版本。版本变化不代表每项实验稿都已修改。</small>}
    <small role="status">{diff.changes.length ? `文本差异 ${formatNumber(diff.changes.length)} 处` : "两份报告文本相同"}
      {` · 依据新增 ${evidence.added}、移除 ${evidence.removed}、标题或修订变化 ${evidence.changed}`}</small>
    {change && <nav className="ar-bar ar-pager" aria-label="报告差异定位">
      <button className="ar-btn" type="button" disabled={!index} onClick={() => setIndex(index - 1)}><ChevronLeft size={13} />上一处</button>
      <small role="status">第 {index + 1} / {diff.changes.length} 处{whitespace && " · 空白符已标出"}</small>
      <button className="ar-btn" type="button" disabled={index + 1 >= diff.changes.length} onClick={() => setIndex(index + 1)}>下一处<ChevronRight size={13} /></button>
    </nav>}
    <div className="ar-columns" ref={columns}>
      {pair.map((item, side) => {
        const label = side ? "当前报告" : "基准报告";
        const text = change ? side ? change.suggested : change.original : item.content;
        const part = parts?.[side];
        return <section className="ar-side" key={item.id} aria-label={label}>
          <h4>{label} · {reportName(item)}</h4><Metadata item={item} />
          {change && <small>{text && `第 ${side ? change.suggestedLine : change.originalLine} 行`}</small>}
          <div className="ar-text" role="region" aria-label={label + "内容"} tabIndex={0}>
            {!text ? <small>{change ? "此处无文本" : "暂无内容"}</small> : part ? <>{display(part.prefix)}<mark>{display(part.change)}</mark>{display(part.suffix)}</> : text}
          </div>
        </section>;
      })}
    </div>
  </section>;
}
