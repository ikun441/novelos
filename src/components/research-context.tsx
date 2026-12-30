"use client";

import { useEffect, useState, type Dispatch, type SetStateAction } from "react";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { api } from "@/lib/api";
import {
  checkResearchPage, emptyFilters, lastOffset, researchBase, researchPageSize, researchQuery, statusLabels,
  type ResearchPage, type ResearchStatus,
} from "@/lib/research";
import {
  checkResearchRevisions, onlyResearch, researchLimit, toggleResearchChoice, type ResearchChoice, type RunContextDraft,
} from "@/lib/research-context";
import "./research-context.css";

type Props = {
  novelId: string;
  recipients: string[];
  draft: RunContextDraft;
  setDraft: Dispatch<SetStateAction<RunContextDraft>>;
  issue?: string;
};
type Search = { query: string; status: ResearchStatus | ""; offset: number };
type Listing = { novelId: string; search: Search; page?: ResearchPage; error?: string };
const statuses = Object.entries(statusLabels).map(([value, label]) => ({ value, label }));

export function ResearchContext({ novelId, recipients, draft, setDraft, issue }: Props) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState<Search>({ query: "", status: "", offset: 0 });
  const [listing, setListing] = useState<Listing>();
  const current = listing?.novelId === novelId && listing.search === search ? listing : undefined;
  const page = current?.page;
  const choices = draft.researchChoices.filter(choice => choice.novel_id === novelId);
  const atLimit = choices.length >= researchLimit;
  const canBrowse = open && !!novelId && (recipients.length > 0 || choices.length > 0);
  const onlySelected = draft.mode === "selected" && !draft.chapter_ids.length && !draft.entity_ids.length &&
    !draft.decision_ids.length && !draft.plot_line_ids.length && !draft.time_range && !draft.world_map && !draft.chapter_versions?.length;

  useEffect(() => {
    if (!canBrowse) return;
    const controller = new AbortController();
    const { signal } = controller;
    const timer = window.setTimeout(async () => {
      try {
        const filters = { ...emptyFilters, q: search.query, status: search.status };
        const path = researchBase(novelId) + researchQuery(filters, search.offset);
        const result = await api<ResearchPage>(path, { signal });
        if (signal.aborted) return;
        checkResearchPage(result, novelId);
        const last = lastOffset(result.total);
        if (search.offset > last) {
          setSearch(previous => previous === search ? { ...search, offset: last } : previous);
          return;
        }
        setListing({ novelId, search, page: result });
        const unfiltered = !search.offset && !search.status && !search.query.trim();
        setDraft(previous => checkResearchRevisions(previous, result, unfiltered));
      } catch (error) {
        if (!signal.aborted) setListing({ novelId, search, error: error instanceof Error ? error.message : "研究资料暂不可用。" });
      }
    }, 180);
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [canBrowse, novelId, search, setDraft]);

  function refresh() {
    setSearch(previous => ({ ...previous }));
    if (choices.length) setDraft(previous => ({ ...previous }));
  }

  function choose(item?: ResearchChoice) {
    if (issue && (!item || choices.some(choice => choice.id === item.id && !choice.stale))) {
      setSearch(previous => ({ ...previous }));
    }
    setDraft(previous => ({
      ...previous, researchChoices: item ? toggleResearchChoice(novelId, previous.researchChoices, item, recipients) : [],
    }));
  }

  return <details className="agent-decision-context research-context" onToggle={event => {
    setOpen(event.currentTarget.open);
    if (event.currentTarget.open) refresh();
  }}>
    <summary>研究资料 · {choices.length} / {researchLimit} 份已选
      {choices.length > 0 && <span>{issue ? " · 需核对" : " · 正文将发送给：" + recipients.join("、")}</span>}
    </summary>
    <p className="agent-context-hint">外部参考和待确认资料仅供本轮只读使用，不作为正式设定。即使选择整本作品，也须逐份勾选。</p>
    <p className="agent-context-hint">将发送标题、分类、来源、状态、修订和正文，不含引文关联或附件。</p>
    {!recipients.length ? <p className="agent-context-hint">请为参与角色选择有可用模型且获准读取「研究资料正文」的档案。</p> :
      (!choices.length || issue) && <p className="agent-context-hint">获准接收正文的档案：{recipients.join("、")}</p>}
    {choices.length > 0 && <div className="research-context-selected">
      <div className="agent-context-list-heading">
        <strong aria-live="polite">{atLimit ? "已达上限，移除后可换选" : "已选资料 · 修订锁定"}</strong>
        <button type="button" className="planning-secondary" onClick={() => choose()}>清空研究资料</button>
      </div>
      <ul aria-label="本轮已选研究资料">{choices.map(choice => <li key={choice.id}>
        <span>{choice.title}</span>
        <small>{statusLabels[choice.status]} · r{choice.revision}{choice.stale && <strong className="agent-context-error"> · 已过期</strong>}</small>
        <button type="button" className="planning-secondary" aria-label={"移除研究资料「" + choice.title + "」"} onClick={() => choose(choice)}>移除</button>
      </li>)}</ul>
      {issue && <p className="agent-context-error" role="alert">{issue}</p>}
      <div className="research-context-scope">
        {onlySelected ? <span>手动选择 · 不带章节。作品资料仍按权限提供。</span> : <>
          <span>仅选研究资料将清除现稿、历史版本和其他手选资料。作品资料权限及另附图片不变。</span>
          <button type="button" className="planning-secondary" onClick={() => setDraft(onlyResearch)}>仅选研究资料</button>
        </>}
      </div>
    </div>}
    {canBrowse && <>
      <div className="research-context-filters">
        <input type="search" className="agent-context-search" aria-label="检索本书研究资料" placeholder="搜索标题、来源或正文"
          value={search.query} maxLength={120} onChange={event => setSearch({ ...search, query: event.target.value, offset: 0 })} />
        <GlassSelect density="compact" className="novel-glass-select" label={<span className="sr-only">按研究资料状态筛选</span>}
          value={search.status || "all"} options={[{ value: "all", label: "全部状态" }, ...statuses]}
          onValueChange={status => setSearch({ ...search, status: status === "external" || status === "pending" ? status : "", offset: 0 })} />
        <button type="button" className="planning-secondary" onClick={refresh}>刷新列表</button>
      </div>
      <div className="agent-context-checklist agent-context-entities" role="group" aria-label="选择研究资料" aria-busy={!current}>
        {current?.error ? <p className="agent-context-error" role="alert">{current.error}</p> : !page ?
          <p className="agent-context-hint" role="status">正在检索研究资料…</p> : !page.items.length ?
            <p className="agent-context-hint">{search.query || search.status ? "没有匹配的资料。" : "本书暂无研究资料。"}</p> :
            page.items.map(item => {
              const selected = choices.find(choice => choice.id === item.id);
              return <label key={item.id} title={[item.title, item.category, item.source].filter(Boolean).join(" · ")}>
                <input type="checkbox" checked={!!selected} disabled={!selected && (atLimit || !recipients.length)} onChange={() => choose(item)} />
                <span>{item.title}<small>{item.category}{item.source && " · " + item.source}</small></span>
                <small>{statusLabels[item.status]} · r{item.revision}{selected?.stale && <strong className="agent-context-error"> · 请先取消</strong>}</small>
              </label>;
            })}
      </div>
      {page && page.total > researchPageSize && <nav className="proposal-pager" aria-label="研究资料选择分页">
        <button type="button" className="planning-secondary" disabled={!search.offset}
          onClick={() => setSearch({ ...search, offset: search.offset - researchPageSize })}>上一页</button>
        <span aria-live="polite">{search.offset / researchPageSize + 1} / {Math.ceil(page.total / researchPageSize)} · 共 {page.total} 份</span>
        <button type="button" className="planning-secondary" disabled={search.offset >= lastOffset(page.total)}
          onClick={() => setSearch({ ...search, offset: search.offset + researchPageSize })}>下一页</button>
      </nav>}
    </>}
  </details>;
}
