"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from "react";
import { ArrowLeft, ArrowRight, ChevronLeft, ChevronRight, FileDiff, History, Link2, RefreshCw, Replace, Save, Search, X } from "lucide-react";
import { CreateButton } from "@/components/create-button";
import { GlassButton } from "@/components/liquid-glass/glass-button";
import {
  GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogDescription, GlassDialogFooter, GlassDialogTitle,
} from "@/components/liquid-glass/glass-dialog";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { GlassTabs } from "@/components/liquid-glass/glass-tabs";
import { api, formatNumber } from "@/lib/api";
import {
  canSupersede, checkDecisionCreated, checkDecisionDetail, checkDecisionPage, decisionBase, decisionChanged, decisionDraft,
  decisionLinkLimit, decisionPageSize, decisionPath, decisionProblem, decisionQuery, decisionRequest, decisionTargets,
  emptyFilters, filterTargets, highlightChange, lastOffset, linkKey, linkLabel, outcomeLabels, pointCount, showWhitespace,
  statusLabels, targetLabels, toggleLink, type DecisionDetail, type DecisionDraft, type DecisionFilters, type DecisionLink,
  type DecisionOutcome, type DecisionPage, type DecisionStatus,
} from "@/lib/decision-log";
import { buildProposalDiff, editProposalText, proposalContext } from "@/lib/proposal-diff";
import "./decision-log.css";

type Props = { novelId: string; onNotify: (message: string) => void; guard?: RefObject<(() => boolean) | null> };
type Catalog = { filters: DecisionFilters; offset: number; page: DecisionPage | null; loading: boolean; error: string };
type Editing = { mode: "draft"; previous: DecisionDetail | null; initial: DecisionDraft; draft: DecisionDraft };
type Panel = Editing | { mode: "read"; id: string; error: string } | { mode: "view"; item: DecisionDetail };
type Browse = (next: DecisionFilters, start?: number) => void;
const outcomes = Object.entries(outcomeLabels).map(([value, label]) => ({ value: value as DecisionOutcome, label }));
const statuses = [{ value: "all", label: "全部" }, ...outcomes, { value: "superseded", label: statusLabels.superseded }] as const;
const targetTypes = [{ value: "all", label: "全部类型" }, ...Object.entries(targetLabels).map(([value, label]) => ({ value, label }))];
const origins = { author: "作者记录", proposal: "Agent 提案" };
const errorText = (error: unknown) => error instanceof Error && error.message || "请稍后重试。";

function showTime(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString("zh-CN", { dateStyle: "medium", timeStyle: "short" });
}

export function DecisionLog(props: Props) {
  if (!props.novelId.trim()) return <p className="planning-footnote" role="status">请先关联书籍，再查看决策记录。</p>;
  return <BookDecisions key={props.novelId} {...props} />;
}

