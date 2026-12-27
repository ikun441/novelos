"use client";

import { useCallback, useEffect, useId, useMemo, useRef, useState, type RefObject } from "react";
import {
  ChevronLeft, ChevronRight, CircleAlert, FileText, FileUp, Link2, MapPin, Pencil, Quote as QuoteIcon, RefreshCw, Save, Search, Trash2, X,
} from "lucide-react";
import { CreateButton } from "@/components/create-button";
import { KnowledgeSearch } from "@/components/knowledge-search";
import { GlassButton } from "@/components/liquid-glass/glass-button";
import {
  GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogDescription, GlassDialogFooter, GlassDialogTitle,
} from "@/components/liquid-glass/glass-dialog";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { GlassTabs } from "@/components/liquid-glass/glass-tabs";
import { api, formatNumber } from "@/lib/api";
import {
  checkResearchDetail, checkResearchPage, checkResearchTargets, citationNoteProblem, citationPayload, draftProblem, draftTags, editResearchText, emptyFilters,
  fileBase64, formatLabels, importedDraft, importFormat, lastOffset, pointCount, quoteFromSelection, quoteLocation,
  rebaseResearch, researchBase, researchChanged, researchDraft, researchPageSize, researchPayload, researchQuery,
  statusLabels, tagsProblem, targetLabels, type Citation, type CitationDraft, type ResearchDetail, type ResearchDraft,
  type ResearchFilters, type ResearchFormat, type ResearchPage, type ResearchStatus, type ResearchTarget,
} from "@/lib/research";
import "./research-workspace.css";

type Props = { novelId: string; onNotify: (message: string) => void; guard?: RefObject<(() => boolean) | null> };
type Panel = { mode: "read"; id: string; error: string }
  | { mode: "view"; item: ResearchDetail; citation: CitationDraft | null }
  | { mode: "edit"; item: ResearchDetail | null; draft: ResearchDraft };
type Catalog = { filters: ResearchFilters; offset: number; page: ResearchPage | null; loading: boolean; error: string };
type Change = { method: "POST" | "PUT" | "DELETE"; path: string; body?: object; message: string; removeItem?: boolean };
const engines = { all: "全部资料", fts5: "全文检索", substring: "子串匹配" };
const statuses = Object.entries(statusLabels).map(([value, label]) => ({ value, label }));
const itemPath = (base: string, id: string) => base + "/" + encodeURIComponent(id);
const errorText = (error: unknown) => error instanceof Error && error.message || "请稍后重试。";
const optionLabel = (value: string) => <span className="rs-option" title={value}>{value}</span>;
const view = (item: ResearchDetail): Panel => ({ mode: "view", item, citation: null });

function showTime(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString("zh-CN", { dateStyle: "medium", timeStyle: "short" });
}

type ResearchSection = "library" | "search";

export function ResearchWorkspace({ novelId, onNotify, guard }: Props) {
  const [section, setSection] = useState<ResearchSection>("library");
  const fallback = useRef<(() => boolean) | null>(null);
  const leave = guard ?? fallback;
  if (!novelId.trim()) return <p className="planning-footnote" role="status">请先关联书籍，再管理研究资料。</p>;
  return <>
    <div className="story-toolbar">
      <GlassTabs<ResearchSection> aria-label="研究资料分区" className="workbench-glass-tabs insights-sections"
        highlightClassName="workbench-glass-highlight" size="sm" value={section}
        onValueChange={next => { if (next !== section && leave.current?.() !== false) setSection(next); }}
        options={[
          { value: "library", label: "研究资料", icon: <FileText size={14} /> },
          { value: "search", label: "跨库检索", icon: <Search size={14} /> },
        ]} />
    </div>
    {section === "library" ? <BookResearch key={novelId} novelId={novelId} onNotify={onNotify} guard={leave} />
      : <KnowledgeSearch novelId={novelId} onNotify={onNotify} />}
  </>;
}

