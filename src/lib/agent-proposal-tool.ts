import type { AgentTeam, ProposalQuoteChapter, ProposalToolTarget, Run, RunContextOptions, RunContextPreview, RunToolRequest } from "./api";

type Profile = {
  id: string; name: string; novel_id: string | null; role: string; enabled: boolean; revision: number; capabilities: string[];
};

export const quoteChapterLimit = 8;
type ToolName = ProposalToolTarget["name"];
export type ToolDraft = {
  writerId: string; chapterId: string; name?: ToolName; entityId?: string;
  quoteChapters?: ProposalQuoteChapter[]; consent?: string;
};
type Available = RunContextOptions["available"];
const tools = {
  create_proposal: { label: "章节正文", role: "writer", reads: ["read_chapters"] },
  create_character_proposal: { label: "人物简介", role: "world", reads: ["read_characters", "read_character_psychology"] },
  create_world_proposal: { label: "世界设定", role: "world", reads: ["read_world"] },
} as const;

function validRevision(value: number) {
  return Number.isSafeInteger(value) && value >= 1;
}

export function proposalToolState(novelId: string, profiles: (Profile | undefined)[], team: AgentTeam | undefined,
  chapters: Available["chapters"], preview: RunContextPreview | undefined, draft: ToolDraft | null,
  editors: (Profile | undefined)[] = [], entities: Available["entities"] = []) {
  const options = (Object.keys(tools) as ToolName[]).flatMap(name => {
    const { label, role, reads } = tools[name];
    return (role === "writer" ? profiles : editors).filter((profile): profile is Profile => !!profile?.enabled && !!profile.id
      && (profile.novel_id === null || profile.novel_id === novelId) && validRevision(profile.revision)
      && profile.capabilities.includes(name) && reads.every(read => profile.capabilities.includes(read))
      && (!team || (team.novel_id === novelId && validRevision(team.revision) && profile.role === role
        && team.members.some(member => member.profile_id === profile.id && member.role === role))))
      .map(profile => ({ name, profile, value: name + ":" + profile.id, label: label + " · " + profile.name }));
  });
  const name = draft?.name ?? "create_proposal";
  const writers = options.filter(option => option.name === name).map(option => option.profile);
  const option = options.find(item => item.name === name && item.profile.id === draft?.writerId);
  const writer = option?.profile;
  const selected = preview?.can_run ? preview.selected : [];
  const chapterIds = new Set(selected.filter(item => item.type === "chapter").map(item => item.id));
  const targets = chapters.filter(item => item.selected && chapterIds.has(item.id) && validRevision(item.revision));
  const chapter = targets.find(item => item.id === draft?.chapterId);
  const entityIds = new Set(selected.filter(item => item.type === "entity").map(item => item.id));
  const entityTargets = entities.filter(item => item.selected && entityIds.has(item.id) && validRevision(item.revision)
    && item.status !== "已归档" && (item.kind === "角色") === (name === "create_character_proposal"));
  const entity = entityTargets.find(item => item.id === draft?.entityId);
  const isChapter = name === "create_proposal";
  const target = isChapter ? chapter : entity;
  const targetTitle = isChapter ? chapter?.title : entity?.name;
  const quotes = draft?.quoteChapters ?? [];
  const quoteIds = new Set(quotes.map(item => item.chapter_id));
  const canQuote = !!writer?.capabilities.includes("read_chapters");
  const invalidQuotes = (!canQuote && quotes.length > 0) || quotes.length > quoteChapterLimit || quotes.length !== quoteIds.size
    || quotes.some(item => !targets.some(source => source.id === item.chapter_id && source.revision === item.revision));
  const scope = writer && target && !invalidQuotes ? JSON.stringify([name, novelId, team?.id, team?.revision, writer.id,
    writer.revision, target.id, target.revision, quotes]) : null;
  const label = tools[name].label;
  const issue = !draft ? "" : !writer ? "档案或团队已变化，请重新选择或取消授权。"
    : !(isChapter ? targets : entityTargets).length ? "请在本轮参考资料中选入" + label + "，并核对预览。"
    : !target ? "请选择本轮提案的目标。"
    : invalidQuotes ? "引用章节已改版或不在本轮范围内，请清空引用后重新选择。"
    : draft.consent !== scope ? "请确认本次提案授权。" : "";
  const request: RunToolRequest | undefined = !issue && draft && writer && target && scope && draft.consent === scope ? {
    ...(name === "create_proposal" ? { name, chapter_id: target.id } : { name, entity_id: target.id }),
    profile_id: writer.id, profile_revision: writer.revision,
    ...(team ? { team_revision: team.revision } : {}),
    ...(quotes.length ? { quote_chapters: quotes } : {}),
    target_revision: target.revision, confirmed: true,
  } : undefined;
  return { options, option, writers, writer, targets, target, targetTitle, label, entityTargets, isChapter, canQuote,
    scope, issue, request, quotes, quoteIds, invalidQuotes };
}

function matchesQuoteScope(expected?: ProposalQuoteChapter[], actual?: ProposalQuoteChapter[]) {
  if (!expected) return actual === undefined;
  return Array.isArray(actual) && actual.length === expected.length && expected.every((item, index) =>
    actual[index]?.chapter_id === item.chapter_id && actual[index].revision === item.revision);
}

export function checkProposalReceipt(run: Run, novelId: string, teamId: string | undefined, request?: RunToolRequest) {
  if (!request && !run?.agent_tool) return;
  const receipt = run?.agent_tool;
  if (!request || !receipt || !run.id || run.novel_id !== novelId || run.mode !== "model" || run.is_proposal_review !== false
    || run.can_resume !== false || run.agent_team?.id !== teamId || run.agent_team?.revision !== request.team_revision
    || receipt.name !== request.name || receipt.chapter_id !== request.chapter_id || receipt.entity_id !== request.entity_id
    || receipt.target_revision !== request.target_revision
    || !matchesQuoteScope(request.quote_chapters, receipt.quote_chapters)
    || receipt.status !== "requested" || !receipt.task_id || !Array.isArray(run.tasks) || !run.tasks.some(task =>
      task.id === receipt.task_id && task.role === tools[request.name].role && task.agent_profile?.id === request.profile_id
      && task.agent_profile.revision === request.profile_revision)) {
    throw new Error("启动回执与提案授权不一致。请先核对协作记录，避免重复提交。");
  }
}

export const toolOutcome = {
  requested: "本轮允许指定任务提交一份待审提案。",
  not_executed: "提案工具未执行。请核对任务状态，重新发起时需再次授权。",
  declined: "指定任务未建议修改，可查看任务中的说明。",
  conflict: "建议与已有决定或目标版本冲突，未创建提案。",
  unchanged: "建议稿与原文相同，未创建提案。",
  created: "已提交待审提案。创建时未修改作品，审批状态见收件箱。",
} as const;
