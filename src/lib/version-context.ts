import type { ChapterVersionOptions, ChapterVersionSelection, RunContextPreview } from "./api";
import type { RunContextDraft } from "./research-context";

export const versionLimit = 8;
export const versionPageSize = 20;

function validIdentifier(value: string) {
  return typeof value === "string" && !!value.trim() && !value.includes("\0") && Array.from(value).length <= 120;
}

function validVersion(item: ChapterVersionSelection) {
  return item && validIdentifier(item.id) && validIdentifier(item.chapter_id) && Number.isSafeInteger(item.revision) && item.revision > 0;
}

export function checkVersionPage(page: ChapterVersionOptions, chapterId: string, offset: number) {
  if (!page || page.chapter_id !== chapterId || page.offset !== offset || !Number.isSafeInteger(page.total) || page.total < 0 ||
      !Array.isArray(page.items) || page.items.length !== Math.max(0, Math.min(versionPageSize, page.total - offset)) ||
      new Set(page.items.map(item => item?.id)).size !== page.items.length ||
      page.items.some((item, index) => !validVersion(item) || item.chapter_id !== chapterId || typeof item.title !== "string" ||
        (index !== 0 && item.revision >= page.items[index - 1].revision))) {
    throw new Error("历史版本目录与所选章节不符，请刷新。");
  }
}

export function onlyVersions(draft: RunContextDraft): RunContextDraft {
  return { ...draft, mode: "selected", anchor_chapter_id: null, chapter_ids: [], entity_ids: [], decision_ids: [],
    plot_line_ids: [], include_plot_graph: false, time_range: null, world_map: null, researchChoices: [] };
}

export function versionSelectionProblem(draft: RunContextDraft, recipients: string[], preview?: RunContextPreview) {
  const choices = draft.chapter_versions ?? [];
  if (choices.length > versionLimit || new Set(choices.map(item => item.id)).size !== choices.length || choices.some(item => !validVersion(item))) {
    return "请选择最多 8 个不同的章节历史版本。";
  }
  if (choices.length && !recipients.length) return "请选择有可用模型且获准读取章节历史的参与档案，或清空历史版本选择。";
  if (!preview?.can_run) return "";
  const confirmed = preview.selection.chapter_versions ?? [];
  const sources = preview.selected.filter(item => item.type === "chapter_version");
  if (choices.length !== confirmed.length || choices.length !== sources.length ||
      (choices.length ? !/^[0-9a-f]{64}$/.test(preview.version_snapshot ?? "") : !!preview.version_snapshot) ||
      choices.some((choice, index) => choice.id !== sources[index]?.id || choice.id !== confirmed[index]?.id ||
        choice.chapter_id !== confirmed[index].chapter_id || choice.revision !== confirmed[index].revision)) {
    return "章节历史与预览不一致，请刷新预览或重新勾选旧稿。";
  }
  if (choices.length && draft.mode === "selected" && !draft.chapter_ids.length &&
      (preview.selection.anchor_chapter_id || preview.selection.chapter_ids.length || preview.selected.some(item => item.type === "chapter"))) {
    return "预览包含未选择的章节现稿，请刷新预览。";
  }
  return "";
}