function BookResearch({ novelId, onNotify, guard }: Props) {
  const base = researchBase(novelId);
  const [catalog, setCatalog] = useState<Catalog>({ filters: emptyFilters, offset: 0, page: null, loading: true, error: "" });
  const [panel, setPanel] = useState<Panel | null>(null);
  const [issue, setIssue] = useState("");
  const [latest, setLatest] = useState<ResearchDetail | null>(null);
  const [busy, setBusy] = useState("");
  const [deleting, setDeleting] = useState<"item" | Citation | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const listing = useRef<AbortController | null>(null);
  const reading = useRef<AbortController | null>(null);
  const operation = useRef<AbortController | null>(null);
  const autoOpen = useRef(false);
  const item = panel && panel.mode !== "read" ? panel.item : null;
  const selected = panel?.mode === "read" ? panel.id : item?.id;
  const composing = panel?.mode === "view" && !!panel.citation;
  const dirty = panel?.mode === "edit" ? researchChanged(panel.draft, panel.item ?? undefined) : composing;
  const locked = !!busy || !!deleting;
  const { filters, offset, page } = catalog;

  const changePanel = useCallback((next: Panel | null) => {
    autoOpen.current = false;
    reading.current?.abort();
    setIssue("");
    setLatest(null);
    setPanel(next);
  }, []);

  const readDetail = useCallback(async (id: string) => {
    changePanel({ mode: "read", id, error: "" });
    const controller = new AbortController();
    reading.current = controller;
    try {
      const detail = await api<ResearchDetail>(itemPath(base, id), { signal: controller.signal });
      if (controller.signal.aborted) return;
      checkResearchDetail(detail, novelId, id);
      setPanel(view(detail));
    } catch (error) {
      if (!controller.signal.aborted) setPanel({ mode: "read", id, error: errorText(error) });
    }
  }, [base, novelId, changePanel]);

  const list = useCallback(async (next: ResearchFilters, start: number, selectFirst: boolean) => {
    listing.current?.abort();
    const controller = new AbortController();
    listing.current = controller;
    if (selectFirst) changePanel(null);
    autoOpen.current = selectFirst;
    setCatalog(previous => ({ filters: next, offset: start, page: previous.page, loading: true, error: "" }));
    try {
      let position = start;
      let result: ResearchPage;
      do {
        result = await api<ResearchPage>(base + researchQuery(next, position), { signal: controller.signal });
        if (controller.signal.aborted) return;
        checkResearchPage(result, novelId);
        if (position <= lastOffset(result.total)) break;
        position = lastOffset(result.total);
      } while (true);
      setCatalog({ filters: next, offset: position, page: result, loading: false, error: "" });
      if (autoOpen.current && result.items.length) void readDetail(result.items[0].id);
    } catch (error) {
      if (!controller.signal.aborted) setCatalog(previous => ({ ...previous, loading: false, error: errorText(error) }));
    }
  }, [base, novelId, changePanel, readDetail]);

  useEffect(() => {
    void list(emptyFilters, 0, true);
    return () => {
      listing.current?.abort();
      reading.current?.abort();
      operation.current?.abort();
    };
  }, [list]);

  useEffect(() => {
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = true;
    }
    function leave() {
      if (operation.current || deleting) return false;
      return !dirty || window.confirm("离开研究资料库？尚未保存的资料或引文将丢失。");
    }
    if (guard) guard.current = leave;
    if (dirty || busy) window.addEventListener("beforeunload", warn);
    return () => {
      if (guard?.current === leave) guard.current = null;
      window.removeEventListener("beforeunload", warn);
    };
  }, [guard, dirty, busy, deleting]);

  function canReplace() {
    return !locked && !operation.current && (!dirty || window.confirm("放弃尚未保存的资料或引文？"));
  }

  function startOperation(label: string) {
    autoOpen.current = false;
    const controller = new AbortController();
    operation.current = controller;
    setBusy(label);
    setIssue("");
    return controller.signal;
  }

  function endOperation(signal: AbortSignal) {
    if (signal.aborted) return;
    operation.current = null;
    setBusy("");
  }

  async function extract(file: File) {
    try {
      importFormat(file.name, file.size);
    } catch (error) {
      setIssue(errorText(error));
      return;
    }
    if (!canReplace()) return;
    const signal = startOperation("正在抽取纯文本…");
    try {
      const bytes = new Uint8Array(await file.arrayBuffer());
      if (signal.aborted) return;
      const extracted = await api<{ format: ResearchFormat; content: string }>(base + "/extract", {
        method: "POST", signal, body: JSON.stringify({ filename: file.name, data_base64: fileBase64(bytes) }),
      });
      if (signal.aborted) return;
      changePanel({ mode: "edit", item: null, draft: importedDraft(file.name, extracted) });
    } catch (error) {
      if (!signal.aborted) setIssue("抽取失败，未入库。" + errorText(error));
    } finally {
      endOperation(signal);
    }
  }

  async function verify(original: ResearchDetail, signal: AbortSignal, prefix: string) {
    try {
      const result = await api<ResearchDetail>(itemPath(base, original.id), { signal });
      if (signal.aborted) return;
      checkResearchDetail(result, novelId, original.id);
      if (result.revision < original.revision) throw new Error("服务器返回了更早的版本。");
      if (result.revision > original.revision && (panel?.mode === "edit" || composing)) {
        setLatest(result);
        setIssue("版本冲突，保留了本地草稿。核对新版后再决定如何处理。");
      } else {
        if (panel?.mode === "view" && !panel.citation) setPanel(view(result));
        if (prefix) setIssue(prefix + `已核对服务器版本 r${result.revision}。`);
        else onNotify(`已核对服务器版本 r${result.revision}。`);
      }
      void list(filters, offset, false);
    } catch (error) {
      if (!signal.aborted) setIssue(prefix + "无法核对最新版本。" + errorText(error));
    }
  }

  async function refreshItem(original: ResearchDetail) {
    if (operation.current) return;
    const signal = startOperation("正在核对版本…");
    try {
      await verify(original, signal, "");
    } finally {
      endOperation(signal);
    }
  }

  async function submit(change: Change) {
    if (operation.current || latest) return;
    const signal = startOperation("正在提交…");
    try {
      const result = await api<ResearchDetail | { deleted: boolean }>(change.path, {
        method: change.method, signal, body: change.body && JSON.stringify(change.body),
      });
      if (signal.aborted) return;
      if (change.removeItem) {
        if (!("deleted" in result) || result.deleted !== true) throw new Error("未收到删除确认。");
        changePanel(null);
      } else {
        if ("deleted" in result) throw new Error("未返回资料详情。");
        checkResearchDetail(result, novelId, item?.id);
        if (item && result.revision <= item.revision) throw new Error("未收到更新后的版本。");
        changePanel(view(result));
      }
      void list(filters, item ? offset : 0, !!change.removeItem);
      onNotify(change.message);
    } catch (error) {
      if (signal.aborted) return;
      const prefix = (dirty ? "提交未确认，草稿已保留。" : "操作未确认。") + errorText(error) + " ";
      setIssue(prefix);
      if (item) await verify(item, signal, prefix);
      else void list(filters, 0, false);
    } finally {
      endOperation(signal);
    }
  }

  function remove() {
    if (!item || !deleting) return;
    const whole = deleting === "item";
    const suffix = whole ? "" : "/citations/" + encodeURIComponent(deleting.id);
    setDeleting(null);
    void submit({
      method: "DELETE", path: itemPath(base, item.id) + suffix + "?revision=" + item.revision,
      message: whole ? "资料和所含引文已删除。" : "引文已删除。", removeItem: whole,
    });
  }

  function continueDraft() {
    if (!latest || !item) return;
    if (panel?.mode === "edit") changePanel({ mode: "edit", item: latest, draft: rebaseResearch(panel.draft, item, latest) });
    if (panel?.mode === "view") changePanel({ ...panel, item: latest });
  }

  function browse(next: ResearchFilters, start = 0) {
    if (!operation.current && !deleting) void list(next, start, panel?.mode !== "edit" && !composing);
  }

  const outside = !!selected && !catalog.loading && !catalog.error && !page?.items.some(row => row.id === selected);
  return <section className="rs-workspace" aria-label="研究资料库">
    <div className="rs-bar">
      <div className="rs-tools">
        <CreateButton size="sm" disabled={locked} onClick={() => {
          if (canReplace()) changePanel({ mode: "edit", item: null, draft: researchDraft() });
        }}>新建资料</CreateButton>
        <input type="file" hidden ref={fileInput} aria-label="选择研究文件" accept=".md,.txt,.pdf,.docx" disabled={locked}
          onChange={event => {
            const file = event.currentTarget.files?.[0];
            event.currentTarget.value = "";
            if (file) void extract(file);
          }} />
        <GlassButton size="sm" icon={<FileUp size={14} />} iconPosition="start" disabled={locked}
          onClick={() => fileInput.current?.click()}>导入文件</GlassButton>
        <small>MD、TXT、PDF、DOCX · 最大 2 MiB</small>
      </div>
      <span role="status" className="rs-muted">{busy || (dirty ? "有未保存的修改" : "仅作资料参考，不写入正式设定。")}</span>
    </div>
    <Filters catalog={catalog} browse={browse} disabled={locked} />
    <div className="rs-layout">
      <CatalogView catalog={catalog} selected={selected} browse={browse} disabled={locked} select={id => {
        if (id !== selected && canReplace()) void readDetail(id);
      }} />
      <section className="rs-card rs-detail" aria-label="资料详情" aria-busy={!!busy}>
        {outside && <small>本资料不在当前结果页，仍可继续查看或编辑。</small>}
        {issue && <div className="rs-warning rs-bar" role="alert"><span><CircleAlert size={14} /> {issue}</span>
          {item && !latest && <button type="button" className="rs-btn" disabled={locked} onClick={() => void refreshItem(item)}>核对版本</button>}
          {panel?.mode === "edit" && item && <button type="button" className="rs-btn" disabled={locked} onClick={() => {
            if (window.confirm("转为新资料草稿？将保留表单内容，但不会复制原有引文。")) changePanel({ ...panel, item: null });
          }}>转为新草稿</button>}
        </div>}
        {latest && item && <div className="rs-inset">
          <strong>原版本 r{item.revision} · 最新版本 r{latest.revision}</strong>
          <details><summary>查看服务器新版</summary><strong>{latest.title}</strong><Metadata item={latest} />
            <textarea className="rs-copy" aria-label="服务器新版正文" readOnly value={latest.content} />
            <small>已保存引文 · {latest.citations.length} 条</small>
            {composing && latest.citations.map(entry => <blockquote key={entry.id}>{entry.quote}</blockquote>)}
          </details>
          <small>{composing ? "继续时保留引文草稿和备注，位置变化后须重新选取。" : "继续时保留本地改过的字段，其他字段采用新版。正文按整个字段处理，请核对后再保存。"}</small>
          <div className="rs-tools"><button type="button" className="rs-btn" disabled={locked} onClick={continueDraft}>保留草稿，按新版继续</button>
            <button type="button" className="rs-btn" disabled={locked} onClick={() => { if (canReplace()) changePanel(view(latest)); }}>放弃草稿，载入新版</button></div>
        </div>}
        {!panel && <div className="rs-empty" role="status"><FileText size={24} />{catalog.loading ? "正在读取资料…" : "从目录选择资料，或新建笔记、导入文件。"}</div>}
        {panel?.mode === "read" && (panel.error ? <div className="rs-empty" role="alert">{panel.error}
          <button type="button" className="rs-btn" disabled={locked} onClick={() => void readDetail(panel.id)}>重新读取详情</button>
        </div> : <p role="status">正在读取正文…</p>)}
        {panel?.mode === "edit" && <Editor draft={panel.draft} item={panel.item} categories={page?.categories ?? []}
          disabled={locked} blocked={!!latest} change={draft => setPanel({ ...panel, draft })}
          cancel={() => {
            if (!canReplace()) return;
            const original = latest ?? item;
            if (original) changePanel(view(original));
            else if (page?.items[0] && !catalog.loading && !catalog.error) void readDetail(page.items[0].id);
            else changePanel(null);
          }}
          save={() => void submit({ method: item ? "PUT" : "POST", path: item ? itemPath(base, item.id) : base,
            body: researchPayload(panel.draft, item?.revision), message: item ? "资料修改已保存。" : "资料已入库。" })} />}
        {panel?.mode === "view" && <Reader key={panel.item.id} item={panel.item} base={base} citation={panel.citation}
          disabled={locked} blocked={!!latest} remove={setDeleting} browse={browse} filters={filters}
          edit={() => changePanel({ mode: "edit", item: panel.item, draft: researchDraft(panel.item) })}
          change={citation => setPanel({ ...panel, citation })}
          cancel={() => { if (canReplace()) changePanel(view(latest ?? panel.item)); }}
          save={citation => void submit({ method: "POST", path: itemPath(base, panel.item.id) + "/citations",
            body: citationPayload(panel.item, citation), message: "引文已保存。" })} />}
      </section>
    </div>
    {deleting && item && <GlassDialog alert open onOpenChange={open => { if (!open) setDeleting(null); }}>
      <GlassDialogContent className="rs-dialog">
        <GlassDialogTitle>{deleting === "item" ? "删除整份资料？" : "删除这条引文？"}</GlassDialogTitle>
        <GlassDialogDescription>《{item.title}》 · r{item.revision}<br />
          {deleting === "item" ? `将同时删除全部 ${item.citations.length} 条引文，无法撤销。`
            : "将删除摘录及关联，不会删除原文或关联对象。"}
        </GlassDialogDescription>
        <GlassDialogFooter><GlassDialogClose>取消</GlassDialogClose>
          <GlassDialogClose variant="destructive" onClick={remove}>确认删除</GlassDialogClose></GlassDialogFooter>
      </GlassDialogContent>
    </GlassDialog>}
  </section>;
}

