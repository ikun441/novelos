"use client";

import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent } from "react";
import { AlertTriangle, ArrowRight, Bookmark, Check, Clock3, Copy, Download, GitBranch, History, Info, LayoutGrid, Link2, Maximize2, Minus, Pencil, Plus, Redo2, RotateCcw, Trash2, Undo2, X } from "lucide-react";
import { CreateButton } from "@/components/create-button";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { PlotLevelBadge, PlotLevelSelect, PlotLevelSettings } from "@/components/plot-levels";
import { PlotNodeNotesPanel } from "@/components/plot-node-notes";
import type { PlotLevelConfig } from "@/lib/plot-levels";
import { downloadPlotGraph } from "@/lib/plot-graph-export";
import { checkedPlotLayout, clampPlotPosition, plotGraphCanvasSize } from "@/lib/plot-graph-layout";
import "./plot-graph-viewport.css";
import { clampPlotZoom, fitPlotZoom, plotZoomMaximum, plotZoomMinimum, plotZoomScroll } from "@/lib/plot-graph-viewport";
import { canRetainPlotLineHistory, checkedPlotLineSave, plotLineEditSnapshot, type PlotLineEdit, type PlotLineRecord } from "@/lib/plot-line-history";
import { checkedPlotNodeStructure, type PlotNodeCommand, type PlotNodeStructureResult } from "@/lib/plot-node-operations";
import { checkedPlotLineStructure, samePlotLineStructureGraph, type PlotLineCommand, type PlotLineStructureResult } from "@/lib/plot-line-operations";
import { checkedPlotLineVersions, checkedPlotLineVersionRestore, type PlotLineVersion } from "@/lib/plot-line-versions";
import { checkedPlotEdgeStructure, plotGraphRevisions, samePlotStructureGraph, type PlotEdgeCommand, type PlotEdgeStructureResult } from "@/lib/plot-edge-operations";
import { advancePlotHistory, canRetainPlotHistory, canRetainPlotEdgeHistory, canRetainPlotMembershipHistory, checkedPlotMembership, plotMembershipIds, checkedPlotEdgeEdit, checkedPlotNodeEdit, plotEdgeEditSnapshot, plotNodeEditSnapshot, type PlotEdgeEdit, type PlotNodeEdit, type PlotOperationHistory } from "@/lib/plot-graph-history";
import { foreshadowingPlotLinks } from "@/lib/foreshadowing-links";
import { describePlotNodeNotes, plotNodeNotesForSave, preserveLayoutNotes, readPlotNodeNotes } from "@/lib/plot-node-notes";
import {
  api,
  type PlotCondition,
  type PlotConditionField,
  type PlotConsistencyReport,
  type PlotGraphEvaluationReport,
  type PlotEdgeKind,
  type PlotEdgeRecord,
  type PlotGraphAnalysis,
  type PlotGraphRecord,
  type PlotNodeKind,
  type PlotNodeLevel,
  type PlotNodeNotes,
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
  original: PlotNodeRecord | null;
  notes: PlotNodeNotes;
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
type PositionSnapshot = Record<string, { x: number; y: number }>;
type PlotLineKind = PlotLineEdit["kind"];
type PlotNodeWithLines = PlotNodeRecord & { plot_lines: PlotLineRecord[] };
type PlotGraphWithLines = Omit<PlotGraphRecord, "nodes"> & { plot_lines: PlotLineRecord[]; nodes: PlotNodeWithLines[] };
type PlotLineDraft = Pick<PlotLineRecord, "name" | "kind" | "description" | "color">;
type PlotHistoryEntry = {
  entityId: string;
  versionId: string;
  kind: "node" | "edge" | "line";
  lineVersion?: PlotLineVersion;
  revision: number;
  source: "update" | "delete" | "restore";
  title?: string;
  sourceNode?: string;
  targetNode?: string;
  createdAt: string;
};
type DeletedPlotEntry = {
  kind: "node" | "edge";
  id: string;
  version_id: string;
  revision: number;
  source: "delete";
  title?: string | null;
  source_node?: string | null;
  target_node?: string | null;
  created_at: string;
};
type PlotHistoryPanel = { title: string; deleted: boolean; entries: PlotHistoryEntry[]; loading: boolean; error: string; lineGraph?: PlotGraphWithLines };

const nodeActionStyle = { minHeight: 29, paddingInline: 6, gap: 4, fontSize: 10, whiteSpace: "nowrap" } as const;

const plotLineKinds: { value: PlotLineKind; label: string }[] = (
  ["主线", "人物线", "感情线", "阵营线", "悬疑线", "支线", "隐藏线", "自定义"] as PlotLineKind[]
).map((value) => ({ value, label: value }));

function graphPositions(graph: PlotGraphRecord): PositionSnapshot {
  return Object.fromEntries(graph.nodes.map((node) => [node.id, { ...node.position }]));
}

function samePositions(first: PositionSnapshot, second: PositionSnapshot) {
  const identifiers = Object.keys(first);
  return identifiers.length === Object.keys(second).length && identifiers.every((identifier) => (
    first[identifier].x === second[identifier]?.x && first[identifier].y === second[identifier]?.y
  ));
}

const nodeKinds: { value: PlotNodeKind; label: string }[] = (
  ["开端", "转折", "冲突", "揭示", "高潮", "伏笔", "回收", "结局", "线索", "自定义"] as PlotNodeKind[]
).map((value) => ({ value, label: value }));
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

type ConditionDraft =
  | { key: string; kind: "predicate"; field: PlotConditionField; operator: "equals" | "contains" | "exists"; value: string }
  | { key: string; kind: "group"; operator: "all" | "any"; items: ConditionDraft[] }
  | { key: string; kind: "not"; item: ConditionDraft };

let conditionDraftSequence = 0;

function nextConditionKey() {
  conditionDraftSequence += 1;
  return `plot-condition-${conditionDraftSequence}`;
}

function createPredicateDraft(): ConditionDraft {
  return { key: nextConditionKey(), kind: "predicate", field: "node.status", operator: "equals", value: "" };
}

function createGroupDraft(operator: "all" | "any" = "all"): ConditionDraft {
  return { key: nextConditionKey(), kind: "group", operator, items: [createPredicateDraft()] };
}

function createNotDraft(): ConditionDraft {
  return { key: nextConditionKey(), kind: "not", item: createPredicateDraft() };
}

function conditionDraftFromValue(condition: PlotCondition | null): ConditionDraft {
  if (!condition) return createPredicateDraft();
  if (condition.op === "all" || condition.op === "any") {
    return { key: nextConditionKey(), kind: "group", operator: condition.op, items: condition.items.map(conditionDraftFromValue) };
  }
  if (condition.op === "not") return { key: nextConditionKey(), kind: "not", item: conditionDraftFromValue(condition.item) };
  if (condition.op === "equals" || condition.op === "contains" || condition.op === "exists") {
    return {
      key: nextConditionKey(), kind: "predicate", field: condition.field, operator: condition.op,
      value: condition.op === "exists" ? "" : String(condition.value),
    };
  }
  return createPredicateDraft();
}

function parseConditionValue(value: string, operator: "equals" | "contains") {
  const normalized = value.trim();
  if (operator === "contains") return normalized;
  if (normalized === "true") return true;
  if (normalized === "false") return false;
  if (/^-?\d+(\.\d+)?$/.test(normalized)) return Number(normalized);
  return normalized;
}

function conditionFromDraft(draft: ConditionDraft): PlotCondition | null {
  if (draft.kind === "predicate") {
    if (draft.operator === "exists") return { op: "exists", field: draft.field };
    if (!draft.value.trim()) return null;
    return { op: draft.operator, field: draft.field, value: parseConditionValue(draft.value, draft.operator) };
  }
  if (draft.kind === "not") {
    const item = conditionFromDraft(draft.item);
    return item ? { op: "not", item } : null;
  }
  const items = draft.items.map(conditionFromDraft);
  if (items.some((item): item is null => item === null)) return null;
  return items.length ? { op: draft.operator, items: items as PlotCondition[] } : null;
}

function ConditionEditor({ draft, onChange, onRemove, depth = 0 }: { draft: ConditionDraft; onChange: (draft: ConditionDraft) => void; onRemove?: () => void; depth?: number }) {
  if (draft.kind === "predicate") {
    return <div className="plot-condition-row" data-depth={depth}>
      <GlassSelect label={<span className="sr-only">条件字段</span>} value={draft.field} onValueChange={(value) => value && onChange({ ...draft, field: value as PlotConditionField })} options={conditionFields} density="compact" className="novel-glass-select" />
      <GlassSelect label={<span className="sr-only">条件操作</span>} value={draft.operator} onValueChange={(value) => value && onChange({ ...draft, operator: value as "equals" | "contains" | "exists" })} options={conditionOperators} density="compact" className="novel-glass-select" />
      {draft.operator !== "exists" && <input className="plot-edge-condition" maxLength={240} value={draft.value} onChange={(event) => onChange({ ...draft, value: event.target.value })} placeholder="条件值" />}
      {onRemove && <button className="planning-icon-button" aria-label="移除条件" onClick={onRemove}><X size={13} /></button>}
    </div>;
  }
  if (draft.kind === "not") {
    return <div className="plot-condition-not" data-depth={depth}>
      <div className="plot-condition-group-heading"><span>NOT</span>{onRemove && <button className="planning-icon-button" aria-label="移除否定条件" onClick={onRemove}><X size={13} /></button>}</div>
      <ConditionEditor draft={draft.item} onChange={(item) => onChange({ ...draft, item })} depth={depth + 1} />
    </div>;
  }
  return <div className="plot-condition-group" data-depth={depth}>
    <div className="plot-condition-group-heading"><GlassSelect label={<span className="sr-only">条件组合</span>} value={draft.operator} onValueChange={(value) => value && onChange({ ...draft, operator: value as "all" | "any" })} options={[{ value: "all", label: "全部满足" }, { value: "any", label: "任一满足" }]} density="compact" className="novel-glass-select" /><div className="plot-condition-add-actions"><button className="plot-condition-add" aria-label="添加条件" title="添加条件" onClick={() => onChange({ ...draft, items: [...draft.items, createPredicateDraft()] })}><Plus size={12} /></button><button className="plot-condition-add" aria-label="添加条件组合" title="添加条件组合" onClick={() => onChange({ ...draft, items: [...draft.items, createGroupDraft()] })}><GitBranch size={12} /></button><button className="plot-condition-add" aria-label="添加否定条件" title="添加否定条件" onClick={() => onChange({ ...draft, items: [...draft.items, createNotDraft()] })}><span>¬</span></button></div>{onRemove && <button className="planning-icon-button" aria-label="移除条件组合" onClick={onRemove}><X size={13} /></button>}</div>
    {draft.items.length ? draft.items.map((item, index) => <ConditionEditor key={item.key} draft={item} onChange={(next) => onChange({ ...draft, items: draft.items.map((current, currentIndex) => currentIndex === index ? next : current) })} onRemove={draft.items.length > 1 ? () => onChange({ ...draft, items: draft.items.filter((_, currentIndex) => currentIndex !== index) }) : undefined} depth={depth + 1} />) : <small className="plot-live-muted">组合中还没有条件。</small>}
  </div>;
}

function PlotConsistencyPanel({ report }: { report: PlotConsistencyReport | null }) {
  if (!report) return null;
  const severityIcon = { error: <AlertTriangle size={13} />, warning: <AlertTriangle size={13} />, info: <Info size={13} /> };
  return <section className="plot-consistency-panel">
    <div className="plot-edge-list-heading"><span><GitBranch size={13} />一致性检查</span><small>{report.issue_count ? `${report.issue_count} 项` : "通过"}</small></div>
    <div className="plot-consistency-summary"><span className="error">{report.error_count} 错误</span><span className="warning">{report.warning_count} 提醒</span><span className="info">{report.info_count} 信息</span></div>
    {report.issues.length ? <div className="plot-consistency-list">{report.issues.slice(0, 5).map((issue) => <div className={`plot-consistency-issue ${issue.severity}`} key={`${issue.source_type}:${issue.source_id}:${issue.code}`}><span>{severityIcon[issue.severity]}</span><p>{issue.message}</p></div>)}{report.issues.length > 5 && <small className="plot-live-muted">还有 {report.issues.length - 5} 项，请打开对应作品资料继续处理。</small>}</div> : <small className="plot-live-muted">剧情节点、连线、事件、时间线和伏笔之间没有发现明显冲突。</small>}
  </section>;
}

function PlotCrossDomainPanel({ nodes, timelines, foreshadowings, selectedId, onSelectNode }: { nodes: PlotNodeRecord[]; timelines: StoryTimelineRecord[]; foreshadowings: ForeshadowingRecord[]; selectedId: string; onSelectNode: (node: PlotNodeRecord) => void }) {
  const linkedNodes = (targetType: PlotNodeReferenceTarget, targetId: string) => nodes.filter((node) => node.references?.some((reference) => reference.target_type === targetType && reference.target_id === targetId));
  return <section className="plot-cross-domain-panel">
    <div className="plot-edge-list-heading"><span><Link2 size={13} />时间线与伏笔联动</span><small>{timelines.length + foreshadowings.length} 项</small></div>
    {!timelines.length && !foreshadowings.length ? <small className="plot-live-muted">创建时间线或伏笔后，这里会显示与剧情节点的联动。</small> : <div className="plot-cross-domain-grid">
      {timelines.length > 0 && <div className="plot-cross-domain-column"><div className="plot-cross-domain-column-heading"><Clock3 size={12} /><span>时间线</span></div>{timelines.slice(0, 5).map((timeline) => { const relatedNodes = linkedNodes("timeline", timeline.id); const progress = Math.min(100, Math.max(12, timeline.events.length * 16 + relatedNodes.length * 12)); return <button key={timeline.id} className={"plot-cross-domain-item" + (relatedNodes.some((node) => node.id === selectedId) ? " is-active" : "")} onClick={() => relatedNodes[0] && onSelectNode(relatedNodes[0])}><span className="plot-cross-domain-item-top"><strong>{timeline.name}</strong><small>{timeline.events.length} 事件</small></span><span className="plot-cross-domain-track"><i style={{ width: `${progress}%` }} /></span><span className="plot-cross-domain-item-meta">{relatedNodes.length ? `关联 ${relatedNodes.length} 个剧情节点` : "尚未关联剧情节点"}</span></button>; })}</div>}
      {foreshadowings.length > 0 && <div className="plot-cross-domain-column"><div className="plot-cross-domain-column-heading"><Bookmark size={12} /><span>伏笔</span></div>{foreshadowings.slice(0, 5).map((item) => { const { nodes: relatedNodes, lineNames } = foreshadowingPlotLinks(item, nodes); return <button key={item.id} className={"plot-cross-domain-item" + (relatedNodes.some((node) => node.id === selectedId) ? " is-active" : "")} onClick={() => relatedNodes[0] && onSelectNode(relatedNodes[0])}><span className="plot-cross-domain-item-top"><strong>{item.title}</strong><small className={`plot-foreshadow-status ${item.status}`}>{item.status === "resolved" ? "已回收" : item.status === "partial" ? "部分回收" : item.status === "abandoned" ? "已放弃" : "待回收"}</small></span><span className="plot-cross-domain-track"><i className={item.status === "resolved" ? "is-resolved" : undefined} style={{ width: `${item.status === "resolved" ? 100 : item.status === "partial" ? 58 : 28}%` }} /></span><span className="plot-cross-domain-item-meta">{relatedNodes.length ? `关联 ${relatedNodes.length} 个剧情节点` : "尚未关联剧情节点"}{lineNames.length > 0 && ` · 剧情线：${lineNames.join("、")}`}</span></button>; })}</div>}
    </div>}
  </section>;
}

function clampPosition(value: number) {
  return clampPlotPosition(value);
}

function draftFromNode(node: PlotNodeRecord): NodeDraft {
  return {
    original: node,
    notes: readPlotNodeNotes(node),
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
  const [graph, setGraph] = useState<PlotGraphWithLines | null>(null);
  const [levelConfig, setLevelConfig] = useState<PlotLevelConfig | null>(null);
  const savedLevels = levelConfig?.novel_id === novelId ? levelConfig : null;
  const levels = savedLevels?.levels;
  const [analysis, setAnalysis] = useState<PlotGraphAnalysis | null>(null);
  const [consistency, setConsistency] = useState<PlotConsistencyReport | null>(null);
  const [evaluation, setEvaluation] = useState<PlotGraphEvaluationReport | null>(null);
  const [detail, setDetail] = useState<NovelDetail | null>(null);
  const [events, setEvents] = useState<StoryEventRecord[]>([]);
  const [timelines, setTimelines] = useState<StoryTimelineRecord[]>([]);
  const [foreshadowings, setForeshadowings] = useState<ForeshadowingRecord[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [draft, setDraft] = useState<NodeDraft | null>(null);
  const newNode = draft?.original === null;
  const [edgeFormOpen, setEdgeFormOpen] = useState(false);
  const [edgeSource, setEdgeSource] = useState("");
  const [edgeTarget, setEdgeTarget] = useState("");
  const [edgeKind, setEdgeKind] = useState<PlotEdgeKind>("普通");
  const [edgeCondition, setEdgeCondition] = useState("");
  const [edgeConditionMode, setEdgeConditionMode] = useState<"text" | "declarative">("text");
  const [edgeConditionDraft, setEdgeConditionDraft] = useState<ConditionDraft>(createPredicateDraft());
  const [editingEdge, setEditingEdge] = useState<PlotEdgeRecord | null>(null);
  const [referenceType, setReferenceType] = useState<PlotNodeReferenceTarget>("entity");
  const [referenceTargetId, setReferenceTargetId] = useState("");
  const [referenceRelation, setReferenceRelation] = useState("关联剧情");
  const [referenceEvidence, setReferenceEvidence] = useState("");
  const [plotLineFilter, setPlotLineFilter] = useState("all");
  const [plotLineEditorId, setPlotLineEditorId] = useState<string | null>(null);
  const [plotLineDraft, setPlotLineDraft] = useState<PlotLineDraft | null>(null);
  const [assignmentDraft, setAssignmentDraft] = useState<{ original: PlotNodeWithLines; ids: string[] } | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [copying, setCopying] = useState(false);
  const copyHintId = useId();
  const [dragging, setDragging] = useState(false);
  const [zoom, setZoom] = useState(1);
  const viewportId = useId() + "-plot-viewport";
  const viewportRef = useRef<HTMLDivElement>(null);
  const zoomRef = useRef(1);
  const zoomScrollRef = useRef<{ left: number; top: number } | null>(null);
  const [canvasSize, setCanvasSize] = useState(() => plotGraphCanvasSize(null));
  const [loadError, setLoadError] = useState("");
  const [operationHistory, setOperationHistory] = useState<PlotOperationHistory>({ past: [], future: [] });
  const [historyPanel, setHistoryPanel] = useState<PlotHistoryPanel | null>(null);
  const [historyEdgeSelection, setHistoryEdgeSelection] = useState("");
  const historyRequestRef = useRef(0);
  const lineHistoryRestoreRef = useRef<AbortController | null>(null);
  const refreshRequestRef = useRef(0);
  const layoutRequestRef = useRef<AbortController | null>(null);
  const nodeEditRequestRef = useRef<AbortController | null>(null);
  const edgeEditRequestRef = useRef<AbortController | null>(null);
  const assignmentRequestRef = useRef<AbortController | null>(null);
  const edgeStructureRequestRef = useRef<AbortController | null>(null);
  const edgeCreationBaseRef = useRef<PlotGraphWithLines | null>(null);
  const plotLineRequestRef = useRef<AbortController | null>(null);
  const plotLineBaseRef = useRef<{ graph: PlotGraphWithLines; original: PlotLineRecord | null } | null>(null);
  const nodeStructureRequestRef = useRef<AbortController | null>(null);
  const nodeCreationBaseRef = useRef<PlotGraphWithLines | null>(null);
  const revealCopyRef = useRef("");
  const boardRef = useRef<HTMLDivElement>(null);
  const graphRef = useRef<PlotGraphWithLines | null>(null);
  const savingRef = useRef(false);
  const dragRef = useRef<{ nodeId: string; pointerId: number; position: { x: number; y: number }; moved: boolean } | null>(null);

  useEffect(() => { graphRef.current = graph; }, [graph]);

  useEffect(() => {
    historyRequestRef.current += 1;
    closeEditor();
    closePlotLineEditor();
    resetEdgeForm();
    setAssignmentDraft(null);
    setHistoryPanel(null);
    setHistoryEdgeSelection("");
    return () => { historyRequestRef.current += 1; };
  }, [novelId]);

  const refresh = useCallback(async (expectedCopyId?: string) => {
    const request = ++refreshRequestRef.current;
    setOperationHistory({ past: [], future: [] });
    if (!novelId) { setGraph(null); setAnalysis(null); setConsistency(null); setEvaluation(null); setDetail(null); setEvents([]); setTimelines([]); setForeshadowings([]); setLoading(false); return; }
    if (!savingRef.current) setLoading(true);
    setLoadError("");
    try {
      const base = "/novels/" + encodeURIComponent(novelId);
      const [next, nextAnalysis, nextConsistency, nextEvaluation, nextDetail, nextEvents, nextTimelines, nextForeshadowings] = await Promise.all([
        api<PlotGraphWithLines>(base + "/plot-graph"),
        api<PlotGraphAnalysis>(base + "/plot-graph/analysis"),
        api<PlotConsistencyReport>(base + "/plot-graph/consistency"),
        api<PlotGraphEvaluationReport>(base + "/plot-graph/evaluation"),
        api<NovelDetail>(base),
        api<StoryEventRecord[]>(base + "/story-events"),
        api<StoryTimelineRecord[]>(base + "/timelines"),
        api<ForeshadowingRecord[]>(base + "/foreshadowing"),
      ]);
      if (request !== refreshRequestRef.current) return;
      if (next.novel_id !== novelId) throw new Error("剧情图与当前作品不符，请重新载入。");
      if (expectedCopyId && !next.nodes.some(node => node.id === expectedCopyId && node.novel_id === novelId)) {
        throw new Error("暂未读到新副本，请重新载入剧情图核对，无需再次复制。");
      }
      graphRef.current = next; setCanvasSize(plotGraphCanvasSize(next));
      setGraph(next); setAnalysis(nextAnalysis); setConsistency(nextConsistency); setEvaluation(nextEvaluation); setDetail(nextDetail); setEvents(nextEvents); setTimelines(nextTimelines); setForeshadowings(nextForeshadowings);
      setSelectedId((current) => next.nodes.some((node) => node.id === current) ? current : next.nodes[0]?.id ?? "");
      return true;
    } catch (error) {
      if (request !== refreshRequestRef.current) return;
      setLoadError(error instanceof Error ? error.message : "剧情图载入失败。");
    } finally { if (request === refreshRequestRef.current) setLoading(false); }
  }, [novelId]);

  useEffect(() => {
    dragRef.current = null;
    setDragging(false);
    zoomRef.current = 1; zoomScrollRef.current = null; setZoom(1);
    if (viewportRef.current) { viewportRef.current.scrollLeft = 0; viewportRef.current.scrollTop = 0; }
    if (layoutRequestRef.current?.signal.aborted) {
      layoutRequestRef.current = null;
      markSaving(false);
    }
    if (nodeEditRequestRef.current?.signal.aborted) {
      nodeEditRequestRef.current = null;
      markSaving(false);
    }
    if (edgeEditRequestRef.current?.signal.aborted) {
      edgeEditRequestRef.current = null;
      markSaving(false);
    }
    if (lineHistoryRestoreRef.current?.signal.aborted) {
      lineHistoryRestoreRef.current = null;
      markSaving(false);
    }
    if (plotLineRequestRef.current?.signal.aborted) {
      plotLineRequestRef.current = null;
      markSaving(false);
    }
    if (nodeStructureRequestRef.current?.signal.aborted) {
      nodeStructureRequestRef.current = null;
      markSaving(false);
      setCopying(false);
    }
    if (edgeStructureRequestRef.current?.signal.aborted) {
      edgeStructureRequestRef.current = null;
      markSaving(false);
    }
    if (assignmentRequestRef.current?.signal.aborted) {
      assignmentRequestRef.current = null;
      markSaving(false);
    }
    void refresh();
    return () => {
      refreshRequestRef.current += 1;
      layoutRequestRef.current?.abort();
      nodeEditRequestRef.current?.abort();
      edgeEditRequestRef.current?.abort();
      assignmentRequestRef.current?.abort();
      edgeStructureRequestRef.current?.abort();
      nodeStructureRequestRef.current?.abort();
      plotLineRequestRef.current?.abort();
      lineHistoryRestoreRef.current?.abort();
      revealCopyRef.current = "";
    };
  }, [refresh]);

  const nodes = useMemo(() => graph?.nodes ?? [], [graph?.nodes]);
  const edges = graph?.edges ?? [];
  const plotLines = useMemo(() => graph?.plot_lines ?? [], [graph?.plot_lines]);
  const selectedNode = nodes.find((node) => node.id === selectedId) ?? null;
  const noteFields = useMemo(() => describePlotNodeNotes(draft?.notes ?? readPlotNodeNotes(selectedNode ?? undefined)), [draft?.notes, selectedNode]);
  const invalidNote = noteFields.find((field) => field.error);
  const activeAssignment = assignmentDraft?.original.id === selectedNode?.id && assignmentDraft?.original.novel_id === novelId ? assignmentDraft : null;
  const selectedPlotLineIds = activeAssignment?.ids ?? selectedNode?.plot_lines?.map((line) => line.id) ?? [];
  const assignmentChanged = !!activeAssignment;
  const visibleNodes = useMemo(() => plotLineFilter === "all" ? nodes : nodes.filter((node) => node.plot_lines?.some((line) => line.id === plotLineFilter)), [nodes, plotLineFilter]);
  const visibleNodeIds = useMemo(() => new Set(visibleNodes.map((node) => node.id)), [visibleNodes]);
  const visibleEdges = edges.filter((edge) => visibleNodeIds.has(edge.source) && visibleNodeIds.has(edge.target));
  const nodeById = useMemo(() => new Map(nodes.map((node) => [node.id, node])), [nodes]);
  const nodeOptions = nodes.map((node) => ({ value: node.id, label: node.title }));
  const evaluationByEdgeId = useMemo(() => new Map((evaluation?.evaluations ?? []).map((item) => [item.edge_id, item])), [evaluation]);
  const referenceOptions = useMemo<Record<PlotNodeReferenceTarget, TargetOption[]>>(() => ({
    entity: (detail?.entities ?? []).map((entity) => ({ value: entity.id, label: entity.name + " · " + entity.kind })),
    chapter: (detail?.chapters ?? []).map((chapter) => ({ value: chapter.id, label: chapter.title })),
    story_event: events.map((event) => ({ value: event.id, label: event.title })),
    timeline: timelines.map((timeline) => ({ value: timeline.id, label: timeline.name })),
    foreshadowing: foreshadowings.map((item) => ({ value: item.id, label: item.title })),
  }), [detail, events, foreshadowings, timelines]);
  const issueCount = (analysis ? analysis.unreachable_node_ids.length + analysis.cycle_node_ids.length + analysis.conditional_edges_without_text.length + analysis.invalid_condition_edge_ids.length : 0) + (consistency?.error_count ?? 0) + (consistency?.warning_count ?? 0);

  const busy = saving || dragging || loading;
  const canvasActive = !loading && !loadError && visibleNodes.length > 0;

  useEffect(() => {
    const pending = zoomScrollRef.current, viewport = viewportRef.current;
    if (pending && viewport) { viewport.scrollLeft = pending.left; viewport.scrollTop = pending.top; }
    zoomScrollRef.current = null;
  }, [zoom]);

  function updateZoom(value: number, fit = false) {
    const viewport = viewportRef.current;
    if (!canvasActive || savingRef.current || dragRef.current || !viewport) return;
    const next = clampPlotZoom(value);
    if (next === zoomRef.current) return;
    zoomScrollRef.current = fit ? { left: 0, top: 0 } : plotZoomScroll({
      width: viewport.clientWidth, height: viewport.clientHeight, scrollLeft: viewport.scrollLeft, scrollTop: viewport.scrollTop,
    }, zoomRef.current, next);
    zoomRef.current = next; setZoom(next);
  }

  function fitCanvas() {
    const viewport = viewportRef.current;
    if (!viewport || !canvasActive || savingRef.current || dragRef.current) return;
    viewport.scrollLeft = 0; viewport.scrollTop = 0;
    updateZoom(fitPlotZoom(canvasSize, { width: viewport.clientWidth, height: viewport.clientHeight }), true);
  }
  const copyBlocked = assignmentChanged ? "请先保存或还原剧情线勾选，再复制节点。"
    : plotLineDraft || edgeFormOpen ? "请先保存或取消正在编辑的剧情线或连线。"
    : selectedNode && !visibleNodeIds.has(selectedNode.id) ? "请选择当前剧情线上的节点，或切换到全部剧情线。"
    : loadError ? "请先重新载入剧情图。" : "";
  const copyDisabled = busy || !!draft || !!copyBlocked || !selectedNode || selectedNode.novel_id !== novelId || graph?.novel_id !== novelId;
  const copyHint = copyBlocked || "复制已保存的内容、四项备注、剧情线归属和引用，不复制连线和历史。";

  useEffect(() => {
    setAssignmentDraft(current => current?.original.id === selectedNode?.id && current?.original.novel_id === novelId ? current : null);
    if (selectedNode && selectedNode.id === revealCopyRef.current) {
      revealCopyRef.current = "";
      boardRef.current?.querySelector(".plot-node-live.active")?.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  }, [selectedNode, novelId]);

  useEffect(() => {
    if (plotLineFilter !== "all" && !plotLines.some((line) => line.id === plotLineFilter)) setPlotLineFilter("all");
  }, [plotLineFilter, plotLines]);

  function markSaving(value: boolean) { savingRef.current = value; setSaving(value); }

  async function openHistory(kind: "node" | "edge", id: string, title: string) {
    if (savingRef.current || dragRef.current || loading || loadError || draft || edgeFormOpen || plotLineDraft || assignmentChanged) return;
    const request = ++historyRequestRef.current;
    setHistoryPanel({ title, deleted: false, entries: [], loading: true, error: "" });
    try {
      const path = kind === "node" ? "/plot-nodes/" + encodeURIComponent(id) + "/history" : "/plot-edges/" + encodeURIComponent(id) + "/history";
      const records = await api<Array<{
        id: string; revision: number; source: "update" | "delete" | "restore";
        title?: string; source_node?: string; target_node?: string; created_at: string;
      }>>(path);
      if (request !== historyRequestRef.current) return;
      setHistoryPanel({
        title, deleted: false,
        entries: records.map((record) => ({
          entityId: id, versionId: record.id, kind, revision: record.revision, source: record.source,
          title: record.title, sourceNode: record.source_node, targetNode: record.target_node,
          createdAt: record.created_at,
        })),
        loading: false,
        error: "",
      });
    } catch (error) {
      if (request !== historyRequestRef.current) return;
      setHistoryPanel({ title, deleted: false, entries: [], loading: false, error: error instanceof Error ? error.message : "历史记录载入失败。" });
    }
  }

  async function openLineHistory(line: PlotLineRecord) {
    const before = graphRef.current;
    if (!before || line.novel_id !== novelId || savingRef.current || dragRef.current || loading || loadError || draft || edgeFormOpen || plotLineDraft || assignmentChanged) return;
    const lineGraph = structuredClone(before);
    const request = ++historyRequestRef.current;
    const panel = { title: line.name, deleted: false, entries: [], lineGraph, loading: true, error: "" };
    setHistoryPanel(panel);
    try {
      const records = await api<unknown>("/plot-lines/" + encodeURIComponent(line.id) + "/history");
      if (request !== historyRequestRef.current) return;
      const versions = checkedPlotLineVersions(novelId, records, line);
      setHistoryPanel({ ...panel, loading: false, entries: versions.map(version => ({
        entityId: line.id, versionId: version.id, kind: "line", revision: version.revision,
        source: version.source, title: version.name, createdAt: version.created_at, lineVersion: version,
      })) });
    } catch (error) {
      if (request !== historyRequestRef.current) return;
      setHistoryPanel({ ...panel, loading: false, error: error instanceof Error ? error.message : "剧情线历史载入失败。" });
    }
  }

  async function restoreLineHistory(entry: PlotHistoryEntry) {
    const panel = historyPanel, before = graphRef.current, version = entry.lineVersion;
    if (!panel || panel.error || !version || !before || !panel.lineGraph || savingRef.current || dragRef.current || loading || loadError
        || draft || edgeFormOpen || plotLineDraft || assignmentChanged || !panel.entries.some(candidate => candidate === entry)) return;
    if (!samePlotLineStructureGraph(panel.lineGraph, before)) {
      setHistoryPanel({ ...panel, error: "剧情图已变化，请关闭后重新打开历史记录，再确认恢复。" }); return;
    }
    const original = panel.lineGraph.plot_lines.find(line => line.id === entry.entityId);
    if (panel.deleted === !!original) return;
    if (!window.confirm(panel.deleted ? "恢复为空剧情线？只恢复元数据，不重连节点；会清空会话撤销栈。"
      : "恢复这版剧情线元数据？当前节点内容和归属不变；会清空会话撤销栈。")) return;
    const controller = new AbortController();
    lineHistoryRestoreRef.current = controller;
    historyRequestRef.current += 1;
    markSaving(true);
    let confirmed = false;
    try {
      const saved = await api<PlotLineRecord>("/plot-lines/" + encodeURIComponent(entry.entityId) + "/history/" + encodeURIComponent(entry.versionId) + "/restore", {
        method: "POST", signal: controller.signal, body: JSON.stringify(original ? { expected_revision: original.revision }
          : { expected_revision: null, expected_deleted_version_id: version.id }),
      });
      if (controller.signal.aborted || lineHistoryRestoreRef.current !== controller) return;
      const expected = checkedPlotLineVersionRestore(before, version, saved);
      confirmed = true;
      setHistoryPanel(null);
      const reloaded = await refresh();
      if (controller.signal.aborted || lineHistoryRestoreRef.current !== controller) return;
      if (reloaded) setPlotLineFilter(saved.id);
      onNotify(!reloaded ? "剧情线元数据已恢复，但刷新失败。请重新载入核对，无需再次提交。"
        : !samePlotLineStructureGraph(expected, graphRef.current) ? "剧情线元数据已恢复，剧情图另有变化，请核对当前数据。"
        : original ? "剧情线元数据已恢复，当前成员归属不变，会话撤销栈已清空。" : "已恢复为空剧情线，未重连节点，会话撤销栈已清空。");
    } catch (error) {
      if (controller.signal.aborted || lineHistoryRestoreRef.current !== controller) return;
      const message = confirmed ? "剧情线元数据已恢复，请重新载入核对，无需再次提交。"
        : (error instanceof Error ? error.message : "无法确认恢复结果。") + " 请关闭后重新载入核对，勿重复提交。";
      setHistoryPanel({ ...panel, error: message });
      onNotify(message);
      await refresh();
    } finally {
      if (lineHistoryRestoreRef.current === controller && !controller.signal.aborted) {
        lineHistoryRestoreRef.current = null;
        markSaving(false);
      }
    }
  }

  async function openDeletedHistory() {
    const before = graphRef.current;
    if (!before || before.novel_id !== novelId || savingRef.current || dragRef.current || loading || loadError || draft || edgeFormOpen || plotLineDraft || assignmentChanged) return;
    const lineGraph = structuredClone(before);
    const request = ++historyRequestRef.current;
    setHistoryPanel({ title: "已删除的剧情内容", deleted: true, entries: [], loading: true, error: "" });
    try {
      const base = "/novels/" + encodeURIComponent(novelId);
      const [records, lineRecords] = await Promise.all([
        api<DeletedPlotEntry[]>(base + "/plot-graph/deleted-history"),
        api<unknown>(base + "/plot-lines/deleted-history"),
      ]);
      if (request !== historyRequestRef.current) return;
      const versions = checkedPlotLineVersions(novelId, lineRecords);
      if (versions.some(version => lineGraph.plot_lines.some(line => line.id === version.line_id))) throw new Error("已删除剧情线列表已变化，请重新打开核对。");
      setHistoryPanel({
        title: "已删除的剧情内容", deleted: true,
        lineGraph, entries: [...records.map((record): PlotHistoryEntry => ({
          entityId: record.id, versionId: record.version_id, kind: record.kind, revision: record.revision,
          source: "delete", title: record.title ?? undefined,
          sourceNode: record.source_node ?? undefined, targetNode: record.target_node ?? undefined,
          createdAt: record.created_at,
        })), ...versions.map((version): PlotHistoryEntry => ({
          entityId: version.line_id, versionId: version.id, kind: "line", revision: version.revision,
          source: version.source, title: version.name, createdAt: version.created_at, lineVersion: version,
        }))].sort((first, second) => second.createdAt.localeCompare(first.createdAt)),
        loading: false,
        error: "",
      });
    } catch (error) {
      if (request !== historyRequestRef.current) return;
      setHistoryPanel({ title: "已删除的剧情内容", deleted: true, entries: [], loading: false, error: error instanceof Error ? error.message : "历史记录载入失败。" });
    }
  }

  async function restoreHistory(entry: PlotHistoryEntry) {
    if (entry.kind === "line") { await restoreLineHistory(entry); return; }
    if (!historyPanel || savingRef.current || dragRef.current || loading || loadError || draft || edgeFormOpen || plotLineDraft || assignmentChanged) return;
    const isDeletedList = historyPanel.deleted;
    const currentNode = entry.kind === "node" ? nodes.find((node) => node.id === entry.entityId) : undefined;
    const currentEdge = entry.kind === "edge" ? edges.find((edge) => edge.id === entry.entityId) : undefined;
    const expectedRevision = entry.kind === "node" ? currentNode?.revision : currentEdge?.revision;
    if (!isDeletedList && expectedRevision === undefined) return;
    markSaving(true);
    try {
      const endpoint = entry.kind === "node" ? "plot-nodes" : "plot-edges";
      const body = isDeletedList ? {} : { expected_revision: expectedRevision };
      await api("/" + endpoint + "/" + encodeURIComponent(entry.entityId) + "/history/" + encodeURIComponent(entry.versionId) + "/restore", {
        method: "POST", body: JSON.stringify(body),
      });
      setHistoryPanel(null);
      await refresh();
      onNotify(entry.kind === "node" ? "剧情节点历史已恢复。" : "剧情连线历史已恢复。");
    } catch (error) {
      onNotify(error instanceof Error ? error.message : "剧情历史恢复失败。请检查当前版本后重试。");
    } finally { markSaving(false); }
  }

  function applyPositionResponse(before: PlotGraphWithLines, saved: PlotGraphWithLines) {
    const updated = { ...saved, nodes: preserveLayoutNotes(before.nodes, saved.nodes) };
    graphRef.current = updated; setGraph(updated); setCanvasSize(plotGraphCanvasSize(updated));
  }

  function acceptPositionChange(before: PlotGraphWithLines, saved: PlotGraphWithLines) {
    const previous = graphPositions(before);
    if (!samePositions(previous, graphPositions(saved))) {
      setOperationHistory(current => advancePlotHistory(current, { kind: "layout", positions: previous }));
    }
    applyPositionResponse(before, saved); setLoadError("");
  }

  async function persistLayout(before: PlotGraphWithLines, positions?: PositionSnapshot, direction?: "undo" | "redo") {
    if (before.novel_id !== novelId || savingRef.current) return;
    const controller = new AbortController();
    layoutRequestRef.current = controller;
    markSaving(true);
    try {
      const response = await api<PlotGraphWithLines>("/novels/" + encodeURIComponent(novelId) + "/plot-graph/" + (positions ? "positions" : "layout"), {
        method: "PUT", signal: controller.signal,
        body: JSON.stringify({ node_revisions: Object.fromEntries(before.nodes.map(node => [node.id, node.revision])),
          ...(positions ? { positions } : { algorithm: "layered" }) }),
      });
      if (controller.signal.aborted || layoutRequestRef.current !== controller) return;
      const saved = checkedPlotLayout(before, response, positions);
      if (direction) {
        const previous = graphPositions(before);
        setOperationHistory(history => advancePlotHistory(history, { kind: "layout", positions: previous }, direction));
        applyPositionResponse(before, saved);
        onNotify(direction === "undo" ? "已撤销布局调整并保存。" : "已重做布局调整并保存。");
      } else {
        acceptPositionChange(before, saved);
        if (!positions) onNotify("剧情图已自动布局并整批保存。");
      }
    } catch (error) {
      if (controller.signal.aborted || layoutRequestRef.current !== controller) return;
      onNotify(error instanceof Error ? error.message : "未确认布局保存结果，请重新载入核对，勿重复提交。");
      await refresh();
    } finally {
      if (layoutRequestRef.current === controller && !controller.signal.aborted) {
        layoutRequestRef.current = null;
        markSaving(false);
      }
    }
  }

  async function restoreOperation(direction: "undo" | "redo") {
    const current = graphRef.current;
    const entries = direction === "undo" ? operationHistory.past : operationHistory.future;
    const operation = entries.at(-1);
    if (!current || !operation || loading || loadError || savingRef.current || dragRef.current || draft || edgeFormOpen || plotLineDraft || assignmentChanged) return;
    if (operation.kind === "line-structure") await persistPlotLineStructure(current, operation.command, direction);
    else if (operation.kind === "node-structure") await persistNodeStructure(current, operation.command, direction);
    else if (operation.kind === "edge-structure") await persistEdgeStructure(current, operation.command, direction);
    else if (operation.kind === "layout") await persistLayout(current, operation.positions, direction);
    else if (operation.kind === "line") {
      const line = current.plot_lines.find(line => line.id === operation.lineId);
      if (!line) { setOperationHistory({ past: [], future: [] }); return; }
      await persistPlotLine(current, line, operation.value, direction);
    }
    else if (operation.kind === "assignment") {
      const node = current.nodes.find(node => node.id === operation.nodeId);
      if (!node) { setOperationHistory({ past: [], future: [] }); return; }
      await persistNodePlotLines(current, node, operation.plotLineIds, direction);
    } else if (operation.kind === "edge") {
      const edge = current.edges.find(edge => edge.id === operation.edgeId);
      if (!edge) { setOperationHistory({ past: [], future: [] }); return; }
      await persistEdgeEdit(current, edge, operation.value, direction);
    } else {
      const node = current.nodes.find(node => node.id === operation.nodeId);
      if (!node) { setOperationHistory({ past: [], future: [] }); return; }
      await persistNodeEdit(current, node, operation.value, direction);
    }
  }

  async function applyLayout() {
    const current = graphRef.current;
    if (!current || !current.nodes.length || loading || loadError || savingRef.current || dragRef.current || draft || edgeFormOpen || plotLineDraft || assignmentChanged) return;
    await persistLayout(current);
  }

  function exportGraph(format: "json" | "svg") {
    if (!graphRef.current || loading || savingRef.current || dragRef.current || draft || edgeFormOpen || loadError) return;
    try { downloadPlotGraph(graphRef.current, format); }
    catch (error) { onNotify(error instanceof Error ? error.message : "剧情图导出失败。"); }
  }

  function selectNode(node: PlotNodeRecord) {
    if (draft) { onNotify("请先保存或取消正在编辑的节点。"); return; }
    if (assignmentChanged) { onNotify("请先保存或还原剧情线勾选，再切换节点。"); return; }
    if (!savingRef.current) setSelectedId(node.id);
  }

  function changePlotLineFilter(value: string | null) {
    if (savingRef.current || assignmentChanged || plotLineDraft) return;
    const nextFilter = value || "all";
    setPlotLineFilter(nextFilter);
    const nextVisibleNodes = nextFilter === "all" ? nodes : nodes.filter((node) => node.plot_lines?.some((line) => line.id === nextFilter));
    if (nextVisibleNodes.length && !nextVisibleNodes.some((node) => node.id === selectedId)) setSelectedId(nextVisibleNodes[0].id);
  }

  function openPlotLineEditor(line?: PlotLineRecord) {
    if (busy || loadError || draft || edgeFormOpen || assignmentChanged || plotLineDraft || !graphRef.current || graphRef.current.novel_id !== novelId) return;
    if (line && (line.novel_id !== novelId || !graphRef.current.plot_lines.some(candidate => candidate.id === line.id && candidate.revision === line.revision))) return;
    plotLineBaseRef.current = { graph: structuredClone(graphRef.current), original: line ? structuredClone(line) : null };
    setPlotLineEditorId(line?.id ?? null);
    setPlotLineDraft(line
      ? { name: line.name, kind: line.kind, description: line.description, color: line.color }
      : { name: "", kind: "主线", description: "", color: "#6B9B83" });
  }

  function closePlotLineEditor() {
    plotLineBaseRef.current = null;
    setPlotLineDraft(null); setPlotLineEditorId(null);
  }

  async function savePlotLine() {
    if (!plotLineDraft || savingRef.current || dragRef.current) return;
    if (loading || loadError) { onNotify("请先重新载入剧情图核对，勿重复提交剧情线草稿。"); return; }
    const name = plotLineDraft.name.trim();
    if (!name) { onNotify("请先填写剧情线名称。"); return; }
    const base = plotLineBaseRef.current, before = graphRef.current;
    if (!base || !before || !samePlotLineStructureGraph(base.graph, before)) {
      onNotify("剧情图已变化，请先取消剧情线草稿，再重新打开核对，勿重复提交。"); return;
    }
    const value = plotLineEditSnapshot({ ...plotLineDraft, name, position: base.original?.position ?? base.graph.plot_lines.length });
    if (base.original) await persistPlotLine(before, base.original, value);
    else await persistPlotLineStructure(before, { action: "create", value });
  }

  async function persistPlotLine(before: PlotGraphWithLines, original: PlotLineRecord, value: PlotLineEdit, direction?: "undo" | "redo") {
    if (before.novel_id !== novelId || original.novel_id !== novelId || savingRef.current) return;
    const controller = new AbortController();
    const previousHistory = operationHistory;
    plotLineRequestRef.current = controller;
    markSaving(true);
    let confirmed = false;
    try {
      const response = await api<PlotLineRecord>("/plot-lines/" + encodeURIComponent(original.id), {
        method: "PUT", signal: controller.signal, body: JSON.stringify({ ...value, revision: original.revision }),
      });
      if (controller.signal.aborted || plotLineRequestRef.current !== controller) return;
      const saved = checkedPlotLineSave(novelId, original, response, value);
      confirmed = true;
      closePlotLineEditor();
      historyRequestRef.current += 1;
      setHistoryPanel(null);
      const reloaded = await refresh();
      if (controller.signal.aborted || plotLineRequestRef.current !== controller) return;
      const retained = reloaded && canRetainPlotLineHistory(before, graphRef.current, saved);
      if (retained) setOperationHistory(advancePlotHistory(previousHistory, { kind: "line", lineId: saved.id, value: plotLineEditSnapshot(original) }, direction));
      setPlotLineFilter(saved.id);
      onNotify(!reloaded ? "剧情线已保存，但刷新失败。请重新载入核对，无需再次提交。"
        : !retained ? "剧情线已保存，剧情图另有变化，本次操作历史已清空。"
        : direction === "undo" ? "已撤销剧情线编辑并保存。" : direction === "redo" ? "已重做剧情线编辑并保存。"
        : "剧情线已更新。");
    } catch (error) {
      if (controller.signal.aborted || plotLineRequestRef.current !== controller) return;
      onNotify(confirmed ? "剧情线已保存，请重新载入核对，无需再次提交。"
        : error instanceof Error ? error.message : "无法确认剧情线保存结果，请重新载入核对，勿重复提交。");
      await refresh();
    } finally {
      if (plotLineRequestRef.current === controller && !controller.signal.aborted) {
        plotLineRequestRef.current = null;
        markSaving(false);
      }
    }
  }

  async function deletePlotLine(line: PlotLineRecord) {
    if (savingRef.current || dragRef.current || loading || loadError || plotLineDraft || draft || edgeFormOpen || assignmentChanged) return;
    if (!window.confirm(`删除“${line.name}”？节点保留并解除这条线的归属，可通过撤销一起恢复。`)) return;
    const before = graphRef.current;
    if (!before || line.novel_id !== novelId || before.plot_lines.find(current => current.id === line.id)?.revision !== line.revision) return;
    await persistPlotLineStructure(before, { action: "delete", line_id: line.id });
  }

  async function persistPlotLineStructure(before: PlotGraphWithLines, command: PlotLineCommand, direction?: "undo" | "redo") {
    if (before.novel_id !== novelId || savingRef.current) return;
    const controller = new AbortController();
    const previousHistory = operationHistory;
    plotLineRequestRef.current = controller;
    markSaving(true);
    let confirmed = false;
    try {
      const response = await api<PlotLineStructureResult>("/novels/" + encodeURIComponent(novelId) + "/plot-graph/line-operations", {
        method: "POST", signal: controller.signal, body: JSON.stringify({ expected: plotGraphRevisions(before), operation: command }),
      });
      if (controller.signal.aborted || plotLineRequestRef.current !== controller) return;
      const receipt = checkedPlotLineStructure(before, response, command);
      confirmed = true;
      closePlotLineEditor();
      historyRequestRef.current += 1;
      setHistoryPanel(null);
      const reloaded = await refresh();
      if (controller.signal.aborted || plotLineRequestRef.current !== controller) return;
      const retained = reloaded && samePlotLineStructureGraph(receipt.graph, graphRef.current);
      if (retained) setOperationHistory(advancePlotHistory(previousHistory, { kind: "line-structure", command: receipt.inverse }, direction));
      if (reloaded) setPlotLineFilter(command.action === "delete" ? "all" : receipt.inverse.line_id);
      onNotify(!reloaded ? "剧情线操作已保存，但刷新失败。请重新载入核对，无需再次提交。"
        : !retained ? "剧情线操作已保存，剧情图另有变化，本次操作历史已清空。"
        : direction === "undo" ? "已撤销剧情线结构操作并保存。" : direction === "redo" ? "已重做剧情线结构操作并保存。"
        : command.action === "create" ? "剧情线已创建，可撤销或重做。" : "剧情线及其成员归属已解除，可撤销一起恢复。");
    } catch (error) {
      if (controller.signal.aborted || plotLineRequestRef.current !== controller) return;
      onNotify(confirmed ? "剧情线操作已保存，请重新载入核对，无需再次提交。"
        : error instanceof Error ? error.message : "无法确认剧情线操作结果，请重新载入核对，勿重复提交。");
      await refresh();
    } finally {
      if (plotLineRequestRef.current === controller && !controller.signal.aborted) {
        plotLineRequestRef.current = null;
        markSaving(false);
      }
    }
  }

  function toggleNodePlotLine(plotLineId: string) {
    if (!selectedNode || savingRef.current || loading || loadError || draft || edgeFormOpen || plotLineDraft) return;
    setAssignmentDraft(current => {
      const original = current?.original.id === selectedNode.id ? current.original : structuredClone(selectedNode);
      const previous = current?.original.id === selectedNode.id ? current.ids : plotMembershipIds(selectedNode);
      const ids = previous.includes(plotLineId) ? previous.filter(id => id !== plotLineId) : [...previous, plotLineId];
      return JSON.stringify([...ids].sort()) === JSON.stringify(plotMembershipIds(original)) ? null : { original, ids };
    });
  }

  async function persistNodePlotLines(before: PlotGraphWithLines, original: PlotNodeWithLines, ids: string[], direction?: "undo" | "redo") {
    if (before.novel_id !== novelId || original.novel_id !== novelId || savingRef.current) return;
    const controller = new AbortController();
    const previousHistory = operationHistory;
    assignmentRequestRef.current = controller;
    markSaving(true);
    let confirmed = false;
    try {
      const response = await api<PlotNodeWithLines>("/plot-nodes/" + encodeURIComponent(original.id) + "/plot-lines", {
        method: "PUT", signal: controller.signal, body: JSON.stringify({ revision: original.revision, plot_line_ids: [...new Set(ids)].sort() }),
      });
      if (controller.signal.aborted || assignmentRequestRef.current !== controller) return;
      const saved = checkedPlotMembership(original, response, ids);
      confirmed = true;
      historyRequestRef.current += 1;
      setHistoryPanel(null);
      setAssignmentDraft(null);
      const reloaded = await refresh();
      if (controller.signal.aborted || assignmentRequestRef.current !== controller) return;
      const retained = reloaded && canRetainPlotMembershipHistory(before, graphRef.current, saved);
      if (retained) setOperationHistory(advancePlotHistory(previousHistory, {
        kind: "assignment", nodeId: original.id, plotLineIds: plotMembershipIds(original),
      }, direction));
      onNotify(!reloaded ? "剧情线归属已保存，但刷新失败。请重新载入核对，无需再次提交。"
        : !retained ? "剧情线归属已保存，剧情图另有变化，本次操作历史已清空。"
        : direction === "undo" ? "已撤销剧情线归属并保存。" : direction === "redo" ? "已重做剧情线归属并保存。" : "节点所属剧情线已保存。");
    } catch (error) {
      if (controller.signal.aborted || assignmentRequestRef.current !== controller) return;
      onNotify(confirmed ? "剧情线归属已保存，请重新载入核对，无需再次提交。"
        : error instanceof Error ? error.message : "无法确认剧情线归属保存结果，请重新载入核对，勿重复提交。");
      await refresh();
    } finally {
      if (assignmentRequestRef.current === controller && !controller.signal.aborted) {
        assignmentRequestRef.current = null;
        markSaving(false);
      }
    }
  }

  async function saveNodePlotLines() {
    if (!selectedNode || !activeAssignment || savingRef.current || dragRef.current || loading || loadError || draft || edgeFormOpen || plotLineDraft) return;
    if (activeAssignment.original.revision !== selectedNode.revision) {
      onNotify("节点版本已变化，请先还原剧情线勾选，再重新选择。"); return;
    }
    const before = graphRef.current;
    if (before) await persistNodePlotLines(before, activeAssignment.original, activeAssignment.ids);
  }

  function openNewNode() {
    if (savingRef.current || dragRef.current || draft || edgeFormOpen || plotLineDraft || assignmentChanged) return;
    if (loading || loadError || !graphRef.current || graphRef.current.novel_id !== novelId) return;
    nodeCreationBaseRef.current = structuredClone(graphRef.current);
    const index = nodes.length;
    setSelectedId(""); setReferenceTargetId(""); setReferenceRelation("关联剧情"); setReferenceEvidence("");
    setDraft({ original: null, notes: readPlotNodeNotes(), title: "", summary: "", kind: "自定义", level: "C", status: "草稿", x: 12 + (index % 4) * 24, y: 18 + (Math.floor(index / 4) % 3) * 27, references: [] });
  }

  function resetEdgeForm() {
    edgeCreationBaseRef.current = null;
    setEdgeFormOpen(false); setEditingEdge(null); setEdgeSource(""); setEdgeTarget(""); setEdgeCondition("");
    setEdgeConditionMode("text"); setEdgeConditionDraft(createPredicateDraft()); setEdgeKind("普通");
  }

  function buildConditionExpression(): PlotCondition | null {
    return edgeConditionMode === "declarative" ? conditionFromDraft(edgeConditionDraft) : null;
  }

  function openNewEdge() {
    if (savingRef.current || dragRef.current || loading || loadError || draft || plotLineDraft || assignmentChanged) return;
    const source = selectedNode?.id ?? nodes[0]?.id ?? "";
    edgeCreationBaseRef.current = graphRef.current ? structuredClone(graphRef.current) : null;
    setEditingEdge(null); setEdgeFormOpen(true); setEdgeSource(source);
    setEdgeTarget(nodes.find((node) => node.id !== source)?.id ?? ""); setEdgeKind("普通");
    setEdgeCondition(""); setEdgeConditionMode("text"); setEdgeConditionDraft(createPredicateDraft());
  }

  function openEdgeEditor(edge: PlotEdgeRecord) {
    if (savingRef.current || dragRef.current || loading || loadError || draft || edgeFormOpen || plotLineDraft || assignmentChanged || edge.novel_id !== novelId) return;
    setEditingEdge(structuredClone(edge)); setEdgeFormOpen(true); setEdgeSource(edge.source); setEdgeTarget(edge.target);
    setEdgeKind(edge.kind); setEdgeCondition(edge.condition);
    setEdgeConditionMode(edge.condition_expression ? "declarative" : "text");
    setEdgeConditionDraft(conditionDraftFromValue(edge.condition_expression));
  }

  function openNodeEditor(node: PlotNodeRecord) {
    if (savingRef.current || dragRef.current || draft || plotLineDraft || edgeFormOpen || assignmentChanged) return;
    setSelectedId(node.id); setReferenceType(node.references?.[0]?.target_type ?? "entity"); setReferenceTargetId(""); setReferenceRelation("关联剧情"); setReferenceEvidence(""); setDraft(draftFromNode(node));
  }

  function closeEditor() { nodeCreationBaseRef.current = null; setDraft(null); }

  async function persistNodeEdit(before: PlotGraphWithLines, original: PlotNodeRecord, value: PlotNodeEdit, direction?: "undo" | "redo") {
    if (before.novel_id !== novelId || original.novel_id !== novelId || savingRef.current) return;
    const controller = new AbortController();
    const previousHistory = operationHistory;
    nodeEditRequestRef.current = controller;
    markSaving(true);
    let confirmed = false;
    try {
      const response = await api<PlotNodeRecord>("/plot-nodes/" + encodeURIComponent(original.id), {
        method: "PUT", signal: controller.signal, body: JSON.stringify({ ...value, revision: original.revision }),
      });
      if (controller.signal.aborted || nodeEditRequestRef.current !== controller) return;
      const saved = checkedPlotNodeEdit(original, response, value);
      confirmed = true;
      historyRequestRef.current += 1;
      setHistoryPanel(null);
      closeEditor();
      const reloaded = await refresh();
      if (controller.signal.aborted || nodeEditRequestRef.current !== controller) return;
      const retained = reloaded && canRetainPlotHistory(before, graphRef.current, saved);
      if (retained) setOperationHistory(advancePlotHistory(previousHistory, {
        kind: "node", nodeId: original.id, value: plotNodeEditSnapshot(original),
      }, direction));
      if (graphRef.current?.nodes.some(node => node.id === saved.id)) setSelectedId(saved.id);
      onNotify(!reloaded ? "节点已保存，但刷新失败。请重新载入核对，无需再次提交。"
        : !retained ? "节点已保存，剧情图另有变化，本次操作历史已清空。"
        : direction === "undo" ? "已撤销节点编辑并保存。" : direction === "redo" ? "已重做节点编辑并保存。" : "剧情节点已更新。");
    } catch (error) {
      if (controller.signal.aborted || nodeEditRequestRef.current !== controller) return;
      onNotify(confirmed ? "节点已保存，请重新载入核对，无需再次提交。"
        : error instanceof Error ? error.message : "无法确认节点保存结果，请重新载入核对，勿重复提交。");
      await refresh();
    } finally {
      if (nodeEditRequestRef.current === controller && !controller.signal.aborted) {
        nodeEditRequestRef.current = null;
        markSaving(false);
      }
    }
  }

  async function saveNode() {
    if (savingRef.current || dragRef.current) return;
    if (!draft || !draft.title.trim()) { onNotify("请先填写剧情节点名称。"); return; }
    if (invalidNote) { onNotify(invalidNote.label + "：" + invalidNote.error); return; }
    if (draft.original && (draft.original.novel_id !== novelId || draft.original.id !== selectedNode?.id || draft.original.revision !== selectedNode.revision)) {
      onNotify("节点版本已变化，请保留修改内容并重新打开节点。"); return;
    }
    const payload = {
      title: draft.title.trim(), summary: draft.summary, kind: draft.kind, level: draft.level, status: draft.status,
      position: { x: clampPosition(draft.x), y: clampPosition(draft.y) }, references: draft.references,
      ...readPlotNodeNotes(draft.original ?? undefined), ...plotNodeNotesForSave(draft.notes, draft.original),
    };
    if (draft.original) {
      const before = graphRef.current;
      if (before) await persistNodeEdit(before, draft.original, plotNodeEditSnapshot(payload));
      return;
    }
    const before = graphRef.current;
    if (!before || !nodeCreationBaseRef.current || !samePlotStructureGraph(nodeCreationBaseRef.current, before)) {
      onNotify("剧情图已变化，请先取消节点草稿，再重新创建，勿重复提交。"); return;
    }
    await persistNodeStructure(before, { action: "create", value: plotNodeEditSnapshot(payload), plot_line_ids: [] });
  }

  async function copyNode() {
    const before = graphRef.current;
    if (!selectedNode || !before || copyDisabled || savingRef.current || dragRef.current || before !== graph) return;
    await persistNodeStructure(before, { action: "duplicate", node_id: selectedNode.id });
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
    if (savingRef.current || dragRef.current || assignmentChanged || loading || loadError || draft || edgeFormOpen || plotLineDraft) return;
    if (!window.confirm("删除“" + node.title + "”？相关连线和关联也会被移除，可通过撤销一起恢复。")) return;
    const before = graphRef.current;
    if (!before || node.novel_id !== novelId || before.nodes.find(current => current.id === node.id)?.revision !== node.revision) return;
    await persistNodeStructure(before, { action: "delete", node_id: node.id });
  }

  async function persistNodeStructure(before: PlotGraphWithLines, command: PlotNodeCommand, direction?: "undo" | "redo") {
    if (before.novel_id !== novelId || savingRef.current) return;
    const controller = new AbortController();
    const previousHistory = operationHistory;
    nodeStructureRequestRef.current = controller;
    markSaving(true);
    setCopying(command.action === "duplicate");
    let confirmed = false;
    try {
      const response = await api<PlotNodeStructureResult>("/novels/" + encodeURIComponent(novelId) + "/plot-graph/node-operations", {
        method: "POST", signal: controller.signal, body: JSON.stringify({ expected: plotGraphRevisions(before), operation: command }),
      });
      if (controller.signal.aborted || nodeStructureRequestRef.current !== controller) return;
      const receipt = checkedPlotNodeStructure(before, response, command);
      confirmed = true;
      historyRequestRef.current += 1;
      setHistoryPanel(null);
      setHistoryEdgeSelection("");
      closeEditor();
      const copyId = command.action === "duplicate" ? receipt.inverse.node_id : undefined;
      if (copyId) revealCopyRef.current = copyId;
      const reloaded = await refresh(copyId);
      if (controller.signal.aborted || nodeStructureRequestRef.current !== controller) return;
      const retained = reloaded && samePlotStructureGraph(receipt.graph, graphRef.current);
      if (retained) setOperationHistory(advancePlotHistory(previousHistory, { kind: "node-structure", command: receipt.inverse }, direction));
      if (command.action !== "delete") {
        const identifier = receipt.inverse.node_id;
        if (command.action === "duplicate" || graphRef.current?.nodes.some(node => node.id === identifier)) {
          revealCopyRef.current = identifier;
          setSelectedId(identifier);
        }
      }
      onNotify(!reloaded ? command.action === "duplicate" ? "节点已复制，但刷新失败。请重新载入核对，无需再次复制。" : "节点操作已保存，但刷新失败。请重新载入核对，无需再次提交。"
        : !retained ? "节点操作已保存，剧情图另有变化，本次操作历史已清空。"
        : direction === "undo" ? "已撤销节点结构操作并保存。" : direction === "redo" ? "已重做节点结构操作并保存。"
        : command.action === "duplicate" ? "已复制节点并选中副本，可撤销或重做。" : command.action === "create" ? "剧情节点已创建。" : "剧情节点及其关联连线已删除，可撤销恢复。");
    } catch (error) {
      if (controller.signal.aborted || nodeStructureRequestRef.current !== controller) return;
      onNotify(confirmed ? "节点操作已保存，请重新载入核对，无需再次提交。"
        : error instanceof Error ? error.message : "无法确认节点操作结果，请重新载入核对，勿重复提交。");
      await refresh();
    } finally {
      if (nodeStructureRequestRef.current === controller && !controller.signal.aborted) {
        nodeStructureRequestRef.current = null;
        setCopying(false);
        markSaving(false);
      }
    }
  }

  async function persistEdgeEdit(before: PlotGraphWithLines, original: PlotEdgeRecord, value: PlotEdgeEdit, direction?: "undo" | "redo") {
    if (before.novel_id !== novelId || original.novel_id !== novelId || savingRef.current) return;
    const controller = new AbortController();
    const previousHistory = operationHistory;
    edgeEditRequestRef.current = controller;
    markSaving(true);
    let confirmed = false;
    try {
      const response = await api<PlotEdgeRecord>("/plot-edges/" + encodeURIComponent(original.id), {
        method: "PUT", signal: controller.signal, body: JSON.stringify({ ...value, revision: original.revision }),
      });
      if (controller.signal.aborted || edgeEditRequestRef.current !== controller) return;
      const saved = checkedPlotEdgeEdit(original, response, value);
      confirmed = true;
      historyRequestRef.current += 1;
      setHistoryPanel(null);
      resetEdgeForm();
      const reloaded = await refresh();
      if (controller.signal.aborted || edgeEditRequestRef.current !== controller) return;
      const retained = reloaded && canRetainPlotEdgeHistory(before, graphRef.current, saved);
      if (retained) setOperationHistory(advancePlotHistory(previousHistory, {
        kind: "edge", edgeId: original.id, value: plotEdgeEditSnapshot(original),
      }, direction));
      onNotify(!reloaded ? "连线已保存，但刷新失败。请重新载入核对，无需再次提交。"
        : !retained ? "连线已保存，剧情图另有变化，本次操作历史已清空。"
        : direction === "undo" ? "已撤销连线编辑并保存。" : direction === "redo" ? "已重做连线编辑并保存。" : "剧情连线已更新。");
    } catch (error) {
      if (controller.signal.aborted || edgeEditRequestRef.current !== controller) return;
      onNotify(confirmed ? "连线已保存，请重新载入核对，无需再次提交。"
        : error instanceof Error ? error.message : "无法确认连线保存结果，请重新载入核对，勿重复提交。");
      await refresh();
    } finally {
      if (edgeEditRequestRef.current === controller && !controller.signal.aborted) {
        edgeEditRequestRef.current = null;
        markSaving(false);
      }
    }
  }

  async function saveEdge() {
    if (savingRef.current || dragRef.current || loading || loadError || draft || plotLineDraft || assignmentChanged) return;
    if (!edgeSource || !edgeTarget || edgeSource === edgeTarget) { onNotify("请选择两个不同的剧情节点。"); return; }
    const conditionExpression = buildConditionExpression();
    if (edgeConditionMode === "declarative" && !conditionExpression) { onNotify("请填写声明式条件值，或选择“存在”。"); return; }
    const payload = { source: edgeSource, target: edgeTarget, kind: edgeKind, condition: edgeCondition.trim(), condition_expression: conditionExpression };
    if (editingEdge) {
      const before = graphRef.current;
      const current = before?.edges.find(edge => edge.id === editingEdge.id);
      if (!before || editingEdge.novel_id !== novelId || !current || current.revision !== editingEdge.revision) {
        onNotify("连线版本已变化，请保留修改内容并重新打开连线。"); return;
      }
      await persistEdgeEdit(before, editingEdge, payload);
      return;
    }
    const before = graphRef.current;
    if (!before || !edgeCreationBaseRef.current || !samePlotStructureGraph(edgeCreationBaseRef.current, before)) {
      onNotify("剧情图已变化，请先取消连线草稿，再重新选择，勿重复提交。"); return;
    }
    await persistEdgeStructure(before, { action: "create", value: payload });
  }

  async function persistEdgeStructure(before: PlotGraphWithLines, command: PlotEdgeCommand, direction?: "undo" | "redo") {
    if (before.novel_id !== novelId || savingRef.current) return;
    const controller = new AbortController();
    const previousHistory = operationHistory;
    edgeStructureRequestRef.current = controller;
    markSaving(true);
    let confirmed = false;
    try {
      const response = await api<PlotEdgeStructureResult>("/novels/" + encodeURIComponent(novelId) + "/plot-graph/edge-operations", {
        method: "POST", signal: controller.signal, body: JSON.stringify({ expected: plotGraphRevisions(before), operation: command }),
      });
      if (controller.signal.aborted || edgeStructureRequestRef.current !== controller) return;
      const receipt = checkedPlotEdgeStructure(before, response, command);
      confirmed = true;
      historyRequestRef.current += 1;
      setHistoryPanel(null);
      resetEdgeForm();
      const reloaded = await refresh();
      if (controller.signal.aborted || edgeStructureRequestRef.current !== controller) return;
      const retained = reloaded && samePlotStructureGraph(receipt.graph, graphRef.current);
      if (retained) setOperationHistory(advancePlotHistory(previousHistory, { kind: "edge-structure", command: receipt.inverse }, direction));
      onNotify(!reloaded ? "连线操作已保存，但刷新失败。请重新载入核对，无需再次提交。"
        : !retained ? "连线操作已保存，剧情图另有变化，本次操作历史已清空。"
        : direction === "undo" ? "已撤销连线结构操作并保存。" : direction === "redo" ? "已重做连线结构操作并保存。"
        : command.action === "create" ? "剧情连线已创建。" : "剧情连线已删除。");
    } catch (error) {
      if (controller.signal.aborted || edgeStructureRequestRef.current !== controller) return;
      onNotify(confirmed ? "连线操作已保存，请重新载入核对，无需再次提交。"
        : error instanceof Error ? error.message : "无法确认连线操作结果，请重新载入核对，勿重复提交。");
      await refresh();
    } finally {
      if (edgeStructureRequestRef.current === controller && !controller.signal.aborted) {
        edgeStructureRequestRef.current = null;
        markSaving(false);
      }
    }
  }

  async function deleteEdge(edge: PlotEdgeRecord) {
    if (savingRef.current || dragRef.current || assignmentChanged) return;
    const before = graphRef.current;
    if (!before || edge.novel_id !== novelId || before.edges.find(current => current.id === edge.id)?.revision !== edge.revision) return;
    await persistEdgeStructure(before, { action: "delete", edge_id: edge.id });
  }

  function handleBoardPointerDown(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || savingRef.current || dragRef.current || loading || loadError || draft || edgeFormOpen || plotLineDraft || assignmentChanged) return;
    const target = (event.target as HTMLElement).closest<HTMLButtonElement>("[data-plot-node]");
    if (!target || !boardRef.current) return;
    const nodeId = target.dataset.plotNode;
    const node = graphRef.current?.nodes.find((item) => item.id === nodeId);
    if (!nodeId || !node) return;
    dragRef.current = { nodeId, pointerId: event.pointerId, position: node.position, moved: false };
    setDragging(true);
    target.setPointerCapture(event.pointerId); target.dataset.dragging = "true"; setSelectedId(nodeId);
  }

  function handleBoardPointerMove(event: ReactPointerEvent<HTMLDivElement>) {
    const gesture = dragRef.current;
    if (!gesture || gesture.pointerId !== event.pointerId || savingRef.current) return;
    const target = (event.target as HTMLElement).closest<HTMLButtonElement>("[data-plot-node][data-dragging='true']");
    const currentGraph = graphRef.current;
    if (!target || !boardRef.current || !currentGraph) return;
    const nodeId = target.dataset.plotNode;
    const rect = boardRef.current.getBoundingClientRect();
    if (!nodeId || !rect.width || !rect.height) return;
    const x = clampPosition(((event.clientX - rect.left) / rect.width) * 100);
    const y = clampPosition(((event.clientY - rect.top) / rect.height) * 100);
    if (Math.abs(x - gesture.position.x) < 0.1 && Math.abs(y - gesture.position.y) < 0.1 && !gesture.moved) return;
    gesture.moved = true;
    const nextGraph = { ...currentGraph, nodes: currentGraph.nodes.map((node) => node.id === nodeId ? { ...node, position: { x, y } } : node) };
    graphRef.current = nextGraph; setGraph(nextGraph);
  }

  async function handleBoardPointerUp(event: ReactPointerEvent<HTMLDivElement>) {
    const gesture = dragRef.current;
    if (!gesture || gesture.pointerId !== event.pointerId) return;
    const target = (event.target as HTMLElement).closest<HTMLButtonElement>("[data-plot-node][data-dragging='true']");
    const currentGraph = graphRef.current;
    if (!target || !currentGraph) return;
    dragRef.current = null; setDragging(false);
    target.dataset.dragging = "false";
    if (target.hasPointerCapture(event.pointerId)) target.releasePointerCapture(event.pointerId);
    if (!gesture.moved) return;
    const node = currentGraph.nodes.find((item) => item.id === target.dataset.plotNode);
    if (!node) return;
    const before = { ...currentGraph, nodes: currentGraph.nodes.map((item) => item.id === node.id ? { ...item, position: gesture.position } : item) };
    await persistLayout(before, graphPositions(currentGraph));
  }

  function cancelDrag(event: ReactPointerEvent<HTMLDivElement>) {
    const gesture = dragRef.current;
    const current = graphRef.current;
    if (!gesture || gesture.pointerId !== event.pointerId || !current) return;
    dragRef.current = null; setDragging(false);
    const target = (event.target as HTMLElement).closest<HTMLButtonElement>("[data-plot-node]");
    if (target) target.dataset.dragging = "false";
    const restored = { ...current, nodes: current.nodes.map((node) => node.id === gesture.nodeId ? { ...node, position: gesture.position } : node) };
    graphRef.current = restored; setGraph(restored);
  }

  return <div className="plot-layout plot-graph-live" tabIndex={0} aria-label="剧情图工作台" onKeyDown={(event) => {
    if (!(event.ctrlKey || event.metaKey) || event.altKey || (event.target as HTMLElement).closest("input, textarea, select, [contenteditable='true']")) return;
    const key = event.key.toLowerCase();
    if (key !== "z" && key !== "y") return;
    event.preventDefault();
    void restoreOperation(key === "y" || event.shiftKey ? "redo" : "undo");
  }}>
    <section className="planning-surface plot-board">
      <header className="plot-board-toolbar" style={{ flexWrap: "wrap", gap: 8 }}>
        <div><span className="planning-eyebrow">PLOT CANVAS · SAVED DATA</span><strong>{visibleNodes.length} / {nodes.length} 个节点 · {visibleEdges.length} / {edges.length} 条连线</strong></div>
        <div style={{ flexWrap: "wrap", gap: 6 }}>
          <GlassSelect label={<span className="sr-only">按剧情线筛选</span>} value={plotLineFilter} onValueChange={changePlotLineFilter} options={[{ value: "all", label: "全部剧情线" }, ...plotLines.map((line) => ({ value: line.id, label: line.name }))]} density="compact" disabled={busy || !!draft || edgeFormOpen || !!plotLineDraft || assignmentChanged} className="novel-glass-select plot-line-filter" />
          <PlotLevelSettings key={novelId} novelId={novelId} saved={savedLevels} onSaved={setLevelConfig} />
          <CreateButton size="sm" disabled={busy || !!draft || edgeFormOpen || assignmentChanged} onClick={() => plotLineDraft ? closePlotLineEditor() : openPlotLineEditor()}><Plus size={12} />{plotLineDraft ? "取消编辑" : "新增剧情线"}</CreateButton>
          {plotLineFilter !== "all" && (() => { const activeLine = plotLines.find((line) => line.id === plotLineFilter); return activeLine ? <><button type="button" className="planning-secondary" disabled={busy || !!draft || edgeFormOpen || !!plotLineDraft || assignmentChanged} onClick={() => openPlotLineEditor(activeLine)}><Pencil size={12} />编辑剧情线</button><button type="button" className="planning-secondary" disabled={busy || !!loadError || !!draft || edgeFormOpen || !!plotLineDraft || assignmentChanged} onClick={() => void openLineHistory(activeLine)}><History size={12} />剧情线历史</button><button type="button" className="planning-secondary" disabled={busy || !!draft || edgeFormOpen || !!plotLineDraft || assignmentChanged} onClick={() => void deletePlotLine(activeLine)}><Trash2 size={12} />删除剧情线</button></> : null; })()}
          <button type="button" className="planning-secondary" disabled={busy || !!loadError || !operationHistory.past.length || !!draft || edgeFormOpen || !!plotLineDraft || assignmentChanged} onClick={() => void restoreOperation("undo")} title="撤销本次会话中的节点编辑/新建/复制/删除、连线编辑/新建/删除、剧情线编辑/新建/删除/归属、拖动或自动布局（Ctrl / ⌘ Z）；持久历史恢复会清空会话栈"><Undo2 size={12} />撤销操作</button>
          <button type="button" className="planning-secondary" disabled={busy || !!loadError || !operationHistory.future.length || !!draft || edgeFormOpen || !!plotLineDraft || assignmentChanged} onClick={() => void restoreOperation("redo")} title="重做节点、连线、剧情线结构/编辑/归属或布局（Ctrl / ⌘ Shift Z）"><Redo2 size={12} />重做操作</button>
          <button type="button" className="planning-secondary" disabled={busy || !!loadError || !nodes.length || !!draft || edgeFormOpen || !!plotLineDraft || assignmentChanged} onClick={() => void applyLayout()}><LayoutGrid size={12} />自动布局</button>
          <button type="button" className="planning-secondary" disabled={busy || !!loadError || !graph || !!draft || edgeFormOpen} onClick={() => exportGraph("json")} title="导出当前已保存的剧情图数据，非完整作品备份"><Download size={12} />JSON</button>
          <button type="button" className="planning-secondary" disabled={busy || !!loadError || !graph || !!draft || edgeFormOpen} onClick={() => exportGraph("svg")} title="导出静态 SVG 剧情图"><Download size={12} />SVG</button>
          <button type="button" className="planning-secondary" disabled={busy || !selectedNode} onClick={() => selectedNode && void openHistory("node", selectedNode.id, selectedNode.title)}><History size={12} />节点历史</button>
          <GlassSelect label={<span className="sr-only">选择要查看历史的连线</span>} value={historyEdgeSelection || null} placeholder="连线历史" onValueChange={(value) => { setHistoryEdgeSelection(value ?? ""); const edge = edges.find((item) => item.id === value); if (edge) void openHistory("edge", edge.id, edge.source_title + " → " + edge.target_title); }} options={edges.map((edge) => ({ value: edge.id, label: edge.source_title + " → " + edge.target_title }))} density="compact" disabled={busy || !edges.length} className="novel-glass-select plot-history-edge-select" />
          <button type="button" className="planning-secondary" disabled={busy} onClick={() => void openDeletedHistory()}><History size={12} />已删除</button>
          <button className="planning-secondary" disabled={busy || nodes.length < 2 || !!draft || !!plotLineDraft || assignmentChanged} onClick={() => edgeFormOpen ? resetEdgeForm() : openNewEdge()}>{edgeFormOpen ? "取消编辑" : "添加连线"}</button>
          <CreateButton size="sm" disabled={busy || !novelId || !!draft || edgeFormOpen || !!plotLineDraft || assignmentChanged} onClick={openNewNode}><Plus size={13} />添加节点</CreateButton>
        </div>
      </header>
      {plotLineDraft && <div className="plot-line-form" inert={saving} aria-busy={saving}><div className="plot-line-form-heading"><strong>{plotLineEditorId ? "编辑剧情线" : "新建剧情线"}</strong><small>剧情线可独立筛选，并支持为节点设置多个归属。</small></div><div className="plot-line-form-fields"><label className="plot-line-form-name"><span>名称</span><input className="story-data-input" autoFocus maxLength={120} value={plotLineDraft.name} onChange={(event) => setPlotLineDraft({ ...plotLineDraft, name: event.target.value })} placeholder="例如：北境继承主线" /></label><GlassSelect label="剧情线类型" value={plotLineDraft.kind} onValueChange={(value) => value && setPlotLineDraft({ ...plotLineDraft, kind: value as PlotLineKind })} options={plotLineKinds} density="compact" className="novel-glass-select" /><label className="plot-line-form-description"><span>说明</span><input className="story-data-input" maxLength={4000} value={plotLineDraft.description} onChange={(event) => setPlotLineDraft({ ...plotLineDraft, description: event.target.value })} placeholder="这条剧情线的叙事重点（可选）" /></label><label className="plot-line-form-color"><span>颜色</span><input type="color" value={plotLineDraft.color} onChange={(event) => setPlotLineDraft({ ...plotLineDraft, color: event.target.value.toUpperCase() })} aria-label="剧情线颜色" /></label></div><div className="plot-line-form-actions"><button className="planning-secondary" disabled={saving} onClick={closePlotLineEditor}>取消</button><CreateButton size="sm" disabled={saving || !plotLineDraft.name.trim()} onClick={() => void savePlotLine()}><Check size={12} />{saving ? "保存中…" : plotLineEditorId ? "保存剧情线" : "创建剧情线"}</CreateButton></div></div>}
      {edgeFormOpen && <div className="plot-edge-form" inert={saving} aria-busy={saving}><div className="plot-edge-form-row"><GlassSelect label={<span className="sr-only">起点节点</span>} value={edgeSource || null} placeholder="起点" onValueChange={(value) => value && setEdgeSource(value)} options={nodeOptions} density="compact" className="novel-glass-select" /><ArrowRight size={14} /><GlassSelect label={<span className="sr-only">终点节点</span>} value={edgeTarget || null} placeholder="终点" onValueChange={(value) => value && setEdgeTarget(value)} options={nodeOptions} density="compact" className="novel-glass-select" /><GlassSelect label={<span className="sr-only">连线类型</span>} value={edgeKind} onValueChange={(value) => setEdgeKind((value ?? "普通") as PlotEdgeKind)} options={edgeKinds} density="compact" className="novel-glass-select" /></div><div className="plot-edge-condition-row"><GlassSelect label={<span className="sr-only">条件模式</span>} value={edgeConditionMode} onValueChange={(value) => setEdgeConditionMode((value ?? "text") as "text" | "declarative")} options={conditionModes} density="compact" className="novel-glass-select" /><input className="plot-edge-condition" maxLength={4000} value={edgeCondition} onChange={(event) => setEdgeCondition(event.target.value)} placeholder="条件说明（可选）" /><button className="planning-icon-button" disabled={saving} aria-label="保存连线" onClick={() => void saveEdge()}><Check size={14} /></button></div>{edgeConditionMode === "declarative" && <div className="plot-condition-editor"><div className="plot-condition-editor-heading"><span>组合条件</span><small>可嵌套全部满足、任一满足与否定条件</small><div><button className="planning-text-button" onClick={() => setEdgeConditionDraft(createGroupDraft())}>添加组合</button><button className="planning-text-button" onClick={() => setEdgeConditionDraft(createNotDraft())}>添加否定</button></div></div><ConditionEditor draft={edgeConditionDraft} onChange={setEdgeConditionDraft} /></div>}</div>}
      <div ref={viewportRef} id={viewportId} className="plot-viewport" aria-label="剧情图可滚动画布" aria-busy={saving}>
      <div className="plot-zoom-stage" style={{ width: canvasActive ? canvasSize.width * zoom : "100%", height: canvasActive ? canvasSize.height * zoom : 380 }}>
      <div ref={boardRef} className="plot-canvas plot-canvas-live" style={{ width: canvasActive ? canvasSize.width : "100%", height: canvasActive ? canvasSize.height : 380, minWidth: canvasActive ? canvasSize.width : 0, minHeight: canvasActive ? canvasSize.height : 380, transform: canvasActive ? "scale(" + zoom + ")" : undefined }} onPointerDown={handleBoardPointerDown} onPointerMove={handleBoardPointerMove} onPointerUp={(event) => void handleBoardPointerUp(event)} onPointerCancel={cancelDrag} onLostPointerCapture={cancelDrag}>
        {loading ? <p className="planning-empty plot-canvas-message">正在载入剧情图…</p> : loadError ? <div className="plot-canvas-message"><p className="planning-empty">{loadError}</p><button className="planning-secondary" onClick={() => void refresh()}>重新载入</button></div> : nodes.length === 0 ? <div className="plot-canvas-message"><p className="planning-empty">还没有剧情节点。先添加一个节点，开始建立主线与分支。</p><CreateButton size="sm" disabled={!!draft || busy} onClick={openNewNode}><Plus size={13} />添加首个节点</CreateButton></div> : visibleNodes.length === 0 ? <div className="plot-canvas-message"><p className="planning-empty">当前剧情线还没有关联节点。</p><button className="planning-secondary" onClick={() => changePlotLineFilter("all")}>显示全部节点</button></div> : <><svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><defs><marker id="plot-arrow-live" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" /></marker></defs>{visibleEdges.map((edge) => { const source = nodeById.get(edge.source); const target = nodeById.get(edge.target); if (!source || !target) return null; const result = evaluationByEdgeId.get(edge.id); return <line key={edge.id} x1={source.position.x} y1={source.position.y} x2={target.position.x} y2={target.position.y} className={`plot-edge-line edge-${edge.kind} edge-condition-${result?.satisfied === true ? "satisfied" : result?.satisfied === false ? "blocked" : "unknown"}`} markerEnd="url(#plot-arrow-live)" />; })}</svg>{visibleNodes.map((node) => <button key={node.id} type="button" data-plot-node={node.id} className={`plot-node plot-node-live${selectedId === node.id ? " active" : ""}`} style={nodePosition(node)} onClick={() => selectNode(node)} onDoubleClick={() => openNodeEditor(node)}><div className="plot-level-node"><span>{node.kind}</span><PlotLevelBadge code={node.level} levels={levels} /></div><strong>{node.title}</strong>{node.plot_lines?.length ? <div className="plot-node-lines">{node.plot_lines.slice(0, 2).map((line) => <span key={line.id} title={line.name}><i style={{ backgroundColor: line.color }} />{line.name}</span>)}{node.plot_lines.length > 2 && <small>+{node.plot_lines.length - 2}</small>}</div> : null}<small>{node.summary || "尚无节点说明"}</small><i>{node.status}</i></button>)}</>}
      </div>
      </div>
      </div>
      <footer className="plot-board-footer"><span><span className="planning-dot" />拖动节点后自动保存</span><span>布局整批保存 · 滚动查看画布</span>{analysis && <span className={issueCount ? "plot-analysis-warning" : "plot-analysis-ok"}>{issueCount ? "发现 " + issueCount + " 项需要检查" : "结构检查通过"}</span>}<div role="group" aria-label="剧情图视图" className="plot-viewport-controls"><button type="button" className="planning-secondary" aria-label="缩小剧情图" aria-controls={viewportId} disabled={busy || !canvasActive || zoom <= plotZoomMinimum} onClick={() => updateZoom(zoomRef.current - 0.1)}><Minus size={12} /></button><button type="button" className="planning-secondary" aria-label="恢复剧情图原始缩放" aria-controls={viewportId} title="恢复 100% 缩放" disabled={busy || !canvasActive || zoom === 1} onClick={() => updateZoom(1)}><output aria-label="剧情图缩放比例" aria-live="polite">{Math.round(zoom * 100)}%</output></button><button type="button" className="planning-secondary" aria-label="放大剧情图" aria-controls={viewportId} disabled={busy || !canvasActive || zoom >= plotZoomMaximum} onClick={() => updateZoom(zoomRef.current + 0.1)}><Plus size={12} /></button><button type="button" className="planning-secondary" aria-label="适应剧情图画布" aria-controls={viewportId} disabled={busy || !canvasActive} onClick={fitCanvas}><Maximize2 size={12} />适应</button></div></footer>
    </section>
    <aside className="planning-surface plot-inspector plot-live-inspector" inert={saving} aria-busy={saving}>
      {draft ? <><div className="plot-inspector-heading"><div><span className="planning-eyebrow">{newNode ? "NEW PLOT NODE" : "EDIT PLOT NODE"}</span><h3>{newNode ? "新建剧情节点" : "编辑剧情节点"}</h3></div><button className="planning-icon-button" aria-label="关闭节点编辑" disabled={saving} onClick={closeEditor}><X size={15} /></button></div><label className="plot-live-field"><span>节点名称</span><input autoFocus className="story-data-input" maxLength={160} value={draft.title} onChange={(event) => setDraft({ ...draft, title: event.target.value })} placeholder="例如：潮汐集市" /></label><label className="plot-live-field"><span>节点说明</span><textarea className="story-data-input story-data-textarea" rows={4} maxLength={12000} value={draft.summary} onChange={(event) => setDraft({ ...draft, summary: event.target.value })} placeholder="记录节点发生的变化" /></label><div className="plot-live-field-grid plot-level-fields"><GlassSelect label="节点类型" value={draft.kind} onValueChange={(value) => setDraft({ ...draft, kind: (value ?? "自定义") as PlotNodeKind })} options={nodeKinds} density="compact" className="novel-glass-select" /><GlassSelect label="状态" value={draft.status} onValueChange={(value) => setDraft({ ...draft, status: (value ?? "草稿") as PlotNodeStatus })} options={statuses} density="compact" className="novel-glass-select" /><PlotLevelSelect code={draft.level} levels={levels} onChange={level => setDraft({ ...draft, level })} /></div><div className="plot-position-grid"><label className="plot-live-field"><span>横向位置</span><input className="story-data-input" type="number" min={0} max={100} value={draft.x} onChange={(event) => setDraft({ ...draft, x: Number(event.target.value) })} /></label><label className="plot-live-field"><span>纵向位置</span><input className="story-data-input" type="number" min={0} max={100} value={draft.y} onChange={(event) => setDraft({ ...draft, y: Number(event.target.value) })} /></label></div>
        <PlotNodeNotesPanel
          key={draft.original?.id ?? "new"}
          fields={noteFields}
          disabled={saving}
          onChange={(key, value) => setDraft({ ...draft, notes: { ...draft.notes, [key]: value } })}
        />
        <div className="story-data-reference-editor plot-node-reference-editor"><div><strong>关联作品数据</strong><small>把节点连接到人物、设定、章节或故事事件</small></div><div className="story-data-reference-controls"><GlassSelect label={<span className="sr-only">关联目标类型</span>} value={referenceType} onValueChange={(value) => { setReferenceType((value ?? "entity") as PlotNodeReferenceTarget); setReferenceTargetId(""); }} options={referenceTypes} density="compact" className="novel-glass-select" /><GlassSelect label={<span className="sr-only">关联目标</span>} value={referenceTargetId || null} placeholder="选择目标" onValueChange={(value) => value && setReferenceTargetId(value)} options={referenceOptions[referenceType]} density="compact" className="novel-glass-select" /><input className="story-data-input" maxLength={80} value={referenceRelation} onChange={(event) => setReferenceRelation(event.target.value)} aria-label="关联关系" placeholder="关系" /><input className="story-data-input" maxLength={2000} value={referenceEvidence} onChange={(event) => setReferenceEvidence(event.target.value)} aria-label="关联证据" placeholder="证据（可选）" /><button className="planning-icon-button" disabled={!referenceTargetId} aria-label="添加节点关联" onClick={addReference}><Plus size={15} /></button></div>{draft.references.length > 0 && <div className="story-data-reference-list">{draft.references.map((reference) => <span key={reference.target_type + ":" + reference.target_id} title={reference.evidence || undefined}>{referenceLabel(reference)} · {reference.relation}{reference.evidence ? " · 有证据" : ""}<button aria-label={"移除" + referenceLabel(reference) + "关联"} onClick={() => setDraft({ ...draft, references: draft.references.filter((item) => item.target_type !== reference.target_type || item.target_id !== reference.target_id) })}><X size={11} /></button></span>)}</div>}</div><div className="plot-inspector-actions"><button className="planning-secondary" disabled={saving} onClick={closeEditor}>取消</button><CreateButton size="sm" disabled={saving || !draft.title.trim() || !!invalidNote} onClick={() => void saveNode()}>{saving ? "保存中…" : "保存节点"}</CreateButton></div></> : <><div className="planning-panel-title"><div><span className="planning-eyebrow">NODE INSPECTOR</span><h3>{selectedNode?.title ?? "剧情图"}</h3></div>{selectedNode && <button className="planning-icon-button" disabled={saving || assignmentChanged} aria-label="删除节点" title="删除节点" onClick={() => void deleteNode(selectedNode)}><Trash2 size={14} /></button>}</div>{selectedNode ? <><div className="plot-level-inspector"><span>{selectedNode.kind} · {selectedNode.status}</span><PlotLevelBadge code={selectedNode.level} levels={levels} /></div><p>{selectedNode.summary || "尚无节点说明。"}</p>
        <PlotNodeNotesPanel key={selectedNode.id} fields={noteFields} />
        <div className="plot-inspector-field"><span>前置节点</span><strong>{edges.filter((edge) => edge.target === selectedNode.id).map((edge) => edge.source_title).join("、") || "无 · 故事起点"}</strong></div><div className="plot-inspector-field"><span>后续节点</span><strong>{edges.filter((edge) => edge.source === selectedNode.id).map((edge) => edge.target_title).join("、") || "尚未连接"}</strong></div>
        <div style={{ display: "grid", gap: 5 }}>
          <div className="plot-inspector-actions" style={{ flexWrap: "wrap", gap: 5 }}>
            <button type="button" className="planning-secondary" style={nodeActionStyle} disabled={busy || !!plotLineDraft || edgeFormOpen || assignmentChanged} onClick={() => openNodeEditor(selectedNode)}>编辑节点</button>
            <button type="button" className="planning-secondary" style={nodeActionStyle} disabled={copyDisabled} aria-label="复制节点" aria-busy={copying}
              title={copyHint} aria-describedby={copyHintId} onClick={event => { if (event?.detail > 1) return; void copyNode(); }}>
              <Copy size={12} aria-hidden />{copying ? "复制中…" : "复制节点"}
            </button>
            <button type="button" className="planning-secondary" style={nodeActionStyle} disabled={busy || assignmentChanged} onClick={openNewEdge}>连接节点 <ArrowRight size={13} /></button>
          </div>
          <small id={copyHintId} className="plot-live-muted" style={{ lineHeight: 1.6 }}>{copyHint}</small>
        </div>
      </> : <p className="planning-empty">选择一个节点查看详情，或添加新的剧情节点。</p>}{selectedNode && <div className="plot-node-reference-list"><div className="plot-edge-list-heading"><span>关联作品数据</span><small>{selectedNode.references?.length ?? 0} 项</small></div>{selectedNode.references?.length ? selectedNode.references.map((reference) => <div className="plot-node-reference-row" key={reference.id}><span><strong>{reference.target_name}</strong><small>{reference.target_kind} · {reference.relation}</small></span></div>) : <small className="plot-live-muted">还没有关联人物、设定、章节或故事事件。</small>}</div>}<div className="plot-edge-list"><div className="plot-edge-list-heading"><span>当前连线</span><small>{edges.length} 条</small></div>{edges.length ? edges.map((edge) => <div className="plot-edge-row" key={edge.id}><span>{edge.source_title} <ArrowRight size={11} /> {edge.target_title}</span><div className="plot-edge-row-actions"><button className="planning-icon-button" disabled={saving || assignmentChanged} aria-label="编辑剧情连线" onClick={() => openEdgeEditor(edge)}><Pencil size={12} /></button><button className="planning-icon-button" disabled={saving || assignmentChanged} aria-label="删除剧情连线" onClick={() => void deleteEdge(edge)}><Trash2 size={12} /></button></div></div>) : <small className="plot-live-muted">还没有剧情连线。</small>}</div></>}
      {selectedNode && <section className="plot-line-assignment"><div className="plot-edge-list-heading"><span>所属剧情线</span><small>{selectedPlotLineIds.length} 项</small></div>{plotLines.length ? <div className="plot-line-assignment-list">{plotLines.map((line) => <label className="plot-line-assignment-option" key={line.id}><input type="checkbox" checked={selectedPlotLineIds.includes(line.id)} disabled={busy || !!draft || edgeFormOpen || !!plotLineDraft} onChange={() => toggleNodePlotLine(line.id)} /><span className="plot-line-color-dot" style={{ backgroundColor: line.color }} /><span className="plot-line-assignment-copy"><strong>{line.name}</strong><small>{line.kind}{line.description ? ` · ${line.description}` : ""}</small></span><i>{line.node_count} 节点</i></label>)}</div> : <small className="plot-live-muted">还没有剧情线。可从画布上方新增剧情线，再为节点设置归属。</small>}<button type="button" className="planning-secondary plot-line-assignment-save" disabled={busy || !!draft || edgeFormOpen || !!plotLineDraft || !assignmentChanged || !selectedNode} onClick={() => void saveNodePlotLines()}><Check size={12} />{saving && !copying ? "保存中…" : "保存剧情线归属"}</button>{assignmentChanged && <button type="button" className="planning-secondary plot-line-assignment-save" disabled={busy} onClick={() => setAssignmentDraft(null)}><RotateCcw size={12} />还原剧情线勾选</button>}</section>}
      <PlotConsistencyPanel report={consistency} />
      <PlotCrossDomainPanel nodes={nodes} timelines={timelines} foreshadowings={foreshadowings} selectedId={selectedId} onSelectNode={selectNode} />
      {historyPanel && <section className="plot-history-panel" aria-label="剧情内容历史" aria-live="polite">
        <div className="plot-edge-list-heading"><span><History size={13} />{historyPanel.deleted ? historyPanel.title : historyPanel.title + " · 历史"}</span><button type="button" className="planning-icon-button" aria-label="关闭历史记录" disabled={saving} onClick={() => { historyRequestRef.current += 1; setHistoryPanel(null); }}><X size={12} /></button></div>
        {historyPanel.lineGraph && <small className="plot-live-muted">剧情线只恢复名称、类型、说明、颜色和排序；活动线保留当前成员，已删除线恢复为空线，不重连节点。恢复后清空会话撤销栈。</small>}
        {historyPanel.entries.some(entry => entry.kind === "node") && <small className="plot-live-muted">恢复节点会同时恢复备注。旧版本没有备注时，恢复后四项为空。</small>}
        {historyPanel.loading ? <small className="plot-live-muted">正在载入历史记录…</small> : historyPanel.error ? <small className="plot-history-error">{historyPanel.error}</small> : historyPanel.entries.length ? <div className="plot-history-list">{historyPanel.entries.map((entry) => {
          const edgeTitle = [nodeById.get(entry.sourceNode ?? "")?.title ?? entry.sourceNode, nodeById.get(entry.targetNode ?? "")?.title ?? entry.targetNode].filter(Boolean).join(" → ");
          const label = entry.kind === "line" ? "剧情线 · " + entry.title : entry.kind === "node" ? entry.title || "剧情节点" : edgeTitle || "剧情连线";
          const action = entry.source === "delete" ? "删除前" : entry.source === "restore" ? "恢复前" : "修改前";
          return <div className="plot-history-row" key={entry.versionId}><span><strong title={label}>{label}</strong><small>第 {entry.revision} 版 · {action} · {new Date(entry.createdAt).toLocaleString()}</small>{entry.lineVersion && <details className="plot-line-version-preview"><summary>查看元数据</summary><small>{entry.lineVersion.kind} · {entry.lineVersion.color} · 排序 {entry.lineVersion.position}</small><p>{entry.lineVersion.description || "无说明"}</p></details>}</span><button type="button" className="planning-secondary" aria-label={entry.kind === "line" ? "恢复剧情线" + entry.title + "第" + entry.revision + "版" : undefined} disabled={busy || !!loadError || !!draft || edgeFormOpen || !!plotLineDraft || assignmentChanged} onClick={() => void restoreHistory(entry)}><RotateCcw size={11} />恢复</button></div>;
        })}</div> : <small className="plot-live-muted">还没有可恢复的历史记录。</small>}
      </section>}
    </aside>
  </div>;
}
