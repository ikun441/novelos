"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent } from "react";
import { ArrowRight, Check, Plus, Trash2, X } from "lucide-react";
import { CreateButton } from "@/components/create-button";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import {
  api,
  type PlotCondition,
  type PlotConditionField,
  type PlotEdgeKind,
  type PlotEdgeRecord,
  type PlotGraphAnalysis,
  type PlotGraphRecord,
  type PlotNodeKind,
  type PlotNodeLevel,
  type PlotNodeRecord,
  type PlotNodeReferenceInput,
  type PlotNodeReferenceTarget,
  type PlotNodeStatus,
  type ForeshadowingRecord,
  type NovelDetail,
  type StoryEventRecord,
  type StoryTimelineRecord,
} from "@/lib/api";

type NodeDraft = {
  title: string;
  summary: string;
  kind: PlotNodeKind;
  level: PlotNodeLevel;
  status: PlotNodeStatus;
  x: number;
  y: number;
  references: PlotNodeReferenceInput[];
};

type TargetOption = { value: string; label: string };

const nodeKinds: { value: PlotNodeKind; label: string }[] = (
  ["开端", "转折", "冲突", "揭示", "高潮", "伏笔", "回收", "结局", "线索", "自定义"] as PlotNodeKind[]
).map((value) => ({ value, label: value }));
const levels: { value: PlotNodeLevel; label: string }[] = (
  ["S", "A", "B", "C", "D"] as PlotNodeLevel[]
).map((value) => ({ value, label: value + " 级" }));
const statuses: { value: PlotNodeStatus; label: string }[] = (
  ["草稿", "计划中", "进行中", "已完成", "搁置"] as PlotNodeStatus[]
).map((value) => ({ value, label: value }));
const edgeKinds: { value: PlotEdgeKind; label: string }[] = (
  ["普通", "条件", "互斥", "平行", "自定义"] as PlotEdgeKind[]
).map((value) => ({ value, label: value }));
const referenceTypes: { value: PlotNodeReferenceTarget; label: string }[] = [
  { value: "entity", label: "人物 / 设定" },
  { value: "chapter", label: "章节" },
  { value: "story_event", label: "故事事件" },
  { value: "timeline", label: "时间线" },
  { value: "foreshadowing", label: "伏笔" },
];
const conditionModes = [
  { value: "text", label: "文本条件" },
  { value: "declarative", label: "声明式条件" },
];
const conditionFields: { value: PlotConditionField; label: string }[] = [
  { value: "node.status", label: "节点状态" },
  { value: "node.kind", label: "节点类型" },
  { value: "node.level", label: "节点等级" },
  { value: "reference.exists", label: "存在关联" },
  { value: "reference.target_type", label: "关联类型" },
  { value: "reference.target_id", label: "关联目标 ID" },
  { value: "story_event.world_time", label: "事件世界时间" },
  { value: "story_event.narrative_time", label: "事件叙事时间" },
];
const conditionOperators = [
  { value: "equals", label: "等于" },
  { value: "contains", label: "包含" },
  { value: "exists", label: "存在" },
];

function clampPosition(value: number) {
  return Math.max(6, Math.min(94, Number.isFinite(value) ? value : 50));
}

function draftFromNode(node: PlotNodeRecord): NodeDraft {
  return {
    title: node.title,
    summary: node.summary,
    kind: node.kind,
    level: node.level,
    status: node.status,
    x: node.position.x,
    y: node.position.y,
    references: (node.references ?? []).map(({ target_type, target_id, relation, evidence }) => ({ target_type, target_id, relation, evidence })),
  };
}

function nodePosition(node: PlotNodeRecord) {
  return { left: `${clampPosition(node.position.x)}%`, top: `${clampPosition(node.position.y)}%` };
}