type Browse = (filters: ResearchFilters, offset?: number) => void;

function Filters({ catalog, browse, disabled }: { catalog: Catalog; browse: Browse; disabled: boolean }) {
  const { page, filters } = catalog;
  const [query, setQuery] = useState(filters.q);
  const tooLong = pointCount(query) > 120;
  function apply(patch: Partial<ResearchFilters>) {
    if (!tooLong) browse({ ...filters, q: query.trim(), ...patch });
  }
  function facet(name: "category" | "tag", label: string, values: string[]) {
    const active = filters[name];
    return <GlassSelect density="compact" className="novel-glass-select" label={<span className="sr-only">按{label}筛选</span>}
      value={active ? "value:" + active : "all"} disabled={disabled || tooLong}
      options={[{ value: "all", label: "全部" + label }, ...Array.from(new Set([...values, active])).filter(Boolean)
        .map(value => ({ value: "value:" + value, label: optionLabel(value) }))]}
      onValueChange={value => apply({ [name]: value?.startsWith("value:") ? value.slice(6) : "" })} />;
  }
  return <form className="rs-filters" role="search" aria-label="检索研究资料" onSubmit={event => { event.preventDefault(); apply({}); }}>
    <div className="rs-search"><Search size={14} />
      <input type="search" aria-label="搜索资料" value={query} disabled={disabled} aria-invalid={tooLong}
        placeholder="按标题、来源或正文搜索" onChange={event => setQuery(event.target.value)} />
      <button className="rs-btn" type="submit" disabled={disabled || tooLong}>搜索</button>
    </div>
    {facet("category", "分类", page?.categories ?? [])}
    {facet("tag", "标签", page?.tags ?? [])}
    <GlassSelect density="compact" className="novel-glass-select" label={<span className="sr-only">按状态筛选</span>}
      value={filters.status || "all"} disabled={disabled || tooLong} options={[{ value: "all", label: "全部状态" }, ...statuses]}
      onValueChange={status => apply({ status: status === "external" || status === "pending" ? status : "" })} />
    <button type="button" className="rs-btn" disabled={disabled} onClick={() => { setQuery(""); browse(emptyFilters); }}>重置</button>
    {tooLong && <span role="alert" className="rs-danger rs-wide">搜索词不能超过 120 个字符。</span>}
  </form>;
}

