"use client";

import { useEffect, useMemo, useState } from "react";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { CreateButton } from "@/components/create-button";
import { api, type Chapter, type Entity, type PlotNodeRecord, type StoryEventRecord, type StoryTimelineRecord } from "@/lib/api";
import type { CharacterSection, CharacterWorkspaceData } from "@/lib/character-workspace";
import {
  characterReference, eventAnchors, eventKinds, participationUpdate, sourceChapterIds,
  storyForCharacter, type StoryDirectory,
} from "@/lib/character-story";

type StoryProps = {
  workspace: CharacterWorkspaceData;
  chapters: Chapter[];
  entities: Entity[];
};

function useStoryDirectory(book: string, includeNodes: boolean) {
  const [directory, setDirectory] = useState<StoryDirectory | null>(null);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    let active = true;
    const path = "/novels/" + book;
    setDirectory(null);
    setError("");
    void Promise.all([
      api<StoryEventRecord[]>(path + "/story-events"),
      api<StoryTimelineRecord[]>(path + "/timelines"),
      includeNodes ? api<PlotNodeRecord[]>(path + "/plot-nodes") : Promise.resolve([]),
    ]).then(([events, timelines, nodes]) => {
      if (active) setDirectory({ events, timelines, nodes });
    }).catch((reason: unknown) => {
      if (active) setError(reason instanceof Error ? reason.message : "故事关联加载失败。");
    });
    return () => { active = false; };
  }, [book, includeNodes, refresh]);
  return { directory, error, reload: () => setRefresh(value => value + 1) };
}

export function CharacterEventPicker({ workspace, entities, chapters, onApply, disabled }: StoryProps & {
  onApply: (anchors: ReturnType<typeof eventAnchors>) => void;
  disabled: boolean;
}) {
  const [eventId, setEventId] = useState("");
  const { directory, error, reload } = useStoryDirectory(workspace.character.novel_id, false);
  const events = useMemo(() => directory ? storyForCharacter(workspace, directory, chapters).events : [], [directory, workspace, chapters]);
  const selected = events.find(event => event.id === eventId);
  const anchors = selected && eventAnchors(selected, entities, chapters);
  const values = anchors && [
    anchors.story_time, chapters.find(ch => ch.id === anchors.chapter_id)?.title,
    entities.find(item => item.id === anchors.event_entity_id)?.name,
  ].filter(Boolean);
  if (error) return <p className="planning-footnote" role="alert">{error} <button className="planning-text-button" onClick={reload}>重试</button></p>;
  if (!directory) return <p className="planning-footnote">正在读取人物时间线…</p>;
  if (!events.length) return <p className="planning-footnote">可先在「人物时间线」关联故事事件，再从事件带入时间和章节。</p>;
  return <div className="cast-anchor">
    <div className="cast-inline">
      <GlassSelect label="从人物时间线带入" value={eventId || null} placeholder="选择故事事件"
        className="novel-glass-select character-compact-select" density="compact" disabled={disabled}
        options={events.map(event => ({ value: event.id, label: [event.world_time, event.title].filter(Boolean).join(" · ") }))}
        onValueChange={value => setEventId(value ?? "")} />
      <button className="planning-secondary" disabled={disabled || !values?.length} onClick={() => {
        if (anchors) onApply(anchors);
      }}>带入草稿</button>
    </div>
    <small>{selected ? values?.join(" · ") || "没有可带入的时间或唯一关联，请手动选择。" : "只带入世界时间、唯一关联章节和唯一事件设定。保存后按这些线索核对，故事事件保持原样。"}</small>
  </div>;
}

type StorySection = "参与的剧情节点" | "人物时间线" | "相关章节";

