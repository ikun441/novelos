"use client";

import { useEffect, useState, type Dispatch, type RefObject, type SetStateAction } from "react";
import { RefreshCw, X } from "lucide-react";
import { api } from "@/lib/api";
import { checkedLongTermMemory, checkedMemoryDestination, longTermMemoryPath, memoryRecipientPath, type LongTermMemory } from "@/lib/agent-project-memory";
import {
  taskIdentity, taskMemoryLimit, taskMemorySize, taskMemoryTotal, taskPreference, taskVersion, type TaskDraft, type TaskTarget,
} from "@/lib/agent-task-memory";
import { GlassButton } from "./liquid-glass/glass-button";
import { GlassSelect } from "./liquid-glass/glass-select";

type DraftSetter = Dispatch<SetStateAction<TaskDraft[]>>;

function LongTermPreview({ scope, selected, locked, onSelect }: {
  scope: TaskTarget;
  selected: TaskDraft["preference"];
  locked: boolean;
  onSelect: (preference?: TaskDraft["preference"]) => void;
}) {
  const [memory, setMemory] = useState<LongTermMemory | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    api<unknown>(longTermMemoryPath(scope), { signal: controller.signal })
      .then(value => { if (!controller.signal.aborted) setMemory(checkedLongTermMemory(scope, value)); })
      .catch((reason: Error) => { if (!controller.signal.aborted) setError(reason.message); });
    return () => controller.abort();
  }, [scope]);

  if (error) return <p role="alert">{error}</p>;
  if (!memory) return <p role="status">正在读取本机偏好…</p>;
  if (!memory.content) return <p role="status">尚未填写。可在团队工作室的档案中编辑长期记忆。</p>;
  return <div className="task-preference-preview">
    <p>{memory.shared ? "全局档案 · 跨作品共享" : "本书档案"} · 版本 {memory.revision} · {Array.from(memory.content).length} 字</p>
    <div role="region" aria-label={`${scope.label} 的长期记忆原文`} tabIndex={0} dir="auto">{memory.content}</div>
    <label><input type="checkbox" disabled={locked} checked={selected?.digest === memory.digest}
      onChange={event => onSelect(event.target.checked ? taskPreference(scope, memory) : undefined)} />本轮附带这份长期记忆</label>
  </div>;
}

function TaskMemoryRow({ draft, target, setDrafts, locked }: {
  draft: TaskDraft;
  target?: TaskTarget;
  setDrafts: DraftSetter;
  locked: boolean;
}) {
  const [error, setError] = useState("");
  const identity = taskIdentity(draft.target);
  const { recipient, content } = draft;
  const [scope] = useState(target);
  const [preview, setPreview] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    function update(changes: Partial<TaskDraft>) {
      if (!controller.signal.aborted) setDrafts(current => current.map(item =>
        taskIdentity(item.target) === identity ? { ...item, ...changes, confirmed: false } : item));
    }
    update({ recipient: null, preference: undefined });
    if (scope) {
      api<unknown>(memoryRecipientPath(scope), { signal: controller.signal }).then(value => {
        const verified = checkedMemoryDestination(scope, value);
        if (!verified) throw new Error("此档案没有有效的模型接收端。");
        update({ target: scope, recipient: verified });
      }).catch((reason: Error) => { if (!controller.signal.aborted) setError(reason.message); });
    }
    return () => controller.abort();
  }, [identity, scope, setDrafts]);

  function change(changes: Partial<TaskDraft>) {
    setDrafts(current => current.map(item => taskIdentity(item.target) === identity ? { ...item, ...changes } : item));
  }

  function remove() {
    if ((content || draft.preference) && !window.confirm("移除这条任务记忆？未发送的内容不会保留，已保存的长期记忆不受影响。")) return;
    setDrafts(current => current.filter(item => taskIdentity(item.target) !== identity));
  }

  return <div className="task-memory-row">
    <div className="task-memory-bar">
      <strong>{draft.target.label}</strong>
      <small>{Array.from(content).length} / {taskMemoryLimit}</small>
      <GlassButton size="sm" tempo="quick" aria-label={`移除 ${draft.target.label} 的任务记忆`} disabled={locked} onClick={remove}><X size={13} /></GlassButton>
    </div>
    <textarea rows={3} autoComplete="off" aria-label={`${draft.target.label} 的任务记忆`} placeholder="只给这项任务的线索或背景…"
      value={content} disabled={locked} onChange={event => change({ content: event.target.value, confirmed: false })} />
    {!scope ? <p role="alert">原任务已不参与或无权接收。草稿仍在，请恢复原选择或移除。</p>
      : error ? <p role="alert">{error}</p>
      : !recipient ? <p role="status">正在核对模型接收端…</p>
      : <>
        <div className="task-memory-bar">
          <GlassButton size="sm" tempo="quick" disabled={locked} aria-expanded={preview} onClick={() => {
            setPreview(!preview);
            if (draft.preference) change({ preference: undefined, confirmed: false });
          }}>{preview ? draft.preference ? "撤下并收起" : "收起预览" : "查看长期记忆"}</GlassButton>
          {!preview && <small>可单独引用，不必填写临时笔记</small>}
        </div>
        {preview && <LongTermPreview scope={scope} selected={draft.preference} locked={locked}
          onSelect={preference => change({ preference, confirmed: false })} />}
        <p>{recipient.origin} · {recipient.model} · {recipient.api_format === "responses" ? "Responses" : "Chat Completions"} · 指纹 {recipient.digest.slice(0, 12)}</p>
        <label><input type="checkbox" disabled={locked || (!content.trim() && !draft.preference)} checked={draft.confirmed}
          onChange={event => change({ confirmed: event.target.checked })} />仅向此任务发送，含本轮自动重试</label>
      </>}
  </div>;
}

