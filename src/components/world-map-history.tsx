"use client";

import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { History, RefreshCw, RotateCcw } from "lucide-react";
import { GlassTabs } from "@/components/liquid-glass/glass-tabs";
import type { MapDocument, MapObject } from "@/lib/api";

export type MapHistoryVersion = {
  id: string; map_id: string; novel_id: string; name: string; revision: number;
  source: "migration" | "update" | "restore" | "import";
  restored_from_revision: number | null; created_at: string; object_count: number; layer_count: number;
};
type VersionDetail = MapHistoryVersion & { document: MapDocument };
type Props = {
  mapId: string; novelId: string; currentRevision: number | null; busy: boolean; restoring: boolean; dirty: boolean;
  readDocument: (value: unknown) => MapDocument;
  onRestore: (version: MapHistoryVersion) => Promise<void>;
  onDownloadDraft: () => void;
};
const PAGE_SIZE = 20;
const SOURCE_LABELS: Record<MapHistoryVersion["source"], string> = { migration: "迁移保留", update: "保存前", restore: "恢复前", import: "导入保留" };

export class MapHistoryRequestError extends Error {
  constructor(message: string, readonly status: number) { super(message); this.name = "MapHistoryRequestError"; }
}
async function historyRequest(path: string, options: RequestInit = {}): Promise<unknown> {
  const response = await fetch(`/api${path}`, { ...options, headers: { "Content-Type": "application/json" }, cache: "no-store" });
  const value = await response.json().catch(() => null);
  if (!response.ok) {
    const message = typeof value?.error?.message === "string" ? value.error.message : typeof value?.detail === "string" ? value.detail : "服务器历史请求失败，请稍后重试。";
    throw new MapHistoryRequestError(message, response.status);
  }
  return value;
}
export function restoreMapHistoryVersion(mapId: string, versionId: string, revision: number): Promise<unknown> {
  return historyRequest(`/maps/${encodeURIComponent(mapId)}/versions/${encodeURIComponent(versionId)}/restore`, { method: "POST", body: JSON.stringify({ revision }) });
}
function readVersion(value: unknown, mapId: string, novelId: string): MapHistoryVersion {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("历史版本格式无效。");
  const item = value as Record<string, unknown>;
  if (typeof item.id !== "string" || !item.id.trim() || item.map_id !== mapId || item.novel_id !== novelId || typeof item.name !== "string" || typeof item.created_at !== "string" || typeof item.source !== "string" || !Object.hasOwn(SOURCE_LABELS, item.source)) throw new Error("历史版本不属于当前地图或格式无效。");
  function integer(input: unknown, minimum: number): number {
    if (typeof input !== "number" || !Number.isSafeInteger(input) || input < minimum) throw new Error("历史版本编号或统计无效。");
    return input;
  }
  return { id: item.id, map_id: mapId, novel_id: novelId, name: item.name, revision: integer(item.revision, 1), source: item.source as MapHistoryVersion["source"], restored_from_revision: item.restored_from_revision === null ? null : integer(item.restored_from_revision, 1), created_at: item.created_at, object_count: integer(item.object_count, 0), layer_count: integer(item.layer_count, 0) };
}
function versionTime(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false });
}
function PreviewShape({ object }: { object: MapObject }) {
  const style = { fill: object.fill, stroke: object.stroke, strokeWidth: object.stroke_width };
  if (object.kind === "polygon") return <polygon points={object.points.map((point) => `${point.x},${point.y}`).join(" ")} {...style} />;
  if (object.kind === "path") return <path d={object.path_data || object.points.map((point, index) => `${index ? "L" : "M"}${point.x} ${point.y}`).join(" ")} {...style} />;
  if (object.kind === "marker") return <circle r={7} {...style} />;
  return <text fontSize={20} xmlSpace="preserve" {...style}>{object.text}</text>;
}
function VersionPreview({ version }: { version: VersionDetail }) {
  const clipId = `wm-history-${useId().replace(/:/g, "")}`;
  const document = version.document;
  const layers = useMemo(() => {
    const visible = new Map(document.layers.filter((layer) => layer.visible).map((layer) => [layer.id, { layer, objects: [] as MapObject[] }]));
    for (const object of document.objects) visible.get(object.layer_id)?.objects.push(object);
    return [...visible.values()];
  }, [document]);
  return <svg className="wm-history-preview" viewBox={`0 0 ${document.width} ${document.height}`} role="img" aria-label={`历史版本 r${version.revision}「${version.name}」只读预览`}>
    <title>{version.name} · r{version.revision}</title>
    <defs><clipPath id={clipId}><rect width={document.width} height={document.height} /></clipPath></defs>
    <rect className="wm-paper" width={document.width} height={document.height} />
    <g clipPath={`url(#${clipId})`}>
      {document.background && <image href={document.background.data_url} x={document.background.x} y={document.background.y} width={document.background.width} height={document.background.height} opacity={document.background.opacity} preserveAspectRatio="none" />}
      {layers.map(({ layer, objects }) => <g key={layer.id} aria-label={layer.name}>{objects.map((object) => <g key={object.id} transform={`translate(${object.x} ${object.y})`}><title>{object.name}</title><PreviewShape object={object} /></g>)}</g>)}
    </g>
  </svg>;
}

