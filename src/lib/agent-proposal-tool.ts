import type { AgentTeam, Run, RunContextOptions, RunContextPreview, RunToolRequest } from "./api";

type Writer = {
  id: string; name: string; novel_id: string | null; role: string; enabled: boolean; revision: number; capabilities: string[];
};

export type ToolDraft = { writerId: string; chapterId: string; consent?: string };
type Chapters = RunContextOptions["available"]["chapters"];

function validRevision(value: number) {
  return Number.isSafeInteger(value) && value >= 1;
}

export function proposalToolState(novelId: string, profiles: (Writer | undefined)[], team: AgentTeam | undefined,
  chapters: Chapters, preview: RunContextPreview | undefined, draft: ToolDraft | null) {
  const writers = profiles.filter((profile): profile is Writer => !!profile?.enabled && !!profile.id
    && (profile.novel_id === null || profile.novel_id === novelId) && validRevision(profile.revision)
    && profile.capabilities.includes("create_proposal") && profile.capabilities.includes("read_chapters")
    && (!team || (team.novel_id === novelId && validRevision(team.revision) && profile.role === "writer"
      && team.members.some(member => member.profile_id === profile.id && member.role === "writer"))));
  const included = new Set(preview?.can_run ? preview.selected.filter(item => item.type === "chapter").map(item => item.id) : []);
  const targets = chapters.filter(chapter => chapter.selected && included.has(chapter.id) && validRevision(chapter.revision));
  const writer = writers.find(item => item.id === draft?.writerId);
  const chapter = targets.find(item => item.id === draft?.chapterId);
  const scope = writer && chapter ? JSON.stringify([novelId, team?.id, team?.revision, writer.id, writer.revision,
    chapter.id, chapter.revision]) : null;
  const issue = !draft ? "" : !writer ? "写作档案或团队已变化，请重新选择或取消授权。"
    : !targets.length ? "请在本轮参考资料中选入章节，并核对预览。" : !chapter ? "请选择本轮提案的目标章节。"
    : draft.consent !== scope ? "请确认本次提案授权。" : "";
  const request: RunToolRequest | undefined = !issue && draft && writer && chapter && scope && draft.consent === scope ? {
    name: "create_proposal", profile_id: writer.id, profile_revision: writer.revision,
    ...(team ? { team_revision: team.revision } : {}),
    chapter_id: chapter.id, target_revision: chapter.revision, confirmed: true,
  } : undefined;
  return { writers, targets, writer, chapter, scope, issue, request };
}

export function checkProposalReceipt(run: Run, novelId: string, teamId: string | undefined, request?: RunToolRequest) {
  if (!request && !run?.agent_tool) return;
  const receipt = run?.agent_tool;
  if (!request || !receipt || !run.id || run.novel_id !== novelId || run.mode !== "model" || run.is_proposal_review !== false
    || run.can_resume !== false || run.agent_team?.id !== teamId || run.agent_team?.revision !== request.team_revision
    || receipt.name !== request.name || receipt.chapter_id !== request.chapter_id || receipt.target_revision !== request.target_revision
    || receipt.status !== "requested" || !receipt.task_id || !Array.isArray(run.tasks) || !run.tasks.some(task =>
      task.id === receipt.task_id && task.role === "writer" && task.agent_profile?.id === request.profile_id
      && task.agent_profile.revision === request.profile_revision)) {
    throw new Error("启动回执与提案授权不一致。请先核对协作记录，避免重复提交。");
  }
}

export const toolOutcome = {
  requested: "本轮允许写作任务提交一份待审提案。",
  not_executed: "提案工具未执行。请核对任务状态，重新发起时需再次授权。",
  declined: "写作任务未建议修改，可查看任务中的说明。",
  conflict: "建议与已有决定或目标版本冲突，未创建提案。",
  unchanged: "建议稿与原文相同，未创建提案。",
  created: "已提交正文提案。创建时未修改正文，审批状态见收件箱。",
} as const;