export function AgentTaskMemory({ drafts, targets, setDrafts, locked, issue, guard, refresh }: {
  drafts: TaskDraft[];
  targets: TaskTarget[];
  setDrafts: DraftSetter;
  locked: boolean;
  issue: string;
  guard: RefObject<(() => boolean) | null>;
  refresh: () => void;
}) {
  const dirty = drafts.some(draft => draft.content.length > 0 || draft.preference);
  useEffect(() => {
    function leave() {
      return !locked && (!dirty || window.confirm("放弃尚未发送的任务记忆？离开后不会保留草稿。"));
    }
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = true;
    }
    guard.current = leave;
    if (dirty || locked) window.addEventListener("beforeunload", warn);
    return () => {
      if (guard.current === leave) guard.current = null;
      window.removeEventListener("beforeunload", warn);
    };
  }, [dirty, locked, guard]);

  const available = new Map(targets.map(target => [taskIdentity(target), target]));
  const used = new Set(drafts.map(draft => taskIdentity(draft.target)));
  const options = targets.filter(target => !used.has(taskIdentity(target))).map(target => ({ value: taskIdentity(target), label: target.label }));
  function add(value: string | null) {
    const target = value && available.get(value);
    if (!target || locked) return;
    setDrafts(current => current.some(draft => taskIdentity(draft.target) === value) ? current : [
      ...current, { target, content: "", recipient: null, confirmed: false },
    ]);
  }

  return <section className="agent-task-memory" aria-label="任务记忆">
    <div className="task-memory-bar">
      <strong>任务记忆</strong>
      {drafts.length > 0 && <small>共 {taskMemorySize(drafts)} / {taskMemoryTotal} 字</small>}
      {options.length > 0 && <GlassSelect density="compact" className="novel-glass-select task-memory-select"
        value={null} label={<span className="sr-only">添加任务记忆</span>} placeholder="选择接收任务" disabled={locked} options={options} onValueChange={add} />}
      {drafts.length > 0 && <GlassButton size="sm" tempo="quick" disabled={locked} onClick={refresh} icon={<RefreshCw size={12} />}>刷新接收端</GlassButton>}
    </div>
    {!drafts.length ? <p>{targets.length ? "为指定任务添加临时笔记或引用档案长期记忆，仅本轮有效。" : "选择有模型密钥且可读取作品资料的 Agent 档案后，可为指定任务添加一次性参考。"}</p> : <>
      <p>临时笔记与长期偏好按任务计入总字数。原文不存入运行记录，中断后不能续跑。任务结果会保存，可能复述参考内容，但不会自动转给下游任务。</p>
      {drafts.map(draft => {
        const target = available.get(taskIdentity(draft.target));
        return <TaskMemoryRow key={target ? taskVersion(target) : taskIdentity(draft.target)} draft={draft}
          target={target} setDrafts={setDrafts} locked={locked} />;
      })}
      {issue && <p role="status">{issue}</p>}
    </>}
  </section>;
}
