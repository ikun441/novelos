"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AlertCircle, Check, ChevronDown, Lightbulb, Plus, Search, Trash2, X } from "lucide-react";
import { CreateButton } from "@/components/create-button";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { GlassTabs } from "@/components/liquid-glass/glass-tabs";
import { ForeshadowingNetwork, ForeshadowingTimeline } from "@/components/foreshadowing-visualizations";
import { api, type Chapter, type Entity, type ForeshadowingInput, type ForeshadowingLinkInput, type ForeshadowingRecord, type ForeshadowingStatus, type NovelDetail, type StoryEventRecord, type StoryTimelineRecord } from "@/lib/api";
import "./foreshadowing-workspace.css";

type TargetOption = { value: string; label: string };
type Draft = ForeshadowingInput;
type ForeshadowingView = "list" | "network" | "timeline";
const statusOptions: { value: ForeshadowingStatus; label: string }[] = [
  { value: "open", label: "未回收" },
  { value: "partial", label: "部分回收" },
  { value: "resolved", label: "已回收" },
  { value: "abandoned", label: "已放弃" },
];
const emptyDraft: Draft = { title: "", description: "", setup_chapter_id: null, setup_paragraph: null, surface_meaning: "", true_meaning: "", planned_resolution_chapter_id: null, actual_resolution_chapter_id: null, status: "open", importance: 3, notes: "", links: [] };
const statusLabel = Object.fromEntries(statusOptions.map((item) => [item.value, item.label])) as Record<ForeshadowingStatus, string>;

function draftFromRecord(item: ForeshadowingRecord): Draft { return { title: item.title, description: item.description, setup_chapter_id: item.setup_chapter_id, setup_paragraph: item.setup_paragraph, surface_meaning: item.surface_meaning, true_meaning: item.true_meaning, planned_resolution_chapter_id: item.planned_resolution_chapter_id, actual_resolution_chapter_id: item.actual_resolution_chapter_id, status: item.status, importance: item.importance, notes: item.notes, links: item.links.map(({ target_type, target_id, relation }) => ({ target_type, target_id, relation })) }; }
function chapterLabel(chapter: Chapter | undefined) { return chapter ? `第 ${chapter.position} 章 · ${chapter.title}` : "未关联章节"; }
function errorMessage(error: unknown, fallback: string) { return error instanceof Error ? error.message : fallback; }