function BookDecisions({ novelId, onNotify, guard }: Props) {
  const base = decisionBase(novelId);
  const [catalog, setCatalog] = useState<Catalog>({ filters: emptyFilters, offset: 0, page: null, loading: true, error: "" });
  const [panel, setPanel] = useState<Panel | null>(null);
  const [issue, setIssue] = useState("");
  const [latest, setLatest] = useState<DecisionDetail | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [saving, setSaving] = useState(false);
  const [checking, setChecking] = useState(false);
  const listing = useRef<AbortController | null>(null);
  const reading = useRef<AbortController | null>(null);
  const writing = useRef<AbortController | null>(null);
  const autoSelect = useRef(false);
  const { filters, page } = catalog;
  const editing = panel?.mode === "draft" ? panel : null;
  const selected = panel?.mode === "read" ? panel.id : panel?.mode === "view" ? panel.item.id : editing?.previous?.id;
  const dirty = !!editing && decisionChanged(editing.draft, editing.initial);
  const locked = saving || confirming;

  const changePanel = useCallback((next: Panel | null) => {
    autoSelect.current = false;
    reading.current?.abort();
    setChecking(false);
    setIssue("");
    setLatest(null);
    setPanel(next);
  }, []);

  const read = useCallback(async (id: string) => {
    changePanel({ mode: "read", id, error: "" });
    const controller = new AbortController();
    reading.current = controller;
    try {
      const item = await api<DecisionDetail>(decisionPath(novelId, id), { signal: controller.signal });
      if (controller.signal.aborted) return;
      checkDecisionDetail(item, novelId, id);
      setPanel({ mode: "view", item });
    } catch (error) {
      if (!controller.signal.aborted) setPanel({ mode: "read", id, error: errorText(error) });
    }
  }, [novelId, changePanel]);

  const list = useCallback(async (next: DecisionFilters, start: number, openFirst: boolean) => {
    listing.current?.abort();
    const controller = new AbortController();
    listing.current = controller;
    if (openFirst) changePanel(null);
    autoSelect.current = openFirst;
    setCatalog({ filters: next, offset: start, page: null, loading: true, error: "" });
    try {
      let offset = start;
      let result: DecisionPage;
      do {
        result = await api<DecisionPage>(base + decisionQuery(next, offset), { signal: controller.signal });
        if (controller.signal.aborted) return;
        checkDecisionPage(result, novelId);
        if (offset <= lastOffset(result.total)) break;
        offset = lastOffset(result.total);
      } while (true);
      setCatalog({ filters: next, offset, page: result, loading: false, error: "" });
      if (autoSelect.current && result.items.length) void read(result.items[0].id);
    } catch (error) {
      if (!controller.signal.aborted) setCatalog({ filters: next, offset: start, page: null, loading: false, error: errorText(error) });
    }
  }, [base, novelId, changePanel, read]);

  useEffect(() => {
    void list(emptyFilters, 0, true);
    return () => {
      listing.current?.abort();
      reading.current?.abort();
      writing.current?.abort();
    };
  }, [list]);

  useEffect(() => {
    function leave() {
      if (writing.current || confirming) return false;
      return !dirty || window.confirm("离开决策日志？尚未保存的决策草稿将丢失。");
    }
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = true;
    }
    if (guard) guard.current = leave;
    if (dirty || saving) window.addEventListener("beforeunload", warn);
    return () => {
      if (guard?.current === leave) guard.current = null;
      window.removeEventListener("beforeunload", warn);
    };
  }, [guard, dirty, saving, confirming]);

  function canLeave() {
    return !locked && !writing.current && (!dirty || window.confirm("放弃尚未保存的决策草稿？"));
  }

  function browse(next: DecisionFilters, start = 0) {
    if (!locked && !writing.current) void list(next, start, !editing);
  }

  function compose(previous: DecisionDetail | null) {
    if (!canLeave()) return;
    const initial = decisionDraft(previous ?? undefined);
    changePanel({ mode: "draft", previous, initial, draft: initial });
  }

  function cancelDraft() {
    if (!canLeave()) return;
    const item = latest ?? editing?.previous;
    if (item) changePanel({ mode: "view", item });
    else if (page?.items.length) void read(page.items[0].id);
    else changePanel(null);
  }

  async function verify(previous: DecisionDetail, message: string) {
    reading.current?.abort();
    const controller = new AbortController();
    reading.current = controller;
    setChecking(true);
    try {
      const current = await api<DecisionDetail>(decisionPath(novelId, previous.id), { signal: controller.signal });
      if (controller.signal.aborted) return;
      checkDecisionDetail(current, novelId, previous.id);
      if (current.revision < previous.revision) throw new Error("服务器返回了更早的版本。");
      if (current.revision !== previous.revision || !canSupersede(current)) {
        setLatest(current);
        setIssue(!canSupersede(current) ? "原决策已被替代。草稿已保留，不能再次替代同一条记录。" : "原记录的版本已变化，请核对后再继续。草稿已保留。");
      } else setIssue(message + ` 已核对原记录 r${current.revision}。`);
    } catch (error) {
      if (!controller.signal.aborted) setIssue(message + " 无法核对原记录。" + errorText(error));
    } finally {
      if (!controller.signal.aborted) setChecking(false);
    }
  }

  async function save() {
    if (!editing || writing.current || checking || latest) return;
    const { previous, draft } = editing;
    const controller = new AbortController();
    writing.current = controller;
    setConfirming(false);
    setSaving(true);
    setIssue("");
    try {
      const { path, body } = decisionRequest(novelId, draft, previous);
      const item = await api<DecisionDetail>(path, { method: "POST", signal: controller.signal, body: JSON.stringify(body) });
      if (controller.signal.aborted) return;
      checkDecisionCreated(item, novelId, previous);
      changePanel({ mode: "view", item });
      void list(filters, 0, false);
      onNotify(previous ? "已追加替代决策，原记录已保留。" : "已保存创作决策。");
    } catch (error) {
      if (controller.signal.aborted) return;
      const message = "提交未确认，草稿已保留。" + errorText(error);
      setIssue(message);
      void list(filters, 0, false);
      if (previous) void verify(previous, message);
    } finally {
      if (!controller.signal.aborted) {
        writing.current = null;
        setSaving(false);
      }
    }
  }

  return <section className="dl-workspace" aria-label="创作决策记录">
    <div className="dl-bar">
      <CreateButton size="sm" disabled={locked || (!!editing && !editing.previous)} onClick={() => compose(null)}>新增决策</CreateButton>
      <small role="status">{saving ? "正在保存决策…" : checking ? "正在核对原记录…" : dirty ? "有未保存的决策草稿" : "仅追加历史记录，不修改正文或设定。"}</small>
    </div>
    <Filters base={base} filters={filters} browse={browse} disabled={locked} />
    <div className="dl-layout">
      <CatalogView catalog={catalog} browse={browse} selected={selected} disabled={locked}
        select={id => { if (id !== selected && canLeave()) void read(id); }} />
      <section className="dl-card" aria-label="决策详情" aria-busy={saving}>
        {selected && page && !page.items.some(row => row.id === selected) && <small>此记录不在当前结果页。</small>}
        {!panel && <div role="status" className="dl-empty"><History size={24} />{catalog.loading ? "正在读取决策…" : "从列表选择一条记录，或新增决策。"}</div>}
        {panel?.mode === "read" && (panel.error ? <div className="dl-empty" role="alert">{panel.error}
          <button type="button" className="dl-btn" onClick={() => void read(panel.id)}>重新读取详情</button>
        </div> : <p role="status">正在读取决策详情…</p>)}
        {panel?.mode === "view" && <Reader key={panel.item.id} item={panel.item} navigate={read} supersede={() => compose(panel.item)}
          filter={target => browse({ ...filters, target })} />}
        {editing && <>
          {issue && <div className="dl-stack dl-warning" role="alert">
            <span>{issue}</span>
            {latest && <details><summary>核对原记录 · r{latest.revision} · {statusLabels[latest.status]}</summary>
              <strong>{latest.title}</strong><DecisionNotes item={latest} />
            </details>}
            {editing.previous && <div className="dl-tools">
              {!latest && <button className="dl-btn" type="button" disabled={checking || locked}
                onClick={() => void verify(editing.previous!, "草稿已保留。")}>核对原记录</button>}
              {latest && canSupersede(latest) && <button className="dl-btn" type="button"
                onClick={() => changePanel({ ...editing, previous: latest })}>保留草稿，按新版继续</button>}
              {latest?.superseded_by_id && <button className="dl-btn" type="button" onClick={() => {
                if (canLeave()) void read(latest.superseded_by_id!);
              }}>放弃草稿，查看后继</button>}
              <button className="dl-btn" type="button" disabled={locked}
                onClick={() => changePanel({ ...editing, previous: null, initial: decisionDraft() })}>转为独立决策草稿</button>
            </div>}
          </div>}
          <Editor base={base} editing={editing} disabled={locked} blocked={checking || !!latest} cancel={cancelDraft}
            change={draft => setPanel({ ...editing, draft })} submit={() => editing.previous ? setConfirming(true) : void save()} />
        </>}
      </section>
    </div>
    {confirming && editing?.previous && <GlassDialog alert open onOpenChange={open => { if (!open) setConfirming(false); }}>
      <GlassDialogContent className="dl-dialog">
        <GlassDialogTitle>确认替代原决策？</GlassDialogTitle>
        <GlassDialogDescription>将追加一条“{outcomeLabels[editing.draft.status]}”决策。原记录《{editing.previous.title}》（r{editing.previous.revision}）将标为“已替代”，原决定仍可追溯。此操作不修改正文或设定。</GlassDialogDescription>
        <GlassDialogFooter><GlassDialogClose>取消</GlassDialogClose>
          <GlassDialogClose variant="solid" onClick={() => void save()}>确认替代</GlassDialogClose></GlassDialogFooter>
      </GlassDialogContent>
    </GlassDialog>}
  </section>;
}

