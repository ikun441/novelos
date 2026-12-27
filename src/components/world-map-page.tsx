"use client";

import { useCallback, useEffect, useId, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent, type ReactNode } from "react";
import { Check, Download, Eye, EyeOff, Hand, History as HistoryIcon, ImagePlus, Layers, LockKeyhole, Map as MapIcon, MapPin, MousePointer2, Pentagon, Redo2, Route, Save, Search, Trash2, Type, Undo2, UnlockKeyhole, X, ZoomIn, ZoomOut } from "lucide-react";
import { CreateButton } from "@/components/create-button";
import { GlassTabs, type GlassTabOption } from "@/components/liquid-glass/glass-tabs";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { MapHistoryRequestError, restoreMapHistoryVersion, WorldMapHistory, type MapHistoryVersion } from "@/components/world-map-history";
import { importWorldMapSvg } from "@/lib/world-map-svg";
import { api, type NovelDetail, type MapPoint as Point, type MapLayer, type MapBinding, type MapObject, type MapBackground, type MapDocument, type MapSummary, type MapRecord } from "@/lib/api";
import "./world-map.css";

type Draft = { name: string; document: MapDocument };
type Drawing = { kind: "polygon" | "path"; layerId: string; points: Point[] };
type History = { past: Draft[]; present: Draft | null; future: Draft[] };
type Busy = "load" | "save" | "delete" | "import" | "restore" | null;
type Tool = "select" | "pan" | MapObject["kind"];
type View = { x: number; y: number; width: number; height: number };
type Recovery = { version: 1; mapId: string; revision: number | null; baseline: string; draft: Draft; drawing: Drawing | null; updatedAt: string };
type Props = { novelId: string; novelTitle: string; onNotify: (s: string) => void };
type SelectOption = { value: string; label: string; disabled?: boolean };
type Gesture = { pointerId: number; clientX: number; clientY: number; unitsPerPixel: number; view: View } & ({ kind: "pan" } | { kind: "object"; objectId: string; x: number; y: number });

const HISTORY_LIMIT = 40;
const IMAGE_LIMIT = 2 * 1024 * 1024;
const OBJECT_LIMIT = 100000;
const POINT_LIMIT = 20000;
const LAYER_KINDS: Record<MapLayer["kind"], string> = { geography: "自然地理", administrative: "行政区域", political: "政治势力", cultural: "文化分布", historical: "历史变迁", plot: "剧情路线", custom: "自定义" };
const OBJECT_KINDS: Record<MapObject["kind"], string> = { polygon: "区域", path: "路径", marker: "标记", label: "文字" };
const TOOL_OPTIONS: { value: Tool; label: string; icon: ReactNode }[] = [
  { value: "select", label: "选择", icon: <MousePointer2 size={14} /> }, { value: "pan", label: "平移", icon: <Hand size={14} /> },
  { value: "polygon", label: "区域", icon: <Pentagon size={14} /> }, { value: "path", label: "路径", icon: <Route size={14} /> },
  { value: "marker", label: "标记", icon: <MapPin size={14} /> }, { value: "label", label: "文字", icon: <Type size={14} /> },
];

