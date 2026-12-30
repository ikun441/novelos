import type { RunContextPreview, RunContextSelection } from "./api";
import type { ResearchPage, ResearchSummary } from "./research";

export const researchLimit = 8;
export type ResearchChoice = Pick<ResearchSummary, "id" | "novel_id" | "revision" | "title" | "status"> & { stale?: boolean };
export type RunContextDraft = Omit<RunContextSelection, "research_documents"> & { researchChoices: ResearchChoice[] };

function validChoice(item: ResearchChoice, novelId: string) {
  return !!novelId && item.novel_id === novelId && typeof item.id === "string" && !!item.id.trim() &&
    !item.id.includes("\0") && Array.from(item.id).length <= 120 && Number.isSafeInteger(item.revision) && item.revision > 0 &&
    (item.status === "external" || item.status === "pending");
}

function selectionIssue(novelId: string, choices: ResearchChoice[]) {
  if (choices.length > researchLimit) return "本轮最多选择 8 份研究资料。";
  if (new Set(choices.map(item => item.id)).size !== choices.length) return "研究资料不能重复选择。";
  if (choices.some(item => !validChoice(item, novelId))) return "研究资料无效或不属于当前作品，请移除后重新勾选。";
  if (choices.some(item => item.stale)) return "有研究资料已过期或已删除，请移除后重新勾选最新修订。";
  return "";
}

export function toggleResearchChoice(novelId: string, choices: ResearchChoice[], item: ResearchChoice, recipients: string[]) {
  if (!validChoice(item, novelId)) return choices;
  if (choices.some(choice => choice.id === item.id)) return choices.filter(choice => choice.id !== item.id);
  if (item.stale || !recipients.length || choices.length >= researchLimit) return choices;
  const { id, novel_id, revision, title, status } = item;
  return [...choices, { id, novel_id, revision, title, status }];
}

export function checkResearchRevisions(draft: RunContextDraft, page: ResearchPage, unfiltered: boolean): RunContextDraft {
  const complete = unfiltered && page.total === page.items.length;
  let changed = false;
  const researchChoices = draft.researchChoices.map(choice => {
    if (choice.stale || choice.novel_id !== page.novel_id) return choice;
    const latest = page.items.find(item => item.id === choice.id && item.novel_id === choice.novel_id);
    if (latest ? latest.revision === choice.revision : !complete) return choice;
    changed = true;
    return { ...choice, stale: true };
  });
  return changed ? { ...draft, researchChoices } : draft;
}

export function onlyResearch(draft: RunContextDraft): RunContextDraft {
  return {
    ...draft, mode: "selected", anchor_chapter_id: null, chapter_ids: [], entity_ids: [],
    decision_ids: [], plot_line_ids: [], include_plot_graph: false, time_range: null, world_map: null,
    ...(draft.chapter_versions?.length ? { chapter_versions: [] } : {}),
  };
}

export function runContextSelection(novelId: string, draft: RunContextDraft): RunContextSelection {
  const { researchChoices, ...selection } = draft;
  const research_documents = selectionIssue(novelId, researchChoices) ? [] : researchChoices.map(({ id, revision }) => ({ id, revision }));
  if ((researchChoices.length || selection.world_map || selection.chapter_versions?.length) && selection.mode === "selected" && !selection.chapter_ids.length) {
    selection.anchor_chapter_id = null;
  }
  return { ...selection, research_documents };
}

export function researchSelectionProblem(novelId: string, draft: RunContextDraft, recipients: string[], preview?: RunContextPreview) {
  const choices = draft.researchChoices;
  const issue = selectionIssue(novelId, choices);
  if (issue) return issue;
  if (choices.length && !recipients.length) return "请为参与角色选择有可用模型且获准读取研究资料正文的档案，或清空已选资料。";
  if (!preview?.can_run) return "";
  const confirmed = preview.selection.research_documents ?? [];
  const sources = preview.selected.filter(item => item.type === "research_document");
  if (confirmed.length !== choices.length || sources.length !== choices.length || choices.some(choice =>
    !confirmed.some(item => item.id === choice.id && item.revision === choice.revision) ||
    !sources.some(item => item.id === choice.id))) return "研究资料与预览不一致，请刷新预览或移除后重新勾选。";
  if (choices.length && draft.mode === "selected" && !draft.chapter_ids.length &&
    (preview.selection.anchor_chapter_id || preview.selection.chapter_ids.length || preview.selected.some(item => item.type === "chapter"))) {
    return "预览包含未选择的章节，请刷新预览。";
  }
  return "";
}