function Filters({ base, filters, browse, disabled }: { base: string; filters: DecisionFilters; browse: Browse; disabled: boolean }) {
  const [query, setQuery] = useState(filters.q);
  const [choosing, setChoosing] = useState(false);
  const invalid = pointCount(query) > 120 || query.includes("\0");
  function apply(patch: Partial<DecisionFilters>) {
    if (!invalid && !disabled) browse({ ...filters, q: query.trim(), ...patch });
  }
  return <div className="dl-stack" inert={disabled}>
    <div className="dl-filters">
      <div inert={invalid}>
        <GlassTabs<DecisionStatus | "all"> aria-label="按决策状态筛选" size="sm" className="workbench-glass-tabs dl-tabs"
          highlightClassName="workbench-glass-highlight" value={filters.status || "all"} options={statuses}
          onValueChange={status => apply({ status: status === "all" ? "" : status })} />
      </div>
      <form className="dl-search" role="search" aria-label="检索决策" onSubmit={event => { event.preventDefault(); apply({}); }}>
        <Search size={14} /><input type="search" aria-label="搜索决策" value={query} aria-invalid={invalid}
          placeholder="搜索标题、前后设定、原因或决定" onChange={event => setQuery(event.target.value)} />
        <button className="dl-btn" type="submit" disabled={invalid}>搜索</button>
      </form>
      <button type="button" className="dl-btn" aria-expanded={choosing} disabled={invalid} onClick={() => setChoosing(!choosing)}>
        <Link2 size={14} />关联筛选</button>
      <button type="button" className="dl-btn" onClick={() => { setQuery(""); setChoosing(false); browse(emptyFilters); }}>重置</button>
    </div>
    {invalid && <span className="dl-error" role="alert">搜索词最多 120 个字符，不能包含空字符。</span>}
    {filters.target && <div className="dl-tools"><small>当前关联</small>
      <button className="dl-chip" type="button" aria-label={"移除筛选 " + linkLabel(filters.target)}
        onClick={() => browse({ ...filters, target: null })}>{linkLabel(filters.target)}<X size={12} /></button>
    </div>}
    {choosing && !invalid && <TargetPicker base={base} links={filters.target ? [filters.target] : []}
      pick={target => { setChoosing(false); apply({ target }); }} />}
  </div>;
}