export function PlotGraphWorkspace({ novelId, onNotify }: { novelId: string; onNotify: (message: string) => void }) {
  const [graph, setGraph] = useState<PlotGraphRecord | null>(null);
  const [analysis, setAnalysis] = useState<PlotGraphAnalysis | null>(null);
  const [detail, setDetail] = useState<NovelDetail | null>(null);
  const [events, setEvents] = useState<StoryEventRecord[]>([]);
  const [timelines, setTimelines] = useState<StoryTimelineRecord[]>([]);
  const [foreshadowings, setForeshadowings] = useState<ForeshadowingRecord[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [draft, setDraft] = useState<NodeDraft | null>(null);
  const [newNode, setNewNode] = useState(false);
  const [edgeFormOpen, setEdgeFormOpen] = useState(false);
  const [edgeSource, setEdgeSource] = useState("");
  const [edgeTarget, setEdgeTarget] = useState("");
  const [edgeKind, setEdgeKind] = useState<PlotEdgeKind>("普通");
  const [edgeCondition, setEdgeCondition] = useState("");
  const [edgeConditionMode, setEdgeConditionMode] = useState<"text" | "declarative">("text");
  const [edgeConditionField, setEdgeConditionField] = useState<PlotConditionField>("node.status");
  const [edgeConditionOperator, setEdgeConditionOperator] = useState<"equals" | "contains" | "exists">("equals");
  const [edgeConditionValue, setEdgeConditionValue] = useState("");
  const [referenceType, setReferenceType] = useState<PlotNodeReferenceTarget>("entity");
  const [referenceTargetId, setReferenceTargetId] = useState("");
  const [referenceRelation, setReferenceRelation] = useState("关联剧情");
  const [referenceEvidence, setReferenceEvidence] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [loadError, setLoadError] = useState("");
  const boardRef = useRef<HTMLDivElement>(null);
  const graphRef = useRef<PlotGraphRecord | null>(null);

  useEffect(() => { graphRef.current = graph; }, [graph]);

  const refresh = useCallback(async () => {
    if (!novelId) { setGraph(null); setAnalysis(null); setDetail(null); setEvents([]); setTimelines([]); setForeshadowings([]); setLoading(false); return; }
    setLoadError("");
    try {
      const [next, nextAnalysis, nextDetail, nextEvents, nextTimelines, nextForeshadowings] = await Promise.all([
        api<PlotGraphRecord>(`/novels/${novelId}/plot-graph`),
        api<PlotGraphAnalysis>(`/novels/${novelId}/plot-graph/analysis`),
        api<NovelDetail>(`/novels/${novelId}`),
        api<StoryEventRecord[]>(`/novels/${novelId}/story-events`),
        api<StoryTimelineRecord[]>(`/novels/${novelId}/timelines`),
        api<ForeshadowingRecord[]>(`/novels/${novelId}/foreshadowing`),
      ]);
      setGraph(next); setAnalysis(nextAnalysis); setDetail(nextDetail); setEvents(nextEvents); setTimelines(nextTimelines); setForeshadowings(nextForeshadowings);
      setSelectedId((current) => next.nodes.some((node) => node.id === current) ? current : next.nodes[0]?.id ?? "");
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : "剧情图载入失败。");
    } finally { setLoading(false); }
  }, [novelId]);

  useEffect(() => { void refresh(); }, [refresh]);

  const nodes = graph?.nodes ?? [];
  const edges = graph?.edges ?? [];
  const selectedNode = nodes.find((node) => node.id === selectedId) ?? null;
  const nodeById = useMemo(() => new Map(nodes.map((node) => [node.id, node])), [nodes]);
  const nodeOptions = nodes.map((node) => ({ value: node.id, label: node.title }));
  const referenceOptions = useMemo<Record<PlotNodeReferenceTarget, TargetOption[]>>(() => ({
    entity: (detail?.entities ?? []).map((entity) => ({ value: entity.id, label: entity.name + " · " + entity.kind })),
    chapter: (detail?.chapters ?? []).map((chapter) => ({ value: chapter.id, label: chapter.title })),
    story_event: events.map((event) => ({ value: event.id, label: event.title })),
    timeline: timelines.map((timeline) => ({ value: timeline.id, label: timeline.name })),
    foreshadowing: foreshadowings.map((item) => ({ value: item.id, label: item.title })),
  }), [detail, events, foreshadowings, timelines]);
  const issueCount = analysis ? analysis.unreachable_node_ids.length + analysis.cycle_node_ids.length + analysis.conditional_edges_without_text.length + analysis.invalid_condition_edge_ids.length : 0;

  function selectNode(node: PlotNodeRecord) { setSelectedId(node.id); setDraft(null); setNewNode(false); }

  function openNewNode() {
    const index = nodes.length;
    setSelectedId(""); setNewNode(true); setReferenceTargetId(""); setReferenceRelation("关联剧情"); setReferenceEvidence("");
    setDraft({ title: "", summary: "", kind: "自定义", level: "C", status: "草稿", x: 12 + (index % 4) * 24, y: 18 + (Math.floor(index / 4) % 3) * 27, references: [] });
  }

  function resetEdgeForm() {
    setEdgeFormOpen(false); setEdgeSource(""); setEdgeTarget(""); setEdgeCondition("");
    setEdgeConditionMode("text"); setEdgeConditionField("node.status");
    setEdgeConditionOperator("equals"); setEdgeConditionValue(""); setEdgeKind("普通");
  }

  function buildConditionExpression(): PlotCondition | null {
    if (edgeConditionMode !== "declarative") return null;
    if (edgeConditionOperator === "exists") return { op: "exists", field: edgeConditionField };
    const value = edgeConditionValue.trim();
    if (!value) return null;
    return { op: edgeConditionOperator, field: edgeConditionField, value };
  }

  function openNodeEditor(node: PlotNodeRecord) {
    setSelectedId(node.id); setNewNode(false); setReferenceType(node.references?.[0]?.target_type ?? "entity"); setReferenceTargetId(""); setReferenceRelation("关联剧情"); setReferenceEvidence(""); setDraft(draftFromNode(node));
  }

  function closeEditor() { setDraft(null); setNewNode(false); }

  async function saveNode() {
    if (!draft || !draft.title.trim()) { onNotify("请先填写剧情节点名称。"); return; }
    setSaving(true);
    try {
      const payload = { title: draft.title.trim(), summary: draft.summary, kind: draft.kind, level: draft.level, status: draft.status, position: { x: clampPosition(draft.x), y: clampPosition(draft.y) }, references: draft.references };
      const saved = newNode
        ? await api<PlotNodeRecord>(`/novels/${novelId}/plot-nodes`, { method: "POST", body: JSON.stringify(payload) })
        : selectedNode
          ? await api<PlotNodeRecord>(`/plot-nodes/${selectedNode.id}`, { method: "PUT", body: JSON.stringify({ ...payload, revision: selectedNode.revision }) })
          : null;
      if (!saved) return;
      await refresh(); setSelectedId(saved.id); closeEditor(); onNotify(newNode ? "剧情节点已创建。" : "剧情节点已更新。");
    } catch (error) { onNotify(error instanceof Error ? error.message : "剧情节点保存失败。"); }
    finally { setSaving(false); }
  }

  function addReference() {
    if (!draft || !referenceTargetId) { onNotify("请选择要关联的作品数据。"); return; }
    if (draft.references.some((item) => item.target_type === referenceType && item.target_id === referenceTargetId)) { onNotify("该作品数据已经关联到当前节点。"); return; }
    setDraft({ ...draft, references: [...draft.references, { target_type: referenceType, target_id: referenceTargetId, relation: referenceRelation.trim() || "关联剧情", evidence: referenceEvidence.trim() }] });
    setReferenceTargetId(""); setReferenceEvidence("");
  }

  function referenceLabel(reference: PlotNodeReferenceInput) {
    return referenceOptions[reference.target_type].find((option) => option.value === reference.target_id)?.label ?? reference.target_id;
  }

  async function deleteNode(node: PlotNodeRecord) {
    if (!window.confirm(`删除“${node.title}”？相关连线和关联也会被移除。`)) return;
    setSaving(true);
    try { await api<void>(`/plot-nodes/${node.id}?revision=${node.revision}`, { method: "DELETE" }); setSelectedId(""); closeEditor(); await refresh(); onNotify("剧情节点已删除。"); }
    catch (error) { onNotify(error instanceof Error ? error.message : "剧情节点删除失败。"); }
    finally { setSaving(false); }
  }

  async function createEdge() {
    if (!edgeSource || !edgeTarget || edgeSource === edgeTarget) { onNotify("请选择两个不同的剧情节点。"); return; }
    const conditionExpression = buildConditionExpression();
    if (edgeConditionMode === "declarative" && !conditionExpression) { onNotify("请填写声明式条件值，或选择“存在”。"); return; }
    setSaving(true);
    try { await api<PlotEdgeRecord>(`/novels/${novelId}/plot-edges`, { method: "POST", body: JSON.stringify({ source: edgeSource, target: edgeTarget, kind: edgeKind, condition: edgeCondition.trim(), condition_expression: conditionExpression }) }); resetEdgeForm(); await refresh(); onNotify("剧情连线已创建。"); }
    catch (error) { onNotify(error instanceof Error ? error.message : "剧情连线创建失败。"); }
    finally { setSaving(false); }
  }

  async function deleteEdge(edge: PlotEdgeRecord) {
    setSaving(true);
    try { await api<void>(`/plot-edges/${edge.id}?revision=${edge.revision}`, { method: "DELETE" }); await refresh(); onNotify("剧情连线已删除。"); }
    catch (error) { onNotify(error instanceof Error ? error.message : "剧情连线删除失败。"); }
    finally { setSaving(false); }
  }

  function handleBoardPointerDown(event: ReactPointerEvent<HTMLDivElement>) {
    const target = (event.target as HTMLElement).closest<HTMLButtonElement>("[data-plot-node]");
    if (!target || !boardRef.current) return;
    const nodeId = target.dataset.plotNode;
    if (!nodeId) return;
    target.setPointerCapture(event.pointerId); target.dataset.dragging = "true"; setSelectedId(nodeId);
  }

  function handleBoardPointerMove(event: ReactPointerEvent<HTMLDivElement>) {
    const target = (event.target as HTMLElement).closest<HTMLButtonElement>("[data-plot-node][data-dragging='true']");
    const currentGraph = graphRef.current;
    if (!target || !boardRef.current || !currentGraph) return;
    const nodeId = target.dataset.plotNode;
    const rect = boardRef.current.getBoundingClientRect();
    if (!nodeId || !rect.width || !rect.height) return;
    const x = clampPosition(((event.clientX - rect.left) / rect.width) * 100);
    const y = clampPosition(((event.clientY - rect.top) / rect.height) * 100);
    const nextGraph = { ...currentGraph, nodes: currentGraph.nodes.map((node) => node.id === nodeId ? { ...node, position: { x, y } } : node) };
    graphRef.current = nextGraph; setGraph(nextGraph);
  }

  async function handleBoardPointerUp(event: ReactPointerEvent<HTMLDivElement>) {
    const target = (event.target as HTMLElement).closest<HTMLButtonElement>("[data-plot-node][data-dragging='true']");
    const currentGraph = graphRef.current;
    if (!target || !currentGraph) return;
    target.dataset.dragging = "false";
    const node = currentGraph.nodes.find((item) => item.id === target.dataset.plotNode);
    if (!node) return;
    try { await api<PlotNodeRecord>(`/plot-nodes/${node.id}`, { method: "PUT", body: JSON.stringify({ title: node.title, summary: node.summary, kind: node.kind, level: node.level, status: node.status, position: node.position, references: node.references, revision: node.revision }) }); await refresh(); }
    catch (error) { onNotify(error instanceof Error ? error.message : "节点位置保存失败。"); await refresh(); }
  }

  return <div className="plot-layout plot-graph-live">
    <section className="planning-surface plot-board">
      <header className="plot-board-toolbar"><div><span className="planning-eyebrow">PLOT CANVAS · SAVED DATA</span><strong>{nodes.length} 个节点 · {edges.length} 条连线</strong></div><div><button className="planning-secondary" disabled={saving || nodes.length < 2} onClick={() => { setEdgeFormOpen((open) => !open); setEdgeSource(selectedNode?.id ?? nodes[0]?.id ?? ""); setEdgeTarget(nodes.find((node) => node.id !== (selectedNode?.id ?? nodes[0]?.id))?.id ?? ""); }}>{edgeFormOpen ? "取消连线" : "添加连线"}</button><CreateButton size="sm" disabled={saving || !novelId} onClick={openNewNode}><Plus size={13} />添加节点</CreateButton></div></header>
      {edgeFormOpen && <div className="plot-edge-form"><div className="plot-edge-form-row"><GlassSelect label={<span className="sr-only">起点节点</span>} value={edgeSource || null} placeholder="起点" onValueChange={(value) => value && setEdgeSource(value)} options={nodeOptions} density="compact" className="novel-glass-select" /><ArrowRight size={14} /><GlassSelect label={<span className="sr-only">终点节点</span>} value={edgeTarget || null} placeholder="终点" onValueChange={(value) => value && setEdgeTarget(value)} options={nodeOptions} density="compact" className="novel-glass-select" /><GlassSelect label={<span className="sr-only">连线类型</span>} value={edgeKind} onValueChange={(value) => setEdgeKind((value ?? "普通") as PlotEdgeKind)} options={edgeKinds} density="compact" className="novel-glass-select" /></div><div className="plot-edge-condition-row"><GlassSelect label={<span className="sr-only">条件模式</span>} value={edgeConditionMode} onValueChange={(value) => setEdgeConditionMode((value ?? "text") as "text" | "declarative")} options={conditionModes} density="compact" className="novel-glass-select" /><input className="plot-edge-condition" maxLength={4000} value={edgeCondition} onChange={(event) => setEdgeCondition(event.target.value)} placeholder="条件说明（可选）" />{edgeConditionMode === "declarative" && <><GlassSelect label={<span className="sr-only">条件字段</span>} value={edgeConditionField} onValueChange={(value) => setEdgeConditionField((value ?? "node.status") as PlotConditionField)} options={conditionFields} density="compact" className="novel-glass-select" /><GlassSelect label={<span className="sr-only">条件操作</span>} value={edgeConditionOperator} onValueChange={(value) => setEdgeConditionOperator((value ?? "equals") as "equals" | "contains" | "exists")} options={conditionOperators} density="compact" className="novel-glass-select" />{edgeConditionOperator !== "exists" && <input className="plot-edge-condition" maxLength={240} value={edgeConditionValue} onChange={(event) => setEdgeConditionValue(event.target.value)} placeholder="条件值" />}</>}<button className="planning-icon-button" disabled={saving} aria-label="保存连线" onClick={() => void createEdge()}><Check size={14} /></button></div></div>}
      <div ref={boardRef} className="plot-canvas plot-canvas-live" onPointerDown={handleBoardPointerDown} onPointerMove={handleBoardPointerMove} onPointerUp={(event) => void handleBoardPointerUp(event)}>
        {loading ? <p className="planning-empty plot-canvas-message">正在载入剧情图…</p> : loadError ? <div className="plot-canvas-message"><p className="planning-empty">{loadError}</p><button className="planning-secondary" onClick={() => void refresh()}>重新载入</button></div> : nodes.length === 0 ? <div className="plot-canvas-message"><p className="planning-empty">还没有剧情节点。先添加一个节点，开始建立主线与分支。</p><CreateButton size="sm" onClick={openNewNode}><Plus size={13} />添加首个节点</CreateButton></div> : <><svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><defs><marker id="plot-arrow-live" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" /></marker></defs>{edges.map((edge) => { const source = nodeById.get(edge.source); const target = nodeById.get(edge.target); if (!source || !target) return null; return <line key={edge.id} x1={source.position.x} y1={source.position.y} x2={target.position.x} y2={target.position.y} className={`plot-edge-line edge-${edge.kind}`} markerEnd="url(#plot-arrow-live)" />; })}</svg>{nodes.map((node) => <button key={node.id} type="button" data-plot-node={node.id} className={`plot-node plot-node-live${selectedId === node.id ? " active" : ""}`} style={nodePosition(node)} onClick={() => selectNode(node)} onDoubleClick={() => openNodeEditor(node)}><span>{node.kind} · {node.level}</span><strong>{node.title}</strong><small>{node.summary || "尚无节点说明"}</small><i>{node.status}</i></button>)}</>}
      </div>
      <footer className="plot-board-footer"><span><span className="planning-dot" />拖动节点后自动保存</span><span>节点 revision 受并发保护</span>{analysis && <span className={issueCount ? "plot-analysis-warning" : "plot-analysis-ok"}>{issueCount ? "发现 " + issueCount + " 项需要检查" : "结构检查通过"}</span>}</footer>
    </section>
    <aside className="planning-surface plot-inspector plot-live-inspector">
      {draft ? <><div className="plot-inspector-heading"><div><span className="planning-eyebrow">{newNode ? "NEW PLOT NODE" : "EDIT PLOT NODE"}</span><h3>{newNode ? "新建剧情节点" : "编辑剧情节点"}</h3></div><button className="planning-icon-button" aria-label="关闭节点编辑" onClick={closeEditor}><X size={15} /></button></div><label className="plot-live-field"><span>节点名称</span><input autoFocus className="story-data-input" maxLength={160} value={draft.title} onChange={(event) => setDraft({ ...draft, title: event.target.value })} placeholder="例如：潮汐集市" /></label><label className="plot-live-field"><span>节点说明</span><textarea className="story-data-input story-data-textarea" rows={4} maxLength={12000} value={draft.summary} onChange={(event) => setDraft({ ...draft, summary: event.target.value })} placeholder="记录节点发生的变化" /></label><div className="plot-live-field-grid"><GlassSelect label="节点类型" value={draft.kind} onValueChange={(value) => setDraft({ ...draft, kind: (value ?? "自定义") as PlotNodeKind })} options={nodeKinds} density="compact" className="novel-glass-select" /><GlassSelect label="等级" value={draft.level} onValueChange={(value) => setDraft({ ...draft, level: (value ?? "C") as PlotNodeLevel })} options={levels} density="compact" className="novel-glass-select" /><GlassSelect label="状态" value={draft.status} onValueChange={(value) => setDraft({ ...draft, status: (value ?? "草稿") as PlotNodeStatus })} options={statuses} density="compact" className="novel-glass-select" /></div><div className="plot-position-grid"><label className="plot-live-field"><span>横向位置</span><input className="story-data-input" type="number" min={0} max={100} value={draft.x} onChange={(event) => setDraft({ ...draft, x: Number(event.target.value) })} /></label><label className="plot-live-field"><span>纵向位置</span><input className="story-data-input" type="number" min={0} max={100} value={draft.y} onChange={(event) => setDraft({ ...draft, y: Number(event.target.value) })} /></label></div><div className="story-data-reference-editor plot-node-reference-editor"><div><strong>关联作品数据</strong><small>把节点连接到人物、设定、章节或故事事件</small></div><div className="story-data-reference-controls"><GlassSelect label={<span className="sr-only">关联目标类型</span>} value={referenceType} onValueChange={(value) => { setReferenceType((value ?? "entity") as PlotNodeReferenceTarget); setReferenceTargetId(""); }} options={referenceTypes} density="compact" className="novel-glass-select" /><GlassSelect label={<span className="sr-only">关联目标</span>} value={referenceTargetId || null} placeholder="选择目标" onValueChange={(value) => value && setReferenceTargetId(value)} options={referenceOptions[referenceType]} density="compact" className="novel-glass-select" /><input className="story-data-input" maxLength={80} value={referenceRelation} onChange={(event) => setReferenceRelation(event.target.value)} aria-label="关联关系" placeholder="关系" /><input className="story-data-input" maxLength={2000} value={referenceEvidence} onChange={(event) => setReferenceEvidence(event.target.value)} aria-label="关联证据" placeholder="证据（可选）" /><button className="planning-icon-button" disabled={!referenceTargetId} aria-label="添加节点关联" onClick={addReference}><Plus size={15} /></button></div>{draft.references.length > 0 && <div className="story-data-reference-list">{draft.references.map((reference) => <span key={reference.target_type + ":" + reference.target_id} title={reference.evidence || undefined}>{referenceLabel(reference)} · {reference.relation}{reference.evidence ? " · 有证据" : ""}<button aria-label={"移除" + referenceLabel(reference) + "关联"} onClick={() => setDraft({ ...draft, references: draft.references.filter((item) => item.target_type !== reference.target_type || item.target_id !== reference.target_id) })}><X size={11} /></button></span>)}</div>}</div><div className="plot-inspector-actions"><button className="planning-secondary" disabled={saving} onClick={closeEditor}>取消</button><CreateButton size="sm" disabled={saving || !draft.title.trim()} onClick={() => void saveNode()}>{saving ? "保存中…" : "保存节点"}</CreateButton></div></> : <><div className="planning-panel-title"><div><span className="planning-eyebrow">NODE INSPECTOR</span><h3>{selectedNode?.title ?? "剧情图"}</h3></div>{selectedNode && <button className="planning-icon-button" disabled={saving} aria-label="删除节点" title="删除节点" onClick={() => void deleteNode(selectedNode)}><Trash2 size={14} /></button>}</div>{selectedNode ? <><span className="planning-chip">{selectedNode.kind} · {selectedNode.level} · {selectedNode.status}</span><p>{selectedNode.summary || "尚无节点说明。"}</p><div className="plot-inspector-field"><span>前置节点</span><strong>{edges.filter((edge) => edge.target === selectedNode.id).map((edge) => edge.source_title).join("、") || "无 · 故事起点"}</strong></div><div className="plot-inspector-field"><span>后续节点</span><strong>{edges.filter((edge) => edge.source === selectedNode.id).map((edge) => edge.target_title).join("、") || "尚未连接"}</strong></div><div className="plot-inspector-actions"><button className="planning-secondary" onClick={() => openNodeEditor(selectedNode)}>编辑节点</button><button className="planning-secondary" onClick={() => { setEdgeFormOpen(true); setEdgeSource(selectedNode.id); setEdgeTarget(nodes.find((node) => node.id !== selectedNode.id)?.id ?? ""); }}>连接节点 <ArrowRight size={13} /></button></div></> : <p className="planning-empty">选择一个节点查看详情，或添加新的剧情节点。</p>}{selectedNode && <div className="plot-node-reference-list"><div className="plot-edge-list-heading"><span>关联作品数据</span><small>{selectedNode.references?.length ?? 0} 项</small></div>{selectedNode.references?.length ? selectedNode.references.map((reference) => <div className="plot-node-reference-row" key={reference.id}><span><strong>{reference.target_name}</strong><small>{reference.target_kind} · {reference.relation}</small></span></div>) : <small className="plot-live-muted">还没有关联人物、设定、章节或故事事件。</small>}</div>}<div className="plot-edge-list"><div className="plot-edge-list-heading"><span>当前连线</span><small>{edges.length} 条</small></div>{edges.length ? edges.map((edge) => <div className="plot-edge-row" key={edge.id}><span>{edge.source_title} <ArrowRight size={11} /> {edge.target_title}</span><button className="planning-icon-button" disabled={saving} aria-label="删除剧情连线" onClick={() => void deleteEdge(edge)}><Trash2 size={12} /></button></div>) : <small className="plot-live-muted">还没有剧情连线。</small>}</div></>}
    </aside>
  </div>;
}
