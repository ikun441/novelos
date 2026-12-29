"use client";

import { useEffect, useRef, useState, type FormEvent, type RefObject } from "react";
import { api } from "@/lib/api";
import {
  checkedProjectMemory, memoryProblem, memoryUpdate, projectMemoryLimit, projectMemoryPath,
  type MemoryDraft, type MemoryScope, type ProjectMemory,
} from "@/lib/agent-project-memory";

type Props = MemoryScope & {
  novelTitle: string;
  canEnable: boolean;
  busy: boolean;
  guard: RefObject<(() => boolean) | null>;
};

export function AgentProjectMemory({ novelId, novelTitle, profileId, profileRevision, busy, canEnable, guard }: Props) {
  const [saved, setSaved] = useState<ProjectMemory | null>(null);
  const [draft, setDraft] = useState<MemoryDraft | null>(null);
  const [saving, setSaving] = useState(false);
  const [reload, setReload] = useState(0);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const writing = useRef<AbortController | null>(null);
  const dirty = !!draft && (draft.content !== saved?.content || draft.enabled !== saved?.enabled);
  const recipient = saved?.recipient;
  const problem = draft ? memoryProblem(draft, canEnable && !!recipient) : "";
  const locked = saving || busy;

  useEffect(() => {
    const scope = { novelId, profileId, profileRevision };
    const controller = new AbortController();
    setSaved(null);
    setError("");
    setNotice("");
    setDraft(null);
    api<unknown>(projectMemoryPath(scope), { signal: controller.signal })
      .then((value) => { if (!controller.signal.aborted) setSaved(checkedProjectMemory(scope, value)); })
      .catch((reason: Error) => { if (!controller.signal.aborted) setError(reason.message); });
    return () => { controller.abort(); writing.current?.abort(); };
  }, [novelId, profileId, profileRevision, reload]);

  useEffect(() => {
    function leave() {
      return !writing.current && (!dirty || window.confirm("放弃尚未保存的作品记忆？"));
    }
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = true;
    }
    guard.current = leave;
    if (dirty || saving) window.addEventListener("beforeunload", warn);
    return () => {
      if (guard.current === leave) guard.current = null;
      window.removeEventListener("beforeunload", warn);
    };
  }, [dirty, saving, guard]);

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!draft || !saved || !dirty || locked || problem || writing.current) return;
    const scope = { novelId, profileId, profileRevision };
    const controller = new AbortController();
    const update = memoryUpdate(draft, saved, profileRevision);
    if (!update.content && saved.content && !window.confirm("清空本书中此 Agent 的作品记忆？已生成的历史成果不会被删除。")) return;
    writing.current = controller;
    setSaving(true);
    setError("");
    try {
      const value = await api<unknown>(projectMemoryPath(scope), {
        method: "PUT", signal: controller.signal, body: JSON.stringify(update),
      });
      if (controller.signal.aborted) return;
      setSaved(checkedProjectMemory(scope, value, update));
      setDraft(null);
      setNotice(update.content ? "作品记忆已保存。" : "作品记忆已清空。");
    } catch (reason) {
      if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "保存未确认，草稿已保留。");
    } finally {
      if (writing.current === controller) writing.current = null;
      if (!controller.signal.aborted) setSaving(false);
    }
  }

  return (
    <section className="agent-capability-panel agent-project-memory" aria-labelledby="project-memory-heading">
      <div className="agent-capability-heading">
        <strong id="project-memory-heading">作品记忆 · 《{novelTitle}》</strong>
        <p>{saved ? `${saved.enabled ? "已启用" : saved.content ? "仅本机保存" : "尚未填写"} · ${Array.from(saved.content).length} 字 · 版本 ${saved.revision}` : error ? "暂未载入" : "正在载入…"}</p>
      </div>
      {error && <div className="agent-studio-message is-error" role="alert">{error}</div>}
      {notice && <p className="planning-footnote" role="status">{notice}</p>}
      {draft ? <form onSubmit={save} className="agent-profile-form">
        <label className="character-form-field"><span>本书专属笔记 · {Array.from(draft.content).length} / {projectMemoryLimit}</span>
          <textarea aria-label="本书专属笔记" value={draft.content} disabled={locked} placeholder="例如：本书中的日期都按潮汐历记录。" onChange={(event) => setDraft({ ...draft, content: event.target.value })} />
        </label>
        <label className="agent-profile-enabled"><input type="checkbox" aria-describedby="memory-destination" disabled={locked || ((!canEnable || !recipient) && !draft.enabled)} checked={draft.enabled} onChange={(event) => setDraft({ ...draft, enabled: event.target.checked })} /><span>允许此 Agent 在本书协作时发送给模型</span></label>
        <p className="planning-footnote" id="memory-destination">{recipient ? <>
          接收端：<bdi>{recipient.origin}</bdi> · <bdi>{recipient.model}</bdi> · {recipient.api_format === "responses" ? "Responses" : "Chat Completions"} · 指纹 {recipient.digest.slice(0, 10)}
          <br />更换服务、地址（含路径）、实际模型或请求格式后，需重新授权。
        </> : "当前模型接收端不可用，请检查地址和模型设置。笔记仍可仅在本机保存。"}</p>
        {!canEnable && <p className="planning-footnote">当前仅可保存笔记。启用档案并授权读取作品资料后，可单独开启发送。</p>}
        <p className="planning-footnote">只用于固定角色和团队协作，不自动摘录正文。启用后，该任务的产物不转给其他档案。变更已启用的记忆会中止引用旧版的运行。</p>
        {problem && <p className="planning-footnote" role="alert">{problem}</p>}
        <div className="agent-profile-form-actions flex-wrap">
          <button type="button" className="planning-secondary" disabled={locked || !draft.content} onClick={() => setDraft({ content: "", enabled: false })}>清空笔记</button>
          <button type="button" className="planning-secondary" disabled={locked} onClick={() => { setDraft(null); setError(""); }}>取消</button>
          <button type="submit" className="planning-primary" disabled={locked || !dirty || !!problem}>{saving ? "正在保存…" : "保存记忆"}</button>
        </div>
      </form> : saved && <div className="agent-profile-actions">
        <button type="button" className="planning-secondary" disabled={locked} onClick={() => { setDraft({ content: saved.content, enabled: saved.enabled }); setNotice(""); }}>{saved.content ? "编辑作品记忆" : "填写作品记忆"}</button>
        {!error && <button type="button" className="planning-secondary" disabled={locked} onClick={() => setReload((value) => value + 1)}>刷新记忆</button>}
      </div>}
      {error && <div className="agent-profile-actions"><button type="button" className="planning-secondary" disabled={locked} onClick={() => { if (guard.current?.() !== false) setReload((value) => value + 1); }}>重新载入记忆</button></div>}
    </section>
  );
}