function Pager({ offset, total, size, name, go, disabled = false }: {
  offset: number; total: number; size: number; name: string; go: (offset: number) => void; disabled?: boolean;
}) {
  if (total <= size) return null;
  return <nav className="dl-bar dl-pager" aria-label={name + "分页"}>
    <button className="dl-btn" type="button" disabled={!offset || disabled} onClick={() => go(offset - size)}><ChevronLeft size={13} />上一页</button>
    <small>第 {1 + offset / size} / {Math.ceil(total / size)} 页</small>
    <button className="dl-btn" type="button" disabled={offset >= lastOffset(total, size) || disabled} onClick={() => go(offset + size)}>下一页<ChevronRight size={13} /></button>
  </nav>;
}

function CatalogView({ catalog, selected, disabled, select, browse }: {
  catalog: Catalog; selected?: string; disabled: boolean; select: (id: string) => void; browse: Browse;
}) {
  const { filters, offset, page, loading, error } = catalog;
  const options = useMemo(() => page?.items.map(row => ({
    value: row.id, "aria-label": row.title + " · " + statusLabels[row.status],
    label: <span className="dl-row">
      <span className="dl-row-title"><strong className="dl-ellipsis" title={row.title}>{row.title}</strong>
        <span className="dl-badge" data-state={row.status}>{statusLabels[row.status]}</span></span>
      <span className="dl-ellipsis">{row.author_decision || row.reason}</span>
      <span className="dl-row-meta"><span>{origins[row.origin]}</span><time dateTime={row.created_at}>{showTime(row.created_at)}</time>
        <span><Link2 size={11} /> {row.links.length}</span></span>
    </span>,
  })) ?? [], [page]);
  return <aside className="dl-catalog" aria-label="决策目录" aria-busy={loading}>
    <div className="dl-bar"><small role="status">{page ? `共 ${formatNumber(page.total)} 条决策` : loading ? "正在检索…" : "决策目录"}</small>
      <button type="button" className="dl-btn" disabled={disabled || loading} onClick={() => browse(filters, offset)}>
        <RefreshCw size={12} />{error ? "重试" : "刷新"}</button></div>
    {error && <p className="dl-warning" role="alert">{error}</p>}
    {page && (page.items.length ? <div inert={disabled}>
      <GlassTabs<string> size="sm" orientation="vertical" aria-label="决策列表" className="workbench-glass-tabs dl-list"
        highlightClassName="workbench-glass-highlight" options={options} onValueChange={select}
        value={selected && page.items.some(row => row.id === selected) ? selected : null} />
    </div> : <p className="dl-empty" role="status">{filters.q || filters.status || filters.target ? "没有匹配的决策，请调整筛选条件。" : "本书还没有决策记录。"}</p>)}
    {page && <Pager offset={offset} total={page.total} name="决策" size={decisionPageSize} disabled={disabled} go={start => browse(filters, start)} />}
  </aside>;
}