function CatalogView({ catalog, browse, select, selected, disabled }: {
  catalog: Catalog; browse: Browse; select: (id: string) => void; selected?: string; disabled: boolean;
}) {
  const { page, filters, offset, loading, error } = catalog;
  const current = !loading && !error && page;
  const options = useMemo(() => page?.items.map(row => ({
    value: row.id, "aria-label": row.title + " · " + statusLabels[row.status] + ` · ${row.citation_count} 条引文`,
    label: <span className="rs-row">
      <span className="rs-row-title"><strong title={row.title}>{row.title}</strong><small>{formatLabels[row.format]}</small></span>
      <span className="rs-excerpt">{row.excerpt || row.source || "暂无摘要"}</span>
      <span className="rs-row-meta"><span>{row.category}</span><span data-state={row.status}>{statusLabels[row.status]}</span>
        <span><QuoteIcon size={11} /> {row.citation_count}</span></span>
    </span>,
  })) ?? [], [page]);
  return <aside className="rs-catalog" aria-label="资料目录" aria-busy={loading}>
    <div className="rs-bar"><span role="status">{current ? `${engines[current.engine]} · ${formatNumber(current.total)} 份` : loading ? "正在检索…" : "资料目录"}</span>
      <button type="button" className="rs-btn" disabled={disabled || loading} onClick={() => browse(filters, offset)}>
        <RefreshCw size={12} />{error ? "重试" : "刷新"}</button></div>
    {error && <p className="rs-warning" role="alert">{error}</p>}
    {current && (current.items.length ? <div inert={disabled}>
      <GlassTabs<string> className="workbench-glass-tabs rs-list" highlightClassName="workbench-glass-highlight" aria-label="研究资料列表"
        size="sm" orientation="vertical" options={options} value={selected && current.items.some(row => row.id === selected) ? selected : null}
        onValueChange={select} />
    </div> : <p className="rs-empty" role="status">{Object.values(filters).some(Boolean) ? "没有匹配的资料，请调整筛选条件。" : "本书还没有研究资料。"}</p>)}
    {current && current.total > researchPageSize && <div className="rs-bar rs-pager">
      <button className="rs-btn" type="button" disabled={!offset || disabled} onClick={() => browse(filters, offset - researchPageSize)}><ChevronLeft size={13} />上一页</button>
      <small>第 {1 + offset / researchPageSize} / {Math.ceil(current.total / researchPageSize)} 页</small>
      <button className="rs-btn" type="button" disabled={offset >= lastOffset(current.total) || disabled} onClick={() => browse(filters, offset + researchPageSize)}>下一页<ChevronRight size={13} /></button>
    </div>}
  </aside>;
}

