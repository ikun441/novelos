"use client";

import { useEffect, useRef, useState } from "react";
import { Archive, ArchiveRestore, ChevronDown, Clock3, FileText, Loader2, RefreshCw } from "lucide-react";
import { AppDialog } from "@/components/workspace-tools";
import { GlassButton } from "@/components/liquid-glass/glass-button";
import { MarkdownContent } from "@/components/markdown-content";
import { api, formatNumber } from "@/lib/api";

type ChapterArchiveSummary = {
  id: string;
  novel_id: string;
  original_chapter_id: string;
  chapter_title: string;
  deleted_at: string;
  revision_count: number;
  snapshot_count: number;
  reference_count: number;
  restorable: boolean;
};

type ArchiveReference = { type: string; label: string; count: number; ids: string[] };
type ArchivedVersion = { id: string; title?: string; content?: string; revision?: number; created_at?: string; summary?: string };
type ChapterArchiveDetail = {
  id: string;
  novel_id: string;
  chapter_title: string;
  deleted_at: string;
  restorable: boolean;
  structure_revision: number;
  chapter: { id: string; title: string; content: string; revision: number; [key: string]: unknown };
  versions: ArchivedVersion[];
  snapshots: ArchivedVersion[];
  references: ArchiveReference[];
};

type ChapterArchivesProps = {
  novelId: string;
  disabled?: boolean;
  onPrepareRestore: () => Promise<void>;
  onRestore: (archiveId: string, structureRevision: number) => Promise<void>;
};

function dateLabel(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" }).format(date);
}