function TargetPicker({ base, links, pick, multiple = false }: {
  base: string; links: DecisionLink[]; pick: (link: DecisionLink) => void; multiple?: boolean;
}) {
  const [items, setItems] = useState<DecisionLink[] | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [type, setType] = useState("");
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const matches = useMemo(() => filterTargets(items ?? [], type, query), [items, type, query]);
  const selected = new Set(links.map(linkKey));
  const full = multiple && selected.size >= decisionLinkLimit;
  const size = 10;
  useEffect(() => {
    const controller = new AbortController();
    api<{ items: DecisionLink[] }>(base + "/targets", { signal: controller.signal }).then(result => {
      if (!controller.signal.aborted) setItems(decisionTargets(result));
    }).catch(error => {
      if (!controller.signal.aborted) setError(errorText(error));
    });
    return () => controller.abort();
  }, [base, attempt]);
  return <div className="dl-stack dl-inset" role="group" aria-label={multiple ? "多选关联对象" : "选择筛选对象"}>
    <div className="dl-target-search">
      <GlassSelect density="compact" label={<span className="sr-only">关联类型</span>} className="novel-glass-select"
        value={type || "all"} options={targetTypes} onValueChange={value => { setType(value && value !== "all" ? value : ""); setOffset(0); }} />
      <input type="search" value={query} aria-label="查找关联对象" placeholder="按名称或编号查找" onChange={event => { setQuery(event.target.value); setOffset(0); }} />
      <button type="button" className="dl-btn" disabled={!items && !error} onClick={() => {
        setItems(null); setError(""); setOffset(0); setAttempt(attempt + 1);
      }}><RefreshCw size={12} />{error ? "重试" : "刷新"}</button>
    </div>
    {error ? <span className="dl-error" role="alert">{error}</span> : !items ? <small role="status">正在读取本书关联对象…</small> : <>
      <small role="status">{!matches.length ? "没有匹配的关联对象。" : full ? "已选满 50 项，取消部分关联后可继续选择。" :
        `共 ${formatNumber(matches.length)} 项 · ${multiple ? "勾选以关联，可跨页多选" : "选择一项以筛选记录"}`}</small>
      {!!matches.length && <div className="dl-target-grid" key={offset}>
        {matches.slice(offset, offset + size).map(link => {
          const key = linkKey(link);
          const checked = selected.has(key);
          const description = <span><span>{linkLabel(link)}</span><small>{link.target_id}</small></span>;
          return multiple ? <label className="dl-target" key={key} data-selected={checked}>
            <input type="checkbox" checked={checked} disabled={full && !checked} onChange={() => pick(link)} />{description}
          </label> : <button type="button" className="dl-target" key={key} aria-pressed={checked} onClick={() => pick(link)}>{description}</button>;
        })}
      </div>}
      <Pager name="关联对象" size={size} offset={offset} total={matches.length} go={setOffset} />
    </>}
  </div>;
}

