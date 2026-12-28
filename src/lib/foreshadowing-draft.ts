import type { ForeshadowingInput, ForeshadowingRecord, ForeshadowingTarget } from "./api";

const fields = ["title", "description", "setup_chapter_id", "setup_paragraph", "surface_meaning", "true_meaning",
  "planned_resolution_chapter_id", "actual_resolution_chapter_id", "status", "importance", "notes"] as const;
const targetTypes: ForeshadowingTarget[] = ["entity", "story_event", "timeline", "plot_node", "plot_line"];
type TargetOption = { value: string; label: string };

export function foreshadowDraft(record: ForeshadowingInput): ForeshadowingInput {
  const result = Object.fromEntries(fields.map(field => [field, record[field]]));
  return { ...result, links: record.links.map(({ target_type, target_id, relation }) => ({ target_type, target_id, relation })) } as ForeshadowingInput;
}

export function foreshadowChanged(initial: ForeshadowingInput, draft: ForeshadowingInput) {
  return JSON.stringify(foreshadowDraft(initial)) !== JSON.stringify(foreshadowDraft(draft));
}

export function foreshadowSaved(record: ForeshadowingRecord, novelId: string, id: string | null, revision: number | null) {
  if (!record || record.novel_id !== novelId || !record.id?.trim() || (id !== null && record.id !== id) ||
      !Number.isSafeInteger(record.revision) || record.revision !== (revision === null ? 1 : revision + 1)) {
    throw new Error("保存回执与本书、伏笔或编辑版本不符，请核对已保存记录后重试。");
  }
  return record;
}

export function availableForeshadowLink(links: ForeshadowingInput["links"], options: Partial<Record<ForeshadowingTarget, TargetOption[]>>) {
  if (links.length >= 100) return null;
  for (const target_type of targetTypes) {
    const target = options[target_type]?.find(option => !links.some(link => link.target_type === target_type && link.target_id === option.value));
    if (target) return { target_type, target_id: target.value, relation: "关联" };
  }
  return null;
}
