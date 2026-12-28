"use client";

import { ChangeEvent, useRef, useState } from "react";
import { ArchiveRestore, Download, FileArchive, FileJson, FileText, Loader2, Upload, X } from "lucide-react";
import { Novel } from "@/lib/api";
import { GlassSelect } from "@/components/liquid-glass/glass-select";

type ImportFormat = "json" | "zip" | "markdown" | "txt";
type BackupPreview = {
  title: string;
  version: number;
  chapters: number;
  volumes: number;
  research_documents: number;
  research_citations: number;
  chapter_archives: number;
  chapter_versions: number;
  entities: number;
  entity_versions: number;
  world_maps: number;
  world_map_versions: number;
  plot_node_versions: number;
  plot_edge_versions: number;
  story_branches: number;
  story_branch_versions: number;
  decision_records: number;
  decision_links: number;
  plot_levels: number;
  blueprints: number;
  notes: number;
  same_title_count: number;
};

const FORMAT_TYPES: Record<ImportFormat, string> = {
  json: "application/json",
  zip: "application/zip",
  markdown: "text/markdown",
  txt: "text/plain",
};

async function responseError(response: Response) {
  const body = await response.json().catch(() => null);
  return body?.error?.message || body?.detail || "暂时无法完成此操作，请稍后重试。";
}

