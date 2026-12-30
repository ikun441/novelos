import type {
  Chapter, Entity, PlotNodeRecord, StoryEventRecord, StoryTimelineRecord,
} from "./api";
import type { CharacterWorkspaceData } from "./character-workspace";

export type StoryDirectory = {
  events: StoryEventRecord[];
  timelines: StoryTimelineRecord[];
  nodes: PlotNodeRecord[];
};
export const eventKinds = ["事件", "剧情事件", "剧情节点"];
export const placeKinds = ["地理", "地点", "区域", "城市", "国家"];
export const factionKinds = ["阵营", "组织", "势力"];
export const traitLabels = {
  openness: "开放性", conscientiousness: "尽责性", extraversion: "外向性", agreeableness: "宜人性", neuroticism: "情绪敏感度",
};

type Source = PlotNodeRecord | StoryEventRecord;

export function characterReference(source: Source, id: string) {
  return source.references.find(ref => ref.target_type === "entity" && ref.target_id === id);
}

export function participationUpdate(source: Source, character: Pick<Entity, "id" | "novel_id">, adding: boolean) {
  if (source.novel_id !== character.novel_id) throw new Error("只能关联同一作品的记录。");
  if (Boolean(characterReference(source, character.id)) === adding) throw new Error("人物关联已变化，请刷新后重试。");
  const node = "level" in source;
  if (adding && source.references.length >= (node ? 50 : 200)) throw new Error("该记录的关联数已达上限。");
  const references = source.references
    .filter(ref => ref.target_type !== "entity" || ref.target_id !== character.id)
    .map(({ target_type, target_id, relation, evidence }) => ({ target_type, target_id, relation, evidence }));
  if (adding) references.push({ target_type: "entity", target_id: character.id, relation: "参与人物", evidence: "" });
  const { revision, title } = source;
  if (node) {
    const { summary, kind, level, position, status, author_notes, agent_notes, plot_logic, creative_intent } = source;
    return { revision, title, summary, kind, level, position, status, author_notes, agent_notes, plot_logic, creative_intent, references };
  }
  const { description, world_time, narrative_time, author_time, narrative_mode, world_time_order, narrative_order } = source;
  return { revision, title, description, world_time, narrative_time, author_time, narrative_mode, world_time_order, narrative_order, references };
}

export function sourceChapterIds(item: Source) {
  return item.references.filter(ref => ref.target_type === "chapter").map(ref => ref.target_id);
}

export function eventAnchors(event: StoryEventRecord, entities: Entity[], chapters: Chapter[]) {
  const chapterIds = new Set(chapters.filter(item => item.novel_id === event.novel_id).map(item => item.id));
  const sourceChapters = sourceChapterIds(event).filter(id => chapterIds.has(id));
  const refs = new Set(event.references.filter(ref => ref.target_type === "entity").map(ref => ref.target_id));
  const events = entities.filter(item => item.novel_id === event.novel_id && eventKinds.includes(item.kind) && refs.has(item.id));
  return {
    story_time: event.world_time.length <= 120 ? event.world_time : "",
    chapter_id: sourceChapters.length === 1 ? sourceChapters[0] : null,
    event_entity_id: events.length === 1 ? events[0].id : null,
  };
}

export function storyForCharacter(workspace: CharacterWorkspaceData, directory: StoryDirectory, chapters: Chapter[]) {
  const { character, state, appearances, knowledge, history, relationships } = workspace;
  const { id, novel_id } = character;
  const lines = directory.timelines.filter(line => line.novel_id === novel_id && line.kind === "character" && line.scope_id === id);
  const memberships = new Map<string, string[]>();
  for (const line of lines) {
    for (const event of line.events) {
      memberships.set(event.id, [...(memberships.get(event.id) ?? []), line.name]);
    }
  }
  const events = directory.events.filter(event =>
    event.novel_id === novel_id && (memberships.has(event.id) || characterReference(event, id)),
  ).sort((a, b) => (a.world_time_order ?? Infinity) - (b.world_time_order ?? Infinity)
    || (a.narrative_order ?? Infinity) - (b.narrative_order ?? Infinity) || a.title.localeCompare(b.title, "zh-CN"));
  const eventIds = new Set(events.map(item => item.id));
  const lineIds = new Set(lines.map(line => line.id));
  const nodes = directory.nodes.filter(node => node.novel_id === novel_id && (characterReference(node, id)
    || node.references.some(ref => (ref.target_type === "story_event" && eventIds.has(ref.target_id))
      || (ref.target_type === "timeline" && lineIds.has(ref.target_id)))));
  const chaptersById = new Map<string, Set<string>>();
  function addChapter(chapterId: unknown, reason: string) {
    if (typeof chapterId !== "string" || !chapterId) return;
    if (!chaptersById.has(chapterId)) chaptersById.set(chapterId, new Set());
    chaptersById.get(chapterId)?.add(reason);
  }
  const entityLinks = new Map<string, Set<string>>();
  function addEntity(entityId: unknown, reason: string) {
    if (typeof entityId !== "string" || !entityId) return;
    if (!entityLinks.has(entityId)) entityLinks.set(entityId, new Set());
    entityLinks.get(entityId)?.add(reason);
  }
  character.relationships.forEach(ref => {
    if (ref.target_type === "chapter") addChapter(ref.target_id, ref.relation);
    else addEntity(ref.target_id, ref.relation);
  });
  for (const key of Object.keys(traitLabels) as (keyof typeof traitLabels)[]) {
    addChapter(character.ocean?.[key]?.chapter_id, traitLabels[key] + "证据");
  }
  addChapter(state.trigger_chapter_id, "当前状态");
  addChapter(state.next_appearance_chapter_id, "预计出场");
  addEntity(state.recent_event_entity_id, "最近事件");
  for (const item of history) {
    if (item.record_type === "state" && item.revision !== state.revision) {
      addChapter(item.snapshot.trigger_chapter_id, "状态 v" + item.revision);
      addEntity(item.snapshot.recent_event_entity_id, "状态 v" + item.revision);
    }
  }
  for (const item of appearances) {
    const reason = item.appearance_type === "actual" ? "已出场" : "计划出场";
    addChapter(item.chapter_id, reason);
    addEntity(item.event_entity_id, reason);
  }
  for (const item of knowledge) {
    addChapter(item.source_chapter_id, "信息来源 · " + item.title);
    if (item.target_type === "chapter") addChapter(item.target_id, "知识边界 · " + item.title);
    if (item.target_type === "entity") addEntity(item.target_id, "知识边界");
  }
  relationships.forEach(item => addEntity(item.event_entity_id, "关系变化 · " + item.relation_type));
  nodes.forEach(node => sourceChapterIds(node).forEach(chapterId => addChapter(chapterId, "节点 · " + node.title)));
  events.forEach(event => sourceChapterIds(event).forEach(chapterId => addChapter(chapterId, "事件 · " + event.title)));
  const related = chapters.filter(chapter => chapter.novel_id === novel_id && chaptersById.has(chapter.id))
    .sort((a, b) => a.position - b.position)
    .map(chapter => ({ chapter, reasons: [...(chaptersById.get(chapter.id) ?? [])] }));
  return { lines, memberships, events, nodes, related, entityLinks };
}

export const statePresets = [
  ["trust", "信任程度"], ["guard", "戒备程度"], ["fear", "恐惧程度"], ["anger", "愤怒程度"],
  ["belonging", "归属感"], ["identity", "自我认同"], ["revenge", "复仇意愿"], ["resolve", "目标坚定程度"],
] as const;