export function CharacterStoryPanel({ workspace, chapters, entities, section, navigate, onNotify, onAnchor }: StoryProps & {
  onAnchor: (entity: Entity) => void;
  section: StorySection;
  navigate: (section: CharacterSection) => void;
  onNotify: (message: string) => void;
}) {
  const { character } = workspace;
  const { directory, error, reload } = useStoryDirectory(character.novel_id, true);
  const [selectedId, setSelectedId] = useState("");
  const [saving, setSaving] = useState(false);
  const [filter, setFilter] = useState("");
  const [lineId, setLineId] = useState("");
  const data = useMemo(() => directory ? storyForCharacter(workspace, directory, chapters) : null, [workspace, chapters, directory]);
  if (error) return <section className="planning-surface"><p className="planning-footnote" role="alert">{error}</p><button className="planning-secondary" onClick={reload}>重新加载</button></section>;
  if (!directory || !data) return <p className="planning-empty">正在核对事件、剧情节点与章节…</p>;
  const isNode = section === "参与的剧情节点";
  const kind = isNode ? "剧情节点" : "故事事件";
  const candidates = (isNode ? directory.nodes : directory.events).filter(item =>
    item.novel_id === character.novel_id && !characterReference(item, character.id));
  const selected = candidates.find(item => item.id === selectedId);
  const line = data.lines.find(item => item.id === lineId);
  const events = line ? line.events : data.events;
  const linkedEntities = entities.filter(entity => entity.novel_id === character.novel_id
    && eventKinds.includes(entity.kind) && data.entityLinks.has(entity.id));
  const titleOf = (id: string | null) => chapters.find(chapter => chapter.id === id)?.title;
  const rows = data.related.filter(({ chapter, reasons }) => [chapter.title, ...reasons].join(" ").includes(filter.trim()));
  async function updateLink(item: PlotNodeRecord | StoryEventRecord, adding: boolean) {
    if (saving || (!adding && !window.confirm("解除此人物与《" + item.title + "》的直接关联？该关联的说明和证据也会移除。"))) return;
    setSaving(true);
    try {
      await api(("/" + ("level" in item ? "plot-nodes" : "story-events") + "/" + item.id), {
        method: "PUT", body: JSON.stringify(participationUpdate(item, character, adding)),
      });
      setSelectedId("");
      reload();
      onNotify(adding ? "已将人物加入" + kind + "。" : "已解除直接关联。");
    } catch (reason) {
      onNotify(reason instanceof Error ? reason.message : "关联更新失败，请刷新重试。");
    } finally { setSaving(false); }
  }
  function references(item: PlotNodeRecord | StoryEventRecord) {
    const direct = characterReference(item, character.id);
    const names = sourceChapterIds(item).map(titleOf).filter(Boolean);
    const indirect = "level" in item ? "经人物时间线或事件关联" : "由人物时间线收录";
    return <>
      <small>{[direct?.relation ?? indirect, ...names].join(" · ")}</small>
      {direct?.evidence && <p>{direct.evidence}</p>}
      {direct && <button className="planning-text-button" disabled={saving} onClick={() => void updateLink(item, false)}>解除直接关联</button>}
    </>;
  }
  return <section className="planning-surface cast-story">
    <div className="planning-panel-title"><div><span className="planning-eyebrow">STORY LINKS</span><h3>{section}</h3></div>
      <button className="planning-secondary" disabled={saving} onClick={reload}>刷新关联</button>
    </div>
    {section === "相关章节" ? <>
      <div className="cast-inline">
        <label className="planning-search"><input aria-label="搜索章节或关联来源" value={filter} placeholder="按章节或来源筛选" onChange={event => setFilter(event.target.value)} /></label>
        <small>{rows.length} / {data.related.length} 章</small>
        <button className="planning-secondary" onClick={() => navigate("出场记录")}>记录出场</button>
      </div>
      {rows.map(({ chapter, reasons }) => <details key={chapter.id} className="cast-row">
        <summary>{chapter.title} · {chapter.status}<small>{reasons.join(" · ")}</small></summary>
        <p className="cast-excerpt">{chapter.content.slice(0, 600) || "暂无正文"}{chapter.content.length > 600 && "…"}</p>
      </details>)}
      {!rows.length && <p className="planning-empty">{filter ? "没有匹配的关联。" : "暂无关联章节。可从出场、知识、状态、人格证据或剧情记录关联章节。"}</p>}
    </> : <>
      <div className="cast-inline">
        <GlassSelect label={"关联已有" + kind} placeholder={"选择" + kind} density="compact"
          className="novel-glass-select character-compact-select" value={selectedId || null} onValueChange={value => setSelectedId(value ?? "")}
          disabled={saving || !candidates.length} options={candidates.map(item => ({ value: item.id, label: item.title }))} />
        <CreateButton size="sm" disabled={!selected || saving} onClick={() => selected && void updateLink(selected, true)}>关联人物</CreateButton>
      </div>
      <p className="planning-footnote">将以“参与人物”写入所选{kind}。不会复制人物档案、心理记录或私人备注。</p>
      {isNode ? <>
        {data.nodes.map(node => <article className="cast-row" key={node.id}>
          <strong>{node.title}</strong><small>{node.level} · {node.kind} · {node.status}</small>
          {node.summary && <p>{node.summary}</p>}{references(node)}
        </article>)}
        {!data.nodes.length && <p className="planning-empty">没有关联剧情节点。可从上方选择已有节点，或在剧情图创建节点。</p>}
      </> : <>
        {data.lines.length > 0 && <GlassSelect label="人物时间线" value={lineId} onValueChange={value => setLineId(value ?? "")}
          className="novel-glass-select character-compact-select" density="compact"
          options={[{ value: "", label: "全部关联事件 · 按世界时间排序" }, ...data.lines.map(item => ({ value: item.id, label: item.name + " · 编排顺序" }))]} />}
        <ol className="character-state-timeline-list">{events.map(event => <li key={event.id}><article className="cast-row">
          <strong>{event.world_time || "世界时间未定"} · {event.title}</strong>
          <small>{[event.narrative_time && "叙事时间 " + event.narrative_time, ...data.memberships.get(event.id) ?? []].filter(Boolean).join(" · ")}</small>
          {event.description && <p>{event.description}</p>}{references(event)}
          <EventSetting event={event} workspace={workspace} entities={entities} onSaved={item => { onAnchor(item); reload(); }}
            disabled={saving} onNotify={onNotify} />
        </article></li>)}</ol>
        {!events.length && <p className="planning-empty">此处收录人物时间线上的事件和直接引用人物的故事事件。</p>}
        <h4>剧情中的人物变化</h4>
        <p className="planning-footnote">按章节顺序交叉查看。未关联章节的记录单列，避免推测故事先后。</p>
        <CharacterMilestones workspace={workspace} chapters={chapters} entities={entities} />
      </>}
      {linkedEntities.length > 0 && <><h4>关联的事件设定</h4>{linkedEntities.map(item => <div className="cast-row" key={item.id}>
        <strong>{item.name}</strong><small>{Array.from(data.entityLinks.get(item.id) ?? []).join(" · ")}</small>
      </div>)}</>}
    </>}
  </section>;
}