export function ForeshadowingWorkspace({ novelId, novelTitle, onNotify }: { novelId: string; novelTitle: string; onNotify: (message: string) => void }) {
  const [detail, setDetail] = useState<NovelDetail | null>(null);
  const [items, setItems] = useState<ForeshadowingRecord[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [view, setView] = useState<ForeshadowingView>("list");
  const [draft, setDraft] = useState<Draft>(emptyDraft);
  const [editing, setEditing] = useState(false);
  const [newItem, setNewItem] = useState(false);
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<ForeshadowingStatus | "all">("all");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState("");
  const [formError, setFormError] = useState("");
  const requestRef = useRef<AbortController | null>(null);

  const load = useCallback(async () => {
    requestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = controller;
    setLoading(true); setError("");
    try {
      const [nextDetail, nextItems, nextEvents, nextTimelines] = await Promise.all([
        api<NovelDetail>(`/novels/${novelId}`, { signal: controller.signal }),
        api<ForeshadowingRecord[]>(`/novels/${novelId}/foreshadowing`, { signal: controller.signal }),
        api<StoryEventRecord[]>(`/novels/${novelId}/story-events`, { signal: controller.signal }),
        api<StoryTimelineRecord[]>(`/novels/${novelId}/timelines`, { signal: controller.signal }),
      ]);
      if (controller.signal.aborted) return;
      setDetail({ ...nextDetail, story_events: nextEvents, timelines: nextTimelines } as NovelDetail & { story_events: StoryEventRecord[]; timelines: StoryTimelineRecord[] }); setItems(nextItems);
      setSelectedId((current) => nextItems.some((item) => item.id === current) ? current : nextItems[0]?.id ?? "");
    } catch (requestError) {
      if ((requestError as DOMException)?.name !== "AbortError") setError(errorMessage(requestError, "伏笔数据加载失败。"));
    } finally { if (!controller.signal.aborted) setLoading(false); }
  }, [novelId]);

  useEffect(() => { setDetail(null); setItems([]); setSelectedId(""); setEditing(false); setNewItem(false); void load(); return () => requestRef.current?.abort(); }, [load]);

  const chapters = detail?.chapters ?? [];
  const entities = detail?.entities ?? [];
  const events = detail?.id ? (detail as NovelDetail & { story_events?: StoryEventRecord[] }).story_events ?? [] : [];
  const timelines = detail?.id ? (detail as NovelDetail & { timelines?: StoryTimelineRecord[] }).timelines ?? [] : [];
  const selected = items.find((item) => item.id === selectedId) ?? null;
  const filtered = useMemo(() => items.filter((item) => (!query.trim() || `${item.title} ${item.description} ${item.true_meaning} ${item.surface_meaning}`.toLowerCase().includes(query.trim().toLowerCase())) && (statusFilter === "all" || item.status === statusFilter)), [items, query, statusFilter]);
  const resolvedCount = items.filter((item) => item.status === "resolved").length;
  const overdueCount = items.filter((item) => item.is_overdue).length;
  const rate = items.length ? Math.round((resolvedCount / items.length) * 100) : 0;
  const entityOptions = entities.map((item) => ({ value: item.id, label: `${item.name} · ${item.kind}` }));
  const eventOptions = events.map((item) => ({ value: item.id, label: item.title }));
  const timelineOptions = timelines.map((item) => ({ value: item.id, label: item.name }));

  const startNew = () => { setSelectedId(""); setDraft(emptyDraft); setNewItem(true); setEditing(true); setFormError(""); };
  const selectItem = (id: string) => { setSelectedId(id); setEditing(false); setNewItem(false); setFormError(""); };
  const startEdit = (item: ForeshadowingRecord) => { setSelectedId(item.id); setDraft(draftFromRecord(item)); setNewItem(false); setEditing(true); setFormError(""); };
  const cancelEdit = () => { setEditing(false); setFormError(""); if (newItem) { setNewItem(false); setSelectedId(items[0]?.id ?? ""); } else if (selected) setDraft(draftFromRecord(selected)); };
  const changeDraft = <K extends keyof Draft>(key: K, value: Draft[K]) => setDraft((current) => ({ ...current, [key]: value }));

  async function save() {
    if (!draft.title.trim()) { setFormError("请填写伏笔标题。"); return; }
    if (draft.setup_paragraph !== null && (!Number.isInteger(draft.setup_paragraph) || draft.setup_paragraph < 1)) { setFormError("埋设段落必须是正整数。"); return; }
    setSaving(true); setFormError("");
    try {
      const saved = newItem
        ? await api<ForeshadowingRecord>(`/novels/${novelId}/foreshadowing`, { method: "POST", body: JSON.stringify({ ...draft, title: draft.title.trim() }) })
        : await api<ForeshadowingRecord>(`/foreshadowing/${selectedId}`, { method: "PUT", body: JSON.stringify({ ...draft, title: draft.title.trim(), revision: selected?.revision }) });
      setItems((current) => newItem ? [...current, saved] : current.map((item) => item.id === saved.id ? saved : item));
      setSelectedId(saved.id); setDraft(draftFromRecord(saved)); setNewItem(false); setEditing(false); onNotify("伏笔已保存。");
    } catch (saveError) { setFormError(errorMessage(saveError, "伏笔保存失败。请确认数据仍是最新版本。")); }
    finally { setSaving(false); }
  }

  async function remove() {
    if (!selected || deleting) return;
    if (!window.confirm(`确认删除伏笔“${selected.title}”吗？删除后无法恢复。`)) return;
    setDeleting(true); setFormError("");
    try {
      await api<void>(`/foreshadowing/${selected.id}?revision=${selected.revision}`, { method: "DELETE" });
      const next = items.filter((item) => item.id !== selected.id); setItems(next); setSelectedId(next[0]?.id ?? ""); setEditing(false); onNotify("伏笔已删除。");
    } catch (deleteError) { setFormError(errorMessage(deleteError, "伏笔删除失败。请确认数据仍是最新版本。")); }
    finally { setDeleting(false); }
  }

  const linkTargetOptions = (type: ForeshadowingLinkInput["target_type"]): TargetOption[] => type === "entity" ? entityOptions : type === "story_event" ? eventOptions : timelineOptions;
  const linkTargetName = (link: ForeshadowingLinkInput) => linkTargetOptions(link.target_type).find((option) => option.value === link.target_id)?.label ?? link.target_id;
  const addLink = () => {
    const candidates: Array<{ type: ForeshadowingLinkInput["target_type"]; option: TargetOption | undefined }> = [
      { type: "entity", option: entityOptions[0] },
      { type: "story_event", option: eventOptions[0] },
      { type: "timeline", option: timelineOptions[0] },
    ];
    const available = candidates.find(({ type, option }) => option && !draft.links.some((link) => link.target_type === type && link.target_id === option.value));
    if (!available?.option) return;
    changeDraft("links", [...draft.links, { target_type: available.type, target_id: available.option.value, relation: "关联" }]);
  };

  return <div className="foreshadow-workspace">
    <div className="foreshadow-toolbar"><label className="foreshadow-search"><Search size={14} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索标题、含义或说明" /></label><GlassSelect label={<span className="sr-only">伏笔状态筛选</span>} value={statusFilter} onValueChange={(value) => setStatusFilter((value ?? "all") as ForeshadowingStatus | "all")} options={[{ value: "all", label: "全部状态" }, ...statusOptions]} density="compact" className="foreshadow-filter" /><CreateButton size="sm" disabled={loading || saving} onClick={startNew}><Plus size={13} />记录伏笔</CreateButton></div>
    <div className="foreshadow-summary-strip"><span><strong>{items.length}</strong> 条伏笔</span><span><strong>{resolvedCount}</strong> 条已回收</span><span><strong>{rate}%</strong> 回收率</span><span className={overdueCount ? "is-warning" : ""}><strong>{overdueCount}</strong> 条超期</span><small>《{novelTitle}》 · 数据实时保存</small></div>
    <div className="foreshadow-grid">
      <section className={`planning-surface foreshadow-list-panel ${view === "list" ? "" : "foreshadow-visual-panel"}`}>
        <div className="planning-panel-title"><div><span className="planning-eyebrow">FORESHADOWING · SAVED DATA</span><h3>{view === "list" ? "伏笔清单" : view === "network" ? "伏笔关系网络" : "埋设与回收时间线"} <small>{filtered.length} / {items.length}</small></h3></div><Lightbulb size={17} /></div>
        <GlassTabs<ForeshadowingView> aria-label="伏笔视图" size="sm" value={view} onValueChange={(value) => value && setView(value)} className="foreshadow-view-tabs workbench-glass-tabs" highlightClassName="workbench-glass-highlight" options={[{ value: "list", label: "清单" }, { value: "network", label: "关系网" }, { value: "timeline", label: "时间线" }]} />
        {loading ? <p className="planning-empty">正在加载《{novelTitle}》的伏笔记录…</p> : error ? <div className="foreshadow-error" role="alert"><AlertCircle size={15} />{error}<button className="planning-secondary" onClick={() => void load()}>重新加载</button></div> : view === "network" ? <ForeshadowingNetwork items={filtered} selectedId={selectedId} onSelect={selectItem} /> : view === "timeline" ? <ForeshadowingTimeline items={filtered} chapters={chapters} selectedId={selectedId} onSelect={selectItem} /> : filtered.length ? <GlassTabs<string> aria-label="伏笔清单" orientation="vertical" size="sm" value={selectedId || null} onValueChange={selectItem} className="foreshadow-list-tabs workbench-glass-tabs" highlightClassName="workbench-glass-highlight" options={filtered.map((item) => ({ value: item.id, "aria-label": item.title, label: <span className="foreshadow-list-option"><span className={`foreshadow-status-dot status-${item.status}`}><Lightbulb size={13} /></span><span><strong>{item.title}</strong><small>{item.setup_chapter_title || "尚未标注埋设章节"}{item.setup_paragraph ? ` · 第 ${item.setup_paragraph} 段` : ""}</small></span><em className={item.is_overdue ? "is-overdue" : ""}>{item.is_overdue ? "超期" : statusLabel[item.status]}</em></span> }))} /> : <div className="planning-empty">{items.length ? "没有匹配的伏笔。" : "这本书还没有伏笔记录，点击“记录伏笔”开始。"}</div>}
      </section>
      <section className="planning-surface foreshadow-detail-panel">{editing ? <Editor draft={draft} chapters={chapters} entityOptions={entityOptions} eventOptions={eventOptions} timelineOptions={timelineOptions} newItem={newItem} saving={saving} formError={formError} onChange={changeDraft} onAddLink={addLink} onRemoveLink={(index) => changeDraft("links", draft.links.filter((_, linkIndex) => linkIndex !== index))} linkTargetName={linkTargetName} onCancel={cancelEdit} onSave={() => void save()} /> : selected ? <Details item={selected} onEdit={() => startEdit(selected)} onDelete={() => void remove()} deleting={deleting} formError={formError} chapters={chapters} /> : <div className="planning-empty foreshadow-empty-detail">选择一条伏笔查看详情。</div>}</section>
    </div>
  </div>;
}

function Editor({ draft, chapters, entityOptions, eventOptions, timelineOptions, newItem, saving, formError, onChange, onAddLink, onRemoveLink, linkTargetName, onCancel, onSave }: { draft: Draft; chapters: Chapter[]; entityOptions: TargetOption[]; eventOptions: TargetOption[]; timelineOptions: TargetOption[]; newItem: boolean; saving: boolean; formError: string; onChange: <K extends keyof Draft>(key: K, value: Draft[K]) => void; onAddLink: () => void; onRemoveLink: (index: number) => void; linkTargetName: (link: ForeshadowingLinkInput) => string; onCancel: () => void; onSave: () => void }) {
  const chapterOptions = chapters.map((chapter) => ({ value: chapter.id, label: chapterLabel(chapter) }));
  const linkTargetOptions = (type: ForeshadowingLinkInput["target_type"]): TargetOption[] => type === "entity" ? entityOptions : type === "story_event" ? eventOptions : timelineOptions;
  const linkTypeOptions = [
    { value: "entity", label: "人物 / 设定" },
    { value: "story_event", label: "故事事件" },
    { value: "timeline", label: "时间线" },
  ];
  return <div className="foreshadow-editor"><div className="foreshadow-editor-heading"><div><span className="planning-eyebrow">{newItem ? "NEW FORESHADOWING" : "EDIT FORESHADOWING"}</span><h3>{newItem ? "记录新伏笔" : "编辑伏笔"}</h3></div><button className="planning-icon-button" aria-label="关闭编辑" onClick={onCancel}><X size={15} /></button></div><label className="foreshadow-field foreshadow-field-wide"><span>标题</span><input autoFocus maxLength={160} value={draft.title} onChange={(event) => onChange("title", event.target.value)} placeholder="例如：邮戳上的日期早于邮局建成" /></label><label className="foreshadow-field foreshadow-field-wide"><span>描述</span><textarea rows={3} maxLength={12000} value={draft.description} onChange={(event) => onChange("description", event.target.value)} placeholder="记录这处伏笔如何出现，以及读者此刻看到的线索。" /></label><div className="foreshadow-form-grid"><GlassSelect label="埋设章节" value={draft.setup_chapter_id} placeholder="暂不关联" onValueChange={(value) => onChange("setup_chapter_id", value)} options={chapterOptions} density="compact" className="foreshadow-select" /><label className="foreshadow-field"><span>埋设段落</span><input type="number" min={1} max={200000} value={draft.setup_paragraph ?? ""} onChange={(event) => onChange("setup_paragraph", event.target.value ? Number(event.target.value) : null)} placeholder="段落号" /></label><GlassSelect label="计划回收章节" value={draft.planned_resolution_chapter_id} placeholder="尚未计划" onValueChange={(value) => onChange("planned_resolution_chapter_id", value)} options={chapterOptions} density="compact" className="foreshadow-select" /><GlassSelect label="实际回收章节" value={draft.actual_resolution_chapter_id} placeholder="尚未回收" onValueChange={(value) => onChange("actual_resolution_chapter_id", value)} options={chapterOptions} density="compact" className="foreshadow-select" /></div><div className="foreshadow-form-grid"><label className="foreshadow-field"><span>表层含义</span><textarea rows={4} maxLength={4000} value={draft.surface_meaning} onChange={(event) => onChange("surface_meaning", event.target.value)} placeholder="角色或读者当下理解到的意思" /></label><label className="foreshadow-field"><span>真实含义</span><textarea rows={4} maxLength={4000} value={draft.true_meaning} onChange={(event) => onChange("true_meaning", event.target.value)} placeholder="后续揭示时真正指向的意思" /></label></div><div className="foreshadow-form-grid"><GlassSelect label="状态" value={draft.status} onValueChange={(value) => onChange("status", (value ?? "open") as ForeshadowingStatus)} options={statusOptions} density="compact" className="foreshadow-select" /><label className="foreshadow-field"><span>重要度 · {draft.importance}/5</span><input type="range" min={1} max={5} value={draft.importance} onChange={(event) => onChange("importance", Number(event.target.value))} /></label></div><label className="foreshadow-field foreshadow-field-wide"><span>备注</span><textarea rows={3} maxLength={6000} value={draft.notes} onChange={(event) => onChange("notes", event.target.value)} placeholder="记录写作提醒、回收方式或风险。" /></label><div className="foreshadow-links"><div className="foreshadow-links-heading"><span><strong>关联实体、事件与时间线</strong><small>最多 100 项，每个目标只能关联一次</small></span><button className="planning-secondary" type="button" onClick={onAddLink}><Plus size={13} />添加关联</button></div>{draft.links.length ? draft.links.map((link, index) => { const options = linkTargetOptions(link.target_type); const nextType = (value: string | null) => { const type = (value ?? "entity") as ForeshadowingLinkInput["target_type"]; const target = linkTargetOptions(type)[0]; if (!target) return; onChange("links", draft.links.map((entry, entryIndex) => entryIndex === index ? { ...entry, target_type: type, target_id: target.value } : entry)); }; const nextTarget = (value: string | null) => { if (!value) return; onChange("links", draft.links.map((entry, entryIndex) => entryIndex === index ? { ...entry, target_id: value } : entry)); }; return <div className="foreshadow-link-row" key={`${link.target_type}-${link.target_id}`}><GlassSelect label={<span className="sr-only">关联类型</span>} value={link.target_type} options={linkTypeOptions} density="compact" className="foreshadow-link-type" onValueChange={nextType} /><GlassSelect label={<span className="sr-only">关联目标</span>} value={link.target_id} options={options} density="compact" className="foreshadow-link-target" onValueChange={nextTarget} /><input maxLength={80} value={link.relation} onChange={(event) => onChange("links", draft.links.map((entry, entryIndex) => entryIndex === index ? { ...entry, relation: event.target.value } : entry))} aria-label="关联关系" /><button className="planning-icon-button" type="button" aria-label="移除关联" onClick={() => onRemoveLink(index)}><X size={13} /></button></div>; }) : <small className="foreshadow-muted">尚未添加关联。可在保存前选择人物、设定、事件或时间线。</small>}</div>{formError && <div className="foreshadow-form-error" role="alert"><AlertCircle size={14} />{formError}</div>}<div className="foreshadow-editor-actions"><button className="planning-secondary" disabled={saving} onClick={onCancel}>取消</button><CreateButton size="sm" disabled={saving} onClick={onSave}>{saving ? "保存中…" : "保存伏笔"}</CreateButton></div></div>;
}

function Details({ item, chapters, onEdit, onDelete, deleting, formError }: { item: ForeshadowingRecord; chapters: Chapter[]; onEdit: () => void; onDelete: () => void; deleting: boolean; formError: string }) {
  const chapterName = (id: string | null, title: string | null) => title || chapterLabel(chapters.find((chapter) => chapter.id === id));
  return <div className="foreshadow-details"><div className="foreshadow-detail-heading"><div><span className="planning-eyebrow">FORESHADOWING · r{item.revision}</span><h2>{item.title}</h2><div className="foreshadow-badges"><span className={`foreshadow-badge status-${item.status}`}>{statusLabel[item.status]}</span><span className="foreshadow-badge">重要度 {item.importance}/5</span>{item.is_overdue && <span className="foreshadow-badge is-overdue">超期</span>}</div></div><div className="foreshadow-detail-actions"><button className="planning-secondary" onClick={onEdit}><Check size={13} />编辑</button><button className="planning-icon-button" disabled={deleting} aria-label="删除伏笔" title="删除伏笔" onClick={onDelete}><Trash2 size={14} /></button></div></div>{item.overdue_reason && <div className="foreshadow-overdue"><AlertCircle size={14} />{item.overdue_reason}</div>}<p className="foreshadow-description">{item.description || "尚无描述。"}</p><dl className="foreshadow-definition"><div><dt>埋设位置</dt><dd>{chapterName(item.setup_chapter_id, item.setup_chapter_title)}{item.setup_paragraph ? ` · 第 ${item.setup_paragraph} 段` : ""}</dd></div><div><dt>计划回收</dt><dd>{chapterName(item.planned_resolution_chapter_id, item.planned_resolution_chapter_title)}</dd></div><div><dt>实际回收</dt><dd>{chapterName(item.actual_resolution_chapter_id, item.actual_resolution_chapter_title)}</dd></div></dl><div className="foreshadow-meaning-grid"><article><span>表层含义</span><p>{item.surface_meaning || "尚未记录"}</p></article><article><span>真实含义</span><p>{item.true_meaning || "尚未记录"}</p></article></div><div className="foreshadow-detail-section"><span className="planning-eyebrow">LINKS</span><h4>关联目标</h4>{item.links.length ? <div className="foreshadow-link-chips">{item.links.map((link) => <span key={`${link.target_type}-${link.target_id}`}>{link.target_name} · {link.relation}</span>)}</div> : <p className="foreshadow-muted">暂未关联实体、事件或时间线。</p>}</div><div className="foreshadow-detail-section"><span className="planning-eyebrow">NOTES</span><h4>备注</h4><p className="foreshadow-notes">{item.notes || "尚未记录备注。"}</p></div>{formError && <div className="foreshadow-form-error" role="alert"><AlertCircle size={14} />{formError}</div>}</div>;
}
