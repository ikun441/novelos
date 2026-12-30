import type { MapContextPage, MapLocation, MapMaterial, MapSummary, RunContextPreview, WorldMapSelection } from "./api";
import type { RunContextDraft } from "./research-context";

type Profile = { id: string; revision: number; novel_id: string | null; name: string; enabled: boolean; capabilities: string[] };
export const mapObjectLimit = 32;
export const mapPageSize = 20;

function validIdentifier(value: string) {
  return typeof value === "string" && !!value.trim() && !value.includes("\0") && Array.from(value).length <= 120;
}

function validRevision(value: number) {
  return Number.isSafeInteger(value) && value > 0;
}

export function mapRecipientsFor(novelId: string, models: (Profile | undefined)[]) {
  return contextRecipientsFor(novelId, models, "read_world_map");
}

export function contextRecipientsFor(novelId: string, models: (Profile | undefined)[], capability: string) {
  const readers = new Map<string, Profile>();
  for (const profile of models) {
    if (novelId && profile?.enabled && validIdentifier(profile.id) && validRevision(profile.revision) &&
        (profile.novel_id === null || profile.novel_id === novelId) && profile.capabilities.includes(capability)) {
      readers.set(profile.id, profile);
    }
  }
  return {
    names: Array.from(readers.values(), profile => profile.name),
    expected: Object.fromEntries(Array.from(readers.values(), profile => [profile.id, profile.revision])),
  };
}

function validLocation(item: MapLocation, width: number, height: number) {
  if (!item || typeof item.name !== "string" || !item.name.trim()) return false;
  const inside = (horizontal: number, vertical: number) => Number.isFinite(horizontal) && horizontal >= 0 && horizontal <= width &&
    Number.isFinite(vertical) && vertical >= 0 && vertical <= height;
  if (item.kind === "marker") return inside(item.x, item.y);
  if (item.kind !== "polygon" || !item.bounds) return false;
  const { left, top, right, bottom } = item.bounds;
  return inside(left, top) && inside(right, bottom) && left <= right && top <= bottom;
}

function validCanvas(value: Pick<MapMaterial, "width" | "height">) {
  return [value.width, value.height].every(size => Number.isInteger(size) && size >= 100 && size <= 10000);
}

export function checkMapDirectory(rows: MapSummary[], novelId: string) {
  if (!novelId || !Array.isArray(rows) || rows.some(row => !row || row.novel_id !== novelId || !validIdentifier(row.id) ||
    !validRevision(row.revision) || typeof row.name !== "string" || !row.name.trim()) || new Set(rows.map(row => row.id)).size !== rows.length) {
    throw new Error("地图目录与当前作品不符，请刷新列表。");
  }
}

export function checkMapPage(page: MapContextPage, map: MapSummary, offset: number) {
  if (!page || page.novel_id !== map.novel_id || page.map_id !== map.id || page.revision !== map.revision ||
      page.name !== map.name || !validCanvas(page) || page.offset !== offset || !Number.isInteger(page.total) ||
      page.total < 0 || page.total > 100000 || !Array.isArray(page.items) ||
      page.items.length !== Math.max(0, Math.min(mapPageSize, page.total - offset)) ||
      page.items.some(item => !validLocation(item, page.width, page.height) || !validIdentifier(item.id)) ||
      new Set(page.items.map(item => item.id)).size !== page.items.length) {
    throw new Error("地图对象或版本与当前目录不符，请刷新列表。");
  }
}

export function locationLabel(item: MapLocation) {
  if (item.kind === "marker") return "地点 · (" + item.x + ", " + item.y + ")";
  const { left, top, right, bottom } = item.bounds;
  return "区域 · (" + left + ", " + top + ") 至 (" + right + ", " + bottom + ")";
}

export function toggleMapObject(draft: RunContextDraft, novelId: string, page: MapContextPage, id: string, allowed: boolean) {
  const current = draft.world_map;
  if (!novelId || page.novel_id !== novelId || !validIdentifier(page.map_id) || !validRevision(page.revision) ||
      !validIdentifier(id) || !page.items.some(item => item.id === id) ||
      (current && (current.map_id !== page.map_id || current.revision !== page.revision))) return draft;
  if (current?.object_ids.includes(id)) return removeMapObject(draft, id);
  if (!allowed || (current?.object_ids.length ?? 0) >= mapObjectLimit) return draft;
  return { ...draft, world_map: {
    map_id: page.map_id, revision: page.revision, object_ids: [...(current?.object_ids ?? []), id],
  } };
}

export function removeMapObject(draft: RunContextDraft, id: string): RunContextDraft {
  const current = draft.world_map;
  if (!current?.object_ids.includes(id)) return draft;
  const object_ids = current.object_ids.filter(item => item !== id);
  return { ...draft, world_map: object_ids.length ? { ...current, object_ids } : null };
}

export function onlyMap(draft: RunContextDraft): RunContextDraft {
  return draft.world_map ? {
    ...draft, mode: "selected", chapter_ids: [], entity_ids: [], anchor_chapter_id: null, decision_ids: [],
    plot_line_ids: [], include_plot_graph: false, time_range: null, researchChoices: [],
    ...(draft.chapter_versions?.length ? { chapter_versions: [] } : {}),
  } : draft;
}

export function mapSelectionProblem(draft: RunContextDraft, recipients: string[], preview?: RunContextPreview, material?: MapMaterial) {
  const selected = draft.world_map;
  const reference = preview?.selection.world_map;
  const sources = preview?.selected.filter(item => item.type === "world_map") ?? [];
  const mismatch = "地图与预览不一致，请刷新预览或清空后重新勾选。";
  if (!selected) return reference || sources.length || preview?.map_snapshot ? mismatch : "";
  if (!validSelection(selected)) return "请选择同一张地图中 1 至 32 个不同的区域或地点。";
  if (!recipients.length) return "请为参与角色选择有可用模型且获准读取世界地图的档案，或清空地图选择。";
  if (!preview?.can_run) return "";
  if (!reference || !validSelection(reference) || reference.map_id !== selected.map_id || reference.revision !== selected.revision ||
      reference.object_ids.length !== selected.object_ids.length || selected.object_ids.some((id, index) => id !== reference.object_ids[index]) ||
      !/^[0-9a-f]{64}$/.test(preview.map_snapshot ?? "") || sources.length !== 1 || sources[0].id !== selected.map_id ||
      !material || material.revision !== selected.revision || sources[0].title !== material.name || !validCanvas(material) ||
      !Array.isArray(material.objects) || material.objects.length !== selected.object_ids.length ||
      !material.objects.every(item => validLocation(item, material.width, material.height))) return mismatch;
  if (draft.mode === "selected" && !draft.chapter_ids.length && (preview.selection.anchor_chapter_id ||
    preview.selection.chapter_ids.length || preview.selected.some(source => source.type === "chapter"))) return "预览包含未选择的章节，请刷新预览。";
  return "";
}

function validSelection(selection: WorldMapSelection) {
  const ids = selection.object_ids;
  return validIdentifier(selection.map_id) && validRevision(selection.revision) && Array.isArray(ids) && ids.length > 0 &&
    ids.length <= mapObjectLimit && new Set(ids).size === ids.length && ids.every(validIdentifier);
}