export function ChapterArchives({ novelId, disabled = false, onPrepareRestore, onRestore }: ChapterArchivesProps) {
  const [open, setOpen] = useState(false);
  const [archives, setArchives] = useState<ChapterArchiveSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<ChapterArchiveDetail | null>(null);
  const [loadingList, setLoadingList] = useState(false);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [busy, setBusy] = useState(false);
  const [confirmRestore, setConfirmRestore] = useState(false);
  const [error, setError] = useState("");
  const [dialogInstance, setDialogInstance] = useState(0);
  const activeRef = useRef(true);
  const novelIdRef = useRef(novelId);
  const listRequestRef = useRef(0);
  const detailRequestRef = useRef(0);
  const busyRef = useRef(false);
  novelIdRef.current = novelId;

  useEffect(() => {
    activeRef.current = true;
    return () => {
      activeRef.current = false;
      listRequestRef.current += 1;
      detailRequestRef.current += 1;
    };
  }, [novelId]);

  function isCurrent(expectedNovelId: string, request: number, kind: "list" | "detail") {
    return activeRef.current && novelIdRef.current === expectedNovelId &&
      request === (kind === "list" ? listRequestRef.current : detailRequestRef.current);
  }

  async function loadDetail(archiveId: string, expectedNovelId = novelId) {
    const request = ++detailRequestRef.current;
    setSelectedId(archiveId);
    setDetail(null);
    setLoadingDetail(true);
    setConfirmRestore(false);
    setError("");
    try {
      const result = await api<ChapterArchiveDetail>(`/chapter-archives/${encodeURIComponent(archiveId)}`);
      if (!isCurrent(expectedNovelId, request, "detail")) return;
      if (result.id !== archiveId || result.novel_id !== expectedNovelId || !result.chapter?.id) {
        throw new Error("归档详情与当前作品不匹配，请刷新归档列表。");
      }
      setDetail(result);
    } catch (caught) {
      if (isCurrent(expectedNovelId, request, "detail")) setError((caught as Error).message);
    } finally {
      if (isCurrent(expectedNovelId, request, "detail")) setLoadingDetail(false);
    }
  }

  async function loadArchives(preserveSelection = false) {
    const expectedNovelId = novelId;
    const request = ++listRequestRef.current;
    detailRequestRef.current += 1;
    setLoadingList(true);
    setError("");
    try {
      const response = await api<ChapterArchiveSummary[]>(`/novels/${encodeURIComponent(expectedNovelId)}/chapter-archives`);
      if (!isCurrent(expectedNovelId, request, "list")) return;
      if (!Array.isArray(response)) throw new Error("归档列表格式无效，请重试。");
      const result = response.filter(item => item.novel_id === expectedNovelId);
      setArchives(result);
      const nextId = preserveSelection && result.some(item => item.id === selectedId)
        ? selectedId
        : result[0]?.id || null;
      setSelectedId(nextId);
      if (nextId) void loadDetail(nextId, expectedNovelId);
      else {
        detailRequestRef.current += 1;
        setDetail(null);
        setLoadingDetail(false);
      }
    } catch (caught) {
      if (isCurrent(expectedNovelId, request, "list")) setError((caught as Error).message);
    } finally {
      if (isCurrent(expectedNovelId, request, "list")) setLoadingList(false);
    }
  }

  function openArchives() {
    if (disabled || busyRef.current) return;
    setOpen(true);
    setArchives([]);
    setSelectedId(null);
    setDetail(null);
    setConfirmRestore(false);
    void loadArchives();
  }

  function closeArchives(force = false) {
    if (busyRef.current && !force) {
      setDialogInstance(value => value + 1);
      return;
    }
    listRequestRef.current += 1;
    detailRequestRef.current += 1;
    setOpen(false);
    setConfirmRestore(false);
  }

  async function prepareRestore() {
    if (loadingList || loadingDetail || !detail || detail.novel_id !== novelId || !detail.restorable || !detail.chapter || busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    setError("");
    const expectedNovelId = novelId;
    const expectedArchiveId = detail.id;
    try {
      await onPrepareRestore();
      if (!activeRef.current || novelIdRef.current !== expectedNovelId || selectedId !== expectedArchiveId) return;
      setConfirmRestore(true);
    } catch (caught) {
      if (activeRef.current && novelIdRef.current === expectedNovelId) setError((caught as Error).message);
    } finally {
      busyRef.current = false;
      if (activeRef.current && novelIdRef.current === expectedNovelId) setBusy(false);
    }
  }

  async function restoreArchive() {
    if (loadingList || loadingDetail || !detail || detail.novel_id !== novelId || !detail.restorable || !detail.chapter || busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    setError("");
    const expectedNovelId = novelId;
    const expectedArchiveId = detail.id;
    try {
      await onRestore(expectedArchiveId, detail.structure_revision);
      if (!activeRef.current || novelIdRef.current !== expectedNovelId || selectedId !== expectedArchiveId) return;
      closeArchives(true);
    } catch (caught) {
      if (!activeRef.current || novelIdRef.current !== expectedNovelId) return;
      if ((caught as Error & { status?: number }).status === 409) await loadArchives(true);
      const message = (caught as Error).message;
      setError((caught as Error & { status?: number }).status === 409 ? `恢复未完成：${message}` : message);
    } finally {
      busyRef.current = false;
      if (activeRef.current && novelIdRef.current === expectedNovelId) setBusy(false);
    }
  }

  const selectedSummary = archives.find(item => item.id === selectedId);
  const referenceGroups = detail?.references ?? [];

  return <>
    <GlassButton size="sm" material="tinted" className="chapter-archive-trigger !h-7 !w-7 !min-w-7 !gap-0 !px-0 !rounded-lg" icon={<Archive size={14} />} aria-label="查看章节归档" title="章节归档" disabled={disabled} onClick={openArchives} />
    {open && <AppDialog
      key={dialogInstance}
      title={`章节归档${archives.length ? ` · ${formatNumber(archives.length)}` : ""}`}
      description="查看已归档章节的正文、版本、快照与引用清单；恢复正文、版本和快照，并尽可能安全重建原关联。"
      onClose={closeArchives}
      footer={<>
        <button type="button" className="quiet-button" disabled={busy} onClick={() => closeArchives()}>关闭</button>
        <GlassButton size="sm" material="tinted" className="glass-secondary" icon={loadingList ? <Loader2 className="spin" /> : <RefreshCw />} disabled={busy || loadingList} onClick={() => void loadArchives(true)}>刷新列表</GlassButton>
        {detail && selectedSummary?.restorable && detail.restorable && (confirmRestore ? <>
          <button type="button" className="quiet-button" disabled={busy} onClick={() => setConfirmRestore(false)}>返回</button>
          <GlassButton size="sm" material="tinted" className="glass-primary" icon={busy ? <Loader2 className="spin" /> : <ArchiveRestore />} disabled={busy || loadingList || loadingDetail} onClick={() => void restoreArchive()}>{busy ? "正在恢复…" : "确认恢复章节"}</GlassButton>
        </> : <GlassButton size="sm" material="tinted" className="glass-primary" icon={busy ? <Loader2 className="spin" /> : <ArchiveRestore />} disabled={busy || loadingList || loadingDetail} onClick={() => void prepareRestore()}>{busy ? "正在保存…" : "恢复到目录末尾"}</GlassButton>)}
      </>}
    >
      <div className="chapter-archives-panel grid gap-3 text-[var(--control-text)]" aria-busy={busy || loadingList || loadingDetail}>
        {error && <p className="form-error" role="alert">{error}</p>}
        {loadingList ? <p className="m-0 flex items-center gap-2 py-4 text-xs text-[var(--muted)]" role="status"><Loader2 size={15} className="spin" />正在读取章节归档…</p>
          : archives.length === 0 ? <div className="grid justify-items-center gap-2 rounded-xl border border-[var(--line)] bg-[var(--control-soft)] px-4 py-7 text-center text-xs text-[var(--muted)]"><Archive size={20} /><strong>暂无章节归档</strong><span>删除并归档章节后，可在这里查阅或恢复。</span></div>
            : <div className="chapter-archive-list grid max-h-40 gap-1.5 overflow-auto" aria-label="已归档章节">{archives.map(item => <button type="button" key={item.id} className={`grid gap-1 rounded-xl border px-3 py-2 text-left transition ${item.id === selectedId ? "border-[var(--accent)] bg-[var(--control-soft)]" : "border-[var(--line)] bg-[var(--control-soft)] hover:border-[var(--accent)]"}`} aria-pressed={item.id === selectedId} disabled={busy || loadingList} onClick={() => void loadDetail(item.id)}>
              <span className="flex min-w-0 items-center justify-between gap-2 text-xs"><strong className="truncate">{item.chapter_title || "未命名章节"}</strong><small className="shrink-0 text-[var(--muted)]">{dateLabel(item.deleted_at)}</small></span>
              <span className="flex flex-wrap gap-x-3 text-[10px] text-[var(--muted)]"><span>{formatNumber(item.revision_count)} 个版本</span><span>{formatNumber(item.snapshot_count)} 个快照</span><span>{formatNumber(item.reference_count)} 条历史引用</span>{!item.restorable && <span className="text-amber-600">当前不可恢复</span>}</span>
            </button>)}</div>}

        {selectedSummary && <section className="chapter-archive-detail grid gap-3 border-t border-[var(--line)] pt-3" aria-label="归档章节详情">
          {loadingDetail ? <p className="m-0 flex items-center gap-2 py-3 text-xs text-[var(--muted)]" role="status"><Loader2 size={14} className="spin" />正在读取正文和历史…</p> : detail && <>
            <header className="grid gap-1"><h3 className="m-0 text-sm font-semibold">{detail.chapter.title || detail.chapter_title}</h3><span className="flex items-center gap-1 text-[10px] text-[var(--muted)]"><Clock3 size={12} />归档于 {dateLabel(detail.deleted_at)}</span></header>
            <div className="grid gap-1"><strong className="text-[10px] text-[var(--muted)]">归档正文 · r{detail.chapter.revision}</strong><div className="max-h-52 overflow-auto rounded-xl border border-[var(--line)] bg-[var(--control-soft)] px-3 py-2 text-xs"><MarkdownContent content={detail.chapter.content || "（正文为空）"} /></div></div>
            <div className="chapter-archive-history grid gap-1.5">
              <strong className="text-[10px] text-[var(--muted)]">完整版本历史 · {formatNumber(detail.versions.length)} 条</strong>
              {detail.versions.length ? detail.versions.map((version, index) => <details className="rounded-lg border border-[var(--line)] bg-[var(--control-soft)] px-2.5 py-2" key={version.id || `version-${index}`}><summary className="flex cursor-pointer list-none items-center justify-between gap-2 text-[11px]"><span className="truncate">r{version.revision ?? index + 1} · {version.title || version.summary || "章节版本"}</span><ChevronDown size={13} /></summary><div className="mt-2 grid gap-1.5">{version.created_at && <small className="text-[9px] text-[var(--muted)]">{dateLabel(version.created_at)}</small>}<div className="max-h-40 overflow-auto text-xs"><MarkdownContent content={version.content || "（此版本没有正文）"} /></div></div></details>) : <p className="m-0 text-[10px] text-[var(--muted)]">归档未包含版本记录。</p>}
            </div>
            <div className="chapter-archive-history grid gap-1.5">
              <strong className="text-[10px] text-[var(--muted)]">快照 · {formatNumber(detail.snapshots.length)} 条</strong>
              {detail.snapshots.length ? detail.snapshots.map((snapshot, index) => <details className="rounded-lg border border-[var(--line)] bg-[var(--control-soft)] px-2.5 py-2" key={snapshot.id || `snapshot-${index}`}><summary className="flex cursor-pointer list-none items-center justify-between gap-2 text-[11px]"><span className="truncate"><FileText size={12} className="mr-1 inline" />{snapshot.title || `快照 ${index + 1}`}{snapshot.revision != null ? ` · r${snapshot.revision}` : ""}</span><ChevronDown size={13} /></summary><div className="mt-2 grid gap-1.5">{snapshot.created_at && <small className="text-[9px] text-[var(--muted)]">{dateLabel(snapshot.created_at)}</small>}<div className="max-h-40 overflow-auto text-xs"><MarkdownContent content={snapshot.content || "（快照未包含正文）"} /></div></div></details>) : <p className="m-0 text-[10px] text-[var(--muted)]">没有快照记录。</p>}
            </div>
            <div className="grid gap-1.5"><strong className="text-[10px] text-[var(--muted)]">归档引用清单 · {formatNumber(referenceGroups.reduce((total, reference) => total + reference.count, 0))} 条</strong>
              {referenceGroups.length ? referenceGroups.map((reference, index) => <details className="rounded-lg border border-[var(--line)] bg-[var(--control-soft)] px-2.5 py-2" key={`${reference.type}-${index}`}><summary className="flex cursor-pointer list-none items-center justify-between gap-2 text-[11px]"><span>{reference.label}</span><span className="flex items-center gap-1 text-[var(--muted)]">{formatNumber(reference.count)}<ChevronDown size={12} /></span></summary>{reference.ids.length ? <div className="mt-2 flex flex-wrap gap-1">{reference.ids.map(id => <code className="break-all rounded bg-[var(--control-soft)] px-1.5 py-1 text-[9px]" key={id}>{id}</code>)}</div> : <p className="m-0 mt-2 text-[10px] text-[var(--muted)]">此组没有可展开的 ID。</p>}</details>) : <p className="m-0 text-[10px] text-[var(--muted)]">归档未包含引用清单。</p>}
            </div>
            <p className="m-0 rounded-xl border border-amber-500/20 bg-amber-500/10 px-3 py-2.5 text-[10px] leading-relaxed">恢复会还原章节正文、版本与快照，并尽可能安全重建原有关联。若关联对象已不存在或状态冲突，未恢复的关联会提示核对；归档引用清单可供复查。</p>
          </>}
        </section>}
        {confirmRestore && <p className="m-0 rounded-xl border border-amber-500/20 bg-amber-500/10 px-3 py-2.5 text-[11px] leading-relaxed" role="alert">已先保存当前编辑。确认后将把“{detail?.chapter.title || detail?.chapter_title}”恢复到目录末尾，并还原正文、版本与快照，尽可能安全重建原关联；对象不存在或发生冲突时会提示未恢复。</p>}
      </div>
    </AppDialog>}
  </>;
}
