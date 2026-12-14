"use client";

import { ChangeEvent, useRef, useState } from "react";
import { ArchiveRestore, Download, FileJson, Loader2, Upload } from "lucide-react";
import { api, Novel } from "@/lib/api";

type BackupPreview = { title: string; chapters: number; entities: number; snapshots: number };

export function BackupPanel({ novels, notify, onRestored }: {
  novels: Novel[];
  notify: (text: string, error?: boolean) => void;
  onRestored: () => Promise<void>;
}) {
  const [novelId, setNovelId] = useState(novels[0]?.id || "");
  const [fileName, setFileName] = useState("");
  const [preview, setPreview] = useState<BackupPreview | null>(null);
  const [payload, setPayload] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const input = useRef<HTMLInputElement>(null);

  async function download() {
    if (!novelId) return;
    setBusy(true); setError("");
    try {
      const response = await fetch(`/api/novels/${encodeURIComponent(novelId)}/backup`, { cache: "no-store" });
      if (!response.ok) {
        const error = await response.json().catch(() => null);
        throw new Error(error?.error?.message || error?.detail || "暂时无法创建备份。");
      }
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = `${(novels.find(novel => novel.id === novelId)?.title || "NovelOS").replace(/[\\/:*?"<>|]/g, "_")}.novelos.json`;
      document.body.append(link); link.click(); link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 30000);
      notify("作品备份已下载。");
    } catch (error) { setError((error as Error).message); }
    finally { setBusy(false); }
  }

  async function choose(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]; event.target.value = "";
    if (!file) return;
    setError(""); setPreview(null); setPayload(null); setFileName("");
    if (file.size > 10 * 1024 * 1024) { setError("备份文件不能超过 10 MB。"); return; }
    try {
      const data = JSON.parse(await file.text());
      if (!data || typeof data !== "object" || data.format !== "novelos-project-backup" || ![1, 2, 3, 4].includes(data.version) || typeof data.novel?.title !== "string" || !Array.isArray(data.chapters)) throw new Error("请选择 NovelOS 导出的完整 JSON 备份。");
      setPayload(data); setFileName(file.name);
      setPreview({ title: data.novel.title, chapters: data.chapters.length, entities: Array.isArray(data.entities) ? data.entities.length : 0, snapshots: Array.isArray(data.snapshots) ? data.snapshots.length : 0 });
    } catch (error) { setError(error instanceof SyntaxError ? "文件不是有效的 JSON 备份。" : (error as Error).message); }
  }

  async function restore() {
    if (!payload) return;
    setBusy(true); setError("");
    try {
      await api("/backups/restore", { method: "POST", body: JSON.stringify(payload) });
      await onRestored(); notify("已恢复为新的作品副本。");
      setPreview(null); setPayload(null); setFileName("");
    } catch (error) { setError((error as Error).message); }
    finally { setBusy(false); }
  }

  return <div className="backup-panel">
    <section className="backup-section">
      <div className="backup-section-heading"><Download size={18}/><div><strong>保存作品备份</strong><p>携带章节、版本历史、设定和灵感。模型密钥不会写入备份。</p></div></div>
      <label>选择作品<select value={novelId} onChange={event => setNovelId(event.target.value)}>{novels.map(novel => <option key={novel.id} value={novel.id}>{novel.title}{novel.archived ? " · 已归档" : ""}</option>)}</select></label>
      <button type="button" className="outline-button" disabled={busy || !novelId} onClick={() => void download()}>{busy ? <Loader2 size={14} className="spin"/> : <FileJson size={14}/>}下载 JSON 备份</button>
      {!novels.length && <p>创建作品后即可保存备份。</p>}
    </section>
    <section className="backup-section">
      <div className="backup-section-heading"><ArchiveRestore size={18}/><div><strong>恢复一个故事</strong><p>导入备份后会在书架新建副本，原作品继续保留。</p></div></div>
      <input className="sr-only" ref={input} type="file" accept="application/json,.json" aria-label="选择作品备份" onChange={event => void choose(event)} tabIndex={-1}/>
      <button type="button" className="backup-upload" disabled={busy} onClick={() => input.current?.click()}><Upload size={22}/><strong>{fileName || "选择本机备份文件"}</strong><span>NovelOS JSON · 最大 10 MB</span></button>
      {preview && <div className="backup-preview"><strong>{preview.title}</strong><span>{preview.chapters} 章 · {preview.entities} 条设定 · {preview.snapshots} 个历史版本</span><button type="button" className="outline-button" disabled={busy} onClick={() => void restore()}>{busy ? <Loader2 size={14} className="spin"/> : <ArchiveRestore size={14}/>}恢复为新副本</button></div>}
      {error && <p className="form-error" role="alert">{error}</p>}
    </section>
  </div>;
}