function DecisionNotes({ item }: { item: DecisionDetail }) {
  return <div className="dl-stack dl-notes">
    <div><h4>作者决定</h4><p>{item.author_decision || "未记录"}</p></div>
    <div><h4>修改原因</h4><p>{item.reason || "未记录"}</p></div>
  </div>;
}

function Reader({ item, navigate, filter, supersede }: {
  item: DecisionDetail; navigate: (id: string) => void; filter: (link: DecisionLink) => void; supersede: () => void;
}) {
  const { supersedes_id, superseded_by_id } = item;
  return <article className="dl-stack">
    <div className="dl-bar">
      <div className="dl-tools"><span className="dl-badge" data-state={item.status}>{statusLabels[item.status]}</span>
        {item.status === "superseded" && <small>原决定：{outcomeLabels[item.original_status]}</small>}
        <small>{origins[item.origin]} · r{item.revision}</small>
      </div>
      {canSupersede(item) && <GlassButton size="sm" icon={<Replace size={14} />} iconPosition="start" onClick={supersede}>替代决策</GlassButton>}
    </div>
    <header><h3>{item.title}</h3>
      <small>创建于 <time dateTime={item.created_at}>{showTime(item.created_at)}</time>
        {item.updated_at !== item.created_at && <> · 更新于 <time dateTime={item.updated_at}>{showTime(item.updated_at)}</time></>}</small>
    </header>
    {(supersedes_id || superseded_by_id) && <nav className="dl-tools dl-chain" aria-label="决策沿革">
      <History size={14} />决策沿革
      {supersedes_id && <button className="dl-btn" type="button" title={supersedes_id} onClick={() => navigate(supersedes_id)}><ArrowLeft size={13} />查看前序</button>}
      {superseded_by_id && <button className="dl-btn" type="button" title={superseded_by_id} onClick={() => navigate(superseded_by_id)}>查看后继<ArrowRight size={13} /></button>}
    </nav>}
    <DecisionNotes item={item} />
    <div className="dl-tools"><h4><Link2 size={14} />关联对象</h4>
      {!item.links.length ? <small>无关联</small> : item.links.map(link =>
        <button className="dl-chip" type="button" key={linkKey(link)} title={"筛选关联记录 · " + link.target_id}
          aria-label={"按关联筛选 " + linkLabel(link)} data-missing={link.title === null} onClick={() => filter(link)}>{linkLabel(link)}</button>)}
    </div>
    <Comparison original={item.original_content} suggested={item.suggested_content} />
  </article>;
}

const modes = [{ value: "changes", label: "逐处差异" }, { value: "full", label: "全文对照" }] as const;
const changeLabels = { add: "新增", remove: "删除", replace: "修改" };

