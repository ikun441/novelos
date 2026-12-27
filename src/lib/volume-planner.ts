export const volumeLimit = 500;
export const chapterPageSize = 30;
export type VolumeChapter = { id: string; title: string; position: number; revision: number; status: string };
export type ChapterView = VolumeChapter & { ordinal: number };
type VolumeFields = { title: string; summary: string; chapter_ids: string[] };
export type VolumeSnapshot = {
  novel_id: string;
  structure_revision: number;
  volumes: (VolumeFields & { id: string; novel_id: string })[];
  chapters: VolumeChapter[];
};
export type VolumeDraft = VolumeFields & { key: string; id?: string };
export type VolumePlan = { novelId: string; revision: number; volumes: VolumeDraft[]; chapters: ChapterView[] };
export type ChapterScope = "all" | "current" | "unassigned" | "selected";

const validId = (id: string) => typeof id === "string" && !!id.trim() && !id.includes("\0") && pointCount(id) <= 120;
const validRevision = (value: number) => Number.isSafeInteger(value) && value > 0;
const sameIds = (left: string[], right: string[]) => left.length === right.length && left.every((id, index) => id === right[index]);

export function volumePath(novelId: string) {
  if (!novelId.trim()) throw new Error("请先选择作品。");
  return "/novels/" + encodeURIComponent(novelId) + "/volumes";
}

export function pointCount(value: string) {
  let size = 0;
  for (let offset = 0; offset < value.length; size++) offset += value.codePointAt(offset)! > 0xffff ? 2 : 1;
  return size;
}

export function volumeProblems(volumes: VolumeDraft[]) {
  const counts = new Map<string, number>();
  const problems = new Map<string, string>();
  for (const { title } of volumes) counts.set(title.trim(), (counts.get(title.trim()) ?? 0) + 1);
  for (const { key, title, summary } of volumes) {
    if (!title.trim() || (title.length > 100 && pointCount(title) > 100)) problems.set(key, "卷名须为 1 至 100 个字符。");
    else if (title.includes("\0")) problems.set(key, "卷名不能包含空字符。");
    else if (counts.get(title.trim())! > 1) problems.set(key, "同一作品内卷名不能重复。");
    else if (summary.includes("\0")) problems.set(key, "摘要不能包含空字符。");
    else if (summary.length > 4000 && pointCount(summary) > 4000) problems.set(key, "摘要最多 4,000 个字符。");
  }
  return problems;
}

export function chapterOwners(volumes: VolumeDraft[]) {
  const owners = new Map<string, string>();
  for (const volume of volumes) {
    for (const id of volume.chapter_ids) {
      if (owners.has(id)) throw new Error("同一章节不能重复分卷。");
      owners.set(id, volume.key);
    }
  }
  return owners;
}

function orderedVolumes(volumes: VolumeDraft[], chapters: ChapterView[], owners: Map<string, string>) {
  const groups = new Map(volumes.map(volume => [volume.key, [] as string[]]));
  let assigned = 0;
  for (const { id } of chapters) {
    const key = owners.get(id);
    if (key === undefined) continue;
    const ids = groups.get(key);
    if (!ids) throw new Error("未找到分配目标卷。");
    ids.push(id);
    assigned++;
  }
  if (assigned !== owners.size) throw new Error("章节不存在或不属于当前作品。");
  return volumes.map(volume => ({ ...volume, chapter_ids: groups.get(volume.key)! }));
}

