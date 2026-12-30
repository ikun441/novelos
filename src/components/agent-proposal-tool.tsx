"use client";

import { useEffect, type Dispatch, type SetStateAction } from "react";
import { FilePenLine, X } from "lucide-react";
import { quoteChapterLimit, type proposalToolState, type ToolDraft } from "@/lib/agent-proposal-tool";
import { GlassButton } from "./liquid-glass/glass-button";
import { GlassSelect } from "./liquid-glass/glass-select";

export function AgentProposalTool({ draft, setDraft, state, locked }: {
  draft: ToolDraft | null;
  setDraft: Dispatch<SetStateAction<ToolDraft | null>>;
  state: ReturnType<typeof proposalToolState>;
  locked: boolean;
}) {
  const { options, option, targets, writer, target, targetTitle, isChapter, entityTargets, label, canQuote,
    scope, request, issue, quotes, quoteIds, invalidQuotes } = state;
  useEffect(() => {
    setDraft(current => current?.consent && current.consent !== scope ? { ...current, consent: undefined } : current);
  }, [scope, setDraft]);
  return <section className="agent-task-memory agent-proposal-tool" aria-label="提案工具">
    <div className="task-memory-bar">
      <strong>创建提案</strong>
      {options.length > 0 && <GlassSelect density="compact" className="novel-glass-select task-memory-select"
        label={<span className="sr-only">提案类型与档案</span>} placeholder="选择类型与档案" value={option?.value ?? null}
        disabled={locked} options={options}
        onValueChange={id => {
          const chosen = options.find(item => item.value === id);
          setDraft(chosen ? { name: chosen.name, writerId: chosen.profile.id, chapterId: "" } : null);
        }} />}
      {draft && <GlassButton size="sm" tempo="quick" disabled={locked} aria-label="取消本轮提案授权"
        onClick={() => setDraft(null)}><X size={13} /></GlassButton>}
    </div>
    {!draft ? <p>{options.length ? "默认关闭。每轮仅允许一个任务为选定目标提交一份待审稿。"
      : "在团队工作室授权提案工具。写作任务可建议章节正文，世界观任务可建议人物简介或设定说明。"}</p>
      : <div className="task-memory-row">
        <div className="task-memory-bar">
          <FilePenLine size={13} aria-hidden="true" />
          <strong>{label}</strong>
          <GlassSelect density="compact" className="novel-glass-select task-memory-select proposal-target-select"
            label={<span className="sr-only">{isChapter ? "提案目标章节" : "提案目标设定"}</span>}
            placeholder={isChapter ? "选择章节" : "选择条目"} value={target?.id ?? null}
            disabled={locked || !writer || !(isChapter ? targets : entityTargets).length}
            options={isChapter ? targets.map(item => ({ value: item.id, label: "第 " + (item.position + 1) + " 章 · " + item.title }))
              : entityTargets.map(item => ({ value: item.id, label: item.kind + " · " + item.name }))}
            onValueChange={id => setDraft({ name: draft.name, writerId: draft.writerId, chapterId: isChapter ? id ?? "" : "",
              entityId: isChapter ? undefined : id ?? undefined })} />
        </div>
        {target && writer && ((canQuote && targets.length > 0) || invalidQuotes) && <div className="proposal-quote-scope">
          {!invalidQuotes && <details>
            <summary>允许引用章节原文 <span>可选 · {quotes.length} / {quoteChapterLimit}</span></summary>
            <p>仅从勾选章节逐字摘录，最多 8 条，每条最多 500 字。引文会随提案及审批决策保存，不会修改被引用的章节。</p>
            <div className="agent-context-checklist" role="group" aria-label="可引用原文的章节">
              {targets.map(item => {
                const checked = quoteIds.has(item.id);
                return <label key={item.id}>
                  <input type="checkbox" checked={checked} disabled={locked || (!checked && quotes.length >= quoteChapterLimit)}
                    onChange={() => setDraft({ ...draft, consent: undefined,
                      quoteChapters: checked ? quotes.filter(source => source.chapter_id !== item.id)
                        : [...quotes, { chapter_id: item.id, revision: item.revision }] })} />
                  <span title={item.title}>第 {item.position + 1} 章 · {item.title}</span>
                  <small>v{item.revision}</small>
                </label>;
              })}
            </div>
          </details>}
          {quotes.length > 0 && <button type="button" className="planning-secondary" disabled={locked}
            onClick={() => setDraft({ ...draft, consent: undefined, quoteChapters: [] })}>清空引用</button>}
        </div>}
        {scope && target && writer ? <>
          <label><input type="checkbox" disabled={locked} checked={!!request}
            onChange={event => setDraft({ ...draft, consent: event.target.checked ? scope : undefined })} />
            <span>本轮仅允许「{writer.name}」为《{targetTitle}》第 {target.revision} 版创建一份待审提案
              {quotes.length > 0 && `，可引用已勾选的 ${quotes.length} 章原文`}</span></label>
          <p>{isChapter ? "任务需返回完整修订稿或说明无需修改。" : "仅建议完整说明，不修改名称、状态、档案或关系。"}须单独审批，中断后须重新授权。</p>
        </> : <p role="status">{issue}</p>}
      </div>}
  </section>;
}
