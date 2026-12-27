"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { checkDecisionPage, decisionBase, decisionPageSize, decisionQuery, emptyFilters, statusLabels, type DecisionPage } from "@/lib/decision-log";

type Props = {
  novelId: string;
  selected: string[];
  recipients: string[];
  onChange: (ids: string[]) => void;
};

export function DecisionContext({ novelId, selected, recipients, onChange }: Props) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<DecisionPage | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setPage(null);
    setError("");
    const timer = window.setTimeout(async () => {
      try {
        const path = decisionBase(novelId) + decisionQuery({ ...emptyFilters, q: query }, offset);
        const result = await api<DecisionPage>(path, { signal: controller.signal });
        checkDecisionPage(result, novelId);
        if (!controller.signal.aborted) setPage(result);
      } catch (failure) {
        if (!controller.signal.aborted) setError((failure as Error).message);
      }
    }, 160);
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [open, query, offset, novelId]);

  return <details className="agent-decision-context" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>历史决策 · {selected.length} / 30 项已选</summary>
    <p className="agent-context-hint">只有手选记录的标题、状态、原因、作者决定和时间等摘要会发送，不含原稿、建议正文或证据。整本作品也不会自动勾选。</p>
    <p className="agent-context-hint">{recipients.length ? "获准接收的档案：" + recipients.join("、") : "请为参与角色选择有可用模型且获准读取创作决策的档案。"}</p>
    <div className="agent-context-checklist agent-context-entities" aria-label="选择历史决策">
      <input className="agent-context-search" value={query} placeholder="搜索本书的决策" aria-label="检索历史决策" maxLength={120}
        onChange={event => { setQuery(event.target.value); setOffset(0); }} />
      {error ? <p className="agent-context-hint" role="alert">{error}</p> : !page ? <p className="agent-context-hint">正在检索…</p> :
        !page.items.length ? <p className="agent-context-hint">{query ? "没有匹配的决策。" : "当前作品尚无决策。"}</p> :
        page.items.map(item => {
          const checked = selected.includes(item.id);
          return <label key={item.id} title={item.author_decision}>
            <input type="checkbox" checked={checked} disabled={!checked && selected.length >= 30}
              onChange={() => onChange(checked ? selected.filter(id => id !== item.id) : [...selected, item.id])} />
            <span>{item.title}</span><small>{statusLabels[item.status]}</small>
          </label>;
        })}
    </div>
    <div className="agent-context-list-heading">
      <button type="button" className="planning-secondary" disabled={!selected.length} onClick={() => onChange([])}>清空选择</button>
      {page && page.total > decisionPageSize && <nav className="proposal-pager" aria-label="检索历史决策分页">
        <button type="button" disabled={!offset} onClick={() => setOffset(offset - decisionPageSize)}>上一页</button>
        <span>{offset / decisionPageSize + 1} / {Math.ceil(page.total / decisionPageSize)}</span>
        <button type="button" disabled={offset + decisionPageSize >= page.total} onClick={() => setOffset(offset + decisionPageSize)}>下一页</button>
      </nav>}
    </div>
  </details>;
}