function EventSetting({ event, workspace, entities, onSaved, disabled, onNotify }: Pick<StoryProps, "workspace" | "entities"> & {
  event: StoryEventRecord; disabled: boolean; onSaved: (entity: Entity) => void; onNotify: (message: string) => void;
}) {
  const [entityId, setEntityId] = useState("");
  const [name, setName] = useState("");
  const [saving, setSaving] = useState(false);
  const settings = entities.filter(item => item.novel_id === event.novel_id && eventKinds.includes(item.kind));
  const linked = settings.filter(item => characterReference(event, item.id));
  if (linked.length) return <>{linked.map(item => {
    const usages = [
      workspace.state.recent_event_entity_id === item.id && "当前状态",
      ...workspace.appearances.filter(row => row.event_entity_id === item.id).map(row => row.appearance_type === "actual" ? "已出场" : "计划出场"),
      ...workspace.relationships.filter(row => row.event_entity_id === item.id).map(row => "关系 · " + row.relation_type),
      ...workspace.history.filter(row => row.record_type === "state" && row.snapshot.recent_event_entity_id === item.id).map(row => "状态 v" + row.revision),
    ].filter(Boolean);
    return <small key={item.id}>事件设定 · {item.name}{usages.length > 0 && " ｜ " + usages.join("、")}</small>;
  })}</>;
  if (!characterReference(event, workspace.character.id)) return null;
  async function save() {
    if (saving || (!entityId && !name.trim())) return;
    setSaving(true);
    try {
      const anchor = await api<Entity>("/characters/" + workspace.character.id + "/story-events/" + event.id + "/anchor", {
        method: "POST",
        body: JSON.stringify({ revision: event.revision, ...(entityId ? { entity_id: entityId } : { new_name: name.trim() }) }),
      });
      onSaved(anchor);
      onNotify("已关联事件设定。可在状态、出场或关系中选择它。");
    } catch (reason) {
      onNotify(reason instanceof Error ? reason.message : "事件设定关联失败。");
    } finally { setSaving(false); }
  }
  return <details className="cast-event-setting">
    <summary>关联事件设定</summary>
    <p className="planning-footnote">状态、出场和关系通过事件设定引用此事件。新增时仅将下方名称写入世界观资料。</p>
    <div className="cast-inline">
      <GlassSelect label="选择事件设定" value={entityId} onValueChange={value => setEntityId(value ?? "")}
        disabled={disabled || saving} density="compact" className="novel-glass-select character-compact-select"
        options={[{ value: "", label: "新增事件设定" }, ...settings.map(item => ({ value: item.id, label: item.name }))]} />
      {!entityId && <label className="character-form-field"><span>新设定名称</span>
        <input maxLength={80} value={name} disabled={saving} onChange={e => setName(e.target.value)} /></label>}
      <button className="planning-secondary" disabled={disabled || saving || (!entityId && !name.trim())} onClick={() => void save()}>
        {entityId ? "关联设定" : "新建并关联"}
      </button>
    </div>
  </details>;
}

