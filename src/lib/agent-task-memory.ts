import type { AgentRole, Run, RunTaskMemory } from "./api";
import type { LongTermMemory, MemoryRecipient, ProfileMemoryScope } from "./agent-project-memory";

export const taskMemoryLimit = 2000;
export const taskMemoryTotal = 8000;

export type TaskTarget = ProfileMemoryScope & { label: string } & (
  { role: AgentRole; teamId?: never; teamRevision?: never } |
  { role?: never; teamId: string; teamRevision: number }
);

export type TaskDraft = {
  target: TaskTarget;
  content: string;
  recipient: MemoryRecipient | null;
  confirmed: boolean;
  preference?: { revision: number; digest: string; size: number; targetVersion: string };
};

export function taskIdentity(target: TaskTarget) {
  return encodeURIComponent(JSON.stringify([target.novelId, target.teamId, target.role, target.profileId]));
}

export function taskVersion(target: TaskTarget) {
  return [taskIdentity(target), target.profileRevision, target.teamRevision, target.shared].join(":");
}

export function taskPreference(target: TaskTarget, memory: LongTermMemory) {
  if (!memory.content || !memory.digest || target.shared !== memory.shared) throw new Error("请重新核对长期记忆。");
  return { revision: memory.revision, digest: memory.digest, size: Array.from(memory.content).length, targetVersion: taskVersion(target) };
}

export function taskMemorySize(drafts: TaskDraft[]) {
  return drafts.reduce((total, draft) => total + Array.from(draft.content).length + (draft.preference?.size ?? 0), 0);
}

export function taskMemoryProblem(drafts: TaskDraft[], targets: TaskTarget[]) {
  if (!drafts.length) return "";
  if (drafts.length > 64 || new Set(drafts.map(draft => taskIdentity(draft.target))).size !== drafts.length) {
    return "每个任务只能附带一条记忆，每轮最多 64 条。";
  }
  const versions = new Set(targets.map(taskVersion));
  if (drafts.some(({ target }) => !versions.has(taskVersion(target)))) return "接收任务已变化，请恢复原选择、刷新接收端或移除对应记忆。";
  if (drafts.some(({ content, preference }) => (!content.trim() && !preference) || content.includes("\u0000"))) return "请填写任务记忆、选择长期记忆或移除空白条目。";
  if (drafts.some(({ target, preference }) => preference && (preference.targetVersion !== taskVersion(target)
    || !Number.isSafeInteger(preference.revision) || preference.revision <= 0 || !/^[0-9a-f]{64}$/.test(preference.digest)
    || !Number.isSafeInteger(preference.size) || preference.size < 1 || preference.size > 2000))) return "请重新核对长期记忆。";
  if (drafts.some(({ content }) => Array.from(content).length > taskMemoryLimit)) return "每条任务记忆不能超过 2000 字。";
  if (taskMemorySize(drafts) > taskMemoryTotal) return "本轮任务记忆与所选长期记忆合计不能超过 8000 字。";
  if (drafts.some(({ recipient, confirmed }) => !recipient || !confirmed)) return "请逐条核对接收端并确认本轮发送。";
  return "";
}

export function taskMemoryRequest(drafts: TaskDraft[], targets: TaskTarget[]): RunTaskMemory[] {
  const problem = taskMemoryProblem(drafts, targets);
  if (problem) throw new Error(problem);
  return drafts.map(({ target, content, recipient, preference }) => {
    if (!recipient) throw new Error("缺少任务记忆接收端。");
    return {
      profile_id: target.profileId, profile_revision: target.profileRevision,
      recipient_digest: recipient.digest,
      ...(content.trim() ? { content: content.trim() } : {}),
      ...(preference ? { long_term: { revision: preference.revision, digest: preference.digest } } : {}),
      ...(target.role ? { role: target.role } : { team_revision: target.teamRevision }),
    };
  });
}

export function checkTaskReceipt(run: Run, drafts: TaskDraft[]) {
  if (!drafts.length) return;
  if (!run?.id || run.mode !== "model" || run.task_memory_requested !== true || run.is_proposal_review !== false
    || run.can_resume !== false || !Array.isArray(run.tasks) || drafts.some(({ target }) =>
      run.novel_id !== target.novelId || run.agent_team?.id !== target.teamId || run.agent_team?.revision !== target.teamRevision ||
      run.tasks.filter(task => (target.role === undefined || task.role === target.role) && task.agent_profile?.id === target.profileId
        && task.agent_profile.revision === target.profileRevision).length !== 1)) {
    throw new Error("启动回执与任务记忆不一致，草稿已保留。请核对协作记录，避免重复发送。");
  }
}