export function readVolumePlan(snapshot: VolumeSnapshot, novelId: string): VolumePlan {
  if (snapshot?.novel_id !== novelId || !validRevision(snapshot.structure_revision) || !Array.isArray(snapshot.chapters) ||
      !Array.isArray(snapshot.volumes) || snapshot.volumes.length > volumeLimit) throw new Error("卷结构无效或与当前作品不符。");
  if (snapshot.chapters.some(chapter => !chapter || !validId(chapter.id) || !Number.isSafeInteger(chapter.position) ||
      !validRevision(chapter.revision) || typeof chapter.title !== "string" || typeof chapter.status !== "string") ||
      new Set(snapshot.chapters.map(chapter => chapter.id)).size !== snapshot.chapters.length) throw new Error("章节目录无效，请刷新。");
  const chapters = [...snapshot.chapters].sort((left, right) => left.position - right.position).map((chapter, index) => ({
    id: chapter.id, title: chapter.title, status: chapter.status, position: chapter.position, revision: chapter.revision, ordinal: index + 1,
  }));
  const volumes = snapshot.volumes.map(volume => {
    if (!volume || volume.novel_id !== novelId || !validId(volume.id) || typeof volume.title !== "string" ||
        typeof volume.summary !== "string" || !Array.isArray(volume.chapter_ids)) throw new Error("卷信息无效或与当前作品不符。");
    return { key: "saved:" + volume.id, id: volume.id, title: volume.title, summary: volume.summary, chapter_ids: volume.chapter_ids };
  });
  if (new Set(volumes.map(volume => volume.key)).size !== volumes.length || volumeProblems(volumes).size) {
    throw new Error("卷名、编号或摘要无效，请核对目录。");
  }
  return { novelId, revision: snapshot.structure_revision, chapters, volumes: orderedVolumes(volumes, chapters, chapterOwners(volumes)) };
}

export function newVolume(volumes: VolumeDraft[]): VolumeDraft {
  if (volumes.length >= volumeLimit) throw new Error("每部作品最多 500 卷。");
  const used = new Set(volumes.map(volume => volume.key));
  let index = 1;
  while (used.has("new:" + index)) index++;
  return { key: "new:" + index, title: "", summary: "", chapter_ids: [] };
}

export function moveVolume(volumes: VolumeDraft[], key: string, index: number) {
  const from = volumes.findIndex(volume => volume.key === key);
  if (from < 0 || from === index || !Number.isInteger(index) || index < 0 || index >= volumes.length) return volumes;
  const next = [...volumes];
  next.splice(index, 0, ...next.splice(from, 1));
  return next;
}

export function removeVolume(volumes: VolumeDraft[], key: string) {
  return volumes.filter(volume => volume.key !== key);
}

export function assignChapters(volumes: VolumeDraft[], chapters: ChapterView[], selection: ReadonlySet<string>, target: string | null) {
  if (target !== null && !volumes.some(volume => volume.key === target)) throw new Error("请选择目标卷。");
  const known = new Set(chapters.map(chapter => chapter.id));
  const owners = chapterOwners(volumes);
  for (const id of selection) {
    if (!known.has(id)) throw new Error("所选章节不属于当前目录。");
    if (target === null) owners.delete(id);
    else owners.set(id, target);
  }
  return orderedVolumes(volumes, chapters, owners);
}

export function filterChapters(chapters: ChapterView[], owners: ReadonlyMap<string, string>, scope: ChapterScope,
  active: string | null, selection: ReadonlySet<string>, query: string) {
  const word = query.trim().toLowerCase().replace(/\s+/g, "");
  return chapters.filter(chapter => {
    if (scope === "current" && owners.get(chapter.id) !== active) return false;
    if (scope === "unassigned" && owners.has(chapter.id)) return false;
    if (scope === "selected" && !selection.has(chapter.id)) return false;
    return !word || `第${chapter.ordinal}章${chapter.title}`.toLowerCase().replace(/\s+/g, "").includes(word);
  });
}

export function toggleChapters(selection: ReadonlySet<string>, chapters: ChapterView[], checked: boolean) {
  const next = new Set(selection);
  for (const { id } of chapters) {
    if (checked) next.add(id);
    else next.delete(id);
  }
  return next;
}

function sameVolume(before: VolumeDraft, after: VolumeDraft) {
  return before.title === after.title && before.summary === after.summary && sameIds(before.chapter_ids, after.chapter_ids);
}

