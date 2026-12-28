import type { TimelineConflict } from "./api";

export function timelineReferenceRoles(targetType: "entity" | "chapter", entityKind?: string) {
  const relations = ["关联"];
  if (targetType === "entity" && entityKind === "角色") relations.push("参与人物", "出生人物", "死亡人物", "移动人物");
  if (targetType === "entity" && ["地理", "地点", "区域", "国家", "城市"].includes(entityKind ?? "")) relations.push("发生地点", "出发地点", "到达地点");
  return relations.map((relation) => ({ value: relation, label: relation }));
}

export function orderedTimelineConflicts(conflicts: readonly TimelineConflict[]): TimelineConflict[] {
  const rank = { error: 0, warning: 1, info: 2 };
  return [...conflicts].sort((first, second) => rank[first.severity] - rank[second.severity]);
}

export function timelineConflictTargets<EventRecord extends { id: string; title: string; novel_id: string }>(conflict: TimelineConflict, events: readonly EventRecord[], novelId: string) {
  const unique = new Set(conflict.event_ids);
  return events.filter((event) => event.novel_id === novelId && unique.has(event.id));
}