function isRecord(value: unknown): value is Record<string, unknown> { return typeof value === "object" && value !== null && !Array.isArray(value); }
function textValue(value: unknown, limit = 6000): string {
  if (typeof value !== "string" || Array.from(value).length > limit) throw new Error("地图文本格式无效或长度超限。");
  return value;
}
function numberValue(value: unknown, minimum = 0, maximum = 10000): number {
  if (typeof value !== "number" || !Number.isFinite(value) || value < minimum || value > maximum) throw new Error("地图数值无效或超出允许范围。");
  return value;
}
function identifier(value: unknown): string { const result = textValue(value, 120); if (!result.trim()) throw new Error("地图标识不能为空。"); return result; }
function paint(value: unknown): string {
  if (typeof value !== "string" || !/^(?:#[0-9a-fA-F]{6}|none)$/.test(value)) throw new Error("颜色只支持 #RRGGBB 或 none。");
  return value === "none" ? value : value.toUpperCase();
}
function layerName(value: unknown): string { const name = textValue(value, 80); if (!name.trim()) throw new Error("图层名称不能为空。"); return name.trim(); }
function validMapName(name: string): boolean { return Boolean(name.trim()) && Array.from(name).length <= 80 && !Array.from(name).some((character) => character !== " " && /[\p{C}\p{Z}]/u.test(character)); }
function positionBounds(object: MapObject, width: number, height: number) {
  if (object.kind === "marker" || object.kind === "label") return { minX: 0, minY: 0, maxX: width, maxY: height };
  const points = object.points;
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const point of points) { minX = Math.min(minX, point.x); minY = Math.min(minY, point.y); maxX = Math.max(maxX, point.x); maxY = Math.max(maxY, point.y); }
  return points.length ? { minX: Math.max(-10000, -minX), minY: Math.max(-10000, -minY), maxX: Math.min(10000, width - maxX), maxY: Math.min(10000, height - maxY) } : { minX: -10000, minY: -10000, maxX: 10000, maxY: 10000 };
}
function pathValue(value: unknown): string {
  const result = textValue(value, 100000);
  if (result && (!/^\s*[Mm]/.test(result) || /[^MmZzLlHhVvCcSsQqTtAa\d+.,eE\s-]/.test(result) || /(?:NaN|Infinity)/i.test(result))) throw new Error("路径仅支持 SVG path 命令和有限数字。");
  const tokens = result.match(/[a-df-zA-DF-Z]|[-+]?(?:\d*\.\d+|\d+\.?\d*)(?:[eE][-+]?\d+)?/g) ?? [];
  const residue = result.replace(/[MmZzLlHhVvCcSsQqTtAa]|[-+]?(?:\d*\.\d+|\d+\.?\d*)(?:[eE][-+]?\d+)?/g, "").replace(/[\s,]/g, "");
  if (residue || tokens.some((token) => !/^[MmZzLlHhVvCcSsQqTtAa]$/.test(token) && !Number.isFinite(Number(token)))) throw new Error("路径数据包含无效数字。");
  return result;
}
function imageSignature(prefix: string, mime: string): boolean {
  if (mime === "png") return prefix.startsWith("\x89PNG\r\n\x1a\n");
  if (mime === "jpeg") return prefix.startsWith("\xff\xd8\xff");
  return prefix.startsWith("RIFF") && prefix.slice(8, 12) === "WEBP";
}
function imageData(value: unknown): string {
  const result = textValue(value, IMAGE_LIMIT);
  const match = /^data:image\/(png|jpeg|webp);base64,([A-Za-z0-9+/]+={0,2})$/.exec(result);
  if (!match || match[2].length % 4 !== 0) throw new Error("底图必须是 base64 PNG、JPEG 或 WEBP。");
  const bytes = match[2].length / 4 * 3 - (match[2].endsWith("==") ? 2 : match[2].endsWith("=") ? 1 : 0);
  if (bytes > IMAGE_LIMIT || !imageSignature(atob(match[2].slice(0, 48)), match[1])) throw new Error("底图格式无效，或原图超过 2 MiB。");
  return result;
}
function readDocument(value: unknown): MapDocument {
  if (!isRecord(value) || !Array.isArray(value.layers) || !Array.isArray(value.objects) || value.layers.length > 100 || value.objects.length > OBJECT_LIMIT) throw new Error("地图文档格式无效，最多 100 层、100000 个对象。");
  const width = numberValue(value.width, 100, 10000), height = numberValue(value.height, 100, 10000);
  if (!Number.isInteger(width) || !Number.isInteger(height)) throw new Error("画布宽高必须为 100–10000 的整数。");
  const layerIds = new Set<string>();
  const layers = value.layers.map((item): MapLayer => {
    if (!isRecord(item) || typeof item.kind !== "string" || !Object.hasOwn(LAYER_KINDS, item.kind) || typeof item.visible !== "boolean" || typeof item.locked !== "boolean") throw new Error("图层数据无效。");
    const id = identifier(item.id);
    if (layerIds.has(id)) throw new Error("图层标识重复。");
    layerIds.add(id);
    return { id, name: layerName(item.name), kind: item.kind as MapLayer["kind"], visible: item.visible, locked: item.locked };
  });
  const objectIds = new Set<string>();
  const objects = value.objects.map((item): MapObject => {
    if (!isRecord(item) || typeof item.kind !== "string" || !Object.hasOwn(OBJECT_KINDS, item.kind) || !Array.isArray(item.points) || item.points.length > POINT_LIMIT || !Array.isArray(item.bindings) || item.bindings.length > 100) throw new Error("地图对象格式无效。");
    const id = identifier(item.id), layerId = identifier(item.layer_id);
    if (objectIds.has(id) || !layerIds.has(layerId)) throw new Error("对象标识重复或关联图层不存在。");
    objectIds.add(id);
    const x = numberValue(item.x, -10000, 10000), y = numberValue(item.y, -10000, 10000);
    const translated = item.kind === "polygon" || item.kind === "path";
    const offsetX = translated ? x : 0, offsetY = translated ? y : 0;
    if (!translated && (x < 0 || y < 0 || x > width || y > height)) throw new Error("标记或文字坐标超出画布边界。");
    const points = item.points.map((point): Point => {
      if (!isRecord(point)) throw new Error("坐标格式无效。");
      const local = { x: numberValue(point.x), y: numberValue(point.y) };
      if (local.x + offsetX < 0 || local.y + offsetY < 0 || local.x + offsetX > width || local.y + offsetY > height) throw new Error("对象的点加位移后超出画布边界。");
      return local;
    });
    const pathData = pathValue(item.path_data);
    if (item.kind === "polygon" && points.length < 3 || item.kind === "path" && points.length < 2 && !pathData.trim()) throw new Error("区域至少需要 3 点，路径至少需要 2 点或路径数据。");
    const bindings = item.bindings.map((binding): MapBinding => {
      if (!isRecord(binding) || binding.target_type !== "entity" && binding.target_type !== "chapter") throw new Error("关联数据必须是实体或章节。");
      return { target_type: binding.target_type, target_id: identifier(binding.target_id), relation: textValue(binding.relation, 80), evidence: textValue(binding.evidence, 1000) };
    });
    return { id, layer_id: layerId, kind: item.kind as MapObject["kind"], name: textValue(item.name, 120), points, path_data: pathData, x, y, fill: paint(item.fill), stroke: paint(item.stroke), stroke_width: numberValue(item.stroke_width, 0, 100), text: textValue(item.text, 2000), bindings, notes: textValue(item.notes) };
  });
  let background: MapBackground | null = null;
  if (value.background !== null) {
    if (!isRecord(value.background)) throw new Error("底图数据无效。");
    const item = value.background;
    background = { data_url: imageData(item.data_url), x: numberValue(item.x), y: numberValue(item.y), width: numberValue(item.width, Number.MIN_VALUE, 10000), height: numberValue(item.height, Number.MIN_VALUE, 10000), opacity: numberValue(item.opacity, 0, 1) };
  }
  if (background && (background.x + background.width > width || background.y + background.height > height)) throw new Error("底图不能超出画布边界。");
  return { width, height, layers, objects, background };
}
function readRecord(value: unknown, novelId: string): MapRecord {
  if (!isRecord(value) || value.novel_id !== novelId) throw new Error("地图不属于当前作品。");
  const revision = numberValue(value.revision, 1, Number.MAX_SAFE_INTEGER);
  if (!Number.isInteger(revision)) throw new Error("地图版本无效。");
  return { id: identifier(value.id), novel_id: novelId, name: textValue(value.name, 80), document: readDocument(value.document), revision, created_at: textValue(value.created_at, 100), updated_at: textValue(value.updated_at, 100) };
}
function readSummaries(value: unknown, novelId: string): MapSummary[] {
  if (!Array.isArray(value)) throw new Error("地图列表格式无效。");
  const ids = new Set<string>();
  return value.map((item): MapSummary => {
    if (!isRecord(item) || item.novel_id !== novelId) throw new Error("地图列表包含其他作品的数据。");
    const id = identifier(item.id);
    if (ids.has(id)) throw new Error("地图列表标识重复。");
    ids.add(id);
    return { id, novel_id: novelId, name: textValue(item.name, 80), revision: numberValue(item.revision, 1, Number.MAX_SAFE_INTEGER), created_at: textValue(item.created_at, 100), updated_at: textValue(item.updated_at, 100), object_count: numberValue(item.object_count, 0, OBJECT_LIMIT), layer_count: numberValue(item.layer_count, 0, 100) };
  });
}
function summaryFromRecord(record: MapRecord): MapSummary {
  return { id: record.id, novel_id: record.novel_id, name: record.name, revision: record.revision, created_at: record.created_at, updated_at: record.updated_at, object_count: record.document.objects.length, layer_count: record.document.layers.length };
}
function fingerprint(draft: Draft): string {
  const serialized = JSON.stringify(draft);
  let first = 2166136261, second = 5381;
  for (let index = 0; index < serialized.length; index += 1) { first = Math.imul(first ^ serialized.charCodeAt(index), 16777619); second = Math.imul(second, 33) ^ serialized.charCodeAt(index); }
  return `${serialized.length}:${first >>> 0}:${second >>> 0}`;
}
function storageKey(novelId: string, mapId: string): string { return `novelos:world-map:${encodeURIComponent(novelId)}:${encodeURIComponent(mapId || "new")}`; }
function readRecovery(novelId: string, mapId: string): Recovery | null {
  const raw = window.localStorage.getItem(storageKey(novelId, mapId));
  if (!raw) return null;
  const value: unknown = JSON.parse(raw);
  if (!isRecord(value) || value.version !== 1 || value.mapId !== mapId || !isRecord(value.draft)) throw new Error("本机地图草稿格式无效。");
  const draft = { name: textValue(value.draft.name, 80), document: readDocument(value.draft.document) };
  let drawing: Drawing | null = null;
  if (value.drawing !== null && value.drawing !== undefined) {
    const item = value.drawing;
    if (!isRecord(item) || item.kind !== "polygon" && item.kind !== "path" || !Array.isArray(item.points) || item.points.length > POINT_LIMIT || !draft.document.layers.some((layer) => layer.id === item.layerId)) throw new Error("本机未完成绘制数据无效。");
    drawing = { kind: item.kind, layerId: identifier(item.layerId), points: item.points.map((point) => { if (!isRecord(point)) throw new Error("本机绘制坐标无效。"); return { x: numberValue(point.x), y: numberValue(point.y) }; }) };
  }
  const revision = value.revision === null ? null : numberValue(value.revision, 1, Number.MAX_SAFE_INTEGER);
  if (revision !== null && !Number.isInteger(revision)) throw new Error("本机草稿版本无效。");
  return { version: 1, mapId, revision, baseline: textValue(value.baseline, 20000000), draft, drawing, updatedAt: textValue(value.updatedAt, 100) };
}
function emptyDraft(): Draft { return { name: "未命名地图", document: { width: 1600, height: 1000, layers: [{ id: crypto.randomUUID(), name: "地理", kind: "geography", visible: true, locked: false }], objects: [], background: null } }; }
function newObject(kind: MapObject["kind"], layerId: string, point: Point, color: string): MapObject {
  return { id: crypto.randomUUID(), layer_id: layerId, kind, name: `新${OBJECT_KINDS[kind]}`, points: [], path_data: "", x: point.x, y: point.y, fill: kind === "path" ? "none" : color, stroke: color, stroke_width: kind === "label" ? 0 : 2, text: kind === "label" ? "新文字" : "", bindings: [], notes: "" };
}
function currentColor(element: Element | null): string {
  if (!element) return "#606060";
  const style = getComputedStyle(element);
  const probe = document.createElement("canvas").getContext("2d");
  if (!probe) return "#606060";
  probe.fillStyle = style.getPropertyValue("--control-color").trim() || style.color;
  const color = probe.fillStyle;
  return /^#[0-9a-f]{6}$/i.test(color) ? color.toUpperCase() : "#606060";
}
function escapeXml(value: string): string { return value.replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\uFFFE\uFFFF]/g, "").replace(/[&<>"']/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&apos;" })[character]!); }
function svgObject(object: MapObject): string {
  const attributes = `fill="${escapeXml(object.fill)}" stroke="${escapeXml(object.stroke)}" stroke-width="${object.stroke_width}" transform="translate(${object.x} ${object.y})"`;
  const title = `<title>${escapeXml(object.name)}</title>`;
  if (object.kind === "polygon") return `<polygon points="${object.points.map((point) => `${point.x},${point.y}`).join(" ")}" ${attributes}>${title}</polygon>`;
  if (object.kind === "path") return `<path d="${escapeXml(object.path_data || object.points.map((point, index) => `${index ? "L" : "M"}${point.x} ${point.y}`).join(" "))}" ${attributes}>${title}</path>`;
  if (object.kind === "marker") return `<circle cx="0" cy="0" r="7" ${attributes}>${title}</circle>`;
  return `<text x="0" y="0" font-size="20" xml:space="preserve" ${attributes}>${escapeXml(object.text)}</text>`;
}
function exportSvg(draft: Draft, layered: boolean): string {
  const document = readDocument(draft.document);
  const background = document.background;
  const image = background ? `<image href="${escapeXml(background.data_url)}" x="${background.x}" y="${background.y}" width="${background.width}" height="${background.height}" opacity="${background.opacity}" preserveAspectRatio="none"/>` : "";
  const shapes = document.layers.filter((layer) => layered || layer.visible).map((layer, index) => {
    const objects = document.objects.filter((object) => object.layer_id === layer.id).map(svgObject).join("\n");
    return layered ? `<g id="layer-${index + 1}" data-name="${escapeXml(layer.name)}" data-kind="${layer.kind}"${layer.visible ? "" : ' visibility="hidden"'}>${objects}</g>` : objects;
  }).join("\n");
  return `<?xml version="1.0" encoding="UTF-8"?>\n<svg xmlns="http://www.w3.org/2000/svg" width="${document.width}" height="${document.height}" viewBox="0 0 ${document.width} ${document.height}"><title>${escapeXml(draft.name)}</title>${image}${shapes}</svg>`;
}
function download(content: string, mime: string, name: string) {
  const url = URL.createObjectURL(new Blob([content], { type: mime }));
  const anchor = document.createElement("a");
  anchor.href = url; anchor.download = name.replace(/[\\/:*?"<>|\u0000-\u001f]/g, "_").slice(0, 160);
  document.body.append(anchor); anchor.click(); anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function CompactSelect({ label, value, options, onChange, disabled = false }: { label: string; value: string; options: SelectOption[]; onChange: (value: string) => void; disabled?: boolean }) {
  return <GlassSelect label={label} value={value || null} placeholder="请选择" options={options} onValueChange={(next) => onChange(next ?? "")} disabled={disabled} density="compact" className="novel-glass-select wm-select" />;
}
function CompactList({ label, value, options, onChange }: { label: string; value: string | null; options: GlassTabOption<string>[]; onChange: (value: string) => void }) {
  return <GlassTabs<string> aria-label={label} orientation="vertical" size="sm" value={value} options={options} onValueChange={onChange} className="wm-list workbench-glass-tabs" highlightClassName="workbench-glass-highlight" />;
}
function NumberField({ label, value, onChange, min = -10000000, max = 10000000, step = 1 }: { label: string; value: number; onChange: (value: number) => void; min?: number; max?: number; step?: number }) {
  const [input, setInput] = useState(String(value));
  useEffect(() => { setInput(String(value)); }, [value]);
  return <label className="wm-field"><span>{label}</span><input type="number" value={input} min={min} max={max} step={step} onChange={(event) => setInput(event.currentTarget.value)} onBlur={() => { const next = Number(input); if (input.trim() && Number.isFinite(next) && next >= min && next <= max) onChange(next); setInput(String(value)); }} onKeyDown={(event) => { if (event.key === "Enter") event.currentTarget.blur(); }} /></label>;
}
function MapShape({ object, selection = false }: { object: MapObject; selection?: boolean }) {
  const common = { fill: selection ? "none" : object.fill, stroke: selection ? "var(--control-color)" : object.stroke, strokeWidth: selection ? 2 : object.stroke_width, className: selection ? "wm-selection" : undefined };
  if (object.kind === "polygon") return <polygon points={object.points.map((point) => `${point.x},${point.y}`).join(" ")} {...common} />;
  if (object.kind === "path") return <path d={object.path_data || object.points.map((point, index) => `${index ? "L" : "M"}${point.x} ${point.y}`).join(" ")} {...common} />;
  if (object.kind === "marker") return <circle r={selection ? 11 : 7} {...common} />;
  return <text fontSize={20} xmlSpace="preserve" {...common}>{object.text}</text>;
}
function ObjectInspector({ object, layers, width, height, detail, disabled, onChange, onDelete }: { object: MapObject; layers: MapLayer[]; width: number; height: number; detail: NovelDetail | null; disabled: boolean; onChange: (patch: Partial<MapObject>, group?: string) => void; onDelete: () => void }) {
  const [bindingType, setBindingType] = useState<MapBinding["target_type"]>("entity");
  const [targetId, setTargetId] = useState("");
  const [relation, setRelation] = useState("");
  const [evidence, setEvidence] = useState("");
  const [bindingIndex, setBindingIndex] = useState(0);
  const targets = bindingType === "entity" ? (detail?.entities ?? []).map((entity) => ({ value: entity.id, label: `${entity.name} · ${entity.kind}` })) : (detail?.chapters ?? []).map((chapter) => ({ value: chapter.id, label: chapter.title }));
  const bindingName = (binding: MapBinding) => binding.target_type === "entity" ? detail?.entities.find((entity) => entity.id === binding.target_id)?.name : detail?.chapters.find((chapter) => chapter.id === binding.target_id)?.title;
  const selectedBinding = object.bindings[bindingIndex];
  const bounds = positionBounds(object, width, height);
  function updateBinding(patch: Partial<MapBinding>) { onChange({ bindings: object.bindings.map((binding, index) => index === bindingIndex ? { ...binding, ...patch } : binding) }, `binding-${bindingIndex}`); }
  return <fieldset className="wm-fields" disabled={disabled}>
    <div className="wm-section-heading"><strong>{OBJECT_KINDS[object.kind]}详情</strong><button type="button" className="wm-icon-button" aria-label="删除选中对象" onClick={onDelete}><Trash2 size={14} /></button></div>
    <label className="wm-field"><span>对象名称</span><input maxLength={120} value={object.name} onChange={(event) => onChange({ name: event.target.value }, "name")} /></label>
    <CompactSelect label="所在图层" value={object.layer_id} disabled={disabled} options={layers.map((layer) => ({ value: layer.id, label: layer.name, disabled: layer.locked || !layer.visible }))} onChange={(value) => onChange({ layer_id: value })} />
    <div className="wm-field-grid"><NumberField label={object.kind === "path" || object.kind === "polygon" ? "横向位移 X" : "横向位置 X"} value={object.x} min={bounds.minX} max={bounds.maxX} onChange={(value) => onChange({ x: value }, "x")} /><NumberField label={object.kind === "path" || object.kind === "polygon" ? "纵向位移 Y" : "纵向位置 Y"} value={object.y} min={bounds.minY} max={bounds.maxY} onChange={(value) => onChange({ y: value }, "y")} /></div>
    <div className="wm-field-grid">{(["fill", "stroke"] as const).map((key) => <div className="wm-field" key={key}><span>{key === "fill" ? "填充" : "描边"}</span><span className="wm-paint"><input type="color" aria-label={key === "fill" ? "填充颜色" : "描边颜色"} value={object[key] === "none" ? "#606060" : object[key]} onChange={(event) => onChange({ [key]: event.target.value.toUpperCase() }, key)} /><label><input type="checkbox" checked={object[key] === "none"} onChange={(event) => onChange({ [key]: event.target.checked ? "none" : "#606060" })} />无</label></span><small>{object[key]}</small></div>)}</div>
    <NumberField label="描边宽度" value={object.stroke_width} min={0} max={100} step={0.5} onChange={(value) => onChange({ stroke_width: value }, "stroke_width")} />
    {object.kind === "label" && <label className="wm-field"><span>文字内容</span><textarea rows={2} maxLength={2000} value={object.text} onChange={(event) => onChange({ text: event.target.value }, "text")} /></label>}
    <label className="wm-field"><span>作者备注</span><textarea rows={3} maxLength={6000} value={object.notes} onChange={(event) => onChange({ notes: event.target.value }, "notes")} placeholder="区域规则、地点描述或剧情线索" /></label>
    <div className="wm-section-heading"><strong>关联设定与章节</strong><small>{object.bindings.length} / 100</small></div>
    {object.bindings.length ? <CompactList label="对象关联列表" value={selectedBinding ? String(bindingIndex) : null} onChange={(value) => setBindingIndex(Number(value))} options={object.bindings.map((binding, index) => ({ value: String(index), label: <span className="wm-option-copy"><strong>{bindingName(binding) ?? "目标已不存在或尚未加载"}</strong><small>{binding.target_type === "entity" ? "设定" : "章节"} · {binding.relation || "未填写关系"}</small></span> }))} /> : <p className="wm-hint">尚未绑定。可关联当前作品的世界观、人物或章节。</p>}
    {selectedBinding && <div className="wm-binding-editor"><label className="wm-field"><span>关联关系</span><input maxLength={80} value={selectedBinding.relation} onChange={(event) => updateBinding({ relation: event.target.value })} /></label><label className="wm-field"><span>关联依据</span><textarea rows={2} maxLength={1000} value={selectedBinding.evidence} onChange={(event) => updateBinding({ evidence: event.target.value })} /></label><button type="button" className="wm-button" onClick={() => { onChange({ bindings: object.bindings.filter((_, index) => index !== bindingIndex) }); setBindingIndex(0); }}><X size={12} />解除关联</button></div>}
    <CompactSelect label="新增关联类型" value={bindingType} options={[{ value: "entity", label: "作品设定 / 人物" }, { value: "chapter", label: "作品章节" }]} disabled={disabled || !detail} onChange={(value) => { setBindingType(value as MapBinding["target_type"]); setTargetId(""); }} />
    <CompactSelect label="关联目标" value={targetId} options={targets} disabled={disabled || !targets.length} onChange={setTargetId} />
    {!targets.length && <p className="wm-hint">{detail ? bindingType === "entity" ? "当前作品还没有实体设定。" : "当前作品还没有章节。" : "作品资料加载后可添加关联。"}</p>}
    <label className="wm-field"><span>新关联关系</span><input maxLength={80} value={relation} onChange={(event) => setRelation(event.target.value)} placeholder="例如：位于、出现于、由其控制" /></label>
    <label className="wm-field"><span>新关联依据</span><textarea rows={2} maxLength={1000} value={evidence} onChange={(event) => setEvidence(event.target.value)} /></label>
    <CreateButton size="sm" disabled={disabled || !targets.some((target) => target.value === targetId) || object.bindings.length >= 100 || object.bindings.some((binding) => binding.target_type === bindingType && binding.target_id === targetId && binding.relation === relation)} onClick={() => { onChange({ bindings: [...object.bindings, { target_type: bindingType, target_id: targetId, relation, evidence }] }); setBindingIndex(object.bindings.length); setTargetId(""); setRelation(""); setEvidence(""); }}>添加关联</CreateButton>
  </fieldset>;
}

export function WorldMapPage({ novelId, novelTitle, onNotify }: { novelId: string; novelTitle: string; onNotify: (s: string) => void }) {
  return <WorldMapEditor key={novelId} novelId={novelId} novelTitle={novelTitle} onNotify={onNotify} />;
}

function WorldMapEditor({ novelId, novelTitle, onNotify }: Props) {
  const [maps, setMaps] = useState<MapSummary[]>([]);
  const [detail, setDetail] = useState<NovelDetail | null>(null);
  const [detailError, setDetailError] = useState("");
  const [loadError, setLoadError] = useState("");
  const [retry, setRetry] = useState(0);
  const [busy, setBusy] = useState<Busy>(novelId ? "load" : null);
  const [showHistory, setShowHistory] = useState(false);
  const [record, setRecord] = useState<MapRecord | null>(null);
  const [mapId, setMapId] = useState("");
  const [baseRevision, setBaseRevision] = useState<number | null>(null);
  const [baseline, setBaseline] = useState("");
  const [history, setHistory] = useState<History>({ past: [], present: null, future: [] });
  const [drawing, setDrawing] = useState<Drawing | null>(null);
  const [tool, setTool] = useState<Tool>("select");
  const [selectedLayerId, setSelectedLayerId] = useState("");
  const [selectedObjectId, setSelectedObjectId] = useState("");
  const [query, setQuery] = useState("");
  const [view, setView] = useState<View>({ x: 0, y: 0, width: 1600, height: 1000 });
  const [preview, setPreview] = useState<{ objectId: string; x: number; y: number } | null>(null);
  const [conflict, setConflict] = useState("");
  const [storageError, setStorageError] = useState("");
  const rootRef = useRef<HTMLElement>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const imageInputRef = useRef<HTMLInputElement>(null);
  const svgInputRef = useRef<HTMLInputElement>(null);
  const historyRef = useRef(history);
  const drawingRef = useRef(drawing);
  const viewRef = useRef(view);
  const gestureRef = useRef<Gesture | null>(null);
  const previewRef = useRef(preview);
  const groupRef = useRef<{ key: string; time: number } | null>(null);
  const operationRef = useRef<Busy>(novelId ? "load" : null);
  const operationSequenceRef = useRef(0);
  const notifyRef = useRef(onNotify);
  const aliveRef = useRef(true);
  const storageWarningRef = useRef(false);
  const backupRef = useRef<{ key: string; value: Recovery | null } | null>(null);
  const leaveRef = useRef(false);
  const spaceRef = useRef(false);
  const wheelRef = useRef<(event: WheelEvent) => void>(() => undefined);
  const gridId = `wm-grid-${useId().replace(/:/g, "")}`;
  notifyRef.current = onNotify;
  const draft = history.present;
  const hasMapDraft = draft !== null;
  const document = draft?.document;
  const stamp = useMemo(() => draft ? fingerprint(draft) : "", [draft]);
  const dirty = Boolean(draft && (!mapId || stamp !== baseline));
  const unsaved = dirty || Boolean(drawing?.points.length) || Boolean(preview);
  leaveRef.current = unsaved;
  const selectedLayer = document?.layers.find((layer) => layer.id === selectedLayerId);
  const selectedObject = document?.objects.find((object) => object.id === selectedObjectId);
  const objectLayer = document?.layers.find((layer) => layer.id === selectedObject?.layer_id);
  const editableLayer = Boolean(selectedLayer && selectedLayer.visible && !selectedLayer.locked);
  const filteredObjects = document?.objects.filter((object) => object.layer_id === selectedLayerId && `${object.name} ${object.notes}`.toLocaleLowerCase().includes(query.toLocaleLowerCase())) ?? [];
  const locked = Boolean(busy || !objectLayer?.visible || objectLayer.locked);
  backupRef.current = draft ? { key: storageKey(novelId, mapId), value: dirty || drawing ? { version: 1, mapId, revision: baseRevision, baseline, draft, drawing, updatedAt: new Date().toISOString() } : null } : null;

  function report(error: unknown, fallback: string) { notifyRef.current(error instanceof Error ? error.message : fallback); }
  function markBusy(value: Busy) { operationRef.current = value; setBusy(value); return ++operationSequenceRef.current; }
  function currentOperation(operation: number) { return aliveRef.current && operationSequenceRef.current === operation; }
  function replaceHistory(next: History) { historyRef.current = next; setHistory(next); }
  function changeDrawing(next: Drawing | null) { drawingRef.current = next; setDrawing(next); }
  function changeView(next: View) { viewRef.current = next; setView(next); }
  function storageFailure() {
    if (storageWarningRef.current) return;
    storageWarningRef.current = true;
    setStorageError("本机暂存不可用或空间已满，请保存到作品或下载草稿后再离开。");
  }
  function clearBackup(id: string) { try { window.localStorage.removeItem(storageKey(novelId, id)); } catch { storageFailure(); } }
  const flushBackup = useCallback(() => {
    const backup = backupRef.current;
    if (!backup) return;
    try { if (backup.value) window.localStorage.setItem(backup.key, JSON.stringify(backup.value)); else window.localStorage.removeItem(backup.key); } catch { storageFailure(); }
  }, []);
  const recoveryFor = useCallback((id: string): Recovery | null => {
    try { return readRecovery(novelId, id); } catch (error) { report(error, "无法读取本机地图草稿。"); return null; }
  }, [novelId]);
  const fit = useCallback((documentToFit = historyRef.current.present?.document) => {
    if (documentToFit) changeView({ x: -documentToFit.width * 0.04, y: -documentToFit.height * 0.04, width: documentToFit.width * 1.08, height: documentToFit.height * 1.08 });
  }, []);
  const install = useCallback((nextRecord: MapRecord | null, recovery: Recovery | null, freshDraft?: Draft) => {
    const next = recovery?.draft ?? (nextRecord ? { name: nextRecord.name, document: nextRecord.document } : freshDraft ?? null);
    setRecord(nextRecord); setMapId(recovery?.mapId ?? nextRecord?.id ?? ""); setBaseRevision(recovery?.revision ?? nextRecord?.revision ?? null);
    setBaseline(recovery?.baseline ?? (nextRecord ? fingerprint({ name: nextRecord.name, document: nextRecord.document }) : ""));
    replaceHistory({ past: [], present: next, future: [] }); changeDrawing(recovery?.drawing ?? null);
    setTool(recovery?.drawing?.kind ?? "select"); setSelectedLayerId(recovery?.drawing?.layerId ?? next?.document.layers[0]?.id ?? "");
    setSelectedObjectId(""); setQuery(""); setPreview(null); previewRef.current = null; gestureRef.current = null; groupRef.current = null;
    setConflict(recovery && nextRecord && recovery.revision !== nextRecord.revision ? `本机草稿基于版本 ${recovery.revision}，服务器已是版本 ${nextRecord.revision}。草稿已保留，请另存副本或重新载入。` : "");
    if (next) fit(next.document);
    try { window.localStorage.setItem(`novelos:world-map:${encodeURIComponent(novelId)}:last`, nextRecord?.id ?? ""); } catch { storageFailure(); }
    if (recovery) notifyRef.current("已恢复本机未保存地图草稿，完成后请手动保存。");
  }, [fit, novelId]);
  function canReplaceDraft(): boolean {
    if (operationRef.current || gestureRef.current) return false;
    return !leaveRef.current || window.confirm("当前地图有未保存修改或未完成绘制。是否放弃这些修改并继续？");
  }
  function editDraft(update: (current: Draft) => Draft, group?: string) {
    if (operationRef.current || gestureRef.current) return;
    const current = historyRef.current;
    if (!current.present) return;
    const next = update(current.present);
    if (next === current.present) return;
    const now = Date.now();
    const merge = Boolean(group && groupRef.current?.key === group && now - groupRef.current.time < 800);
    replaceHistory({ past: merge ? current.past : [...current.past, current.present].slice(-HISTORY_LIMIT), present: next, future: [] });
    groupRef.current = group ? { key: group, time: now } : null;
  }
  function editDocument(update: (current: MapDocument) => MapDocument, group?: string) { editDraft((current) => ({ ...current, document: update(current.document) }), group); }
  function undo() {
    if (operationRef.current || gestureRef.current) return;
    if (drawingRef.current) { const current = drawingRef.current; changeDrawing(current.points.length > 1 ? { ...current, points: current.points.slice(0, -1) } : null); return; }
    const current = historyRef.current, previous = current.past.at(-1);
    if (!current.present || !previous) return;
    replaceHistory({ past: current.past.slice(0, -1), present: previous, future: [current.present, ...current.future].slice(0, HISTORY_LIMIT) }); groupRef.current = null;
  }
  function redo() {
    if (operationRef.current || gestureRef.current || drawingRef.current) return;
    const current = historyRef.current, next = current.future[0];
    if (!current.present || !next) return;
    replaceHistory({ past: [...current.past, current.present].slice(-HISTORY_LIMIT), present: next, future: current.future.slice(1) }); groupRef.current = null;
  }
  const loadDetail = useCallback(async (signal?: AbortSignal) => {
    try {
      const result = await api<NovelDetail>(`/novels/${encodeURIComponent(novelId)}`, { signal });
      if (!aliveRef.current || signal?.aborted) return;
      if (result.id !== novelId || !Array.isArray(result.entities) || !Array.isArray(result.chapters)) throw new Error("作品资料格式无效。");
      setDetail({ ...result, entities: result.entities.filter((entity) => entity.novel_id === novelId), chapters: result.chapters.filter((chapter) => chapter.novel_id === novelId) }); setDetailError("");
    } catch (error) { if (aliveRef.current && !signal?.aborted) setDetailError(error instanceof Error ? error.message : "作品关联资料加载失败。"); }
  }, [novelId]);
  useEffect(() => {
    aliveRef.current = true;
    return () => { aliveRef.current = false; };
  }, []);
  useEffect(() => {
    if (!novelId) return;
    const controller = new AbortController();
    const { signal } = controller;
    const operation = markBusy("load"); setLoadError("");
    void loadDetail(signal);
    void api<unknown>(`/novels/${encodeURIComponent(novelId)}/maps`, { signal }).then(async (result) => {
      if (signal.aborted || !currentOperation(operation)) return;
      const summaries = readSummaries(result, novelId); setMaps(summaries);
      const recoveredNew = recoveryFor("");
      if (recoveredNew) { install(null, recoveredNew); return; }
      let last = "";
      try { last = window.localStorage.getItem(`novelos:world-map:${encodeURIComponent(novelId)}:last`) ?? ""; } catch { storageFailure(); }
      const first = summaries.find((item) => item.id === last) ?? summaries[0];
      if (first) {
        const loaded = readRecord(await api<unknown>(`/maps/${encodeURIComponent(first.id)}`, { signal }), novelId);
        if (signal.aborted || !currentOperation(operation)) return;
        if (loaded.id !== first.id) throw new Error("地图响应与请求不一致。");
        install(loaded, recoveryFor(first.id));
      }
    }).catch((error: unknown) => {
      if (signal.aborted || !currentOperation(operation)) return;
      setLoadError(error instanceof Error ? error.message : "地图加载失败。");
      const cached = recoveryFor("");
      if (cached) install(null, cached);
    }).finally(() => {
      if (!signal.aborted && currentOperation(operation)) markBusy(null);
    });
    return () => controller.abort();
  }, [novelId, retry, install, loadDetail, recoveryFor]);
  useEffect(() => { flushBackup(); }, [stamp, drawing, mapId, baseRevision, baseline, flushBackup]);
  useEffect(() => {
    function beforeUnload(event: BeforeUnloadEvent) { flushBackup(); if (leaveRef.current) { event.preventDefault(); event.returnValue = ""; } }
    function leaveLink(event: MouseEvent) {
      if (!leaveRef.current || event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      const target = event.target instanceof Element ? event.target.closest("a[href]") : null;
      if (!(target instanceof HTMLAnchorElement) || target.download || target.target === "_blank" || target.origin !== window.location.origin || target.href === window.location.href || target.getAttribute("href")?.startsWith("#")) return;
      flushBackup();
      if (!window.confirm("地图尚未保存到作品。本机已尝试暂存草稿，仍要离开吗？")) { event.preventDefault(); event.stopImmediatePropagation(); }
    }
    function pageHide() { flushBackup(); }
    function resetSpace() { spaceRef.current = false; }
    window.addEventListener("beforeunload", beforeUnload); window.addEventListener("pagehide", pageHide); window.addEventListener("keyup", resetSpace); window.addEventListener("blur", resetSpace);
    window.document.addEventListener("click", leaveLink, true);
    return () => { flushBackup(); window.removeEventListener("beforeunload", beforeUnload); window.removeEventListener("pagehide", pageHide); window.removeEventListener("keyup", resetSpace); window.removeEventListener("blur", resetSpace); window.document.removeEventListener("click", leaveLink, true); };
  }, [flushBackup]);
  useEffect(() => {
    const svg = svgRef.current; if (!svg) return;
    const handleWheel = (event: WheelEvent) => wheelRef.current(event);
    svg.addEventListener("wheel", handleWheel, { passive: false });
    return () => svg.removeEventListener("wheel", handleWheel);
  }, [hasMapDraft]);
  useEffect(() => {
    if (document && !document.layers.some((layer) => layer.id === selectedLayerId)) setSelectedLayerId(document.layers[0]?.id ?? "");
    if (document && !document.objects.some((object) => object.id === selectedObjectId)) setSelectedObjectId("");
  }, [document, selectedLayerId, selectedObjectId]);

  async function openMap(id: string, force = false) {
    if (operationRef.current || gestureRef.current) return;
    if (!force && (id === mapId || !canReplaceDraft())) return;
    const previousId = mapId;
    const operation = markBusy("load"); setLoadError("");
    try {
      const loaded = readRecord(await api<unknown>(`/maps/${encodeURIComponent(id)}`), novelId);
      if (!currentOperation(operation)) return;
      if (loaded.id !== id) throw new Error("地图响应与请求不一致。");
      if (previousId !== id) clearBackup(previousId);
      const recovered = force ? null : recoveryFor(id);
      if (force) clearBackup(id);
      install(loaded, recovered);
      setMaps((items) => items.map((item) => item.id === loaded.id ? summaryFromRecord(loaded) : item));
    } catch (error) { if (currentOperation(operation)) { setLoadError(error instanceof Error ? error.message : "地图读取失败，当前草稿已保留。"); report(error, "地图读取失败，当前草稿已保留。"); } }
    finally { if (currentOperation(operation)) markBusy(null); }
  }
  function createMap() { if (!novelId || !canReplaceDraft()) return; clearBackup(mapId); install(null, null, emptyDraft()); }
  async function checkConflict(id: string, revision: number | null, operation: number) {
    try {
      const latest = readRecord(await api<unknown>(`/maps/${encodeURIComponent(id)}`), novelId);
      if (currentOperation(operation) && latest.id === id && latest.revision !== revision) { setConflict(`保存基于版本 ${revision}，服务器已是版本 ${latest.revision}。当前草稿未被覆盖，可下载草稿、另存副本或重新载入。`); return true; }
    } catch { }
    return false;
  }
  async function saveMap(copy = false) {
    if (operationRef.current || gestureRef.current || !historyRef.current.present) return;
    if (drawingRef.current) { notifyRef.current("请先完成或取消当前绘制，再保存地图。"); return; }
    const current = historyRef.current.present, previousId = mapId;
    const name = current.name.trim();
    if (!validMapName(name)) { notifyRef.current("地图标题须为 1–80 个可见字符。"); return; }
    let snapshot: Draft;
    try { snapshot = { name: copy ? `${name.slice(0, 76)}（副本）` : name, document: readDocument(current.document) }; } catch (error) { report(error, "地图数据无效。"); return; }
    if (mapId && baseRevision === null) { notifyRef.current("地图缺少基础版本，请另存副本。"); if (!copy) return; }
    const operation = markBusy("save");
    try {
      const saved = readRecord(await api<unknown>(mapId && !copy ? `/maps/${encodeURIComponent(mapId)}` : `/novels/${encodeURIComponent(novelId)}/maps`, { method: mapId && !copy ? "PUT" : "POST", body: JSON.stringify(mapId && !copy ? { ...snapshot, revision: baseRevision } : snapshot) }), novelId);
      if (!currentOperation(operation)) return;
      if (mapId && !copy && saved.id !== mapId) throw new Error("保存响应与当前地图不一致。");
      clearBackup(previousId); setMapId(saved.id); setRecord(saved); setBaseRevision(saved.revision); setConflict("");
      const savedDraft = { name: saved.name, document: saved.document };
      replaceHistory({ past: historyRef.current.past, present: savedDraft, future: [] }); setBaseline(fingerprint(savedDraft));
      setMaps((items) => items.some((item) => item.id === saved.id) ? items.map((item) => item.id === saved.id ? summaryFromRecord(saved) : item) : [...items, summaryFromRecord(saved)]);
      try { window.localStorage.setItem(`novelos:world-map:${encodeURIComponent(novelId)}:last`, saved.id); } catch { storageFailure(); }
      notifyRef.current(copy ? "地图已另存为副本。" : `地图已保存 · 版本 ${saved.revision}`);
    } catch (error) {
      if (currentOperation(operation)) { const hasConflict = mapId && !copy ? await checkConflict(mapId, baseRevision, operation) : false; if (!currentOperation(operation)) return; report(error, "保存失败，当前草稿已保留。"); if (!hasConflict) setLoadError("保存失败，草稿已保留；可重试或下载草稿。"); }
    } finally { if (currentOperation(operation)) markBusy(null); }
  }
  async function restoreVersion(version: MapHistoryVersion) {
    if (operationRef.current || gestureRef.current || !record || record.id !== mapId || version.map_id !== mapId || version.novel_id !== novelId) return;
    const hasDraft = leaveRef.current || Boolean(drawingRef.current) || Boolean(previewRef.current);
    const warning = hasDraft ? "当前有未保存修改或未完成绘制，恢复会丢弃这些草稿。如需留存，请取消并先保存、另存副本或下载草稿。\n\n" : "";
    if (!window.confirm(`${warning}确定将「${record.name}」恢复到 r${version.revision}「${version.name}」？\n服务器当前 r${record.revision} 将保留为“恢复前”快照，恢复后生成新的版本。`)) return;
    const operation = markBusy("restore");
    try {
      const restored = readRecord(await restoreMapHistoryVersion(mapId, version.id, record.revision), novelId);
      if (!currentOperation(operation)) return;
      if (restored.id !== mapId || restored.revision <= record.revision) throw new Error("恢复响应与当前地图不一致，请重新载入以核实服务器状态。");
      clearBackup(mapId); install(restored, null); setLoadError("");
      setMaps((items) => items.some((item) => item.id === restored.id) ? items.map((item) => item.id === restored.id ? summaryFromRecord(restored) : item) : [...items, summaryFromRecord(restored)]);
      try {
        const refreshed = readSummaries(await api<unknown>(`/novels/${encodeURIComponent(novelId)}/maps`), novelId);
        if (!currentOperation(operation)) return;
        setMaps(refreshed.map((item) => item.id === restored.id && item.revision < restored.revision ? summaryFromRecord(restored) : item));
      } catch { if (currentOperation(operation)) setLoadError("地图已恢复，但作品地图列表刷新失败；当前地图已更新，可稍后重新载入列表。"); }
      if (currentOperation(operation)) notifyRef.current(`已恢复 r${version.revision} 的地图内容 · 当前版本 r${restored.revision}`);
    } catch (error) {
      if (!currentOperation(operation)) return;
      if (error instanceof MapHistoryRequestError && error.status === 409) {
        setConflict("恢复时服务器地图版本已变化。当前草稿已保留，请下载草稿、另存副本或重新载入后再恢复。");
        throw new Error("恢复冲突（409）：服务器地图已更新，当前草稿已保留。请重新载入后再试。");
      }
      if (error instanceof MapHistoryRequestError && error.status === 422) throw new Error(`无法恢复（422）：快照中的实体或章节关联已不存在。当前草稿已保留。${error.message}`);
      throw error;
    } finally { if (currentOperation(operation)) markBusy(null); }
  }
  async function deleteMap() {
    if (operationRef.current || !mapId || !record || !window.confirm(`确定删除地图「${draft?.name || record.name}」？${leaveRef.current ? "当前未保存修改也将被丢弃。" : "此操作不可撤销。"}`)) return;
    const operation = markBusy("delete");
    try {
      await api<void>(`/maps/${encodeURIComponent(mapId)}?revision=${baseRevision ?? record.revision}`, { method: "DELETE" });
      if (!currentOperation(operation)) return;
      clearBackup(mapId); setMaps((items) => items.filter((item) => item.id !== mapId)); install(null, null); notifyRef.current("地图已删除。");
    } catch (error) { if (currentOperation(operation)) { await checkConflict(mapId, baseRevision, operation); if (currentOperation(operation)) report(error, "删除失败，草稿已保留。"); } }
    finally { if (currentOperation(operation)) markBusy(null); }
  }
  function updateObject(patch: Partial<MapObject>, group?: string) {
    if (!selectedObject || locked) return;
    if (patch.layer_id && !document?.layers.some((layer) => layer.id === patch.layer_id && layer.visible && !layer.locked)) return;
    editDocument((current) => ({ ...current, objects: current.objects.map((object) => object.id === selectedObjectId ? { ...object, ...patch, id: object.id } : object) }), group ? `${selectedObjectId}:${group}` : undefined);
  }
  function deleteObject() {
    if (!selectedObject || locked) return;
    editDocument((current) => ({ ...current, objects: current.objects.filter((object) => object.id !== selectedObjectId) })); setSelectedObjectId("");
  }
  function updateLayer(patch: Partial<MapLayer>) {
    if (!selectedLayer || drawingRef.current) return;
    editDocument((current) => ({ ...current, layers: current.layers.map((layer) => layer.id === selectedLayerId ? { ...layer, ...patch, id: layer.id } : layer) }), patch.name !== undefined ? `layer:${selectedLayerId}:name` : undefined);
  }
  function addLayer() {
    if (!document || operationRef.current || drawingRef.current || document.layers.length >= 100) return;
    const layer: MapLayer = { id: crypto.randomUUID(), name: `图层 ${document.layers.length + 1}`, kind: "custom", visible: true, locked: false };
    editDocument((current) => ({ ...current, layers: [...current.layers, layer] })); setSelectedLayerId(layer.id); setSelectedObjectId("");
  }
  function chooseLayer(id: string) {
    if (drawingRef.current && drawingRef.current.layerId !== id) { notifyRef.current("请先完成或取消当前图层的绘制。"); return; }
    setSelectedLayerId(id); setSelectedObjectId("");
  }
  function chooseTool(next: Tool) {
    if (drawingRef.current && next !== drawingRef.current.kind) { notifyRef.current("请先完成或取消当前绘制。"); return; }
    setTool(next);
  }
  function selectObject(id: string) {
    const object = document?.objects.find((item) => item.id === id);
    if (!object || drawingRef.current) return;
    setSelectedObjectId(id); setSelectedLayerId(object.layer_id);
  }
  function downloadDraft() { if (draft) download(JSON.stringify({ name: draft.name, document: draft.document, revision: baseRevision, drawing }, null, 2), "application/json;charset=utf-8", `${draft.name || "地图草稿"}.json`); }
  function pointFromPointer(event: ReactPointerEvent<SVGSVGElement>): Point | null {
    const svg = svgRef.current, map = historyRef.current.present?.document;
    if (!svg || !map) return null;
    const matrix = svg.getScreenCTM();
    if (!matrix) return null;
    const point = svg.createSVGPoint(); point.x = event.clientX; point.y = event.clientY;
    const local = point.matrixTransform(matrix.inverse());
    if (!Number.isFinite(local.x) || !Number.isFinite(local.y) || local.x < 0 || local.y < 0 || local.x > map.width || local.y > map.height) return null;
    return { x: local.x, y: local.y };
  }
  function zoomAt(factor: number, anchor?: Point) {
    const current = viewRef.current;
    const center = anchor ?? { x: current.x + current.width / 2, y: current.y + current.height / 2 };
    const width = Math.min(100000, Math.max(100, current.width * factor));
    const height = current.height * (width / current.width);
    const ratio = width / current.width;
    changeView({ x: center.x - (center.x - current.x) * ratio, y: center.y - (center.y - current.y) * ratio, width, height });
  }
  wheelRef.current = (event) => {
    const svg = svgRef.current; if (!svg || !historyRef.current.present || busy) return;
    event.preventDefault();
    if (spaceRef.current || event.button === 1) {
      const current = viewRef.current, units = current.width / Math.max(1, svg.clientWidth);
      changeView({ ...current, x: current.x + event.deltaX * units, y: current.y + event.deltaY * units });
    } else {
      const matrix = svg.getScreenCTM();
      if (!matrix) return;
      const point = svg.createSVGPoint(); point.x = event.clientX; point.y = event.clientY;
      const anchor = point.matrixTransform(matrix.inverse());
      zoomAt(event.deltaY < 0 ? 0.86 : 1.16, { x: anchor.x, y: anchor.y });
    }
  };
  function startPointer(event: ReactPointerEvent<SVGSVGElement>) {
    if (!draft || operationRef.current || gestureRef.current) return;
    if (tool === "pan" || spaceRef.current || event.button === 1) {
      if (event.button !== 0 && event.button !== 1) return;
      const matrix = svgRef.current?.getScreenCTM(); if (!matrix) return;
      event.preventDefault(); event.currentTarget.focus(); event.currentTarget.setPointerCapture(event.pointerId);
      gestureRef.current = { kind: "pan", pointerId: event.pointerId, clientX: event.clientX, clientY: event.clientY, unitsPerPixel: 1 / matrix.a, view: viewRef.current };
      return;
    }
    if (event.button !== 0) return;
    event.preventDefault(); event.currentTarget.focus();
    if (tool === "polygon" || tool === "path" || tool === "marker" || tool === "label") { canvasClick(event); return; }
    const target = event.target instanceof Element ? event.target.closest<SVGGElement>("[data-object-id]") : null;
    const object = historyRef.current.present?.document.objects.find((item) => item.id === target?.dataset.objectId);
    if (!object) { setSelectedObjectId(""); return; }
    selectObject(object.id);
    const layer = historyRef.current.present?.document.layers.find((item) => item.id === object.layer_id);
    const matrix = svgRef.current?.getScreenCTM();
    if (!layer || !layer.visible || layer.locked || !matrix) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    gestureRef.current = { kind: "object", pointerId: event.pointerId, clientX: event.clientX, clientY: event.clientY, unitsPerPixel: 1 / matrix.a, view: viewRef.current, objectId: object.id, x: object.x, y: object.y };
  }
  function movePointer(event: ReactPointerEvent<SVGSVGElement>) {
    const gesture = gestureRef.current; if (!gesture || gesture.pointerId !== event.pointerId) return;
    const deltaX = (event.clientX - gesture.clientX) * gesture.unitsPerPixel, deltaY = (event.clientY - gesture.clientY) * gesture.unitsPerPixel;
    if (gesture.kind === "pan") changeView({ ...gesture.view, x: gesture.view.x - deltaX, y: gesture.view.y - deltaY });
    else {
      const map = historyRef.current.present?.document, object = map?.objects.find((item) => item.id === gesture.objectId);
      if (!map || !object) return;
      const bounds = positionBounds(object, map.width, map.height);
      const next = { objectId: gesture.objectId, x: Math.max(bounds.minX, Math.min(bounds.maxX, gesture.x + deltaX)), y: Math.max(bounds.minY, Math.min(bounds.maxY, gesture.y + deltaY)) };
      previewRef.current = next; setPreview(next);
    }
  }
  function endPointer(event: ReactPointerEvent<SVGSVGElement>) {
    const gesture = gestureRef.current; if (!gesture || gesture.pointerId !== event.pointerId) return;
    gestureRef.current = null;
    if (gesture.kind === "object") {
      const final = previewRef.current; previewRef.current = null; setPreview(null);
      if (final && (Math.abs(final.x - gesture.x) > 0.01 || Math.abs(final.y - gesture.y) > 0.01)) editDocument((current) => ({ ...current, objects: current.objects.map((object) => object.id === gesture.objectId ? { ...object, x: final.x, y: final.y } : object) }));
    }
  }
  function addPoint(event: ReactPointerEvent<SVGSVGElement>) {
    if (tool !== "polygon" && tool !== "path") return;
    if (!editableLayer) { notifyRef.current("请选取可见且未锁定的图层后绘制。"); return; }
    const point = pointFromPointer(event); if (!point) return;
    const current = drawingRef.current;
    if (current && current.kind !== tool) return;
    if (current && current.points.length >= POINT_LIMIT) { notifyRef.current(`单个对象最多 ${POINT_LIMIT} 个点。`); return; }
    changeDrawing({ kind: tool, layerId: current?.layerId ?? selectedLayerId, points: [...(current?.points ?? []), point] });
  }
  function finishDrawing() {
    const current = drawingRef.current; if (!current) return;
    if (current.kind === "polygon" && current.points.length < 3 || current.kind === "path" && current.points.length < 2) { notifyRef.current(current.kind === "polygon" ? "区域至少需要 3 个点。" : "路径至少需要 2 个点。"); return; }
    if ((historyRef.current.present?.document.objects.length ?? 0) >= OBJECT_LIMIT) { notifyRef.current(`单张地图最多 ${OBJECT_LIMIT} 个对象。`); return; }
    const layerId = current.layerId, kind = current.kind, color = currentColor(rootRef.current);
    const object = { ...newObject(kind, layerId, { x: 0, y: 0 }, color), name: kind === "polygon" ? "未命名区域" : "未命名路径", points: current.points };
    changeDrawing(null); replaceHistory({ ...historyRef.current, future: [] });
    editDocument((document) => ({ ...document, objects: [...document.objects, object] })); setSelectedObjectId(object.id); setTool("select");
  }
  function canvasClick(event: ReactPointerEvent<SVGSVGElement>) {
    if (tool === "polygon" || tool === "path") { addPoint(event); return; }
    if (tool !== "marker" && tool !== "label") {
      if (!event.target || event.target === event.currentTarget) setSelectedObjectId("");
      return;
    }
    if (!editableLayer || !historyRef.current.present) { notifyRef.current("请选取可见且未锁定的图层后添加对象。"); return; }
    if (historyRef.current.present.document.objects.length >= OBJECT_LIMIT) { notifyRef.current(`单张地图最多 ${OBJECT_LIMIT} 个对象。`); return; }
    const point = pointFromPointer(event); if (!point) return;
    const object = newObject(tool, selectedLayerId, point, currentColor(rootRef.current));
    editDocument((document) => ({ ...document, objects: [...document.objects, object] })); setSelectedObjectId(object.id); setTool("select");
  }
  function keyDown(event: React.KeyboardEvent<HTMLElement>) {
    if (operationRef.current) return;
    if ((event.target instanceof HTMLInputElement || event.target instanceof HTMLTextAreaElement || event.target instanceof HTMLSelectElement) && event.key !== "Escape") return;
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "z") { event.preventDefault(); if (event.shiftKey) redo(); else undo(); }
    else if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "y") { event.preventDefault(); redo(); }
    else if (event.key === "Enter" && drawingRef.current) { event.preventDefault(); finishDrawing(); }
    else if (event.key === "Escape") { if (drawingRef.current) { event.preventDefault(); changeDrawing(null); setTool("select"); } else if (selectedObjectId) setSelectedObjectId(""); }
    else if (event.code === "Space" && event.target === svgRef.current && !event.repeat) { event.preventDefault(); spaceRef.current = true; }
    else if ((event.key === "Delete" || event.key === "Backspace") && selectedObject && !locked) { event.preventDefault(); deleteObject(); }
  }
  function keyUp(event: React.KeyboardEvent<HTMLElement>) { if (event.code === "Space") spaceRef.current = false; }
  function addMarkerAtDocumentCenter(kind: "marker" | "label") {
    if (!editableLayer || !document || document.objects.length >= OBJECT_LIMIT) { notifyRef.current("请选取可编辑图层后再添加对象。"); return; }
    const object = newObject(kind, selectedLayerId, { x: document.width / 2, y: document.height / 2 }, currentColor(rootRef.current));
    editDocument((current) => ({ ...current, objects: [...current.objects, object] })); setSelectedObjectId(object.id); setTool("select");
  }
  function beginDrawing(kind: Drawing["kind"]) {
    if (!editableLayer) { notifyRef.current("请选取可见且未锁定的图层后绘制。"); return; }
    if (drawingRef.current && drawingRef.current.kind !== kind) { notifyRef.current("请先完成或取消当前绘制。"); return; }
    changeDrawing(drawingRef.current ?? { kind, layerId: selectedLayerId, points: [] }); setTool(kind);
  }
  function updateBackground(patch: Partial<MapBackground>) {
    if (!document || busy || !document.background) return;
    editDocument((current) => ({ ...current, background: current.background ? { ...current.background, ...patch, data_url: current.background.data_url } : null }), patch.opacity !== undefined ? "background:opacity" : undefined);
  }
  async function importSvg(file: File) {
    if (!document || operationRef.current || gestureRef.current || drawingRef.current) return;
    if (file.size > IMAGE_LIMIT || !file.name.toLowerCase().endsWith(".svg")) { notifyRef.current("请选择不超过 2 MiB 的 SVG 文件。"); return; }
    const operation = markBusy("import");
    try {
      const imported = readDocument(importWorldMapSvg(await file.text()));
      if (!currentOperation(operation)) return;
      if ((document.objects.length || document.background) && !window.confirm("导入 SVG 将替换当前地图的画布、图层与对象，可通过撤销恢复。是否继续？")) return;
      markBusy(null); editDocument(() => imported);
      setSelectedLayerId(imported.layers[0]?.id ?? ""); setSelectedObjectId(""); setQuery(""); setTool("select"); fit(imported);
      notifyRef.current(`已导入 ${imported.objects.length} 个可编辑对象，请保存地图。`);
    } catch (error) { if (currentOperation(operation)) report(error, "SVG 导入失败，当前地图已保留。"); }
    finally { if (currentOperation(operation)) markBusy(null); }
  }
  async function importImage(file: File) {
    if (!document || operationRef.current || drawingRef.current) return;
    if (file.size > IMAGE_LIMIT || !["image/png", "image/jpeg", "image/webp"].includes(file.type)) { notifyRef.current("请导入不超过 2 MiB 的 PNG、JPEG 或 WEBP 图片。"); return; }
    const operation = markBusy("import");
    try {
      const bytes = new Uint8Array(await file.arrayBuffer()), prefix = String.fromCharCode(...bytes.slice(0, 12));
      const mime = file.type === "image/png" ? "png" : file.type === "image/jpeg" ? "jpeg" : "webp";
      if (!imageSignature(prefix, mime)) throw new Error("图片内容与文件类型不符。");
      const binaryParts: string[] = [];
      for (let offset = 0; offset < bytes.length; offset += 24576) binaryParts.push(String.fromCharCode(...bytes.subarray(offset, offset + 24576)));
      const dataUrl = `data:${file.type};base64,${btoa(binaryParts.join(""))}`;
      imageData(dataUrl);
      const bitmap = await createImageBitmap(new Blob([bytes], { type: file.type }));
      if (bitmap.width * bitmap.height > 89478485) { bitmap.close(); throw new Error("图片像素数量超过底图限制。"); }
      const scale = Math.min(document.width / bitmap.width, document.height / bitmap.height, 1);
      const background: MapBackground = { data_url: dataUrl, x: (document.width - bitmap.width * scale) / 2, y: (document.height - bitmap.height * scale) / 2, width: bitmap.width * scale, height: bitmap.height * scale, opacity: 0.45 };
      bitmap.close(); if (!currentOperation(operation)) return; markBusy(null); editDocument((current) => ({ ...current, background }));
    } catch (error) { if (currentOperation(operation)) report(error, "图片底图导入失败。"); }
    finally { if (currentOperation(operation)) markBusy(null); }
  }

  const validationMessage = useMemo(() => {
    if (!draft) return "";
    if (!validMapName(draft.name.trim())) return "地图标题须为 1–80 个可见字符。";
    try { readDocument(draft.document); return ""; } catch (error) { return error instanceof Error ? error.message : "请检查地图数据。"; }
  }, [draft]);
  function resizeDocument(key: "width" | "height", value: number) {
    if (!Number.isInteger(value)) { notifyRef.current("画布宽高必须是整数。"); return; }
    if (drawingRef.current) { notifyRef.current("请先完成或取消绘制。"); return; }
    const current = historyRef.current.present?.document; if (!current) return;
    const next = { ...current, [key]: value };
    try { readDocument(next); editDocument(() => next); } catch (error) { report(error, "缩小后的画布无法容纳现有对象或底图。"); }
  }
  const visibleCount = document?.objects.filter((object) => document.layers.some((layer) => layer.id === object.layer_id && layer.visible)).length ?? 0;
  const mapOptions = maps.map((map) => ({ value: map.id, label: <span className="wm-option-copy"><strong>{map.id === mapId && draft ? draft.name || "未命名地图" : map.name}</strong><small>{map.object_count} 个对象 · {map.layer_count} 个图层{map.id === mapId && dirty ? " · 未保存" : ""}</small></span>, icon: <MapIcon size={13} /> }));
  if (draft && !maps.some((item) => item.id === mapId)) mapOptions.unshift({ value: mapId || "__draft__", label: <span className="wm-option-copy"><strong>{draft.name || "未命名地图"}</strong><small>本机草稿 · 尚未保存到作品</small></span>, icon: <MapIcon size={13} /> });
  return <section className="wm-page" ref={rootRef} onKeyDown={keyDown} onKeyUp={keyUp} aria-label="世界地图编辑器">
    <header className="wm-heading"><div><span className="wm-eyebrow">WORLD ATLAS · 世界地图</span><h1>为故事画出边界与去向</h1><p>{novelId ? "《" + novelTitle + "》的区域、地点与剧情路线。" : "选择一部作品后，即可建立和保存世界地图。"}</p></div><CreateButton size="sm" disabled={!novelId || Boolean(busy)} onClick={createMap}>新建地图</CreateButton></header>
    {!novelId ? <div className="wm-empty wm-empty-page"><MapIcon size={28} /><h2>尚未选择作品</h2><p>请先在工作台选择或新建作品，地图将与该作品独立关联。</p></div> : <>
      {loadError && <div className="wm-notice" role="alert"><span>{loadError}</span><div>{!draft && <button type="button" className="wm-button" disabled={Boolean(busy)} onClick={() => setRetry((value) => value + 1)}>重试加载</button>}<button type="button" className="wm-icon-button" aria-label="关闭错误提示" onClick={() => setLoadError("")}><X size={13} /></button></div></div>}
      {conflict && <div className="wm-notice" role="alert"><span>{conflict}</span><div><button type="button" className="wm-button" disabled={Boolean(busy) || Boolean(drawing) || Boolean(validationMessage)} onClick={() => void saveMap(true)}>另存副本</button><button type="button" className="wm-button" disabled={Boolean(busy)} onClick={downloadDraft}>下载草稿</button><button type="button" className="wm-button" disabled={Boolean(busy)} onClick={() => { if (canReplaceDraft()) void openMap(mapId, true); }}>重新载入</button></div></div>}
      {storageError && <div className="wm-notice" role="alert"><span>{storageError}</span><button type="button" className="wm-button" onClick={downloadDraft}>下载草稿</button></div>}
      <div className="wm-layout" aria-busy={Boolean(busy)}>
        <aside className="wm-panel wm-sidebar" aria-label="地图、图层与对象">
          <div className="wm-section-heading"><div><span className="wm-eyebrow">ATLAS</span><h2>作品地图</h2></div><small>{maps.length} 张</small></div>
          <fieldset className="wm-fields" disabled={Boolean(busy)}>{mapOptions.length ? <CompactList label="作品地图列表" value={mapId || (draft ? "__draft__" : null)} options={mapOptions} onChange={(id) => { if (id !== "__draft__") void openMap(id); }} /> : <p className="wm-hint">{busy === "load" ? "正在读取地图…" : "还没有地图，新建一张开始绘制。"}</p>}</fieldset>
          {draft && document && <>
            <div className="wm-section-heading"><div><span className="wm-eyebrow">LAYERS</span><h2>图层</h2></div><CreateButton size="sm" disabled={Boolean(busy) || Boolean(drawing) || document.layers.length >= 100} onClick={addLayer}>添加</CreateButton></div>
            <fieldset className="wm-fields" disabled={Boolean(busy)}>{document.layers.length ? <CompactList label="地图图层列表" value={selectedLayerId || null} onChange={chooseLayer} options={document.layers.map((layer) => ({ value: layer.id, label: <span className="wm-layer-option"><span className="wm-option-copy"><strong>{layer.name}</strong><small>{LAYER_KINDS[layer.kind]}</small></span>{!layer.visible && <EyeOff size={12} />}{layer.locked && <LockKeyhole size={12} />}</span>, icon: <Layers size={13} /> }))} /> : <p className="wm-hint">添加一个图层后即可绘制。</p>}</fieldset>
            {selectedLayer && <fieldset className="wm-fields wm-layer-settings" disabled={Boolean(busy) || Boolean(drawing)}><label className="wm-field"><span>图层名称</span><input maxLength={80} value={selectedLayer.name} onChange={(event) => updateLayer({ name: event.target.value })} /></label><CompactSelect label="图层类型" value={selectedLayer.kind} options={Object.entries(LAYER_KINDS).map(([value, label]) => ({ value, label }))} disabled={Boolean(busy) || Boolean(drawing)} onChange={(kind) => updateLayer({ kind: kind as MapLayer["kind"] })} /><div className="wm-actions"><button type="button" className="wm-button" aria-pressed={!selectedLayer.visible} onClick={() => updateLayer({ visible: !selectedLayer.visible })}>{selectedLayer.visible ? <Eye size={13} /> : <EyeOff size={13} />}{selectedLayer.visible ? "隐藏" : "显示"}</button><button type="button" className="wm-button" aria-pressed={selectedLayer.locked} onClick={() => updateLayer({ locked: !selectedLayer.locked })}>{selectedLayer.locked ? <LockKeyhole size={13} /> : <UnlockKeyhole size={13} />}{selectedLayer.locked ? "解锁" : "锁定"}</button></div></fieldset>}
            <div className="wm-section-heading"><div><span className="wm-eyebrow">OBJECTS</span><h2>当前图层对象</h2></div><small>{filteredObjects.length}</small></div>
            <label className="wm-search"><Search size={13} /><input aria-label="搜索当前图层对象" placeholder="搜索名称或备注" value={query} onChange={(event) => setQuery(event.target.value)} /></label>
            <fieldset className="wm-fields" disabled={Boolean(busy) || Boolean(drawing)}>{filteredObjects.length ? <CompactList label="地图对象列表" value={filteredObjects.some((object) => object.id === selectedObjectId) ? selectedObjectId : null} onChange={selectObject} options={filteredObjects.map((object) => ({ value: object.id, label: <span className="wm-option-copy"><strong>{object.name || "未命名"}</strong><small>{OBJECT_KINDS[object.kind]}{object.bindings.length ? " · " + object.bindings.length + " 项关联" : ""}</small></span>, icon: object.kind === "marker" ? <MapPin size={13} /> : object.kind === "label" ? <Type size={13} /> : object.kind === "path" ? <Route size={13} /> : <Pentagon size={13} /> }))} /> : <p className="wm-hint">{query ? "没有匹配的对象。" : "当前图层还没有对象，选择绘制工具开始。"}</p>}</fieldset>
          </>}
        </aside>
        {draft && document ? <>
          <main className="wm-panel wm-board">
            <div className="wm-board-heading"><label className="wm-field wm-title-field"><span className="wm-eyebrow">MAP TITLE</span><input aria-label="地图标题" maxLength={80} value={draft.name} disabled={Boolean(busy)} onChange={(event) => editDraft((current) => ({ ...current, name: event.target.value }), "map:name")} /></label><div className="wm-save-state" role="status">{busy === "save" ? "正在保存…" : drawing ? "绘制尚未完成" : dirty ? "有未保存修改" : "已保存"}{baseRevision !== null && <small>版本 {baseRevision}</small>}</div><CreateButton size="sm" icon={<Save size={13} />} disabled={Boolean(busy) || !dirty || Boolean(drawing) || Boolean(conflict) || Boolean(validationMessage)} onClick={() => void saveMap()}>保存</CreateButton></div>
            <div className="wm-toolbar" role="toolbar" aria-label="地图编辑工具"><div className="wm-actions">{TOOL_OPTIONS.map((option) => <button key={option.value} type="button" className="wm-tool" aria-pressed={tool === option.value} disabled={Boolean(busy) || Boolean(drawing && drawing.kind !== option.value) || (option.value !== "select" && option.value !== "pan" && !editableLayer)} onClick={() => option.value === "polygon" || option.value === "path" ? beginDrawing(option.value) : chooseTool(option.value)}>{option.icon}<span>{option.label}</span></button>)}</div><div className="wm-actions"><button type="button" className="wm-icon-button" title="撤销（Ctrl / ⌘ Z）" aria-label="撤销" disabled={Boolean(busy) || !drawing?.points.length && !history.past.length} onClick={undo}><Undo2 size={14} /></button><button type="button" className="wm-icon-button" title="重做（Ctrl / ⌘ Shift Z）" aria-label="重做" disabled={Boolean(busy) || Boolean(drawing) || !history.future.length} onClick={redo}><Redo2 size={14} /></button></div></div>
            {drawing && <div className="wm-drawing-bar" role="status"><span>{drawing.kind === "polygon" ? "逐点绘制区域" : "逐点绘制路径"} · 已选 {drawing.points.length} 点</span><div className="wm-actions"><CreateButton size="sm" icon={<Check size={12} />} disabled={Boolean(busy) || drawing.points.length < (drawing.kind === "polygon" ? 3 : 2)} onClick={finishDrawing}>完成绘制</CreateButton><button type="button" className="wm-button" disabled={Boolean(busy)} onClick={() => { changeDrawing(null); setTool("select"); }}>取消</button></div></div>}
            {validationMessage && <p className="wm-validation" role="status">{validationMessage}</p>}
            <div className="wm-canvas-wrap">
              <svg ref={svgRef} className={"wm-canvas wm-canvas-" + tool} viewBox={[view.x, view.y, view.width, view.height].join(" ")} role="application" aria-label="世界地图画布" aria-describedby={gridId + "-hint"} tabIndex={0} onPointerDown={startPointer} onPointerMove={movePointer} onPointerUp={endPointer} onPointerCancel={() => { gestureRef.current = null; previewRef.current = null; setPreview(null); }} onLostPointerCapture={() => { gestureRef.current = null; previewRef.current = null; setPreview(null); }} onContextMenu={(event) => event.preventDefault()}>
                <defs><clipPath id={gridId}><rect x={0} y={0} width={document.width} height={document.height} /></clipPath></defs>
                <rect className="wm-paper" x={0} y={0} width={document.width} height={document.height} />
                <g clipPath={"url(#" + gridId + ")"}>
                  {document.background && <image href={document.background.data_url} x={document.background.x} y={document.background.y} width={document.background.width} height={document.background.height} opacity={document.background.opacity} preserveAspectRatio="none" pointerEvents="none" />}
                  {document.layers.filter((layer) => layer.visible).map((layer) => <g key={layer.id} aria-label={layer.name}>{document.objects.filter((object) => object.layer_id === layer.id).map((object) => { const position = preview?.objectId === object.id ? preview : object; return <g key={object.id} data-object-id={object.id} className="wm-object" transform={"translate(" + position.x + " " + position.y + ")"} role="button" tabIndex={tool === "select" ? 0 : -1} aria-label={object.name || OBJECT_KINDS[object.kind]} aria-pressed={selectedObjectId === object.id} onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); selectObject(object.id); } }}><title>{object.name || OBJECT_KINDS[object.kind]}</title><MapShape object={object} />{object.id === selectedObjectId && <MapShape object={object} selection />}</g>; })}</g>)}
                  {drawing && <g className="wm-drawing-preview" pointerEvents="none"><polyline points={drawing.points.map((point) => point.x + "," + point.y).join(" ")} fill="none" stroke="var(--control-color)" strokeWidth={2} vectorEffect="non-scaling-stroke" strokeDasharray="5 4" />{drawing.points.map((point, index) => <circle key={index} cx={point.x} cy={point.y} r={3 / (document.width / view.width)} fill="var(--control-color)" />)}</g>}
                </g>
              </svg>
              {!document.objects.length && !drawing && <div className="wm-canvas-empty" aria-hidden="true"><MapIcon size={25} /><strong>从一个地点或一片区域开始</strong><span>选择工具，在画布上放置或逐点绘制。</span></div>}
              <div className="wm-zoom"><button type="button" className="wm-icon-button" aria-label="缩小画布" disabled={Boolean(busy)} onClick={() => zoomAt(1.2)}><ZoomOut size={14} /></button><button type="button" className="wm-button" disabled={Boolean(busy)} onClick={() => fit()} title="让地图适应画布">{Math.round(document.width / view.width * 100)}%</button><button type="button" className="wm-icon-button" aria-label="放大画布" disabled={Boolean(busy)} onClick={() => zoomAt(1 / 1.2)}><ZoomIn size={14} /></button></div>
            </div>
            <div className="wm-board-footer"><span>{document.width} × {document.height} · {visibleCount} / {document.objects.length} 个可见对象</span><button type="button" className="wm-text-button" disabled={Boolean(busy)} onClick={() => fit()}>适应画布</button></div>
            <p className="wm-hint wm-keyboard-hint" id={gridId + "-hint"}>滚轮缩放 · 平移工具或按住空格拖动 · Enter 完成绘制 · Esc 取消 · 撤销最多保留 40 步</p>
            <div className="wm-export-actions"><button type="button" className="wm-button" disabled={Boolean(busy) || Boolean(validationMessage)} onClick={() => { try { download(exportSvg(draft, false), "image/svg+xml;charset=utf-8", (draft.name || "地图") + ".svg"); } catch (error) { report(error, "SVG 导出失败。"); } }}><Download size={12} />图形 SVG</button><button type="button" className="wm-button" disabled={Boolean(busy) || Boolean(validationMessage)} onClick={() => { try { download(exportSvg(draft, true), "image/svg+xml;charset=utf-8", (draft.name || "地图") + "-分层.svg"); } catch (error) { report(error, "分层 SVG 导出失败。"); } }}><Layers size={12} />分层 SVG</button><button type="button" className="wm-button" disabled={Boolean(busy)} onClick={downloadDraft}>下载草稿</button></div>
          </main>
          <aside className="wm-panel wm-inspector" aria-label="地图对象详情与画布设置">
            <div className="wm-section-heading"><div><span className="wm-eyebrow">{showHistory ? "SERVER HISTORY" : "INSPECTOR"}</span><h2>{showHistory ? "服务器历史" : selectedObject ? "选中对象" : "地图详情"}</h2></div><button type="button" className="wm-button" aria-pressed={showHistory} aria-controls={gridId + "-history"} disabled={Boolean(busy)} onClick={() => setShowHistory((value) => !value)}><HistoryIcon size={12} />{showHistory ? "返回详情" : "历史"}</button></div>
            {showHistory ? <div id={gridId + "-history"}><WorldMapHistory key={`${mapId}:${record?.revision ?? "new"}`} mapId={mapId} novelId={novelId} currentRevision={record?.revision ?? null} busy={Boolean(busy)} restoring={busy === "restore"} dirty={unsaved || Boolean(drawing)} readDocument={readDocument} onRestore={restoreVersion} onDownloadDraft={downloadDraft} /></div> : <>
            {detailError && <div className="wm-notice wm-notice-small"><span>关联资料加载失败：{detailError}</span><button type="button" className="wm-button" disabled={Boolean(busy)} onClick={() => void loadDetail()}>重试</button></div>}
            {selectedObject ? <>{locked && !busy && <p className="wm-hint">{objectLayer?.locked ? "当前图层已锁定，解锁后可编辑对象。" : "当前图层已隐藏，显示后可编辑对象。"}</p>}<ObjectInspector key={selectedObject.id} object={selectedObject} layers={document.layers} width={document.width} height={document.height} detail={detail} disabled={locked} onChange={updateObject} onDelete={deleteObject} /></> : <div className="wm-inspector-empty"><MousePointer2 size={20} /><p>选择画布区域、地点或文字，查看和编辑详情。</p><div className="wm-actions"><button type="button" className="wm-button" disabled={Boolean(busy) || !editableLayer} onClick={() => addMarkerAtDocumentCenter("marker")}><MapPin size={12} />居中放置标记</button><button type="button" className="wm-button" disabled={Boolean(busy) || !editableLayer} onClick={() => addMarkerAtDocumentCenter("label")}><Type size={12} />居中放置文字</button></div></div>}
            <div className="wm-section-heading"><strong>SVG 地图</strong><button type="button" className="wm-button" disabled={Boolean(busy) || Boolean(drawing)} onClick={() => svgInputRef.current?.click()}><ImagePlus size={12} />导入 SVG</button></div>
            <input ref={svgInputRef} type="file" accept=".svg,image/svg+xml" hidden onChange={(event) => { const file = event.target.files?.[0]; event.target.value = ""; if (file) void importSvg(file); }} />
            <p className="wm-hint">支持基础图形、路径、20px 文字与平移分组；复杂样式请先转换为路径，文件不超过 2 MiB。</p>
            <fieldset className="wm-fields wm-document-settings" disabled={Boolean(busy) || Boolean(drawing)}><div className="wm-section-heading"><strong>画布设置</strong></div><div className="wm-field-grid"><NumberField label="宽度" value={document.width} min={100} max={10000} onChange={(value) => resizeDocument("width", value)} /><NumberField label="高度" value={document.height} min={100} max={10000} onChange={(value) => resizeDocument("height", value)} /></div><p className="wm-hint">宽高为 100–10000 的整数；缩小前需确保现有图形与底图位于新边界内。</p></fieldset>
            <div className="wm-section-heading"><strong>图片底图</strong><button type="button" className="wm-button" disabled={Boolean(busy) || Boolean(drawing)} onClick={() => imageInputRef.current?.click()}><ImagePlus size={12} />{document.background ? "更换" : "导入"}</button></div>
            <input ref={imageInputRef} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={(event) => { const file = event.target.files?.[0]; event.target.value = ""; if (file) void importImage(file); }} />
            {document.background ? <fieldset className="wm-fields" disabled={Boolean(busy)}><div className="wm-field-grid"><NumberField label="底图 X" value={document.background.x} min={0} max={document.width - document.background.width} onChange={(x) => updateBackground({ x })} /><NumberField label="底图 Y" value={document.background.y} min={0} max={document.height - document.background.height} onChange={(y) => updateBackground({ y })} /><NumberField label="底图宽度" value={document.background.width} min={0.01} max={document.width - document.background.x} onChange={(width) => updateBackground({ width })} /><NumberField label="底图高度" value={document.background.height} min={0.01} max={document.height - document.background.y} onChange={(height) => updateBackground({ height })} /></div><label className="wm-field"><span>底图透明度 · {Math.round(document.background.opacity * 100)}%</span><input type="range" min={0} max={1} step={0.01} value={document.background.opacity} onChange={(event) => updateBackground({ opacity: Number(event.target.value) })} /></label><button type="button" className="wm-button" onClick={() => editDocument((current) => ({ ...current, background: null }))}><Trash2 size={12} />移除底图</button></fieldset> : <p className="wm-hint">支持 PNG / JPEG / WEBP；原图和编码后 data URL 均不超过 2 MiB。</p>}
            {mapId && <button type="button" className="wm-button wm-delete-map" disabled={Boolean(busy) || !record} onClick={() => void deleteMap()}><Trash2 size={12} />删除当前地图</button>}
            </>}
          </aside>
        </> : <div className="wm-panel wm-empty wm-empty-board"><MapIcon size={29} /><h2>{busy === "load" ? "正在读取地图" : "这部作品还没有打开的地图"}</h2><p>从左侧选择已有地图，或新建地图。区域、图层和关联将独立保存。</p><CreateButton size="sm" disabled={Boolean(busy)} onClick={createMap}>新建地图</CreateButton></div>}
      </div>
    </>}
  </section>;
}