function Editor({ draft, item, categories, disabled, blocked, change, save, cancel }: {
  draft: ResearchDraft; item: ResearchDetail | null; categories: string[]; disabled: boolean; blocked: boolean;
  change: (draft: ResearchDraft) => void; save: () => void; cancel: () => void;
}) {
  const categoryId = useId();
  const imported = !item && draft.format !== "note";
  const changed = researchChanged(draft, item ?? undefined);
  const tags = draftTags(draft);
  const tagIssue = tagsProblem(tags);
  const issue = draftProblem(draft);
  const length = useMemo(() => pointCount(draft.content), [draft.content]);
  const patch = (values: Partial<ResearchDraft>) => change({ ...draft, ...values });
  const addTags = () => { if (!tagIssue) patch({ tags, tagInput: "" }); };
  return <div className="rs-stack" inert={disabled}>
    <div className="rs-bar"><h3>{item ? "编辑资料" : imported ? "导入预览" : "新建资料"}</h3>
      <small>{formatLabels[draft.format]} · {item ? `r${item.revision}` : "尚未入库"}</small></div>
    {imported && <p className="rs-note">仅抽取纯文本。请核对来源和正文，编辑后点击「确认入库」才会保存。</p>}
    <div className="rs-fields">
      <label className="rs-wide"><span className="rs-bar">标题 · 必填<small>{pointCount(draft.title)} / 160</small></span>
        <input value={draft.title} aria-label="资料标题" required aria-invalid={pointCount(draft.title) > 160} placeholder="资料标题"
          onChange={event => patch({ title: event.target.value })} /></label>
      <label className="rs-wide"><span className="rs-bar">来源<small>{pointCount(draft.source)} / 500</small></span>
        <input value={draft.source} aria-label="资料来源" aria-invalid={pointCount(draft.source) > 500} placeholder="作者、出版信息、文件名或网址（仅作文本记录）"
          onChange={event => patch({ source: event.target.value })} /></label>
      <label>分类 · 必填<input value={draft.category} aria-label="资料分类" list={categoryId} required aria-invalid={pointCount(draft.category) > 60}
        placeholder="输入或选择分类" onChange={event => patch({ category: event.target.value })} />
        <datalist id={categoryId}>{categories.map(name => <option key={name} value={name} />)}</datalist></label>
      <div className="rs-stack rs-field"><span>资料状态</span>
        <GlassTabs<ResearchStatus> size="sm" aria-label="资料状态" className="workbench-glass-tabs rs-status" highlightClassName="workbench-glass-highlight"
          options={[{ value: "external", label: statusLabels.external }, { value: "pending", label: statusLabels.pending }]}
          value={draft.status} onValueChange={status => patch({ status })} /></div>
      <div className="rs-stack rs-field rs-wide">
        <span className="rs-bar">标签<small>{tags.length} / 16 · 每个不超过 40 字符</small></span>
        {draft.tags.length > 0 && <div className="rs-tools">{draft.tags.map(tag =>
          <button type="button" className="rs-chip" key={tag} aria-label={"移除标签 " + tag}
            onClick={() => patch({ tags: draft.tags.filter(value => value !== tag) })}>{tag}<X size={12} /></button>)}</div>}
        <div className="rs-tools"><input className="rs-grow" aria-label="添加标签" value={draft.tagInput} aria-invalid={!!tagIssue}
          placeholder="逗号分隔，回车添加；保存时自动收录" onChange={event => patch({ tagInput: event.target.value })}
          onKeyDown={event => { if (event.key === "Enter" && !event.nativeEvent.isComposing) { event.preventDefault(); addTags(); } }} />
          <button type="button" className="rs-btn" disabled={!draft.tagInput.trim() || !!tagIssue} onClick={addTags}>添加</button></div>
        {tagIssue && <span className="rs-danger" role="alert">{tagIssue}</span>}
      </div>
      <label className="rs-wide"><span className="rs-bar">正文 · 必填<small>{formatNumber(length)} / 200,000 字符</small></span>
        <textarea className="rs-copy" aria-label="资料正文" value={draft.content.replace(/\r\n?/g, "\n")} required aria-invalid={length > 200000}
          placeholder="记录参考内容，保留换行与首尾空白" spellCheck={false}
          onChange={event => patch({ content: editResearchText(draft.content, event.target.value) })} /></label>
    </div>
    {!!item?.citations.length && draft.content !== item.content && <p className="rs-warning">原文位置变化的引文将标为待复核，保留原摘录。</p>}
    <div className="rs-bar"><small role="status">{changed && issue && issue !== tagIssue ? issue : "研究资料不会成为正式设定。"}</small>
      <div className="rs-tools"><button className="rs-btn" type="button" onClick={cancel}>取消</button>
        <GlassButton size="sm" className="glass-primary" material="tinted" icon={<Save size={14} />} iconPosition="start"
          disabled={disabled || blocked || !changed || !!issue} onClick={save}>{item ? "保存修改" : imported ? "确认入库" : "保存资料"}</GlassButton></div>
    </div>
  </div>;
}

