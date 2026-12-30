"use client";

import { useMemo, useRef, useState } from "react";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { CreateButton } from "@/components/create-button";
import type { Chapter, Entity, Note, ProposalEvidence } from "@/lib/api";
import { quoteFromSelection } from "@/lib/research";

type Props = {
  novelId: string;
  chapters: Chapter[];
  entities: Entity[];
  notes: Note[];
  disabled: boolean;
  limit?: number;
  evidence: ProposalEvidence[];
  onChange: (items: ProposalEvidence[]) => void;
};

export function ProposalEvidencePicker({ novelId, chapters, entities, notes, disabled, evidence, onChange, limit = 100 }: Props) {
  const [sourceKey, setSourceKey] = useState("");
  const [error, setError] = useState("");
  const preview = useRef<HTMLTextAreaElement>(null);
  const sources = useMemo(() => {
    const options = new Map<string, { source_type: ProposalEvidence["source_type"]; source_id: string; label: string; content: string }>();
    function append(kind: "chapter" | "entity" | "note", item: Chapter | Entity | Note, title: string) {
      if (item.novel_id !== novelId || !item.content.trim()) return;
      options.set(kind + ":" + item.id, {
        source_type: kind, source_id: item.id, label: Array.from(title).slice(0, 160).join(""), content: item.content,
      });
    }
    for (const chapter of chapters) append("chapter", chapter, "章节 · " + chapter.title);
    for (const entity of entities) append("entity", entity, entity.kind + " · " + entity.name);
    for (const note of notes) append("note", note, "灵感 · " + (note.title || "未命名"));
    return options;
  }, [novelId, chapters, entities, notes]);
  const selected = sourceKey || sources.keys().next().value;
  const source = selected ? sources.get(selected) : undefined;

  function addQuote() {
    const field = preview.current;
    if (!field || !source || disabled || evidence.length >= limit) return;
    try {
      const { quote } = quoteFromSelection(source.content, field.selectionStart, field.selectionEnd);
      if (!quote.trim()) throw new Error("请选中非空白的原文内容。");
      const { source_type, source_id, label } = source;
      if (evidence.some(item => item.source_type === source_type && item.source_id === source_id && item.excerpt === quote)) {
        throw new Error("这段原文已经添加。");
      }
      onChange([...evidence, { source_type, source_id, label, excerpt: quote }]);
      setError("");
    } catch (failure) { setError((failure as Error).message); }
  }

  return <details className="proposal-compose-wide proposal-quote-picker">
    <summary>原文证据（可选） · 已添加 {evidence.length} 条</summary>
    <div className="proposal-quote-body">
      <p className="proposal-compose-warning">重新提出作者已否决的建议，需要补充新的原文依据。请在下方选中文字，每条最多 2,000 字。</p>
      {sources.size ? <>
        <GlassSelect density="compact" className="novel-glass-select" label="证据来源" value={selected} disabled={disabled}
          options={Array.from(sources, ([value, item]) => ({ value, label: item.label }))}
          onValueChange={value => { if (value) { setSourceKey(value); setError(""); } }} />
        <textarea key={selected} ref={preview} readOnly rows={4} value={source?.content ?? ""} aria-label="证据原文" />
        <div className="proposal-compose-actions"><CreateButton size="sm" disabled={disabled || !source || evidence.length >= limit} onClick={addQuote}>添加选中摘录</CreateButton></div>
        {error && <p role="alert">{error}</p>}
      </> : <p>当前作品暂无可摘录的章节、设定或灵感。</p>}
      {evidence.map((item, index) => <div className="proposal-quote-entry" key={index}>
        <div><strong>{item.label}</strong><blockquote>{item.excerpt}</blockquote></div>
        <button type="button" className="planning-secondary" disabled={disabled} aria-label={"移除摘录 " + (index + 1)}
          onClick={() => { onChange(evidence.filter((_, position) => position !== index)); setError(""); }}>移除</button>
      </div>)}
    </div>
  </details>;
}