function Comparison({ original, suggested }: { original: string; suggested: string }) {
  const diff = useMemo(() => buildProposalDiff(original, suggested), [original, suggested]);
  const [mode, setMode] = useState<"changes" | "full">(diff.changes.length ? "changes" : "full");
  const [index, setIndex] = useState(0);
  const [visible, setVisible] = useState(false);
  const change = mode === "changes" ? diff.changes[index] : undefined;
  const context = change && proposalContext(diff, index);
  const parts = useMemo(() => change && highlightChange(change.original, change.suggested), [change]);
  const whitespaceOnly = parts?.every(part => !part.change.trim());
  const display = (text: string) => visible || whitespaceOnly ? showWhitespace(text) : text;
  const pair = useRef<HTMLDivElement>(null);
  useEffect(() => {
    for (const region of pair.current?.querySelectorAll<HTMLElement>(".dl-text") ?? []) {
      const mark = region.querySelector("mark");
      region.scrollTop = mark ? Math.max(0, mark.offsetTop - 48) : 0;
    }
  }, [change, visible]);
  const total = diff.changes.length;
  return <section className="dl-stack dl-comparison" aria-label="设定对照">
    <div className="dl-bar">
      <GlassTabs<"changes" | "full"> aria-label="对照方式" size="sm" className="workbench-glass-tabs dl-tabs" highlightClassName="workbench-glass-highlight"
        options={modes} value={mode} onValueChange={setMode} />
      <label className="dl-tools"><input type="checkbox" checked={visible} onChange={event => setVisible(event.target.checked)} />显示空白符</label>
    </div>
    <small role="status">{total ? `共 ${formatNumber(total)} 处变更 · 新增 ${diff.counts.add} · 删除 ${diff.counts.remove} · 修改 ${diff.counts.replace}` : "前后设定相同。"}
      {whitespaceOnly && !visible && " · 此处仅空白符不同，已显示标记。"}</small>
    {change && <nav className="dl-bar dl-pager" aria-label="差异定位">
      <button type="button" className="dl-btn" disabled={!index} onClick={() => setIndex(index - 1)}><ChevronLeft size={13} />上一处</button>
      <label className="dl-tools">{changeLabels[change.kind]}<input type="number" aria-label="跳转到差异" min={1} max={total} defaultValue={index + 1} key={index}
        onKeyDown={event => { if (event.key === "Enter") { event.preventDefault(); event.currentTarget.blur(); } }}
        onBlur={event => {
          const field = event.currentTarget;
          if (field.value && field.validity.valid) setIndex(field.valueAsNumber - 1);
          else field.value = String(index + 1);
        }} /> / {total}</label>
      <button type="button" className="dl-btn" disabled={index + 1 >= total} onClick={() => setIndex(index + 1)}>下一处<ChevronRight size={13} /></button>
    </nav>}
    {context?.before && <small className="dl-context">上文　{context.before}</small>}
    {(change || mode === "full") && <div className="dl-columns" ref={pair}>
      {["原始设定", "建议设定"].map((label, side) => {
        const text = side ? (change?.suggested ?? suggested) : (change?.original ?? original);
        const line = side ? change?.suggestedLine : change?.originalLine;
        const part = parts?.[side];
        return <div className="dl-side" key={label}>
          <div className="dl-bar"><h4>{label}</h4><small>{line ? text && `第 ${line} 行` : formatNumber(pointCount(text)) + " 字符"}</small></div>
          <div className="dl-text" role="region" aria-label={label} tabIndex={text ? 0 : undefined}>
            {!text ? <small>{change ? "此处无文本" : "未填写"}</small> : !part ? display(text) : <>{display(part.prefix)}<mark>{display(part.change)}</mark>{display(part.suffix)}</>}
          </div>
        </div>;
      })}
    </div>}
    {context?.after && <small className="dl-context">下文　{context.after}</small>}
  </section>;
}