export function BackupPanel({ novels, notify, onRestored }: {
  novels: Novel[];
  notify: (text: string, error?: boolean) => void;
  onRestored: () => Promise<void>;
}) {
  const [novelId, setNovelId] = useState(novels[0]?.id || "");
  const [exportFormat, setExportFormat] = useState<ImportFormat>("json");
  const [fileName, setFileName] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<BackupPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const input = useRef<HTMLInputElement>(null);

  async function download() {
    if (!novelId) return;
    setBusy(true);
    setError("");
    try {
      const isText = exportFormat === "markdown" || exportFormat === "txt";
      const endpoint = isText ? "export" : "backup";
      const response = await fetch(`/api/novels/${encodeURIComponent(novelId)}/${endpoint}?format=${exportFormat}`, { cache: "no-store" });
      if (!response.ok) throw new Error(await responseError(response));
      const url = URL.createObjectURL(await response.blob());
      const safeTitle = (novels.find(novel => novel.id === novelId)?.title || "NovelOS").replace(/[\/:*?"<>|]/g, "_");
      const extension = exportFormat === "markdown" ? "md" : exportFormat;
      const link = document.createElement("a");
      link.href = url;
      link.download = `${safeTitle}.${extension}`;
      document.body.append(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
      notify("作品文件已下载。");
    } catch (caught) {
      setError((caught as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function choose(event: ChangeEvent<HTMLInputElement>) {
    const selected = event.target.files?.[0];
    event.target.value = "";
    if (!selected) return;
    setError("");
    setPreview(null);
    setFile(null);
    setFileName(selected.name);
    if (selected.size > 10 * 1024 * 1024) {
      setFileName("");
      setError("导入文件不能超过 10 MB。");
      return;
    }
    const extension = selected.name.split(".").pop()?.toLowerCase();
    const format: ImportFormat | null = extension === "json" ? "json" : extension === "zip" ? "zip" : extension === "md" || extension === "markdown" ? "markdown" : extension === "txt" ? "txt" : null;
    if (!format) {
      setFileName("");
      setError("请选择 JSON、ZIP、Markdown 或 TXT 文件。");
      return;
    }
    setBusy(true);
    try {
      const response = await fetch("/api/backups/preview", {
        method: "POST",
        headers: { "Content-Type": FORMAT_TYPES[format] },
        body: selected,
        cache: "no-store",
      });
      if (!response.ok) throw new Error(await responseError(response));
      setPreview(await response.json());
      setFile(selected);
    } catch (caught) {
      setFileName("");
      setError((caught as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function restore() {
    if (!file || !preview) return;
    const extension = file.name.split(".").pop()?.toLowerCase();
    const format: ImportFormat = extension === "zip" ? "zip" : extension === "md" || extension === "markdown" ? "markdown" : extension === "txt" ? "txt" : "json";
    setBusy(true);
    setError("");
    try {
      const response = await fetch("/api/backups/restore", {
        method: "POST",
        headers: { "Content-Type": FORMAT_TYPES[format] },
        body: file,
        cache: "no-store",
      });
      if (!response.ok) throw new Error(await responseError(response));
      await onRestored();
      notify("作品已恢复为书架中的新副本。");
      setFile(null);
      setFileName("");
      setPreview(null);
    } catch (caught) {
      setError((caught as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <div className="backup-panel">
    <section className="backup-section">
      <div className="backup-section-heading"><Download size={18}/><div><strong>导出作品</strong><p>JSON 和 ZIP 含分卷、章节与历史、人物和世界设定、剧情、节点等级及私有备注和历史、实验分支与修订、灵感、研究资料及引文、创作决策与证据摘录，以及整书蓝图的创意、草稿和正式框架。不含模型配置、Agent 分工与档案、任务、提案原件、报告或工作流。请妥善保管备份。</p></div></div>
      <GlassSelect label="选择作品" value={novelId || null} onValueChange={value => setNovelId(value || "")} disabled={!novels.length} options={novels.map(novel => ({ value: novel.id, label: `${novel.title}${novel.archived ? " · 已归档" : ""}` }))} className="novel-glass-select" />
      <GlassSelect label="文件格式" value={exportFormat} onValueChange={value => value && setExportFormat(value as ImportFormat)} options={[{ value: "json", label: "JSON 作品包" }, { value: "zip", label: "ZIP 作品包" }, { value: "markdown", label: "Markdown 正文" }, { value: "txt", label: "TXT 正文" }]} className="novel-glass-select" />
      <button type="button" className="outline-button" disabled={busy || !novelId} onClick={() => void download()}>{busy ? <Loader2 size={14} className="spin"/> : exportFormat === "zip" ? <FileArchive size={14}/> : exportFormat === "markdown" || exportFormat === "txt" ? <FileText size={14}/> : <FileJson size={14}/>}下载文件</button>
      {!novels.length && <p>创建作品后即可导出。</p>}
    </section>
    <section className="backup-section">
      <div className="backup-section-heading"><ArchiveRestore size={18}/><div><strong>导入作品</strong><p>先校验文件并预览内容；确认后会在书架新建副本，不覆盖现有作品。</p></div></div>
      <input className="sr-only" ref={input} type="file" accept=".json,.zip,.md,.markdown,.txt,application/json,application/zip,text/markdown,text/plain" aria-label="选择要导入的作品文件" onChange={event => void choose(event)} tabIndex={-1}/>
      <button type="button" className="backup-upload" disabled={busy} onClick={() => input.current?.click()}><Upload size={22}/><strong>{busy ? "正在校验文件…" : fileName || "选择本机文件"}</strong><span>JSON · ZIP · Markdown · TXT，最大 10 MB</span></button>
      {preview && <div className="backup-preview">
        <div><strong>{preview.title}</strong><span>{preview.volumes ?? 0} 卷 · {preview.chapters} 章 · {preview.entities} 条设定 · {preview.notes} 条灵感</span></div>
        {(preview.research_documents > 0 || preview.research_citations > 0) && <span>{preview.research_documents} 篇研究资料 · {preview.research_citations} 条原文引文</span>}
        {preview.chapter_archives > 0 && <span>{preview.chapter_archives} 条章节删除归档</span>}
        {(preview.chapter_versions > 0 || preview.entity_versions > 0) && <span>{preview.chapter_versions} 个章节版本 · {preview.entity_versions} 个设定版本</span>}
        {preview.world_maps > 0 && <span>{preview.world_maps} 张世界地图，包含图层、区域与关联资料</span>}
        {preview.world_map_versions > 0 && <span>{preview.world_map_versions} 个地图历史版本，恢复为副本时保留</span>}
        {(preview.plot_node_versions > 0 || preview.plot_edge_versions > 0) && <span>{preview.plot_node_versions} 个剧情节点历史 · {preview.plot_edge_versions} 个连线历史，含已删除记录</span>}
        {preview.story_branches > 0 && <span>{preview.story_branches} 个实验分支 · {preview.story_branch_versions} 次分支修订，实验稿与正式稿分开恢复</span>}
        {preview.decision_records > 0 && <span>{preview.decision_records} 条创作决策 · {preview.decision_links} 个关联，原提案和任务仅保留归档引用</span>}
        {preview.plot_levels > 0 && <span>{preview.plot_levels} 个剧情节点等级，保留本书的名称、顺序和样式</span>}
        {preview.blueprints > 0 && <span>{preview.blueprints} 份整书蓝图，保留草稿、审阅结果和正式框架。恢复后需重新分配 Agent 才能生成。</span>}
        {preview.same_title_count > 0 && <p role="status">书架中已有 {preview.same_title_count} 本同名作品；导入仍会创建独立副本。</p>}
        <button type="button" className="outline-button" disabled={busy} onClick={() => void restore()}>{busy ? <Loader2 size={14} className="spin"/> : <ArchiveRestore size={14}/>}确认恢复为新副本</button>
      </div>}
      {(fileName || preview) && <button type="button" className="quiet-button" disabled={busy} onClick={() => { setFile(null); setPreview(null); setFileName(""); setError(""); }}><X size={14}/>清除文件</button>}
      {error && <p className="form-error" role="alert">{error}</p>}
    </section>
  </div>;
}
