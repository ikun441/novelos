import type { AgentRole, Run, RunTaskMemory } from "./api";
import type { MemoryRecipient, MemoryScope } from "./agent-project-memory";

export const taskMemoryLimit = 2000;
export const taskMemoryTotal = 8000;

export type TaskTarget = MemoryScope & { label: string } & (
  { role: AgentRole; teamId?: never; teamRevision?: never } |
  { role?: never; teamId: string; teamRevision: number }
);

export type TaskDraft = {
  target: TaskTarget;
  content: string;
  recipient: MemoryRecipient | null;
  confirmed: boolean;
};

export function taskIdentity(target: TaskTarget) {
  return encodeURIComponent(JSON.stringify([target.novelId, target.teamId, target.role, target.profileId]));
}

export function taskVersion(target: TaskTarget) {
  return [taskIdentity(target), target.profileRevision, target.teamRevision].join(":");
}

export function taskMemoryProblem(drafts: TaskDraft[], targets: TaskTarget[]) {
  if (!drafts.length) return "";
  if (drafts.length > 64 || new Set(drafts.map(draft => taskIdentity(draft.target))).size !== drafts.length) {
    return "每个任务只能附带一条记忆，每轮最多 64 条。";
  }
  const versions = new Set(targets.map(taskVersion));
  if (drafts.some(({ target }) => !versions.has(taskVersion(target)))) return "接收任务已变化，请恢复原选择、刷新接收端或移除对应记忆。";
  if (drafts.some(({ content }) => !content.trim() || content.includes("\u0000"))) return "请填写有效的任务记忆，或移除空白条目。";
  const sizes = drafts.map(({ content }) => Array.from(content).length);
  if (sizes.some(count => count > taskMemoryLimit)) return "每条任务记忆不能超过 2000 字。";
  if (sizes.reduce((sum, count) => sum + count, 0) > taskMemoryTotal) return "本轮任务记忆总计不能超过 8000 字。";
  if (drafts.some(({ recipient, confirmed }) => !recipient || !confirmed)) return "请逐条核对接收端并确认本轮发送。";
  return "";
}

export function taskMemoryRequest(drafts: TaskDraft[], targets: TaskTarget[]): RunTaskMemory[] {
  const problem = taskMemoryProblem(drafts, targets);
  if (problem) throw new Error(problem);
  return drafts.map(({ target, content, recipient }) => {
    if (!recipient) throw new Error("缺少任务记忆接收端。");
    return {
      profile_id: target.profileId, profile_revision: target.profileRevision,
      recipient_digest: recipient.digest, content: content.trim(),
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