function Editor({ base, editing, disabled, blocked, change, submit, cancel }: {
  base: string; editing: Editing; disabled: boolean; blocked: boolean;
  change: (draft: DecisionDraft) => void; submit: () => void; cancel: () => void;
}) {
  const [choosing, setChoosing] = useState(false);
  const [preview, setPreview] = useState(false);
  const { previous, draft, initial } = editing;
  const problem = decisionProblem(draft);
  const patch = (values: Partial<DecisionDraft>) => change({ ...draft, ...values });
  const toggle = (link: DecisionLink) => patch({ links: toggleLink(draft.links, link) });
  function textField(name: "original_content" | "suggested_content" | "reason" | "author_decision", label: string, placeholder: string) {
    const content = name === "original_content" || name === "suggested_content";
    const limit = content ? 200000 : 4000;
    const length = pointCount(draft[name]);
    return <label className="dl-field"><span className="dl-bar">{label}{!content && " · 必填"}<small>{formatNumber(length)} / {formatNumber(limit)}</small></span>
      <textarea rows={content ? 6 : 3} aria-label={label} aria-invalid={length > limit} required={!content} placeholder={placeholder}
        value={draft[name].replace(/\r\n?/g, "\n")} onChange={event => patch({ [name]: editProposalText(draft[name], event.target.value) })} />
    </label>;
  }
  return <div className="dl-stack" inert={disabled}>
    <div className="dl-bar"><h3>{previous ? "追加替代决策" : "新增决策"}</h3><small>保存后只能追加，不能修改或删除。</small></div>
    {previous && <details className="dl-inset">
      <summary>原记录 · {previous.title} · r{previous.revision} · {outcomeLabels[previous.original_status]}</summary>
      <DecisionNotes item={previous} />
      <small>已带入原记录的标题、前后设定和有效关联。{initial.links.length < previous.links.length && "已跳过删除的对象。"}请核对后填写本次原因和决定。</small>
    </details>}
    <label className="dl-field"><span className="dl-bar">标题 · 必填<small>{pointCount(draft.title)} / 160</small></span>
      <input aria-label="决策标题" required autoFocus placeholder="为这次取舍命名" value={draft.title} aria-invalid={pointCount(draft.title) > 160}
        onChange={event => patch({ title: event.target.value })} />
    </label>
    <div className="dl-bar"><h4>前后设定 · 至少填写一项</h4>
      <button className="dl-btn" type="button" onClick={() => setPreview(!preview)} disabled={!preview && !draft.original_content && !draft.suggested_content}>
        <FileDiff size={14} />{preview ? "返回填写" : "预览差异"}</button>
    </div>
    {preview ? <Comparison original={draft.original_content} suggested={draft.suggested_content} /> : <div className="dl-columns">
      {textField("original_content", "原始设定", "原来的设定或文本")}
      {textField("suggested_content", "建议设定", "提出的修改或新设定")}
    </div>}
    <div className="dl-columns">
      {textField("reason", "修改原因", "为什么考虑这次改动？")}
      {textField("author_decision", "作者决定", "记录最终取舍与依据")}
    </div>
    <div className="dl-bar"><h4>决定状态</h4>
      <GlassTabs<DecisionOutcome> size="sm" aria-label="决定状态" className="workbench-glass-tabs dl-tabs"
        highlightClassName="workbench-glass-highlight" options={outcomes} value={draft.status} onValueChange={status => patch({ status })} />
    </div>
    <div className="dl-bar"><h4><Link2 size={14} />关联对象 <small>可选 · {draft.links.length} / {decisionLinkLimit}</small></h4>
      <button className="dl-btn" type="button" aria-expanded={choosing} onClick={() => setChoosing(!choosing)}>{choosing ? "收起选择" : "选择关联"}</button>
    </div>
    {!!draft.links.length && <div className="dl-tools">{draft.links.map(link =>
      <button type="button" key={linkKey(link)} className="dl-chip" aria-label={"移除关联 " + linkLabel(link)}
        title={link.target_id} onClick={() => toggle(link)}>{linkLabel(link)}<X size={12} /></button>)}</div>}
    {choosing && <TargetPicker base={base} links={draft.links} multiple pick={toggle} />}
    <div className="dl-bar dl-footer">
      <small role="status">{blocked ? "请先核对原记录。" : problem || "仅保存至本书决策日志。"}</small>
      <div className="dl-tools"><button className="dl-btn" type="button" disabled={disabled} onClick={cancel}>取消</button>
        <GlassButton size="sm" className="glass-primary" material="tinted" icon={<Save size={14} />} iconPosition="start"
          disabled={disabled || blocked || !!problem} onClick={submit}>{previous ? "保存替代决策" : "保存决策"}</GlassButton>
      </div>
    </div>
  </div>;
}
