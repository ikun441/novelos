"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, ArrowDown, ArrowUp, CheckCircle2, Clock3, Info, Plus, RefreshCw, Trash2, X } from "lucide-react";
import { CreateButton } from "@/components/create-button";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import {
  api,
  type NovelDetail,
  type StoryEventRecord,
  type StoryEventReferenceInput,
  type StoryTimelineKind,
  type StoryTimelineRecord,
  type TimelineConflictReport,
} from "@/lib/api";

import { orderedTimelineConflicts, timelineConflictTargets, timelineReferenceRoles } from "@/lib/timeline-audit";

type EventDraft = {
  title: string;
  description: string;
  world_time: string;
  narrative_time: string;
  author_time: string;
  narrative_mode: StoryEventRecord["narrative_mode"];
  world_time_order: number | null;
  narrative_order: number | null;
  references: StoryEventReferenceInput[];
};

type PlotLineScope = { id: string; name: string; kind: string };

const emptyEvent: EventDraft = { title: "", description: "", world_time: "", narrative_time: "", author_time: "", narrative_mode: "linear", world_time_order: null, narrative_order: null, references: [] };
const timelineKinds: { value: StoryTimelineKind; label: string }[] = [
  { value: "global", label: "全局" },
  { value: "character", label: "人物" },
  { value: "location", label: "地点" },
  { value: "plotline", label: "剧情线" },
  { value: "event", label: "事件" },
  { value: "parallel", label: "平行线" },
];
const kindLabel = Object.fromEntries(timelineKinds.map((item) => [item.value, item.label])) as Record<StoryTimelineKind, string>;

function eventDraft(event: StoryEventRecord): EventDraft {
  return {
    title: event.title,
    description: event.description,
    world_time: event.world_time,
    narrative_time: event.narrative_time,
    author_time: event.author_time,
    narrative_mode: event.narrative_mode,
    world_time_order: event.world_time_order,
    narrative_order: event.narrative_order,
    references: event.references.map(({ target_type, target_id, relation, evidence }) => ({ target_type, target_id, relation, evidence })),
  };
}

