"use client";

import { Fragment, useCallback, useEffect, useId, useRef, useState } from "react";
import { BookOpen, Boxes, ChevronLeft, ChevronRight, FileText, History, LockKeyhole, Route, Search, Waypoints } from "lucide-react";
import { GlassButton } from "@/components/liquid-glass/glass-button";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { GlassTabs } from "@/components/liquid-glass/glass-tabs";
import { api, formatNumber } from "@/lib/api";
import {
  categoryLabels, checkKnowledgePage, engineLabel, initialSearch, isKnowledgeSource, knowledgeKey, knowledgePageSize, knowledgePath,
  lastOffset, modeLabels, queryLength, queryLimit, queryProblem, resolveSearch, shortExcerpt, sourceFilterLabels, sourceLabels, statusLabel,
  type KnowledgeCategory, type KnowledgeItem, type KnowledgeMode, type KnowledgePage, type KnowledgeRequest,
} from "@/lib/knowledge-search";
import "./knowledge-search.css";

type Props = { novelId: string; onNotify: (message: string) => void };
type Results = {
  request: KnowledgeRequest; page: KnowledgePage | null; semantic: boolean | null; error: string; notice: string;
};
const categories = Object.entries(categoryLabels).map(([value, label]) => ({ value: value as KnowledgeCategory, label }));
const modes = Object.entries(modeLabels).map(([value, label]) => ({ value: value as KnowledgeMode, label }));
const sources = Object.entries(sourceFilterLabels).map(([value, label]) => ({ value, label }));
const sourceIcons = { entity: Boxes, research: BookOpen, decision: History, chapter: FileText, plot_node: Waypoints, plot_line: Route };

export function KnowledgeSearch(props: Props) {
  if (!props.novelId.trim()) return <p role="status" className="planning-footnote">请先关联书籍，再检索知识与研究资料。</p>;
  return <BookKnowledge key={props.novelId} {...props} />;
}