export function WorldMapHistory({ mapId, novelId, currentRevision, busy, restoring, dirty, readDocument, onRestore, onDownloadDraft }: Props) {
  const [versions, setVersions] = useState<MapHistoryVersion[]>([]);
  const [loading, setLoading] = useState<"initial" | "more" | null>(mapId ? "initial" : null);
  const [listError, setListError] = useState("");
  const [hasMore, setHasMore] = useState(false);
  const [selectedId, setSelectedId] = useState("");
  const [selected, setSelected] = useState<VersionDetail | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState("");
  const [restoreError, setRestoreError] = useState("");
  const listRequest = useRef<AbortController | null>(null);
  const previewRequest = useRef<AbortController | null>(null);
  const mounted = useRef(false);

  const loadVersions = useCallback(async (before?: number) => {
    if (!mapId) return;
    listRequest.current?.abort();
    const request = new AbortController();
    listRequest.current = request;
    setLoading(before === undefined ? "initial" : "more"); setListError("");
    if (before === undefined) {
      previewRequest.current?.abort();
      setVersions([]); setHasMore(false); setSelectedId(""); setSelected(null); setPreviewLoading(false); setPreviewError(""); setRestoreError("");
    }
    try {
      const value = await historyRequest(`/maps/${encodeURIComponent(mapId)}/versions?limit=${PAGE_SIZE}${before === undefined ? "" : `&before_revision=${before}`}`, { signal: request.signal });
      if (request.signal.aborted || listRequest.current !== request) return;
      if (!Array.isArray(value) || value.length > PAGE_SIZE) throw new Error("历史列表格式无效。");
      const page = value.map((item) => readVersion(item, mapId, novelId));
      const ids = new Set<string>();
      let previous = before ?? Infinity;
      for (const version of page) {
        if (ids.has(version.id) || version.revision >= previous) throw new Error("历史列表顺序或分页数据无效。");
        ids.add(version.id); previous = version.revision;
      }
      setVersions((items) => before === undefined ? page : [...items, ...page.filter((version) => !items.some((item) => item.id === version.id))]);
      setHasMore(page.length === PAGE_SIZE);
    } catch (error) { if (!request.signal.aborted && listRequest.current === request) setListError(error instanceof Error ? error.message : "历史加载失败。"); }
    finally { if (!request.signal.aborted && listRequest.current === request) setLoading(null); }
  }, [mapId, novelId]);
  useEffect(() => {
    mounted.current = true;
    void loadVersions();
    return () => { mounted.current = false; listRequest.current?.abort(); previewRequest.current?.abort(); };
  }, [loadVersions]);

  async function selectVersion(version: MapHistoryVersion) {
    if (busy) return;
    previewRequest.current?.abort();
    const request = new AbortController();
    previewRequest.current = request;
    setSelectedId(version.id); setSelected(null); setPreviewLoading(true); setPreviewError(""); setRestoreError("");
    try {
      const value = await historyRequest(`/maps/${encodeURIComponent(mapId)}/versions/${encodeURIComponent(version.id)}`, { signal: request.signal });
      if (request.signal.aborted || previewRequest.current !== request) return;
      const metadata = readVersion(value, mapId, novelId);
      if (metadata.id !== version.id || metadata.revision !== version.revision) throw new Error("历史预览与选中版本不一致。");
      const document = readDocument((value as Record<string, unknown>).document);
      setSelected({ ...metadata, document });
    } catch (error) { if (!request.signal.aborted && previewRequest.current === request) setPreviewError(error instanceof Error ? error.message : "历史预览加载失败。"); }
    finally { if (!request.signal.aborted && previewRequest.current === request) setPreviewLoading(false); }
  }
  async function restoreSelected() {
    if (!selected || busy) return;
    setRestoreError("");
    try { await onRestore(selected); }
    catch (error) { if (mounted.current) setRestoreError(error instanceof Error ? error.message : "恢复失败，当前草稿已保留。"); }
  }

  if (!mapId) return <div className="wm-history-state wm-hint">保存地图到作品后，即可查看服务器历史。</div>;
  return <section className="wm-history" aria-label="地图服务器历史">
    <div className="wm-history-heading"><span className="wm-hint">{currentRevision === null ? "服务器快照" : `当前载入 r${currentRevision}`}</span><button type="button" className="wm-icon-button" aria-label="刷新服务器历史" disabled={busy || Boolean(loading)} onClick={() => void loadVersions()}><RefreshCw size={12} /></button></div>
    <p className="wm-hint">仅列出更新前保留的快照，不含服务器当前版本。预览不会修改编辑器草稿。</p>
    {loading === "initial" && <p className="wm-history-state wm-hint" role="status">正在加载服务器历史…</p>}
    {listError && <div className="wm-history-message" role="alert"><span>{listError}</span><button type="button" className="wm-button" disabled={busy || Boolean(loading)} onClick={() => void loadVersions(versions.at(-1)?.revision)}>重试{versions.length ? "加载更多" : "加载"}</button></div>}
    {!loading && !listError && !versions.length && <div className="wm-history-state wm-hint" role="status"><History size={18} /><span>暂无历史版本。下次保存更新或恢复时，会保留操作前的地图。</span></div>}
    {Boolean(versions.length) && <fieldset className="wm-history-list" disabled={busy} aria-busy={Boolean(loading)}><GlassTabs<string> aria-label="服务器历史版本列表" orientation="vertical" size="sm" value={selectedId || null} className="wm-list workbench-glass-tabs" highlightClassName="workbench-glass-highlight" onValueChange={(versionId) => { const version = versions.find((item) => item.id === versionId); if (version) void selectVersion(version); }} options={versions.map((version) => ({ value: version.id, "aria-label": 'r' + version.revision + ' · ' + version.name, label: <span className="wm-history-entry"><span className="wm-history-entry-top"><strong>r{version.revision} · {version.name}</strong><small>{SOURCE_LABELS[version.source]}</small></span><span className="wm-history-meta"><time dateTime={version.created_at}>{versionTime(version.created_at)}</time><span>{version.object_count} 对象 · {version.layer_count} 层</span></span>{version.source === "restore" && version.restored_from_revision !== null && <span className="wm-history-origin">当次恢复目标 r{version.restored_from_revision} · 此快照为恢复前 r{version.revision}</span>}</span> }))} /></fieldset>}
    {hasMore && !listError && <button type="button" className="wm-button" disabled={busy || Boolean(loading)} onClick={() => void loadVersions(versions.at(-1)?.revision)}>{loading === "more" ? "正在加载…" : "加载更早版本"}</button>}
    <div className="wm-history-detail" aria-busy={previewLoading}>
      {previewLoading && <p className="wm-history-state wm-hint" role="status">正在加载历史预览…</p>}
      {previewError && <div className="wm-history-message" role="alert"><span>{previewError}</span><button type="button" className="wm-button" disabled={busy} onClick={() => { const version = versions.find((item) => item.id === selectedId); if (version) void selectVersion(version); }}>重试预览</button></div>}
      {selected && <><div className="wm-history-heading"><strong>r{selected.revision} 只读预览</strong><span className="wm-hint">{selected.document.width} × {selected.document.height}</span></div><VersionPreview version={selected} />
        {dirty && <div className="wm-history-message"><p>当前有未保存修改或未完成绘制。恢复会替换这些草稿，请先保存、另存副本或下载留存。</p><button type="button" className="wm-button" disabled={busy} onClick={onDownloadDraft}>下载当前草稿</button></div>}
        <button type="button" className="wm-button" disabled={busy || currentRevision === null} onClick={() => void restoreSelected()}><RotateCcw size={12} />{restoring ? "正在恢复…" : `恢复到 r${selected.revision}…`}</button><p className="wm-hint">确认后生成新的当前版本，并保留恢复前的服务器地图。</p></>}
      {!selectedId && Boolean(versions.length) && <p className="wm-history-state wm-hint">选择一个版本查看独立预览。</p>}
      {restoreError && <div className="wm-history-message" role="alert">{restoreError}</div>}
    </div>
  </section>;
}