function Metadata({ item, filter }: { item: ResearchDetail; filter?: (filters: Partial<ResearchFilters>) => void }) {
  return <div className="rs-stack rs-metadata">
    <div className="rs-tools"><span className="rs-badge" data-state={item.status}>{statusLabels[item.status]}</span>
      <small>{formatLabels[item.format]} · r{item.revision} · {formatNumber(pointCount(item.content))} 字符</small>
      <small>更新于 <time dateTime={item.updated_at}>{showTime(item.updated_at)}</time></small></div>
    <p className="rs-source">来源：{item.source || "未填写"}</p>
    <div className="rs-tools">{filter ? <button className="rs-chip" type="button" aria-label={"筛选分类 " + item.category}
      onClick={() => filter({ category: item.category })}>{item.category}</button> : <span>{item.category}</span>}
      {item.tags.map(tag => filter ? <button className="rs-chip" type="button" key={tag} aria-label={"筛选标签 " + tag}
        onClick={() => filter({ tag })}>#{tag}</button> : <span key={tag}>#{tag}</span>)}</div>
  </div>;
}

function Reader({ item, base, citation, disabled, blocked, remove, edit, change, save, cancel, browse, filters }: {
  item: ResearchDetail; base: string; citation: CitationDraft | null; disabled: boolean; blocked: boolean;
  remove: (value: Citation | "item") => void; edit: () => void; change: (draft: CitationDraft) => void;
  save: (draft: CitationDraft) => void; cancel: () => void; browse: Browse; filters: ResearchFilters;
}) {
  const field = useRef<HTMLTextAreaElement>(null);
  const [message, setMessage] = useState("");
  function capture() {
    const input = field.current;
    if (!input) return;
    try {
      const selection = quoteFromSelection(item.content, input.selectionStart, input.selectionEnd);
      change({ ...selection, note: citation?.note ?? "", target: citation?.target ?? null });
      setMessage("");
    } catch (error) {
      setMessage(errorText(error));
      input.focus();
    }
  }
  function locate(entry: Citation) {
    const selection = quoteLocation(item.content, entry);
    const input = field.current;
    if (!input) return;
    if (!selection) {
      setMessage("该引文与当前原文位置不符，已保留历史摘录。");
      input.scrollIntoView({ block: "start" });
      return;
    }
    setMessage("");
    const mirror = input.cloneNode(false) as HTMLTextAreaElement;
    mirror.value = input.value.slice(0, selection.from) + "\u200b";
    Object.assign(mirror.style, { position: "absolute", visibility: "hidden", width: input.offsetWidth + "px", minHeight: "0", height: "0" });
    input.after(mirror);
    const top = mirror.scrollHeight;
    mirror.remove();
    input.focus();
    input.setSelectionRange(selection.from, selection.to);
    input.scrollTop = top - input.clientHeight / 3;
    input.scrollIntoView({ block: "nearest" });
  }
  return <div className="rs-stack" inert={disabled}>
    <div className="rs-bar">
      <h3 className="rs-grow">{item.title}</h3>
      <div className="rs-tools"><button type="button" className="rs-btn" disabled={!!citation} onClick={edit}><Pencil size={13} />编辑</button>
        <button type="button" className="rs-btn rs-danger" disabled={!!citation} onClick={() => remove("item")}><Trash2 size={13} />删除资料</button></div>
    </div>
    <Metadata item={item} filter={patch => browse({ ...filters, ...patch })} />
    <textarea className="rs-copy" readOnly ref={field} spellCheck={false} value={item.content.replace(/\r\n?/g, "\n")} aria-label="资料原文" />
    <div className="rs-bar"><small>选中原文后摘录，单条最多 2,000 字符。</small>
      <GlassButton size="sm" icon={<QuoteIcon size={13} />} iconPosition="start" disabled={blocked || disabled} onClick={capture}>
        {citation ? "重选引文" : "摘录选区"}</GlassButton></div>
    {message && <p className="rs-warning" role="alert">{message}</p>}
    {citation && <CitationEditor key={item.revision} item={item} draft={citation} base={base} change={change}
      blocked={blocked || disabled} cancel={cancel} save={() => save(citation)} />}
    <div className="rs-bar rs-rule"><h4>引文 · {item.citations.length}</h4><small>位置按 Unicode 码点，从 0 开始，不含结束位。</small></div>
    {item.citations.length ? <ul className="rs-quotes" aria-label="已保存的引文">
      {item.citations.map(entry => <li className="rs-inset" key={entry.id}>
        <div className="rs-bar"><div className="rs-tools">
          {entry.stale && <span className="rs-badge" data-state="pending">待复核 · 历史摘录</span>}
          <small>原文 r{entry.source_revision} · [{entry.start}, {entry.end}) · {showTime(entry.created_at)}</small>
        </div>
          <div className="rs-tools"><button type="button" className="rs-btn" onClick={() => locate(entry)}><MapPin size={12} />定位原文</button>
            <button type="button" className="rs-btn rs-danger" disabled={!!citation} onClick={() => remove(entry)}>删除引文</button></div>
        </div>
        <blockquote tabIndex={entry.quote.length > 160 ? 0 : undefined}>{entry.quote}</blockquote>
        {entry.note && <p className="rs-source">备注：{entry.note}</p>}
        <small>{entry.target_type ? (targetLabels[entry.target_type as keyof typeof targetLabels] || "关联对象") + " · " +
          (entry.target_title === null ? "对象已不可用" : entry.target_title || "未命名对象") : "独立摘录"}</small>
        {entry.stale && <small>原文位置有变或关联对象已删除，请重新核对。</small>}
      </li>)}
    </ul> : <small>暂无引文，可独立摘录或关联本书的章节、实体和剧情节点。</small>}
  </div>;
}

function targetKey(target: ResearchTarget) {
  return target.target_type + ":" + target.target_id;
}

function targetName(target: ResearchTarget) {
  const type = targetLabels[target.target_type];
  return [type, target.kind !== type && target.kind, target.title || "未命名对象"].filter(Boolean).join(" · ");
}

function CitationEditor({ item, draft, base, change, blocked, save, cancel }: {
  item: ResearchDetail; draft: CitationDraft; base: string; change: (draft: CitationDraft) => void;
  blocked: boolean; save: () => void; cancel: () => void;
}) {
  const [targets, setTargets] = useState<ResearchTarget[] | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [query, setQuery] = useState("");
  const [limit, setLimit] = useState(80);
  const { start, end, quote, target, note } = draft;
  const matches = useMemo(() => !!quoteLocation(item.content, { start, end, quote }), [item.content, start, end, quote]);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setTargets(null);
    setError("");
    void api<{ items: ResearchTarget[] }>(base + "/targets", { signal }).then(result => {
      if (signal.aborted) return;
      checkResearchTargets(result.items);
      setTargets(result.items);
    }).catch(reason => { if (!signal.aborted) setError(errorText(reason)); });
    return () => controller.abort();
  }, [base, attempt]);

  const selected = target ? targetKey(target) : "none";
  const present = targets?.find(candidate => targetKey(candidate) === selected);
  const term = query.trim().toLowerCase();
  const found = (targets ?? []).filter(candidate => !term || targetName(candidate).toLowerCase().includes(term));
  const visible = found.slice(0, limit);
  if (target && !visible.some(candidate => targetKey(candidate) === selected)) visible.unshift(present ?? target);
  const noteIssue = citationNoteProblem(note);
  return <section className="rs-inset" aria-label="引文草稿">
    <div className="rs-bar"><h4>新引文</h4><small>原文 r{item.revision} · [{start}, {end}) · {end - start} 字符</small></div>
    <blockquote tabIndex={quote.length > 160 ? 0 : undefined}>{quote}</blockquote>
    {!matches && <p className="rs-warning" role="alert">原文位置已变。请在新版正文中重新选中内容，再点「重选引文」。</p>}
    <label><span className="rs-bar">备注<small>{pointCount(note)} / 500</small></span>
      <textarea rows={2} aria-label="引文备注" aria-invalid={!!noteIssue} value={note} onChange={event => change({ ...draft, note: event.target.value })} /></label>
    {noteIssue && <span className="rs-danger" role="alert">{noteIssue}</span>}
    <div className="rs-bar"><h4><Link2 size={13} />关联本书对象 · 可选</h4>
      <button className="rs-btn" type="button" onClick={() => setAttempt(previous => previous + 1)} disabled={!targets && !error}>
        <RefreshCw size={12} />{error ? "重试加载" : "刷新对象"}</button></div>
    <div className="rs-targets">
      <input type="search" aria-label="筛选关联对象" placeholder="筛选名称或类型" value={query}
        onChange={event => { setQuery(event.target.value); setLimit(80); }} />
      <GlassSelect density="compact" className="novel-glass-select" label={<span className="sr-only">选择关联对象</span>}
        value={selected} options={[{ value: "none", label: "独立摘录（不关联）" }, ...visible.map(candidate => ({
          value: targetKey(candidate), label: optionLabel(targetName(candidate)),
        }))]} onValueChange={value => change({ ...draft, target: targets?.find(candidate => targetKey(candidate) === value) ?? null })} />
    </div>
    {error ? <p className="rs-warning" role="alert">关联对象加载失败，仍可保存独立摘录。{error}</p> :
      <small role="status">{!targets ? "正在读取关联对象…" : !found.length ? "没有匹配的对象，可保存独立摘录。" :
        found.length > limit ? `匹配 ${found.length} 项，显示前 ${limit} 项。可输入更多关键词。` : `匹配 ${found.length} 项。`}</small>}
    {found.length > limit && <button type="button" className="rs-btn" onClick={() => setLimit(previous => previous + 80)}>显示更多对象</button>}
    {target && <p className={targets && !present ? "rs-warning" : "rs-muted"}>已选：{targetName(present ?? target)}{targets && !present ? "（对象不可用，请重新选择）" : ""}</p>}
    <div className="rs-tools rs-end"><button className="rs-btn" type="button" onClick={cancel}>取消摘录</button>
      <GlassButton size="sm" material="tinted" className="glass-primary" icon={<Save size={13} />} iconPosition="start"
        disabled={blocked || !matches || !!noteIssue || (!!target && !present)} onClick={save}>保存引文</GlassButton></div>
  </section>;
}