export function volumesChanged(base: VolumePlan, draft: VolumeDraft[]) {
  return draft.length !== base.volumes.length || draft.some((volume, index) => {
    const before = base.volumes[index];
    return before.key !== volume.key || !sameVolume(before, volume);
  });
}

export function volumePayload(base: VolumePlan, draft: VolumeDraft[]) {
  if (!validRevision(base.revision)) throw new Error("目录版本无效，请重新核对。");
  if (draft.length > volumeLimit) throw new Error("每部作品最多 500 卷。");
  const problems = volumeProblems(draft);
  if (problems.size) throw new Error(problems.values().next().value);
  const saved = new Map(base.volumes.map(volume => [volume.key, volume.id]));
  if (new Set(draft.map(volume => volume.key)).size !== draft.length || draft.some(volume => !volume.key || saved.get(volume.key) !== volume.id)) {
    throw new Error("卷编号重复或不属于当前目录。");
  }
  return {
    structure_revision: base.revision,
    volumes: orderedVolumes(draft, base.chapters, chapterOwners(draft)).map(({ id, title, summary, chapter_ids }) => ({
      ...(id === undefined ? {} : { id }), title: title.trim(), summary, chapter_ids,
    })),
  };
}

export function matchesSavedPlan(plan: VolumePlan, draft: VolumeDraft[]) {
  return plan.volumes.length === draft.length && draft.every((volume, index) => {
    const saved = plan.volumes[index];
    return (volume.id === undefined || volume.id === saved.id) && sameVolume({ ...volume, title: volume.title.trim() }, saved);
  });
}

export function mergeVolumeDraft(base: VolumePlan, draft: VolumeDraft[], latest: VolumePlan) {
  if (base.novelId !== latest.novelId || latest.revision <= base.revision) throw new Error("只能合并同一本书的较新目录。");
  if (matchesSavedPlan(latest, draft)) return latest.volumes;
  const original = new Map(base.volumes.map(volume => [volume.key, volume]));
  const remote = new Map(latest.volumes.map(volume => [volume.key, volume]));
  const merged = new Map<string, VolumeDraft>();
  for (const local of draft) {
    const before = original.get(local.key);
    const current = remote.get(local.key);
    if (!before) merged.set(local.key, local);
    else if (current) merged.set(local.key, {
      ...current,
      title: local.title === before.title ? current.title : local.title,
      summary: local.summary === before.summary ? current.summary : local.summary,
    });
    else if (!sameVolume(before, local)) merged.set(local.key, {
      key: local.key, title: local.title, summary: local.summary, chapter_ids: [],
    });
  }
  for (const volume of latest.volumes) if (!original.has(volume.key)) merged.set(volume.key, volume);
  const localOrder = draft.filter(volume => remote.has(volume.key)).map(volume => volume.key);
  const baseOrder = base.volumes.filter(volume => merged.has(volume.key) && remote.has(volume.key)).map(volume => volume.key);
  const reordered = !sameIds(localOrder, baseOrder);
  let slot = 0;
  const order = latest.volumes.filter(volume => merged.has(volume.key)).map(volume =>
    reordered && original.has(volume.key) ? localOrder[slot++] : volume.key);
  let anchor = order.length;
  for (let index = draft.length - 1; index >= 0; index--) {
    const { key } = draft[index];
    if (remote.has(key)) anchor = order.indexOf(key);
    else if (merged.has(key)) order.splice(anchor, 0, key);
  }
  const previousOwners = chapterOwners(base.volumes);
  const localOwners = chapterOwners(draft);
  const latestOwners = chapterOwners(latest.volumes);
  const owners = new Map<string, string>();
  for (const { id } of latest.chapters) {
    const local = localOwners.get(id);
    const key = local !== previousOwners.get(id) ? local : latestOwners.get(id);
    if (key && merged.has(key)) owners.set(id, key);
  }
  return orderedVolumes(order.map(key => merged.get(key)!), latest.chapters, owners);
}