function BookKnowledge({ novelId, onNotify }: Props) {
  const [text, setText] = useState("");
  const [mode, setMode] = useState<KnowledgeMode>("literal");
  const [results, setResults] = useState<Results>({ request: initialSearch, page: null, semantic: null, error: "", notice: "" });
  const pending = useRef<AbortController | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const summary = useRef<HTMLDivElement>(null);
  const helpId = useId();
  const { request, page, semantic, error, notice } = results;
  const loading = !page && !error;
  const problem = queryProblem(text);
  const keyword = text.trim();
  const effectiveMode = semantic && keyword ? mode : "literal";
  const unchanged = keyword === request.q && effectiveMode === request.mode;
  const canPage = !problem && unchanged;
  const filtered = request.category !== "all" || request.source !== "all";
  const pages = page ? Math.ceil(page.total / knowledgePageSize) : 0;

  const load = useCallback(async (next: KnowledgeRequest, notify?: Props["onNotify"]) => {
    pending.current?.abort();
    const controller = new AbortController();
    pending.current = controller;
    setResults(previous => ({ ...previous, request: next, page: null, error: "", notice: "" }));
    let cursor = next;
    let message = "";
    try {
      while (!controller.signal.aborted) {
        const result = await api<KnowledgePage>(knowledgePath(novelId, cursor), { signal: controller.signal });
        if (controller.signal.aborted) return;
        checkKnowledgePage(result, novelId, cursor);
        const resolved = resolveSearch(cursor, result);
        cursor = resolved.request;
        message ||= resolved.notice;
        if (!result.semantic_available || resolved.notice) setMode("literal");
        setResults({ request: cursor, semantic: result.semantic_available, page: resolved.reload ? null : result, error: "", notice: message });
        if (!resolved.reload) break;
      }
    } catch (error) {
      if (!controller.signal.aborted) setResults(previous => ({ ...previous, error: error instanceof Error && error.message || "暂时无法检索，请稍后重试。" }));
      return;
    }
    if (message && !controller.signal.aborted) notify?.(message);
  }, [novelId]);

  useEffect(() => {
    void load(initialSearch);
    return () => pending.current?.abort();
  }, [load]);

  function search(filters: Partial<Pick<KnowledgeRequest, "category" | "source" | "mode">> = {}) {
    if (problem) return;
    const { category = request.category, source = request.source, mode: selected = mode } = filters;
    void load({ q: keyword, category, source, mode: semantic && keyword ? selected : "literal", offset: 0 }, onNotify);
  }

  function reset() {
    setText("");
    setMode("literal");
    input.current?.focus();
    void load(initialSearch, onNotify);
  }

  function turnPage(offset: number) {
    if (!page || !canPage || offset < 0 || offset > lastOffset(page.total)) return;
    summary.current?.focus({ preventScroll: true });
    void load({ ...request, offset }, onNotify);
  }

  return <section className="ks-workspace" aria-label="本书知识检索">
    <form role="search" aria-label="本书跨库检索" className="ks-form" onSubmit={event => { event.preventDefault(); search(); }}>
      <div className="ks-line ks-query">
        <div className="ks-input">
          <Search size={15} aria-hidden />
          <input ref={input} type="search" value={text} aria-label="检索词"
            placeholder={request.source === "all" ? "检索知识、资料、决策、章节和剧情" : "检索" + sourceLabels[request.source]}
            autoComplete="off" spellCheck={false} aria-invalid={!!problem} aria-describedby={helpId} onChange={event => setText(event.target.value)} />
          <small aria-hidden>{formatNumber(queryLength(text))} / {queryLimit}</small>
        </div>
        <GlassSelect className="novel-glass-select ks-source-filter" density="compact" label={<span className="sr-only">按来源筛选</span>}
          options={sources} value={request.source} disabled={!!problem} onValueChange={value => {
            if (isKnowledgeSource(value) && value !== request.source) search({ source: value });
          }} />
        <GlassButton size="sm" type="submit" material="tinted" className="glass-primary" disabled={!!problem || (loading && unchanged)}>检索</GlassButton>
        <button type="button" className="ks-btn" onClick={reset} disabled={!text && !filtered && !request.q && !request.offset && mode === "literal" && !error}>重置</button>
      </div>
      <div id={helpId} className={problem ? "ks-error" : "sr-only"} role={problem ? "alert" : undefined}>
        {problem || "最多 120 个字符。按回车检索，留空可按来源和类别浏览。"}
      </div>
      <div className="ks-bar ks-filters" inert={!!problem}>
        <GlassTabs<KnowledgeCategory> aria-label="知识类别" options={categories} value={request.category} size="sm"
          className="workbench-glass-tabs ks-tabs" highlightClassName="workbench-glass-highlight" onValueChange={category => search({ category })} />
        {semantic ? <GlassTabs<KnowledgeMode> aria-label="检索模式" options={modes} value={mode} size="sm"
          className="workbench-glass-tabs ks-tabs" highlightClassName="workbench-glass-highlight" onValueChange={next => {
            setMode(next);
            if (keyword || request.q) search({ mode: next });
          }} /> : <small>{semantic === false ? "语义检索不可用，当前仅支持字面检索。" : "字面检索"}</small>}
      </div>
    </form>
    <div className="ks-line ks-note"><LockKeyhole size={13} aria-hidden />只读检索，不向模型发送数据。章节和剧情仅检索当前版本，不含分支、历史版本或废弃内容。</div>
    {notice && <p className="ks-notice" role="status">{notice}</p>}
    <section className="ks-panel" aria-label="检索结果" aria-busy={loading}>
      <div className="ks-bar ks-summary">
        <div ref={summary} tabIndex={-1} className="ks-line" role="status" aria-atomic="true">
          <strong>{page ? <>共 {formatNumber(page.total)} 条{pages > 1 && ` · 第 ${request.offset / knowledgePageSize + 1} / ${formatNumber(pages)} 页`}</>
            : loading ? "正在检索…" : "检索失败"}</strong>
          <span>{request.q ? <>“<bdi>{request.q}</bdi>”</> : "浏览"} · {sourceFilterLabels[request.source]} · {categoryLabels[request.category]}</span>
          <span>{!request.q && mode !== "literal" ? `输入检索词后使用${modeLabels[mode]}` : modeLabels[request.mode]}
            {page && <> · 引擎：<bdi>{engineLabel(page.engine)}</bdi></>}</span>
        </div>
        {page && pages > 1 && <nav aria-label="检索分页" className="ks-line">
          <button type="button" className="ks-btn" disabled={!canPage || !request.offset} onClick={() => turnPage(request.offset - knowledgePageSize)}>
            <ChevronLeft size={13} aria-hidden />上一页</button>
          <button type="button" className="ks-btn" disabled={!canPage || request.offset >= lastOffset(page.total)} onClick={() => turnPage(request.offset + knowledgePageSize)}>
            下一页<ChevronRight size={13} aria-hidden /></button>
        </nav>}
      </div>
      {error ? <div className="ks-empty" role="alert">
        <span className="ks-error">{error}</span>
        <div className="ks-line"><button type="button" className="ks-btn" onClick={() => void load(request, onNotify)}>重试</button>
          {request.mode !== "literal" && <button type="button" className="ks-btn" onClick={() => {
            setMode("literal");
            void load({ ...request, mode: "literal", offset: 0 }, onNotify);
          }}>改用字面检索</button>}
        </div>
      </div> : page && (page.items.length ? <>
        <ol className="ks-list" aria-label="本页匹配条目" tabIndex={0} start={request.offset + 1}>
          {page.items.map(item => <ResultRow key={knowledgeKey(item)} item={item} query={page.query} />)}
        </ol>
        {page.items.some(item => item.score !== null) && <small className="ks-score-note">匹配分只表示检索相关性，不代表资料可信度。</small>}
      </> : <p className="ks-empty">{request.q || filtered ? "未找到匹配条目，请调整检索词、来源或类别。" : "本书暂无可检索的条目。"}</p>)}
    </section>
  </section>;
}

function Highlight({ text, query }: { text: string; query: string }) {
  if (!query || !text.includes(query)) return text;
  return text.split(query).map((part, index) => <Fragment key={index}>{index > 0 && <mark>{query}</mark>}{part}</Fragment>);
}

function ResultRow({ item, query }: { item: KnowledgeItem; query: string }) {
  const Icon = sourceIcons[item.type];
  const excerpt = shortExcerpt(item.excerpt, query);
  return <li className="ks-hit">
    <div className="ks-copy">
      <div className="ks-line">
        <span className="ks-badge" data-category={item.category}>{categoryLabels[item.category]}</span>
        <h3><bdi><Highlight text={item.title || "未命名条目"} query={query} /></bdi></h3>
        {item.score !== null && <small>匹配分 {item.score}</small>}
      </div>
      <p>{excerpt ? <bdi><Highlight text={excerpt} query={query} /></bdi> : <small>暂无摘录</small>}</p>
    </div>
    <div className="ks-source">
      <div className="ks-line"><strong><Icon size={13} aria-hidden /><span className="sr-only">来源：</span>{sourceLabels[item.type]}</strong>
        <span>状态：<bdi>{statusLabel(item.status)}</bdi></span><span><span className="sr-only">修订号：</span>r{item.revision}</span></div>
      <small>编号：<bdi>{item.id}</bdi></small>
    </div>
  </li>;
}