export function StoryTimelineWorkspace({ novelId, onNotify }: { novelId: string; onNotify: (message: string) => void }) {
  const [detail, setDetail] = useState<NovelDetail | null>(null);
  const [events, setEvents] = useState<StoryEventRecord[]>([]);
  const [plotLines, setPlotLines] = useState<PlotLineScope[]>([]);
  const [timelines, setTimelines] = useState<StoryTimelineRecord[]>([]);
  const [timelineId, setTimelineId] = useState("");
  const [eventId, setEventId] = useState("");
  const [eventRevision, setEventRevision] = useState<number | null>(null);
  const [draft, setDraft] = useState<EventDraft>(emptyEvent);
  const [editorOpen, setEditorOpen] = useState(false);
  const [newEvent, setNewEvent] = useState(false);
  const [referenceType, setReferenceType] = useState<"entity" | "chapter">("entity");
  const [referenceTargetId, setReferenceTargetId] = useState("");
  const [referenceRelation, setReferenceRelation] = useState("关联");
  const [referenceEvidence, setReferenceEvidence] = useState("");
  const [timelineFormOpen, setTimelineFormOpen] = useState(false);
  const [timelineEditingId, setTimelineEditingId] = useState<string | null>(null);
  const [timelineName, setTimelineName] = useState("");
  const [timelineKind, setTimelineKind] = useState<StoryTimelineKind>("global");
  const [scopeId, setScopeId] = useState("");
  const [timelineDescription, setTimelineDescription] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [conflictReport, setConflictReport] = useState<TimelineConflictReport | null>(null);
  const [conflictsLoading, setConflictsLoading] = useState(false);
  const [conflictError, setConflictError] = useState("");
  const [allConflicts, setAllConflicts] = useState(false);
  const loadVersion = useRef(0);
  const auditVersion = useRef(0);
  const editorTitle = useRef<HTMLInputElement>(null);

  const refreshConflicts = useCallback(async () => {
    const version = ++auditVersion.current;
    setConflictsLoading(true); setConflictError("");
    try {
      const report = await api<TimelineConflictReport>("/novels/" + novelId + "/timeline-conflicts");
      if (version === auditVersion.current) setConflictReport(report.novel_id === novelId ? report : null);
    } catch (error) {
      if (version === auditVersion.current) {
        setConflictReport(null);
        setConflictError(error instanceof Error ? error.message : "时间一致性检查失败，请重试。");
      }
    } finally {
      if (version === auditVersion.current) setConflictsLoading(false);
    }
  }, [novelId]);

  const refresh = useCallback(async () => {
    const version = ++loadVersion.current;
    if (!novelId) {
      setDetail(null); setEvents([]); setTimelines([]); setLoading(false); return;
    }
    setLoadError(""); setLoading(true);
    try {
      const [novel, nextEvents, nextTimelines, nextPlotLines] = await Promise.all([
        api<NovelDetail>("/novels/" + novelId),
        api<StoryEventRecord[]>("/novels/" + novelId + "/story-events"),
        api<StoryTimelineRecord[]>("/novels/" + novelId + "/timelines"),
        api<PlotLineScope[]>("/novels/" + novelId + "/plot-lines"),
      ]);
      if (version !== loadVersion.current) return;
      setDetail(novel);
      setEvents(nextEvents);
      setTimelines(nextTimelines);
      setPlotLines(nextPlotLines);
      setTimelineId((current) => nextTimelines.some((timeline) => timeline.id === current)
        ? current : nextTimelines.find((timeline) => timeline.kind === "global")?.id ?? nextTimelines[0]?.id ?? "");
      setEventId((current) => nextEvents.some((event) => event.id === current) ? current : "");
      await refreshConflicts();
    } catch (error) {
      if (version === loadVersion.current) setLoadError(error instanceof Error ? error.message : "剧情事件载入失败。");
    } finally {
      if (version === loadVersion.current) setLoading(false);
    }
  }, [novelId, refreshConflicts]);

  useEffect(() => {
    void refresh();
    return () => { loadVersion.current += 1; auditVersion.current += 1; };
  }, [refresh]);

  useEffect(() => { if (editorOpen) editorTitle.current?.focus(); }, [editorOpen, eventId]);

  const activeTimeline = timelines.find((timeline) => timeline.id === timelineId) ?? null;
  const visibleEvents = activeTimeline?.events ?? events;
  const activeEvent = events.find((event) => event.id === eventId) ?? null;
  const memberIds = useMemo(() => new Set(activeTimeline?.events.map((event) => event.id) ?? []), [activeTimeline]);
  const unassignedEvents = activeTimeline ? events.filter((event) => !memberIds.has(event.id)) : [];
  const entities = useMemo(() => detail?.entities ?? [], [detail?.entities]);
  const chapters = detail?.chapters ?? [];
  const rankedConflicts = useMemo(() => orderedTimelineConflicts(conflictReport?.conflicts ?? []), [conflictReport]);
  const shownConflicts = allConflicts ? rankedConflicts : rankedConflicts.slice(0, 5);
  const relationOptions = timelineReferenceRoles(referenceType, entities.find((entity) => entity.id === referenceTargetId)?.kind);
  const relationIsPreset = relationOptions.some((option) => option.value === referenceRelation);

  const scopeOptions = useMemo(() => {
    if (timelineKind === "event") return events.map((event) => ({ value: event.id, label: event.title }));
    if (timelineKind === "plotline") {
      const options = plotLines.map((line) => ({ value: line.id, label: line.name + " · " + line.kind }));
      const legacyEntity = timelineEditingId && scopeId && !plotLines.some((line) => line.id === scopeId)
        ? entities.find((entity) => entity.id === scopeId)
        : undefined;
      if (legacyEntity) options.push({ value: legacyEntity.id, label: legacyEntity.name + " · 旧版关联" });
      return options;
    }
    let candidates = entities;
    if (timelineKind === "character") candidates = entities.filter((entity) => entity.kind === "角色");
    if (timelineKind === "location") candidates = entities.filter((entity) => ["地理", "地点", "区域", "国家", "城市"].includes(entity.kind));
    return candidates.map((entity) => ({ value: entity.id, label: entity.name }));
  }, [entities, events, plotLines, scopeId, timelineEditingId, timelineKind]);

  const referenceOptions = referenceType === "entity"
    ? entities.map((entity) => ({ value: entity.id, label: entity.name + " · " + entity.kind }))
    : chapters.map((chapter) => ({ value: chapter.id, label: chapter.title }));

  function openNewEvent() {
    setEventId(""); setEventRevision(null); setDraft(emptyEvent); setReferenceType("entity"); setReferenceTargetId("");
    setReferenceRelation("关联"); setReferenceEvidence(""); setNewEvent(true); setEditorOpen(true);
  }

  function openEvent(event: StoryEventRecord) {
    setEventId(event.id); setEventRevision(event.revision); setDraft(eventDraft(event)); setReferenceType("entity"); setReferenceTargetId("");
    setReferenceRelation("关联"); setReferenceEvidence(""); setNewEvent(false); setEditorOpen(true);
  }

  function addReference() {
    if (!referenceTargetId || draft.references.some((item) => item.target_type === referenceType && item.target_id === referenceTargetId)) return;
    setDraft((current) => ({ ...current, references: [...current.references, {
      target_type: referenceType, target_id: referenceTargetId, relation: referenceRelation.trim() || "关联", evidence: referenceEvidence.trim(),
    }] }));
    setReferenceTargetId(""); setReferenceEvidence("");
  }

  async function saveEvent() {
    if (!draft.title.trim()) { onNotify("请先填写事件名称。"); return; }
    setSaving(true);
    try {
      const payload = { ...draft, title: draft.title.trim() };
      let saved: StoryEventRecord;
      if (newEvent) {
        saved = await api<StoryEventRecord>("/novels/" + novelId + "/story-events", { method: "POST", body: JSON.stringify(payload) });
        if (activeTimeline) {
          try {
            await api<StoryTimelineRecord>("/timelines/" + activeTimeline.id + "/events", {
              method: "PUT",
              body: JSON.stringify({ revision: activeTimeline.revision, event_ids: [...activeTimeline.events.map((event) => event.id), saved.id] }),
            });
          } catch (error) {
            await refresh(); setEventId(saved.id); setEditorOpen(false);
            onNotify("事件已保存，但未加入时间线：" + (error instanceof Error ? error.message : "请重试。"));
            return;
          }
        }
      } else if (eventId && eventRevision !== null) {
        saved = await api<StoryEventRecord>("/story-events/" + eventId, {
          method: "PUT", body: JSON.stringify({ ...payload, revision: eventRevision }),
        });
      } else { onNotify("原事件已移除，请保留草稿并重新选择事件。"); return; }
      await refresh(); setEventId(saved.id); setEditorOpen(false); setNewEvent(false);
      onNotify(newEvent ? "故事事件已保存。" : "故事事件已更新。");
    } catch (error) {
      onNotify(error instanceof Error ? error.message : "故事事件保存失败。");
    } finally { setSaving(false); }
  }

  async function removeEvent(event: StoryEventRecord) {
    if (!window.confirm("删除“" + event.title + "”？该事件会从时间线成员中移除。")) return;
    setSaving(true);
    try {
      await api<void>("/story-events/" + event.id + "?revision=" + event.revision, { method: "DELETE" });
      setEventId(""); setEditorOpen(false); await refresh(); onNotify("故事事件已删除。");
    } catch (error) { onNotify(error instanceof Error ? error.message : "故事事件删除失败。"); }
    finally { setSaving(false); }
  }

  async function reorderEvent(index: number, direction: -1 | 1) {
    if (!activeTimeline) return;
    const destination = index + direction;
    if (destination < 0 || destination >= activeTimeline.events.length) return;
    const ids = activeTimeline.events.map((event) => event.id);
    [ids[index], ids[destination]] = [ids[destination], ids[index]];
    setSaving(true);
    try {
      await api<StoryTimelineRecord>("/timelines/" + activeTimeline.id + "/events", {
        method: "PUT", body: JSON.stringify({ revision: activeTimeline.revision, event_ids: ids }),
      });
      await refresh();
    } catch (error) { onNotify(error instanceof Error ? error.message : "时间线顺序更新失败。"); }
    finally { setSaving(false); }
  }

  async function addToTimeline(event: StoryEventRecord) {
    if (!activeTimeline) return;
    setSaving(true);
    try {
      await api<StoryTimelineRecord>("/timelines/" + activeTimeline.id + "/events", {
        method: "PUT", body: JSON.stringify({ revision: activeTimeline.revision, event_ids: [...activeTimeline.events.map((item) => item.id), event.id] }),
      });
      await refresh(); onNotify("事件已加入当前时间线。");
    } catch (error) { onNotify(error instanceof Error ? error.message : "加入时间线失败。"); }
    finally { setSaving(false); }
  }

  async function removeFromTimeline(event: StoryEventRecord) {
    if (!activeTimeline) return;
    setSaving(true);
    try {
      await api<StoryTimelineRecord>("/timelines/" + activeTimeline.id + "/events", {
        method: "PUT",
        body: JSON.stringify({
          revision: activeTimeline.revision,
          event_ids: activeTimeline.events.filter((item) => item.id !== event.id).map((item) => item.id),
        }),
      });
      if (eventId === event.id) { setEventId(""); setEditorOpen(false); }
      await refresh();
      onNotify("事件已从当前时间线移除，仍保留在作品中。");
    } catch (error) { onNotify(error instanceof Error ? error.message : "移除时间线事件失败。"); }
    finally { setSaving(false); }
  }

  function openNewTimeline() {
    setTimelineEditingId(null); setTimelineName(""); setTimelineKind("global"); setScopeId("");
    setTimelineDescription(""); setTimelineFormOpen(true);
  }

  function openTimelineEditor(timeline: StoryTimelineRecord) {
    setTimelineEditingId(timeline.id); setTimelineName(timeline.name); setTimelineKind(timeline.kind);
    setScopeId(timeline.scope_id ?? ""); setTimelineDescription(timeline.description); setTimelineFormOpen(true);
  }

  function closeTimelineForm() {
    setTimelineFormOpen(false); setTimelineEditingId(null); setTimelineName(""); setScopeId("");
    setTimelineDescription(""); setTimelineKind("global");
  }

  async function createTimeline() {
    if (!timelineName.trim()) { onNotify("请填写时间线名称。"); return; }
    if (timelineKind !== "global" && timelineKind !== "parallel" && !scopeId) { onNotify("请选择这条时间线的范围对象。"); return; }
    setSaving(true);
    try {
      const editing = Boolean(timelineEditingId);
      const body = { name: timelineName.trim(), kind: timelineKind, scope_id: timelineKind === "global" || timelineKind === "parallel" ? null : scopeId, description: timelineDescription.trim() };
      const saved = timelineEditingId
        ? await api<StoryTimelineRecord>("/timelines/" + timelineEditingId, { method: "PUT", body: JSON.stringify({ ...body, revision: activeTimeline?.revision ?? 0 }) })
        : await api<StoryTimelineRecord>("/novels/" + novelId + "/timelines", { method: "POST", body: JSON.stringify(body) });
      await refresh(); setTimelineId(saved.id); closeTimelineForm(); onNotify(editing ? "时间线已更新。" : "时间线已创建。");
    } catch (error) { onNotify(error instanceof Error ? error.message : "时间线保存失败。"); }
    finally { setSaving(false); }
  }

  async function removeTimeline() {
    if (!activeTimeline || !window.confirm("删除时间线“" + activeTimeline.name + "”？其中的事件会保留在作品中。")) return;
    setSaving(true);
    try {
      await api<void>("/timelines/" + activeTimeline.id + "?revision=" + activeTimeline.revision, { method: "DELETE" });
      setTimelineId(""); setEventId(""); setEditorOpen(false); await refresh(); onNotify("时间线已删除，故事事件仍保留。");
    } catch (error) { onNotify(error instanceof Error ? error.message : "时间线删除失败。"); }
    finally { setSaving(false); }
  }

  function referenceLabel(reference: StoryEventReferenceInput) {
    return reference.target_type === "entity"
      ? entities.find((entity) => entity.id === reference.target_id)?.name ?? reference.target_id
      : chapters.find((chapter) => chapter.id === reference.target_id)?.title ?? reference.target_id;
  }

  return <div className="timeline-layout story-data-workspace">
    <section className="planning-surface timeline-main">
      <header className="planning-panel-title"><div><span className="planning-eyebrow">MULTI TIMELINE · SAVED DATA</span><h3>作品事件与多时间线 <small>{events.length} 个事件 · {timelines.length} 条时间线</small></h3></div><CreateButton size="sm" disabled={saving || !novelId} onClick={openNewEvent}><Plus size={13} />新建事件</CreateButton></header>
      {timelines.length > 0 ? <div className="story-data-timeline-bar">
        <GlassSelect label={<span className="sr-only">选择时间线</span>} value={timelineId || null} onValueChange={(value) => { if (value) { setTimelineId(value); setEventId(""); setEditorOpen(false); } }} options={timelines.map((timeline) => ({ value: timeline.id, label: timeline.name + " · " + kindLabel[timeline.kind] }))} className="novel-glass-select story-data-timeline-select" />
        <span className="planning-chip">{activeTimeline ? activeTimeline.events.length + " 个成员" : "未选时间线"}</span>
        {activeTimeline && <button className="planning-secondary" disabled={saving} onClick={() => openTimelineEditor(activeTimeline)}>编辑时间线</button>}
        {activeTimeline && <button className="planning-icon-button" disabled={saving} aria-label="删除当前时间线" title="删除时间线" onClick={() => void removeTimeline()}><Trash2 size={14} /></button>}
        <button className="planning-secondary" disabled={saving} onClick={() => timelineFormOpen ? closeTimelineForm() : openNewTimeline()}>{timelineFormOpen ? "取消" : "新建时间线"}</button>
      </div> : <div className="story-data-first-line"><span>先创建时间线，再把事件按顺序加入其中。</span><button className="planning-secondary" onClick={openNewTimeline}><Plus size={13} />新建时间线</button></div>}
      {timelineFormOpen && <div className="story-data-timeline-form">
        <label><span>时间线名称</span><input className="story-data-input" maxLength={120} value={timelineName} onChange={(event) => setTimelineName(event.target.value)} placeholder="例如：主线、雾港支线" /></label>
        <label><span>类型</span><GlassSelect label={<span className="sr-only">时间线类型</span>} value={timelineKind} onValueChange={(value) => { setTimelineKind(value as StoryTimelineKind); setScopeId(""); }} options={timelineKinds.map((item) => ({ value: item.value, label: item.label }))} className="novel-glass-select" /></label>
        {timelineKind !== "global" && timelineKind !== "parallel" && <label className="story-data-scope"><span>关联范围</span><GlassSelect label={<span className="sr-only">选择范围对象</span>} value={scopeId || null} placeholder="选择作品内对象" onValueChange={(value) => value && setScopeId(value)} options={scopeOptions} className="novel-glass-select" />{scopeOptions.length === 0 && <small>当前作品没有可选的范围对象。</small>}</label>}
        <label className="story-data-timeline-description"><span>描述</span><textarea className="story-data-input story-data-textarea" rows={2} maxLength={1200} value={timelineDescription} onChange={(event) => setTimelineDescription(event.target.value)} placeholder="说明这条时间线关注的范围和用途" /></label>
        <CreateButton size="sm" disabled={saving} onClick={() => void createTimeline()}>{saving ? "保存中…" : timelineEditingId ? "保存时间线" : "创建时间线"}</CreateButton>
      </div>}
      <div className="story-data-list-heading"><span>当前顺序</span>{activeTimeline && <small>顺序变更会立即保存</small>}</div>
      <section className="story-time-audit" aria-label="时间线一致性检查" aria-busy={conflictsLoading}>
        <div className="story-time-audit-heading"><span><AlertTriangle size={13} />时间一致性</span><span>{conflictsLoading ? <RefreshCw className="story-time-audit-spin" size={12} /> : conflictReport ? `${conflictReport.summary.errors} 项冲突 · ${conflictReport.summary.warnings} 项提醒` : "暂不可用"}<button className="planning-icon-button" aria-label="刷新时间一致性检查" disabled={saving || loading || conflictsLoading || !novelId} onClick={() => void refresh()}><RefreshCw size={12} /></button></span></div>
        <p>仅核对显式关系与世界排序值，不推断人物生日、自由时间文字或计划出场；移动与同序多地点仅提醒核对，不推算速度或路径。</p>
        {conflictError && <p role="alert">{conflictError}</p>}
        {conflictReport && (rankedConflicts.length ? <>
          <ul id="story-time-conflicts" className={allConflicts ? "is-expanded" : undefined}>{shownConflicts.map((item, index) => <li key={item.code + "-" + item.event_ids.join("-") + "-" + index} data-severity={item.severity}>
            {item.severity === "error" ? <AlertTriangle size={12} /> : item.severity === "warning" ? <Info size={12} /> : <CheckCircle2 size={12} />}
            <span>{item.message}{Object.entries(item.current_values).length > 0 && <small>{Object.entries(item.current_values).map(([field, value]) => field + "：" + value).join(" · ")}</small>}{item.evidence.length > 0 && <small>{item.evidence.join(" · ")}</small>}{item.suggested_fields.length > 0 && <small>建议补充：{item.suggested_fields.join("、")}</small>}
              <span className="story-time-audit-targets">{timelineConflictTargets(item, events, novelId).map((event) => <button key={event.id} className="planning-secondary" disabled={saving || loading} onClick={() => openEvent(event)}>编辑：{event.title}</button>)}</span>
            </span>
          </li>)}</ul>
          {rankedConflicts.length > 5 && <button className="planning-secondary story-time-audit-expand" aria-expanded={allConflicts} aria-controls="story-time-conflicts" onClick={() => setAllConflicts((current) => !current)}>{allConflicts ? "收起检查结果" : "查看全部 " + rankedConflicts.length + " 项"}</button>}
        </> : <p>已检查的显式关联未发现时间矛盾；未填写或未关联的状态不代表已验收。</p>)}
        {conflictReport?.truncated && <p role="status">结果已达 2500 项上限，优先展示冲突。当前计数仅含已展示项，请先修正后刷新检查。</p>}
      </section>
      {loading ? <p className="planning-empty">正在载入作品事件…</p> : loadError ? <div className="story-data-error"><span>{loadError}</span><button className="planning-secondary" onClick={() => void refresh()}>重新载入</button></div> : visibleEvents.length === 0 ? <div className="planning-empty story-data-empty">{activeTimeline ? "这条时间线还没有事件。新建事件后会自动加入当前时间线。" : "当前作品还没有故事事件。"}</div> : <div className="story-timeline-list story-data-event-list">{visibleEvents.map((event, index) => <article key={event.id} className={"story-timeline-row story-data-event-row" + (eventId === event.id ? " is-selected" : "")}>
        <span className="story-data-order">{String(index + 1).padStart(2, "0")}</span><span className={"timeline-dot dot-" + (index % 4)} />
        <button className="story-data-event-select" onClick={() => openEvent(event)}><span className="planning-eyebrow">{event.world_time || "未标故事时间"}{event.narrative_time ? " · 叙事 " + event.narrative_time : ""}</span><strong>{event.title}</strong><small>{event.description || "尚无事件说明"}</small></button>
        <span className="planning-chip">{event.references.length} 个关联</span>
        {activeTimeline && <span className="story-data-order-actions"><button className="planning-icon-button" aria-label="事件上移" disabled={saving || index === 0} onClick={() => void reorderEvent(index, -1)}><ArrowUp size={14} /></button><button className="planning-icon-button" aria-label="事件下移" disabled={saving || index === visibleEvents.length - 1} onClick={() => void reorderEvent(index, 1)}><ArrowDown size={14} /></button><button className="planning-icon-button" aria-label={"从时间线移除" + event.title} title="从时间线移除" disabled={saving} onClick={() => void removeFromTimeline(event)}><X size={13} /></button></span>}
      </article>)}</div>}
      {unassignedEvents.length > 0 && <div className="story-data-unassigned"><div><strong>尚未加入这条时间线</strong><small>{unassignedEvents.length} 个事件仍保留在作品中</small></div>{unassignedEvents.slice(0, 4).map((event) => <button key={event.id} className="planning-secondary" disabled={saving} onClick={() => void addToTimeline(event)}><Plus size={12} />{event.title}</button>)}</div>}
    </section>
    <aside className="planning-surface timeline-aside story-data-inspector">
      {!editorOpen ? <><span className="planning-eyebrow">EVENT DETAILS</span>{activeEvent ? <><h3>{activeEvent.title}</h3><p>{activeEvent.description || "尚无事件说明。"}</p><dl className="story-data-definition"><div><dt>故事时间</dt><dd>{activeEvent.world_time || "未填写"}</dd></div><div><dt>叙事时间</dt><dd>{activeEvent.narrative_time || "未填写"}</dd></div><div><dt>关联对象</dt><dd>{activeEvent.references.length ? activeEvent.references.map((reference) => reference.target_name).join("、") : "暂未关联"}</dd></div></dl><div className="story-data-inspector-actions"><button className="planning-secondary" onClick={() => openEvent(activeEvent)}>编辑事件</button><button className="planning-icon-button" disabled={saving} aria-label="删除事件" title="删除事件" onClick={() => void removeEvent(activeEvent)}><Trash2 size={14} /></button></div></> : <p className="planning-empty">选择一个事件查看详情，或创建新的事件记录。</p>}{activeTimeline && <div className="story-data-summary"><span><Clock3 size={14} />{activeTimeline.name}</span><small>{activeTimeline.description || kindLabel[activeTimeline.kind] + "时间线 · r" + activeTimeline.revision}</small></div>}</> : <>
        <div className="story-data-editor-heading"><div><span className="planning-eyebrow">{newEvent ? "NEW STORY EVENT" : "EDIT STORY EVENT"}</span><h3>{newEvent ? "新建事件" : "编辑事件"}</h3></div><button className="planning-icon-button" aria-label="关闭编辑" onClick={() => setEditorOpen(false)}><X size={15} /></button></div>
        <label className="story-data-field"><span>事件名称</span><input ref={editorTitle} autoFocus className="story-data-input" maxLength={160} value={draft.title} onChange={(event) => setDraft((current) => ({ ...current, title: event.target.value }))} placeholder="为这段故事变化命名" /></label>
        <div className="story-data-time-fields"><label className="story-data-field"><span>故事世界时间</span><input className="story-data-input" maxLength={200} value={draft.world_time} onChange={(event) => setDraft((current) => ({ ...current, world_time: event.target.value }))} placeholder="例如：雾港纪年 04.12" /></label><label className="story-data-field"><span>叙事时间说明</span><input className="story-data-input" maxLength={200} value={draft.narrative_time} onChange={(event) => setDraft((current) => ({ ...current, narrative_time: event.target.value }))} placeholder="例如：第 3 章的回忆片段" /></label></div>
        <div className="story-data-time-fields"><label className="story-data-field"><span>作者创作时间</span><input className="story-data-input" maxLength={200} value={draft.author_time} onChange={(event) => setDraft((current) => ({ ...current, author_time: event.target.value }))} placeholder="例如：2026-12-18 初稿" /></label><label className="story-data-field"><span>叙事语义</span><GlassSelect label={<span className="sr-only">叙事语义</span>} value={draft.narrative_mode} onValueChange={(value) => setDraft((current) => ({ ...current, narrative_mode: (value ?? "linear") as EventDraft["narrative_mode"] }))} options={[{ value: "linear", label: "线性" }, { value: "flashback", label: "闪回" }, { value: "foreshadow", label: "预叙" }, { value: "jump", label: "时间跳跃" }, { value: "parallel", label: "平行叙事" }]} className="novel-glass-select" /></label></div>
        <div className="story-data-time-fields"><label className="story-data-field"><span>世界时间排序值</span><input type="number" className="story-data-input" min={-10000000} max={10000000} value={draft.world_time_order ?? ""} onChange={(event) => setDraft((current) => ({ ...current, world_time_order: event.target.value ? Number(event.target.value) : null }))} placeholder="可选，用于冲突检查" /></label><label className="story-data-field"><span>读者叙事顺序值</span><input type="number" className="story-data-input" min={0} max={10000000} value={draft.narrative_order ?? ""} onChange={(event) => setDraft((current) => ({ ...current, narrative_order: event.target.value ? Number(event.target.value) : null }))} placeholder="可选，用于冲突检查" /></label></div>
        <label className="story-data-field"><span>事件说明</span><textarea className="story-data-input story-data-textarea" maxLength={12000} rows={4} value={draft.description} onChange={(event) => setDraft((current) => ({ ...current, description: event.target.value }))} placeholder="记录发生了什么，以及它如何改变故事。" /></label>
        <div className="story-data-reference-editor"><div><strong>关联人物、设定或章节</strong><small>生死与移动均按世界排序核对。移动事件需显式选择移动人物、出发地点与到达地点；不猜测未记录的行程。</small></div><div className="story-data-reference-controls"><GlassSelect label={<span className="sr-only">引用目标类型</span>} value={referenceType} onValueChange={(value) => { setReferenceType(value as "entity" | "chapter"); setReferenceTargetId(""); setReferenceRelation("关联"); }} options={[{ value: "entity", label: "人物 / 设定" }, { value: "chapter", label: "章节" }]} className="novel-glass-select" /><GlassSelect label={<span className="sr-only">选择引用目标</span>} value={referenceTargetId || null} placeholder="选择目标" onValueChange={(value) => { if (value) { setReferenceTargetId(value); setReferenceRelation("关联"); } }} options={referenceOptions} className="novel-glass-select" /><div className="story-data-relation"><GlassSelect density="compact" label={<span className="sr-only">关联关系类型</span>} value={relationIsPreset ? referenceRelation : "custom"} onValueChange={(value) => { if (value) setReferenceRelation(value === "custom" ? "" : value); }} options={[...relationOptions, { value: "custom", label: "自定义关系" }]} className="novel-glass-select" />{!relationIsPreset && <input className="story-data-input" maxLength={80} value={referenceRelation} onChange={(event) => setReferenceRelation(event.target.value)} aria-label="关联关系说明" placeholder="填写自定义关系" />}</div><input className="story-data-input" maxLength={2000} value={referenceEvidence} onChange={(event) => setReferenceEvidence(event.target.value)} aria-label="关联证据" placeholder="证据" /><button className="planning-icon-button" disabled={!referenceTargetId} aria-label="添加关联" onClick={addReference}><Plus size={15} /></button></div>{draft.references.length > 0 && <div className="story-data-reference-list">{draft.references.map((reference) => <span key={reference.target_type + ":" + reference.target_id} title={reference.evidence || undefined}>{referenceLabel(reference)} · {reference.relation}{reference.evidence ? " · 有证据" : ""}<button aria-label={"移除" + referenceLabel(reference) + "关联"} onClick={() => setDraft((current) => ({ ...current, references: current.references.filter((item) => item.target_type !== reference.target_type || item.target_id !== reference.target_id) }))}><X size={11} /></button></span>)}</div>}</div>
        <div className="story-data-editor-actions"><button className="planning-secondary" disabled={saving} onClick={() => setEditorOpen(false)}>取消</button><CreateButton size="sm" disabled={saving || !draft.title.trim()} onClick={() => void saveEvent()}>{saving ? "保存中…" : "保存事件"}</CreateButton></div>
      </>}</aside>
  </div>;
}