function CharacterMilestones({ workspace, chapters, entities }: StoryProps) {
  const chapterMap = new Map(chapters.map(chapter => [chapter.id, chapter]));
  const entityName = (id: unknown) => entities.find(item => item.id === id)?.name;
  const rows = [
    ...workspace.history.filter(item => item.record_type === "state").map(item => ({
      id: item.id, chapter: item.snapshot.trigger_chapter_id as string, time: item.snapshot.story_time as string,
      name: "状态 v" + item.revision, detail: [entityName(item.snapshot.recent_event_entity_id), item.snapshot.action, item.snapshot.mental_state, item.reason],
    })),
    ...workspace.knowledge.map(item => ({
      id: item.id, chapter: item.source_chapter_id, time: item.story_time, name: "知识边界", detail: [item.title, item.reason],
    })),
    ...workspace.appearances.map(item => ({
      id: item.id, chapter: item.chapter_id, time: item.story_time, name: item.appearance_type === "actual" ? "已出场" : "计划出场",
      detail: [entityName(item.event_entity_id), item.role_in_scene, item.summary],
    })),
    ...workspace.relationships.map(item => ({
      id: item.id, chapter: null, time: [item.start_story_time, item.end_story_time].filter(Boolean).join(" → "),
      name: "关系 · " + item.relation_type, detail: [item.left_name, item.right_name, entityName(item.event_entity_id), item.change_reason],
    })),
  ].map(item => ({ ...item, source: item.chapter ? chapterMap.get(item.chapter) : undefined }))
    .sort((a, b) => (a.source?.position ?? Infinity) - (b.source?.position ?? Infinity));
  if (!rows.length) return <p className="planning-empty">暂无状态、知识、出场或关系记录。</p>;
  return <>{rows.map(row => <div className="cast-row" key={row.id}>
    <strong>{row.source?.title ?? "未关联章节"} · {row.name}</strong>
    <small>{[row.time, ...row.detail].filter(Boolean).join(" · ")}</small>
  </div>)}</>;
}
