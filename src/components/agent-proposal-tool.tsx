"use client";

import { useEffect, type Dispatch, type SetStateAction } from "react";
import { FilePenLine, X } from "lucide-react";
import type { proposalToolState, ToolDraft } from "@/lib/agent-proposal-tool";
import { GlassButton } from "./liquid-glass/glass-button";
import { GlassSelect } from "./liquid-glass/glass-select";

export function AgentProposalTool({ draft, setDraft, state, locked }: {
  draft: ToolDraft | null;
  setDraft: Dispatch<SetStateAction<ToolDraft | null>>;
  state: ReturnType<typeof proposalToolState>;
  locked: boolean;
}) {
  const { writers, targets, writer, chapter, scope, request, issue } = state;
  useEffect(() => {
    setDraft(current => current?.consent && current.consent !== scope ? { ...current, consent: undefined } : current);
  }, [scope, setDraft]);
  return <section className="agent-task-memory agent-proposal-tool" aria-label="正文提案工具">
    <div className="task-memory-bar">
      <strong>正文提案</strong>
      {writers.length > 0 && <GlassSelect density="compact" className="novel-glass-select task-memory-select"
        label={<span className="sr-only">提交提案的写作档案</span>} placeholder="选择写作档案" value={writer?.id ?? null}
        disabled={locked} options={writers.map(item => ({ value: item.id, label: item.name }))}
        onValueChange={id => setDraft(id ? { writerId: id, chapterId: "" } : null)} />}
      {draft && <GlassButton size="sm" tempo="quick" disabled={locked} aria-label="取消本轮提案授权"
        onClick={() => setDraft(null)}><X size={13} /></GlassButton>}
    </div>
    {!draft ? <p>{writers.length ? "默认关闭。选择写作档案后，可授权它向收件箱提交一份待审稿。"
      : "在团队工作室授予「章节内容」和「创建正文提案」后，将该档案用于写作角色或团队 writer 成员。"}</p>
      : <div className="task-memory-row">
        <div className="task-memory-bar">
          <FilePenLine size={13} aria-hidden="true" />
          <strong>仅限本轮已选章节</strong>
          <GlassSelect density="compact" className="novel-glass-select task-memory-select proposal-target-select"
            label={<span className="sr-only">提案目标章节</span>} placeholder="选择章节" value={chapter?.id ?? null}
            disabled={locked || !writer || !targets.length} options={targets.map(item => ({ value: item.id,
              label: `第 ${item.position + 1} 章 · ${item.title}` }))}
            onValueChange={id => setDraft({ writerId: draft.writerId, chapterId: id ?? "" })} />
        </div>
        {scope && chapter && writer ? <>
          <label><input type="checkbox" disabled={locked} checked={!!request}
            onChange={event => setDraft({ ...draft, consent: event.target.checked ? scope : undefined })} />
            <span>本轮仅允许「{writer.name}」为《{chapter.title}》第 {chapter.revision} 版创建一份待审提案</span></label>
          <p>任务需返回完整修订稿或说明无需修改。不会自动批准或整轮写入；服务中断后须重新授权。</p>
        </> : <p role="status">{issue}</p>}
      </div>}
  </section>;
}
