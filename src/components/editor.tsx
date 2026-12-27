"use client";

import { useCallback, useDeferredValue, useEffect, useRef, useState } from "react";
import Image from "next/image";
import {
  ArrowLeft,
  ArrowRight,
  ArrowDown,
  ArrowUp,
  BookOpen,
  Bold,
  Check,
  ChevronDown,
  Clock3,
  Download,
  Feather,
  FileText,
  History,
  Heading2,
  ImagePlus,
  Italic,
  Link,
  Code,
  Quote,
  List,
  Loader2,
  Maximize2,
  Minimize2,
  Redo2,
  Save,
  Search,
  Sparkles,
  Trash2,
  Undo2,
  X,
} from "lucide-react";
import { GlassButton } from "@/components/liquid-glass/glass-button";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { CreateButton } from "@/components/create-button";
import { GlassTabs } from "@/components/liquid-glass/glass-tabs";
import { MarkdownContent } from "@/components/markdown-content";
import { MarkdownEditor, type MarkdownEditorHandle } from "@/components/markdown-editor";
import { ChapterArchives } from "@/components/chapter-archives";
import { AppDialog } from "@/components/workspace-tools";
import { formatMarkdown, type MarkdownAction } from "@/lib/markdown-edit";
import {
  api,
  Chapter,
  ChapterSearchResult,
  ChapterAssistAction,
  ChapterAssistResult,
  ChapterVersion,
  countWords,
  formatNumber,
  NovelDetail,
  utcOffset,
} from "@/lib/api";

type EditorProps = {
  novelId: string;
  modelConfigured: boolean;
  onExit: () => void;
  onAgent: (novelId: string, chapterId?: string) => void;
  onSaved: () => void;
  notify: (text: string, error?: boolean) => void;
  navigationGuard: React.MutableRefObject<(() => Promise<boolean>) | null>;
};

type EditorSelectionTarget = { text: string; from: number; to: number; surface: "rich" | "text" };
type EditorAssistImage = { id: string; name: string; size: number; dataUrl: string };
type EditorAssistDraft = ChapterAssistResult & { target: EditorSelectionTarget; revision: number; chapterId: string; baseContent: string };
type ChapterDeletionImpact = {
  chapter_id: string;
  novel_id: string;
  chapter_title: string;
  revision: number;
  structure_revision: number;
  impact_token: string;
  can_delete: boolean;
  references: { type: string; label: string; count: number; ids: string[] }[];
  summary: { reference_groups: number; reference_count: number };
};
type ChapterDeletion = {
  chapterId: string;
  title: string;
  phase: "preview" | "confirm" | "deleted";
  impact: ChapterDeletionImpact | null;
  error: string;
  previousIndex?: number;
};

function deletionReferenceCount(impact: ChapterDeletionImpact) {
  return Math.max(impact.summary.reference_count, impact.references.reduce((total, reference) => total + reference.count, 0));
}

function deletionReferenceGroupCount(impact: ChapterDeletionImpact) {
  return Math.max(impact.summary.reference_groups, impact.references.filter(reference => reference.count > 0 || reference.ids.length > 0).length);
}

function hasDeletionReferences(impact: ChapterDeletionImpact) {
  return deletionReferenceCount(impact) > 0 || impact.references.some(reference => reference.ids.length > 0);
}

const assistActions: { value: ChapterAssistAction; label: string }[] = [
  { value: "continue", label: "续写" }, { value: "expand", label: "扩写" },
  { value: "shorten", label: "缩写" }, { value: "rewrite", label: "改写" },
  { value: "style", label: "文风调整" }, { value: "logic", label: "逻辑检查" },
  { value: "character", label: "人物一致性" }, { value: "world", label: "世界观冲突" },
  { value: "emotion", label: "情绪分析" }, { value: "pacing", label: "叙事节奏" },
  { value: "proposal", label: "生成修改提案" },
];

export function Editor({
  novelId,
  modelConfigured,
  onExit,
  onAgent,
  onSaved,
  notify,
  navigationGuard,
}: EditorProps) {
  const [novel, setNovel] = useState<NovelDetail | null>(null);
  const [chapter, setChapter] = useState<Chapter | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [saveStatus, setSaveStatus] = useState("saved");
  const [focus, setFocus] = useState(false);
  const [mobilePanel, setMobilePanel] = useState<"chapters" | "inspector" | null>(null);
  const [tab, setTab] = useState("write");
  const previewContent = useDeferredValue(chapter?.content || "");
  const [fontSize, setFontSize] = useState(18);
  const [history, setHistory] = useState<ChapterVersion[] | null>(null);
  const historyOpen = history !== null;
  const historyButton = useRef<HTMLButtonElement>(null);
  const [selectedSnapshot, setSelectedSnapshot] = useState<ChapterVersion | null>(
    null,
  );
  const [compareVersion, setCompareVersion] = useState(false);
  const [versionLabel, setVersionLabel] = useState("");
  const [editorSelection, setEditorSelection] = useState<EditorSelectionTarget | null>(null);
  const [assistTarget, setAssistTarget] = useState<EditorSelectionTarget | null>(null);
  const [assistAction, setAssistAction] = useState<ChapterAssistAction>("rewrite");
  const [assistInstruction, setAssistInstruction] = useState("");
  const [assistEntityIds, setAssistEntityIds] = useState<string[]>([]);
  const [assistImages, setAssistImages] = useState<EditorAssistImage[]>([]);
  const [assistImagesReading, setAssistImagesReading] = useState(false);
  const [assistImageDropActive, setAssistImageDropActive] = useState(false);
  const [assistDraft, setAssistDraft] = useState<EditorAssistDraft | null>(null);
  const [assistOpen, setAssistOpen] = useState(false);
  const [assistBusy, setAssistBusy] = useState(false);
  const [assistError, setAssistError] = useState("");
  const selectedWorldRule = (novel?.entities ?? []).some(
    entity => assistEntityIds.includes(entity.id) && entity.kind === "世界规则",
  );
  const [suggestionSelection, setSuggestionSelection] = useState<{ from: number; to: number } | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<ChapterSearchResult[]>([]);
  const [pendingSearch, setPendingSearch] = useState<{ chapterId: string; start: number; length: number; title: boolean } | null>(null);
  const [dragChapterId, setDragChapterId] = useState<string | null>(null);
  const [reordering, setReordering] = useState(false);
  const [chapterBusy, setChapterBusy] = useState(false);
  const [deletion, setDeletion] = useState<ChapterDeletion | null>(null);
  const deletionRef = useRef<ChapterDeletion | null>(null);
  const deletionRequestRef = useRef(0);
  const chapterActionRef = useRef<"switch" | "add" | "reorder" | "preview" | "delete" | "refresh" | "restore" | null>(null);
  const novelIdRef = useRef(novelId);
  const editorSessionRef = useRef(0);
  novelIdRef.current = novelId;
  const chapterRef = useRef<Chapter | null>(null);
  const savedRef = useRef<Chapter | null>(null);
  const savingRef = useRef<Promise<boolean> | null>(null);
  const undoRef = useRef<string[]>([]);
  const redoRef = useRef<string[]>([]);
  const [historyTick, setHistoryTick] = useState(0);
  const textRef = useRef<HTMLTextAreaElement>(null);
  const chapterTitleRef = useRef<HTMLInputElement>(null);
  const richRef = useRef<MarkdownEditorHandle>(null);
  const suggestionRef = useRef<HTMLTextAreaElement>(null);
  const assistImageInputRef = useRef<HTMLInputElement>(null);
  const assistImageReadRef = useRef<number | null>(null);
  const assistRequestRef = useRef(0);
  const assistImageSessionRef = useRef(0);
  const [richHistory, setRichHistory] = useState({ undo: false, redo: false });
  const notifyRef = useRef(notify);
  const onSavedRef = useRef(onSaved);
  notifyRef.current = notify;
  onSavedRef.current = onSaved;

  useEffect(() => {
    let active = true;
    editorSessionRef.current += 1;
    chapterActionRef.current = null;
    savingRef.current = null;
    deletionRequestRef.current += 1;
    updateDeletion(null);
    selectChapter(null);
    setNovel(null);
    setLoading(true);
    setLoadError("");
    setChapterBusy(false);
    setReordering(false);
    setSearchQuery("");
    setSearchResults([]);
    api<NovelDetail>(`/novels/${novelId}`)
      .then((data) => {
        if (!active || novelIdRef.current !== novelId) return;
        setNovel(data);
        const current =
          data.chapters.find((item) => item.id === data.last_chapter_id) ||
          data.chapters[0] || null;
        selectChapter(current);
        setLoading(false);
      })
      .catch((error) => {
        if (active) {
          setLoadError(error.message);
          setLoading(false);
        }
      });
    return () => {
      active = false;
      editorSessionRef.current += 1;
    };
  }, [novelId]);

  const save = useCallback(async (source: "editor" | "manual" | "agent" = "editor", force = false, summary = ""): Promise<boolean> => {
    const session = editorSessionRef.current;
    const requestedNovelId = novelIdRef.current;
    if (chapterActionRef.current === "delete" || chapterActionRef.current === "refresh") return false;
    if (savingRef.current) {
      const success = await savingRef.current;
      if (!success) return false;
    }
    if (!isActiveSession(session, requestedNovelId)) return false;
    const current = chapterRef.current;
    const saved = savedRef.current;
    if (current && (current.novel_id !== requestedNovelId || saved?.id !== current.id)) return false;
    if (
      !current ||
      !saved ||
      (!force && current.content === saved.content &&
        current.title === saved.title &&
        current.status === saved.status)
    )
      return true;
    setSaveStatus("saving");
    const operation = (async () => {
      try {
        const updated = await api<Chapter>(`/chapters/${current.id}`, {
          method: "PATCH",
          body: JSON.stringify({
            title: current.title,
            content: current.content,
            status: current.status,
            revision: saved.revision,
            utc_offset: utcOffset(),
            source,
            summary: summary || (source === "manual" ? "手动保存版本" : ""),
          }),
        });
        if (!isActiveSession(session, requestedNovelId) || chapterRef.current?.id !== current.id) return false;
        savedRef.current = updated;
        const latest = chapterRef.current;
        if (latest?.id === updated.id) {
          chapterRef.current = {
            ...latest,
            revision: updated.revision,
            updated_at: updated.updated_at,
          };
          setChapter(chapterRef.current);
        }
        setNovel((previous) =>
          previous
            ? {
                ...previous,
                chapters: previous.chapters.map((item) =>
                  item.id === updated.id ? updated : item,
                ),
              }
            : previous,
        );
        setSaveStatus("saved");
        onSavedRef.current();
        return true;
      } catch (error) {
        if (!isActiveSession(session, requestedNovelId)) return false;
        setSaveStatus("error");
        notifyRef.current((error as Error).message, true);
        return false;
      }
    })();
    savingRef.current = operation;
    const success = await operation;
    if (savingRef.current === operation) savingRef.current = null;
    if (!isActiveSession(session, requestedNovelId)) return false;
    if (!success) return false;
    const latest = chapterRef.current;
    const baseline = savedRef.current;
    if (
      latest &&
      baseline &&
      (latest.content !== baseline.content ||
        latest.title !== baseline.title ||
        latest.status !== baseline.status)
    )
      return save(source, force, summary);
    return true;
  }, []);

  useEffect(() => {
    navigationGuard.current = async () => !chapterActionRef.current && await save();
    return () => {
      navigationGuard.current = null;
    };
  }, [navigationGuard, save]);

  useEffect(() => {
    if (!chapter) return;
    const saved = savedRef.current;
    if (
      saved &&
      chapter.content === saved.content &&
      chapter.title === saved.title &&
      chapter.status === saved.status
    )
      return;
    setSaveStatus("dirty");
    const timeout = setTimeout(() => void save(), 900);
    return () => clearTimeout(timeout);
  }, [chapter, save]);

  useEffect(() => {
    const textarea = textRef.current;
    if (!textarea) return;
    textarea.style.height = "0px";
    textarea.style.height = `${Math.max(550, textarea.scrollHeight)}px`;
  }, [chapter?.content, fontSize, tab]);

  useEffect(() => {
    if (!pendingSearch || tab !== "source" || chapter?.id !== pendingSearch.chapterId) return;
    const frame = requestAnimationFrame(() => {
      const target = pendingSearch.title ? chapterTitleRef.current : textRef.current;
      if (!target) return;
      target.focus({ preventScroll: true });
      target.setSelectionRange(pendingSearch.start, pendingSearch.start + pendingSearch.length);
      setPendingSearch(null);
    });
    return () => cancelAnimationFrame(frame);
  }, [chapter?.id, pendingSearch, tab]);

  useEffect(() => {
    if (!historyOpen) return;
    const trigger = historyButton.current;
    return () => trigger?.focus({ preventScroll: true });
  }, [historyOpen]);

  useEffect(() => {
    const beforeUnload = (event: BeforeUnloadEvent) => {
      const current = chapterRef.current;
      const saved = savedRef.current;
      if (
        current &&
        saved &&
        (current.content !== saved.content ||
          current.title !== saved.title ||
          current.status !== saved.status)
      )
        event.preventDefault();
    };
    const keydown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "s") {
        event.preventDefault();
        void save();
      }
      if (event.key === "Escape" && !event.defaultPrevented) {
        setFocus(false);
        setMobilePanel(null);
      }
    };
    window.addEventListener("beforeunload", beforeUnload);
    window.addEventListener("keydown", keydown);
    return () => {
      window.removeEventListener("beforeunload", beforeUnload);
      window.removeEventListener("keydown", keydown);
    };
  }, [save]);

  function isActiveSession(session: number, requestedNovelId: string) {
    return editorSessionRef.current === session && novelIdRef.current === requestedNovelId;
  }

  function updateDeletion(next: ChapterDeletion | null) {
    deletionRef.current = next;
    setDeletion(next);
  }

  function selectChapter(selected: Chapter | null) {
    chapterRef.current = selected;
    savedRef.current = selected;
    setChapter(selected);
    undoRef.current = [];
    redoRef.current = [];
    setHistoryTick(value => value + 1);
    setRichHistory({ undo: false, redo: false });
    setSaveStatus("saved");
    setMobilePanel(null);
    setSelectedSnapshot(null);
    setHistory(null);
    setPendingSearch(null);
    setEditorSelection(null);
    assistRequestRef.current += 1;
    setAssistOpen(false);
    setAssistBusy(false);
    setAssistDraft(null);
  }

  function edit(patch: Partial<Chapter>, record = true) {
    const current = chapterRef.current;
    if (!current || current.novel_id !== novelIdRef.current || chapterActionRef.current === "delete" || chapterActionRef.current === "refresh" || chapterActionRef.current === "restore") return;
    if (
      record &&
      patch.content !== undefined &&
      patch.content !== current.content
    ) {
      undoRef.current.push(current.content);
      if (undoRef.current.length > 100) undoRef.current.shift();
      redoRef.current = [];
      setHistoryTick((value) => value + 1);
    }
    chapterRef.current = { ...current, ...patch };
    setChapter(chapterRef.current);
  }

  function applyFormat(action: MarkdownAction) {
    if (tab === "write") {
      richRef.current?.format(action);
      return;
    }
    const textarea = textRef.current;
    if (!textarea || !chapterRef.current) return;
    const result = formatMarkdown(chapterRef.current.content, textarea.selectionStart, textarea.selectionEnd, action);
    edit({ content: result.value });
    requestAnimationFrame(() => {
      textarea.focus({ preventScroll: true });
      textarea.setSelectionRange(result.start, result.end);
    });
  }

  function updateEditorSelection(selection: { text: string; from: number; to: number } | null, surface: EditorSelectionTarget["surface"]) {
    setEditorSelection(selection && selection.text.trim() ? { ...selection, surface } : null);
  }

  function openEditorAssist() {
    if (!editorSelection) return;
    assistImageSessionRef.current += 1;
    setAssistTarget(editorSelection);
    setAssistDraft(null);
    setAssistImages([]);
    setSuggestionSelection(null);
    setAssistError("");
    setAssistOpen(true);
  }

  function closeEditorAssist() {
    assistRequestRef.current += 1;
    assistImageSessionRef.current += 1;
    assistImageReadRef.current = null;
    setAssistBusy(false);
    setAssistImages([]);
    setAssistImagesReading(false);
    setAssistImageDropActive(false);
    setAssistOpen(false);
  }

  async function addAssistImages(files: FileList | File[] | null) {
    if (!files?.length) return;
    const imageSession = assistImageSessionRef.current;
    if (!modelConfigured) {
      setAssistError("请先配置模型服务，再附加图片。");
      if (assistImageInputRef.current) assistImageInputRef.current.value = "";
      return;
    }
    if (assistImageReadRef.current === imageSession) {
      setAssistError("上一组图片仍在读取，请稍后再添加。");
      return;
    }
    const selectedFiles = Array.from(files);
    const imageFiles = selectedFiles.filter(file => ["image/png", "image/jpeg", "image/webp"].includes(file.type));
    const errors = selectedFiles
      .filter(file => !["image/png", "image/jpeg", "image/webp"].includes(file.type))
      .map(file => `${file.name}：仅支持 PNG、JPEG、WebP`);
    if (!imageFiles.length) {
      if (errors.length) setAssistError(`图片未添加：${errors.join("；")}`);
      if (assistImageInputRef.current) assistImageInputRef.current.value = "";
      return;
    }
    assistImageReadRef.current = imageSession;
    setAssistImagesReading(true);
    setAssistError("");
    const accepted: EditorAssistImage[] = [];
    let totalBytes = assistImages.reduce((total, image) => total + image.size, 0);
    try {
      for (const file of imageFiles) {
        if (imageSession !== assistImageSessionRef.current) return;
        if (file.size > 2 * 1024 * 1024) {
          errors.push(`${file.name}：单张不能超过 2 MiB`);
          continue;
        }
        if (assistImages.length + accepted.length >= 3) {
          errors.push(`${file.name}：选区辅助最多附加 3 张图片`);
          continue;
        }
        if (totalBytes + file.size > 6 * 1024 * 1024) {
          errors.push(`${file.name}：图片总量不能超过 6 MiB`);
          continue;
        }
        try {
          const dataUrl = await new Promise<string>((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => typeof reader.result === "string" ? resolve(reader.result) : reject(new Error("读取结果无效"));
            reader.onerror = () => reject(new Error("读取失败"));
            reader.readAsDataURL(file);
          });
          if (imageSession !== assistImageSessionRef.current) return;
          await new Promise<void>((resolve, reject) => {
            const preview = new window.Image();
            preview.onload = () => preview.width * preview.height > 20_000_000
              ? reject(new Error("图片像素尺寸不能超过 2000 万"))
              : resolve();
            preview.onerror = () => reject(new Error("无法识别图片内容"));
            preview.src = dataUrl;
          });
          if (imageSession !== assistImageSessionRef.current) return;
          accepted.push({ id: crypto.randomUUID(), name: file.name, size: file.size, dataUrl });
          totalBytes += file.size;
        } catch (error) {
          errors.push(`${file.name}：${(error as Error).message}`);
        }
      }
      if (imageSession !== assistImageSessionRef.current) return;
      if (accepted.length) setAssistImages(current => [...current, ...accepted]);
      if (errors.length) setAssistError(`部分图片未添加：${errors.join("；")}`);
    } finally {
      if (assistImageReadRef.current === imageSession) assistImageReadRef.current = null;
      if (imageSession === assistImageSessionRef.current) {
        setAssistImagesReading(false);
        if (assistImageInputRef.current) assistImageInputRef.current.value = "";
      }
    }
  }

  async function generateEditorAssist() {
    const target = assistTarget;
    if (!target || !chapterRef.current) return;
    if (assistImagesReading) {
      setAssistError("请等待图片读取完成后再生成建议。");
      return;
    }
    if (target.text.length > 20000) {
      setAssistError("选区超过 20,000 个字符，请缩小范围后重试。");
      return;
    }
    const requestId = ++assistRequestRef.current;
    setAssistBusy(true);
    setAssistError("");
    setAssistDraft(null);
    setSuggestionSelection(null);
    if (!(await save())) {
      if (requestId === assistRequestRef.current) setAssistBusy(false);
      return;
    }
    const current = chapterRef.current;
    const baseline = savedRef.current;
    if (!current || !baseline || (target.surface === "text" && !current.content.includes(target.text))) {
      setAssistError("正文或选区已发生变化，请重新选择文字后生成。");
      setAssistBusy(false);
      return;
    }
    const baseContent = current.content;
    try {
      const result = await api<ChapterAssistResult>("/chapters/" + current.id + "/assist", {
        method: "POST",
        body: JSON.stringify({
          action: assistAction,
          revision: baseline.revision,
          selected_text: target.text,
          entity_ids: assistEntityIds,
          instruction: assistInstruction,
          images: assistImages.map(image => ({ data_url: image.dataUrl })),
        }),
      });
      if (requestId !== assistRequestRef.current) return;
      setAssistDraft({ ...result, target, revision: baseline.revision, chapterId: current.id, baseContent });
    } catch (error) {
      if (requestId === assistRequestRef.current) setAssistError((error as Error).message);
    } finally {
      if (requestId === assistRequestRef.current) setAssistBusy(false);
    }
  }

  async function adoptEditorAssist(partial: boolean) {
    const draft = assistDraft;
    const current = chapterRef.current;
    const baseline = savedRef.current;
    if (!draft || !current || current.id !== draft.chapterId || current.content !== draft.baseContent || baseline?.revision !== draft.revision) {
      setAssistError("建议生成后正文已变化。请关闭此窗口，重新选择并生成建议。");
      return;
    }
    const suggestion = suggestionRef.current;
    const selectedText = partial && suggestion
      ? suggestion.value.slice(suggestion.selectionStart, suggestion.selectionEnd)
      : draft.suggestion;
    if (!selectedText.trim()) {
      setAssistError("请先在建议文本中选择要采纳的部分。");
      return;
    }
    const from = draft.action === "continue" ? draft.target.to : draft.target.from;
    const to = draft.target.to;
    if (draft.target.surface === "rich") {
      if (!richRef.current?.replaceRange(from, to, selectedText)) {
        setAssistError("无法将建议插入富文本编辑器，请重新生成后重试。");
        return;
      }
    } else {
      edit({ content: current.content.slice(0, from) + selectedText + current.content.slice(to) });
    }
    const label = assistActions.find(action => action.value === draft.action)?.label || "AI 建议";
    const summary = "采纳编辑器 " + label + (partial ? "（部分）" : "");
    const saved = await save("agent", true, summary);
    if (!saved) {
      setAssistError("建议已放入正文，但版本保存失败；请检查连接后手动保存。");
      return;
    }
    setAssistOpen(false);
    setAssistDraft(null);
    notify(partial ? "已采纳所选建议，并记录为 Agent 版本。" : "已采纳建议，并记录为 Agent 版本。");
  }

  async function switchChapter(next: Chapter): Promise<boolean> {
    if (chapterActionRef.current || deletionRef.current || next.novel_id !== novelIdRef.current) return false;
    const session = editorSessionRef.current;
    chapterActionRef.current = "switch";
    setChapterBusy(true);
    try {
      if (!(await save()) || !isActiveSession(session, novelId)) return false;
      const fresh = await api<NovelDetail>(`/novels/${novelId}`);
      if (!isActiveSession(session, novelId) || !(await save()) || !isActiveSession(session, novelId)) return false;
      const selected = next.id === chapterRef.current?.id ? chapterRef.current : fresh.chapters.find(item => item.id === next.id);
      if (!selected) return false;
      setNovel(fresh);
      selectChapter(selected);
      return true;
    } catch (error) {
      if (isActiveSession(session, novelId)) notifyRef.current((error as Error).message, true);
      return false;
    } finally {
      if (isActiveSession(session, novelId)) {
        chapterActionRef.current = null;
        setChapterBusy(false);
      }
    }
  }

  async function addChapter() {
    if (chapterActionRef.current || deletionRef.current) return;
    const session = editorSessionRef.current;
    chapterActionRef.current = "add";
    setChapterBusy(true);
    try {
      if (!(await save()) || !isActiveSession(session, novelId)) return;
      const next = await api<Chapter>(`/novels/${novelId}/chapters`, {
        method: "POST",
        body: JSON.stringify({
          title: `第 ${(novel?.chapters.length || 0) + 1} 章 · 未命名章节`,
        }),
      });
      if (!isActiveSession(session, novelId)) return;
      onSavedRef.current();
      const fresh = await api<NovelDetail>(`/novels/${novelId}`);
      if (!isActiveSession(session, novelId) || !(await save()) || !isActiveSession(session, novelId)) return;
      setNovel(fresh);
      selectChapter(fresh.chapters.find(item => item.id === next.id) || null);
      notifyRef.current("新章节已创建，让故事继续。");
    } catch (error) {
      if (isActiveSession(session, novelId)) notifyRef.current((error as Error).message, true);
    } finally {
      if (isActiveSession(session, novelId)) {
        chapterActionRef.current = null;
        setChapterBusy(false);
      }
    }
  }

  async function reorderChapters(chapterIds: string[]) {
    if (!novel || chapterActionRef.current || deletionRef.current) return;
    const session = editorSessionRef.current;
    chapterActionRef.current = "reorder";
    setReordering(true);
    setChapterBusy(true);
    try {
      const result = await api<{ structure_revision: number; chapters: Chapter[] }>(`/novels/${novel.id}/chapters/order`, {
        method: "PUT",
        body: JSON.stringify({ structure_revision: novel.structure_revision, chapter_ids: chapterIds }),
      });
      if (!isActiveSession(session, novelId)) return;
      setNovel(current => current ? { ...current, structure_revision: result.structure_revision, chapters: result.chapters } : current);
      onSavedRef.current();
    } catch (error) {
      if (!isActiveSession(session, novelId)) return;
      notifyRef.current((error as Error).message, true);
      try {
        const fresh = await api<NovelDetail>(`/novels/${novelId}`);
        if (isActiveSession(session, novelId)) setNovel(fresh);
      } catch {}
    } finally {
      if (isActiveSession(session, novelId)) {
        chapterActionRef.current = null;
        setChapterBusy(false);
        setReordering(false);
        setDragChapterId(null);
      }
    }
  }

  function closeDeletion() {
    deletionRequestRef.current += 1;
    updateDeletion(null);
  }

  async function previewDeletion() {
    const current = chapterRef.current;
    if (!current || current.novel_id !== novelId || chapterActionRef.current) return;
    const session = editorSessionRef.current;
    const request = ++deletionRequestRef.current;
    chapterActionRef.current = "preview";
    setChapterBusy(true);
    updateDeletion({ chapterId: current.id, title: current.title, phase: "preview", impact: null, error: "" });
    try {
      if (!(await save())) {
        if (isActiveSession(session, novelId) && request === deletionRequestRef.current) {
          updateDeletion({ chapterId: current.id, title: current.title, phase: "preview", impact: null, error: "当前编辑尚未保存，已停止删除。请保存成功后重新检查。" });
        }
        return;
      }
      if (!isActiveSession(session, novelId) || request !== deletionRequestRef.current) return;
      const impact = await api<ChapterDeletionImpact>(`/chapters/${current.id}/deletion-impact`);
      if (!isActiveSession(session, novelId) || request !== deletionRequestRef.current) return;
      if (impact.novel_id !== novelId || impact.chapter_id !== chapterRef.current?.id) throw new Error("章节已变化，请重新检查删除影响。");
      if (impact.revision !== savedRef.current?.revision || impact.structure_revision !== novel?.structure_revision) {
        if (!isActiveSession(session, novelId) || request !== deletionRequestRef.current || !(await save())) return;
        const fresh = await api<NovelDetail>("/novels/" + novelId);
        if (!isActiveSession(session, novelId) || request !== deletionRequestRef.current) return;
        const canonicalChapter = fresh.chapters.find(item => item.id === current.id);
        setNovel(fresh);
        if (!canonicalChapter) {
          const fallback = fresh.chapters.find(item => item.id === fresh.last_chapter_id) || fresh.chapters[0] || null;
          selectChapter(fallback);
          closeDeletion();
          notifyRef.current("此章节已在其他位置移出目录，已重新加载作品。");
          return;
        }
        selectChapter(canonicalChapter);
        updateDeletion({ chapterId: canonicalChapter.id, title: canonicalChapter.title, phase: "preview", impact: null, error: "作品或章节已在其他位置更新；已载入最新内容，请重新检查删除影响。" });
        return;
      }
      updateDeletion({ chapterId: current.id, title: impact.chapter_title, phase: "preview", impact, error: "" });
    } catch (error) {
      if (isActiveSession(session, novelId) && request === deletionRequestRef.current) {
        updateDeletion({ chapterId: current.id, title: current.title, phase: "preview", impact: null, error: (error as Error).message });
      }
    } finally {
      if (isActiveSession(session, novelId)) {
        chapterActionRef.current = null;
        setChapterBusy(false);
      }
    }
  }

  async function refreshAfterDeletion(target: ChapterDeletion, previousIndex: number) {
    const session = editorSessionRef.current;
    chapterActionRef.current = "refresh";
    setChapterBusy(true);
    try {
      const fresh = await api<NovelDetail>(`/novels/${novelId}`);
      if (!isActiveSession(session, novelId)) return;
      if (fresh.chapters.some(item => item.id === target.chapterId)) throw new Error("章节目录尚未同步，请稍后重试。");
      setNovel(fresh);
      selectChapter(fresh.chapters[Math.min(Math.max(previousIndex, 0), fresh.chapters.length - 1)] || null);
      setSearchResults([]);
      closeDeletion();
      notifyRef.current("章节已移出正文目录，正文与完整版本历史已归档。");
    } catch (error) {
      if (isActiveSession(session, novelId)) {
        updateDeletion({ ...target, phase: "deleted", error: `章节已删除，但目录刷新失败：${(error as Error).message} 请重试刷新，不会再次删除。` });
      }
    } finally {
      if (isActiveSession(session, novelId)) {
        chapterActionRef.current = null;
        setChapterBusy(false);
      }
    }
  }

  async function deleteChapter() {
    const target = deletionRef.current;
    const impact = target?.impact;
    if (!target || target.phase !== "confirm" || !impact || chapterActionRef.current) return;
    const session = editorSessionRef.current;
    const request = deletionRequestRef.current;
    chapterActionRef.current = "preview";
    setChapterBusy(true);
    try {
      if (!(await save())) throw new Error("当前编辑尚未保存，已停止删除。");
      if (!isActiveSession(session, novelId) || request !== deletionRequestRef.current) return;
      if (impact.novel_id !== novelId || chapterRef.current?.id !== target.chapterId) throw new Error("当前章节已变化，请重新检查删除影响。");
      if (savedRef.current?.revision !== impact.revision || novel?.structure_revision !== impact.structure_revision) {
        throw new Error("正文或章节顺序已更新，请重新检查删除影响后确认。");
      }
      chapterActionRef.current = "delete";
      const params = new URLSearchParams({ revision: String(impact.revision), structure_revision: String(impact.structure_revision), impact_token: impact.impact_token, policy: "unlink_archive", confirmed: "true" });
      await api<void>(`/chapters/${target.chapterId}?${params}`, { method: "DELETE" });
      if (!isActiveSession(session, novelId)) return;
      const previousIndex = novel?.chapters.findIndex(item => item.id === target.chapterId) ?? 0;
      selectChapter(null);
      setNovel(previous => previous ? { ...previous, chapters: previous.chapters.filter(item => item.id !== target.chapterId) } : previous);
      setSearchResults([]);
      updateDeletion({ ...target, phase: "deleted", error: "", previousIndex });
      onSavedRef.current();
      await refreshAfterDeletion(deletionRef.current || target, previousIndex);
    } catch (error) {
      if (!isActiveSession(session, novelId)) return;
      if (request === deletionRequestRef.current) {
        updateDeletion({ ...target, phase: "preview", impact: null, error: `${(error as Error).message} 请重新检查后再确认。` });
      } else {
        notifyRef.current((error as Error).message, true);
      }
    } finally {
      if (isActiveSession(session, novelId)) {
        chapterActionRef.current = null;
        setChapterBusy(false);
      }
    }
  }

  async function prepareArchiveRestore() {
    if (chapterActionRef.current) throw new Error("编辑器正在处理其他操作，请稍后再试。");
    const session = editorSessionRef.current;
    chapterActionRef.current = "restore";
    setChapterBusy(true);
    try {
      if (chapterRef.current && !(await save())) throw new Error("当前编辑尚未保存，已停止恢复。请保存成功后重试。");
      if (!isActiveSession(session, novelId)) throw new Error("作品已切换，请重新打开章节归档。");
    } finally {
      if (isActiveSession(session, novelId)) {
        chapterActionRef.current = null;
        setChapterBusy(false);
      }
    }
  }

  async function restoreArchivedChapter(archiveId: string, structureRevision: number) {
    if (chapterActionRef.current) throw new Error("编辑器正在处理其他操作，请稍后再试。");
    const session = editorSessionRef.current;
    const requestedNovelId = novelId;
    chapterActionRef.current = "restore";
    setChapterBusy(true);
    try {
      if (chapterRef.current && !(await save())) throw new Error("当前编辑尚未保存，已停止恢复。请保存成功后重试。");
      if (!isActiveSession(session, requestedNovelId)) throw new Error("作品已切换，已取消本次恢复。");

      const refreshForConflict = async () => {
        const fresh = await api<NovelDetail>(`/novels/${requestedNovelId}`);
        if (!isActiveSession(session, requestedNovelId)) return;
        const activeChapterId = chapterRef.current?.id;
        const selected = fresh.chapters.find(item => item.id === activeChapterId) ||
          fresh.chapters.find(item => item.id === fresh.last_chapter_id) || fresh.chapters[0] || null;
        setNovel(fresh);
        selectChapter(selected);
      };

      if (novel?.structure_revision !== structureRevision) {
        await refreshForConflict();
        throw Object.assign(new Error("章节目录已变化，作品已刷新。请重新打开归档并确认恢复。"), { status: 409 });
      }

      const response = await fetch(`/api/chapter-archives/${encodeURIComponent(archiveId)}/restore?confirmed=true&structure_revision=${encodeURIComponent(String(structureRevision))}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        cache: "no-store",
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        const message = typeof payload?.error?.message === "string" ? payload.error.message
          : typeof payload?.detail === "string" ? payload.detail
            : response.status === 409 ? "章节目录已变化，作品已刷新。请重新打开归档并确认恢复。"
              : "暂时无法恢复章节，请稍后重试。";
        if (response.status === 409) await refreshForConflict();
        throw Object.assign(new Error(message), { status: response.status });
      }

      const restored = payload as { chapter_id: string; archive_id: string; title: string; restoration_warnings?: string[] };
      if (!isActiveSession(session, requestedNovelId)) throw new Error("作品已切换，已停止更新当前编辑器。");
      onSavedRef.current();
      let fresh: NovelDetail;
      try {
        fresh = await api<NovelDetail>(`/novels/${requestedNovelId}`);
      } catch (error) {
        if (isActiveSession(session, requestedNovelId)) {
          notifyRef.current(`章节已恢复，但作品目录刷新失败：${(error as Error).message} 请重新打开作品查看。`, true);
        }
        return;
      }
      if (!isActiveSession(session, requestedNovelId)) throw new Error("作品已切换，已停止更新当前编辑器。");
      const restoredChapter = fresh.chapters.find(item => item.id === restored.chapter_id);
      setNovel(fresh);
      if (restoredChapter) {
        selectChapter(restoredChapter);
      } else {
        const fallback = fresh.chapters.find(item => item.id === fresh.last_chapter_id) || fresh.chapters[0] || null;
        selectChapter(fallback);
        notifyRef.current("章节恢复已完成，作品目录暂未返回恢复章节；请重新打开作品确认。", true);
        return;
      }
      setSearchResults([]);
      const warnings = restored.restoration_warnings ?? [];
      notifyRef.current("章节正文、版本与快照已恢复到目录末尾。" + warnings.slice(0, 2).join("") +
        (warnings.length > 2 ? "其余未恢复的关联请对照归档核对。" : ""));
    } finally {
      if (isActiveSession(session, requestedNovelId)) {
        chapterActionRef.current = null;
        setChapterBusy(false);
      }
    }
  }

  function moveChapter(chapterId: string, targetId: string) {
    if (!novel || chapterId === targetId) return;
    const ids = novel.chapters.map(item => item.id);
    const from = ids.indexOf(chapterId);
    const to = ids.indexOf(targetId);
    if (from < 0 || to < 0) return;
    ids.splice(from, 1);
    ids.splice(to, 0, chapterId);
    void reorderChapters(ids);
  }

  async function searchNovel(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (chapterActionRef.current || deletionRef.current) return;
    const session = editorSessionRef.current;
    const query = searchQuery.trim();
    if (!query) { setSearchResults([]); return; }
    try {
      const result = await api<{ results: ChapterSearchResult[] }>(`/novels/${novelId}/search?q=${encodeURIComponent(query)}`);
      if (!isActiveSession(session, novelId) || chapterActionRef.current || deletionRef.current) return;
      setSearchResults(result.results);
      if (!result.results.length) notify("没有找到匹配内容。");
    } catch (error) { if (isActiveSession(session, novelId)) notifyRef.current((error as Error).message, true); }
  }

  async function openSearchResult(result: ChapterSearchResult) {
    if (chapterActionRef.current || deletionRef.current) return;
    const target = novel?.chapters.find(item => item.id === result.chapter_id);
    if (!target) return;
    if (target.id !== chapter?.id && !(await switchChapter(target))) return;
    setPendingSearch({
      chapterId: result.chapter_id,
      start: result.match_index,
      length: result.match_length,
      title: result.matched_title,
    });
    setTab("source");
  }

  function undo() {
    const content = undoRef.current.pop();
    if (content === undefined || !chapterRef.current) return;
    redoRef.current.push(chapterRef.current.content);
    edit({ content }, false);
    setHistoryTick((value) => value + 1);
  }

  function redo() {
    const content = redoRef.current.pop();
    if (content === undefined || !chapterRef.current) return;
    undoRef.current.push(chapterRef.current.content);
    edit({ content }, false);
    setHistoryTick((value) => value + 1);
  }

  async function markSelectedVersion() {
    if (!chapter || !selectedSnapshot || !versionLabel.trim() || !(await save())) return;
    try {
      const marked = await api<ChapterVersion>(`/chapters/${chapter.id}/versions/${selectedSnapshot.id}/mark`, {
        method: "PUT",
        body: JSON.stringify({ revision: savedRef.current?.revision, label: versionLabel.trim() }),
      });
      const versions = await api<ChapterVersion[]>(`/chapters/${chapter.id}/history`);
      setHistory(versions);
      setSelectedSnapshot(marked);
      notify("版本标记已保存。");
    } catch (error) { notify((error as Error).message, true); }
  }

  async function restoreSelectedVersion() {
    if (!chapter || !selectedSnapshot || !(await save())) return;
    try {
      const restored = await api<Chapter>(`/chapters/${chapter.id}/versions/${selectedSnapshot.id}/restore`, {
        method: "POST",
        body: JSON.stringify({ revision: savedRef.current?.revision }),
      });
      chapterRef.current = restored;
      savedRef.current = restored;
      setChapter(restored);
      setNovel(current => current ? { ...current, chapters: current.chapters.map(item => item.id === restored.id ? restored : item) } : current);
      const versions = await api<ChapterVersion[]>(`/chapters/${chapter.id}/history`);
      setHistory(versions);
      setSelectedSnapshot(versions[0] || null);
      setCompareVersion(false);
      onSavedRef.current();
      notify(`已恢复第 ${selectedSnapshot.revision} 版，并创建新版本。`);
    } catch (error) { notify((error as Error).message, true); }
  }

  function closeHistory() {
    setHistory(null);
    setSelectedSnapshot(null);
  }

  async function openHistory() {
    if (!chapter || !(await save())) return;
    try {
    setHistory(await api<ChapterVersion[]>(`/chapters/${chapter.id}/history`));
    setCompareVersion(false);
    setVersionLabel("");
    } catch (error) {
      notify((error as Error).message, true);
    }
  }

  const deletionDialog = deletion && (
    <AppDialog
      title={deletion.phase === "confirm" ? "确认归档并删除章节" : deletion.phase === "deleted" ? "章节已归档" : "删除章节 · 影响预览"}
      description={deletion.phase === "confirm"
        ? deletion.impact && hasDeletionReferences(deletion.impact)
          ? "请复核引用清理范围；确认后章节从本书目录移除，正文与完整历史归档。"
          : "未发现活动引用；仍需确认归档章节并从本书目录移除。"
        : deletion.phase === "deleted"
          ? "归档已完成，正在重新读取作品目录。"
          : "当前章节已先保存。检查本书中引用后，再选择取消或解除关联并归档。"}
      onClose={closeDeletion}
      footer={<>
        <button type="button" className="quiet-button" disabled={chapterBusy} onClick={closeDeletion}>{deletion.phase === "deleted" ? "关闭" : "取消"}</button>
        {deletion.phase === "deleted" ? (
          <GlassButton size="sm" material="tinted" className="glass-secondary" disabled={chapterBusy} onClick={() => { if (!chapterActionRef.current) void refreshAfterDeletion(deletion, deletion.previousIndex ?? 0); }}>重新加载目录</GlassButton>
        ) : deletion.impact ? (
          <GlassButton size="sm" material="tinted" className="glass-primary chapter-delete-confirm" disabled={chapterBusy} icon={chapterBusy ? <Loader2 className="spin" /> : <Trash2 />} onClick={() => {
            if (deletion.phase === "confirm") return deleteChapter();
            if (!chapterActionRef.current) updateDeletion({ ...deletion, phase: "confirm" });
          }}>{chapterBusy ? (deletion.phase === "confirm" ? "正在归档…" : "正在检查…") : deletion.phase === "confirm" ? hasDeletionReferences(deletion.impact) ? "确认解除关联并归档" : "确认归档并移除" : hasDeletionReferences(deletion.impact) ? "解除关联并归档" : "继续并确认归档"}</GlassButton>
        ) : (
          <GlassButton size="sm" material="tinted" className="glass-secondary" disabled={chapterBusy} onClick={() => previewDeletion()}>{chapterBusy ? "正在检查…" : "重新检查"}</GlassButton>
        )}
      </>}
    >
      <div className="chapter-delete-dialog grid gap-3 text-[var(--control-text)]" aria-busy={chapterBusy}>
        <div className="chapter-delete-target flex items-center gap-2 rounded-xl border border-[var(--line)] bg-[var(--control-soft)] px-3 py-2.5 text-xs"><FileText size={16} /><strong>{deletion.title || "未命名章节"}</strong></div>
        {chapterBusy && <p className="chapter-delete-progress m-0 flex items-center gap-2 text-[11px] text-[var(--muted)]" role="status"><Loader2 size={14} className="spin" />{deletion.phase === "deleted" ? "正在刷新作品目录…" : deletion.phase === "confirm" ? "正在保存并归档章节…" : "正在保存当前编辑并检查引用…"}</p>}
        {deletion.error && <p className="form-error" role="alert">{deletion.error}</p>}
        {deletion.phase === "deleted" && <p className="chapter-delete-warning m-0 rounded-xl border border-emerald-500/20 bg-emerald-500/10 px-3 py-2.5 text-[11px] leading-relaxed">正文、全部快照和完整版本历史已归档；重新加载后可继续编辑其他章节，或新增章节。</p>}
        {deletion.impact && <>
          <div className="chapter-delete-impact-summary flex flex-wrap gap-2 text-[10px] text-[var(--muted)]">
            <span className="rounded-lg bg-[var(--control-soft)] px-2 py-1">引用来源 <strong className="text-[var(--control-text)]">{formatNumber(deletionReferenceGroupCount(deletion.impact))}</strong> 组</span>
            <span className="rounded-lg bg-[var(--control-soft)] px-2 py-1">活动引用 <strong className="text-[var(--control-text)]">{formatNumber(deletionReferenceCount(deletion.impact))}</strong> 处</span>
            <span className="rounded-lg bg-[var(--control-soft)] px-2 py-1">正文版本 <strong className="text-[var(--control-text)]">v{deletion.impact.revision}</strong></span>
          </div>
          {hasDeletionReferences(deletion.impact) ? <>
            <p className="chapter-delete-warning m-0 rounded-xl border border-amber-500/20 bg-amber-500/10 px-3 py-2.5 text-[11px] leading-relaxed">{deletion.phase === "deleted" ? <>已解除 {formatNumber(deletionReferenceCount(deletion.impact))} 处活动引用；章节标题、正文、全部快照和完整版本历史已归档。</> : deletion.phase === "confirm" ? <>确认处理结果：将解除 {formatNumber(deletionReferenceCount(deletion.impact))} 处活动引用，并保留章节标题、正文、全部快照和完整版本历史。</> : "归档将解除以下活动引用，并保留章节标题、正文、全部快照和完整版本历史。"}</p>
          </> : <p className="chapter-delete-warning m-0 rounded-xl border border-amber-500/20 bg-amber-500/10 px-3 py-2.5 text-[11px] leading-relaxed">{deletion.phase === "deleted" ? "未发现需要解除的活动引用；正文、全部快照和完整版本历史已归档。" : "未发现需要解除的活动引用。确认后章节会从本书目录移除，正文、全部快照和完整版本历史会归档保留。"}</p>}
          <div className="chapter-delete-references grid max-h-64 gap-1.5 overflow-auto" aria-label="章节引用来源及关联 ID">
            {deletion.impact.references.length ? deletion.impact.references.map((reference, index) => <details className="chapter-delete-reference" key={reference.type + "-" + index}>
              <summary className="flex cursor-pointer list-none items-center justify-between gap-2 rounded-lg border border-[var(--line)] bg-[var(--control-soft)] px-2.5 py-2 text-[11px]"><span className="grid min-w-0 gap-1"><span className="truncate">{reference.label}</span><small className="text-[9px] text-[var(--muted)]">{formatNumber(reference.count)} 处 · {formatNumber(reference.ids.length)} 个 ID 可核对</small></span><ChevronDown size={14} /></summary>
              {reference.ids.length > 0 ? <div className="chapter-delete-reference-ids mt-2 flex flex-wrap gap-1.5">{reference.ids.map(id => <code className="break-all rounded bg-[var(--control-soft)] px-1.5 py-1 text-[9px]" key={id}>{id}</code>)}{reference.count > reference.ids.length && <small className="w-full text-[9px] text-[var(--muted)]">还有 {formatNumber(reference.count - reference.ids.length)} 个未在预览中展开</small>}</div> : <p className="m-0 px-2 py-1.5 text-[10px] text-[var(--muted)]">此组未返回关联 ID。</p>}
            </details>) : <p>没有关联来源。</p>}
          </div>
          {deletion.phase === "confirm" && <p className="chapter-delete-note m-0 text-[10px] leading-relaxed text-[var(--muted)]">确认后活动章节记录将移除，归档中可复核正文与版本历史。其余章节会保留并整理顺序；删除最后一章后仍可新增章节。</p>}
        </>}
      </div>
    </AppDialog>
  );

  if (loading || (novel && novel.id !== novelId))
    return (
      <div className="loading-state">
        <Loader2 className="spin" />
        <p>正在打开你的故事…</p>
      </div>
    );
  if (loadError || !novel)
    return (
      <div className="empty-state">
        <BookOpen />
        <h2>暂时无法打开作品</h2>
        <p>{loadError}</p>
        <GlassButton onClick={onExit}>返回工作台</GlassButton>
      </div>
    );
  if (!chapter)
    return (
      <div className="editor-workspace">
        <div className="editor-topbar"><button type="button" className="quiet-button" disabled={chapterBusy} onClick={onExit}><ArrowLeft size={16} /><span>{novel.title}</span></button></div>
        <div className="empty-state chapter-empty-state">
          {chapterBusy ? <Loader2 className="spin" /> : <Feather />}
          <h2>{chapterBusy ? "正在整理章节…" : novel.chapters.length ? "重新打开你的故事" : "下一章，从这里开始"}</h2>
          <p>{novel.chapters.length ? "章节已更新，重新加载目录后继续写作。" : "这本作品暂时没有章节，添加一章就能继续写作。"}</p>
          <div className="flex flex-wrap justify-center gap-2">
            {novel.chapters.length ? <GlassButton size="sm" material="tinted" className="glass-secondary" disabled={chapterBusy || !!deletion} onClick={() => { if (!chapterActionRef.current) void refreshAfterDeletion({ chapterId: "", title: "", phase: "deleted", impact: null, error: "" }, 0); }}>重新加载目录</GlassButton> : <CreateButton size="sm" disabled={chapterBusy || !!deletion} onClick={() => addChapter()}>添加新章节</CreateButton>}
            <ChapterArchives key={novelId} novelId={novelId} disabled={chapterBusy || !!deletion} onPrepareRestore={prepareArchiveRestore} onRestore={restoreArchivedChapter} />
          </div>
          {deletion?.phase === "deleted" && deletion.error && <p className="form-error" role="alert">{deletion.error}</p>}
        </div>
        {deletionDialog}
      </div>
    );

  const wordCount = countWords(chapter.content);
  const volumeTitles = novel.chapter_volumes ?? {};
  const showVolumes = Object.keys(volumeTitles).length > 0;
  const currentIndex = novel.chapters.findIndex(
    (item) => item.id === chapter.id,
  );
  void historyTick;

  return (
    <div className={`editor-workspace ${focus ? "focus-mode" : ""} ${tab === "split" ? "editor-split" : ""}`}>
      <div className="editor-topbar" inert={historyOpen}>
        <button className="quiet-button" aria-label={`返回工作台 · ${novel.title}`} disabled={chapterBusy} onClick={onExit}>
          <ArrowLeft size={16} />
          <span>{novel.title}</span>
        </button>
        <div className="editor-view-tabs">
          <button
            className="icon-button mobile-chapter-toggle"
            aria-label="章节目录"
            aria-expanded={mobilePanel === "chapters"}
            aria-controls="editor-chapters"
            onClick={() => setMobilePanel(current => current === "chapters" ? null : "chapters")}
          >
            <List size={17} />
          </button>
          <GlassTabs
            aria-label="编辑器视图"
            value={tab}
            onValueChange={value => { setMobilePanel(null); setTab(value); setEditorSelection(null); }}
            options={[
              { value: "write", label: "写作" },
              { value: "source", label: "源码" },
              { value: "split", label: "分栏" },
              { value: "preview", label: "阅读" },
            ]}
          />
          <button
            className="icon-button mobile-inspector-toggle"
            aria-label="创作伴侣"
            aria-expanded={mobilePanel === "inspector"}
            aria-controls="editor-inspector"
            onClick={() => setMobilePanel(current => current === "inspector" ? null : "inspector")}
          >
            <Sparkles size={17} />
          </button>
        </div>
        <div className="editor-top-actions">
          <span className={`save-state ${saveStatus}`} aria-live="polite">
            {saveStatus === "saving" ? (
              <Loader2 size={13} className="spin" />
            ) : saveStatus === "saved" ? (
              <Check size={13} />
            ) : (
              <Clock3 size={13} />
            )}
            {saveStatus === "saved"
              ? "已保存"
              : saveStatus === "saving"
                ? "保存中"
                : saveStatus === "error"
                  ? "保存失败"
                  : "未保存"}
          </span>
          <button className="icon-button" aria-label="手动保存版本" title="手动保存一个版本" disabled={saveStatus === "saving" || chapterBusy || !!deletion} onClick={() => void save("manual", true)}>
            <Save size={16} />
          </button>
          <button
            className="icon-button"
            aria-label={focus ? "退出专注模式" : "专注模式"}
            title="专注模式 · Esc 退出"
            onClick={() => { setMobilePanel(null); setFocus(!focus); }}
          >
            {focus ? <Minimize2 size={17} /> : <Maximize2 size={17} />}
          </button>
          <a
            className="icon-button"
            aria-label="导出本书"
            title="导出 Markdown"
            href={`/api/novels/${novelId}/export`}
            onClick={async (event) => {
              event.preventDefault();
              if (await save())
                window.location.assign(`/api/novels/${novelId}/export`);
            }}
          >
            <Download size={17} />
          </a>
        </div>
      </div>
      <div className="editor-layout" inert={historyOpen}>
        <aside id="editor-chapters" className={`chapter-sidebar ${mobilePanel === "chapters" ? "show" : ""}`}>
          <div className="chapter-list-title">
            <span>
              <List size={15} />
              章节目录 <small>{novel.chapters.length}</small>
            </span>
            <CreateButton
              size="sm"
              className="chapter-create-icon !h-7 !w-7 !px-0"
              disabled={chapterBusy || !!deletion}
              onClick={() => void addChapter()}
              aria-label="新增章节"
            />
            <ChapterArchives key={novelId} novelId={novelId} disabled={chapterBusy || !!deletion} onPrepareRestore={prepareArchiveRestore} onRestore={restoreArchivedChapter} />
          </div>
          <form className="chapter-search-form" onSubmit={event => void searchNovel(event)}>
            <Search size={14} />
            <input aria-label="全文搜索" value={searchQuery} maxLength={200} onChange={event => setSearchQuery(event.target.value)} placeholder="搜索本书正文" />
            <button type="submit" aria-label="搜索"><ArrowRight size={13} /></button>
          </form>
          {searchResults.length > 0 && <div className="chapter-search-results" aria-label="搜索结果">
            <div className="chapter-search-results-head"><span>搜索结果</span><button type="button" onClick={() => setSearchResults([])}>收起</button></div>
            {searchResults.map((result, index) => <button key={`${result.chapter_id}-${result.position}-${index}`} type="button" onClick={() => void openSearchResult(result)}>
              <strong>{result.chapter_title}</strong><small>{result.snippet}</small>
            </button>)}
          </div>}
          <div className="chapter-items">
            {novel.chapters.map((item, index) => (
              <div
                key={item.id}
                className={`chapter-item-row ${dragChapterId === item.id ? "dragging" : ""}`}
                draggable={!chapterBusy && !deletion}
                onDragStart={event => { setDragChapterId(item.id); event.dataTransfer.effectAllowed = "move"; event.dataTransfer.setData("text/plain", item.id); }}
                onDragOver={event => event.preventDefault()}
                onDrop={event => { event.preventDefault(); const dragged = event.dataTransfer.getData("text/plain") || dragChapterId; if (dragged) moveChapter(dragged, item.id); }}
                onDragEnd={() => setDragChapterId(null)}
              >
                <button
                  type="button"
                  className={`chapter-item ${item.id === chapter.id ? "active" : ""}`}
                  disabled={chapterBusy || !!deletion}
                  onClick={() => void switchChapter(item)}
                  aria-current={item.id === chapter.id ? "page" : undefined}
                  title="拖动排序；也可用右侧箭头调整"
                >
                  <span className="chapter-number">{String(index + 1).padStart(2, "0")}</span>
                  <span>
                    <strong>{item.id === chapter.id ? chapter.title : item.title}</strong>
                    <small>
                      {formatNumber(countWords(item.id === chapter.id ? chapter.content : item.content))} 字 <span className={`chapter-dot ${item.status === "已完成" ? "green" : ""}`} /> {item.id === chapter.id ? chapter.status : item.status}
                      {showVolumes && <span className="chapter-volume" title={volumeTitles[item.id] ?? "未分卷"}>{volumeTitles[item.id] ?? "未分卷"}</span>}
                    </small>
                  </span>
                </button>
                <span className="chapter-order-actions">
                  <button type="button" aria-label={`上移${item.title}`} title="上移章节" disabled={index === 0 || reordering || chapterBusy || !!deletion} onClick={() => moveChapter(item.id, novel.chapters[index - 1]?.id)}><ArrowUp size={12} /></button>
                  <button type="button" aria-label={`下移${item.title}`} title="下移章节" disabled={index === novel.chapters.length - 1 || reordering || chapterBusy || !!deletion} onClick={() => moveChapter(item.id, novel.chapters[index + 1]?.id)}><ArrowDown size={12} /></button>
                </span>
              </div>
            ))}
          </div>
          <CreateButton
            className="chapter-create-action w-full justify-center"
            disabled={chapterBusy || !!deletion}
            onClick={() => void addChapter()}
          >
            添加新章节
          </CreateButton>
          <div className="chapter-summary">
            <BookOpen size={18} />
            <span>
              每一章，都是新的可能。
              <small>
                全书{" "}
                {shortCount(
                  novel.chapters.reduce(
                    (sum, item) =>
                      sum +
                      countWords(
                        item.id === chapter.id ? chapter.content : item.content,
                      ),
                    0,
                  ),
                )}{" "}
                字
              </small>
            </span>
          </div>
        </aside>
          <section className="manuscript-panel" inert={chapterActionRef.current === "delete" || chapterActionRef.current === "refresh" || chapterActionRef.current === "restore"}>
          <div className="writing-toolbar">
            <div>
              <span className="toolbar-label">
                <Feather size={15} />
                正文编辑
              </span>
              <span className="toolbar-divider" />
              <button
                className="icon-button"
                aria-label="撤销"
                title="撤销"
                onClick={() => tab === "write" ? richRef.current?.undo() : undo()}
                disabled={tab === "write" ? !richHistory.undo : !undoRef.current.length}
              >
                <Undo2 size={16} />
              </button>
              <button
                className="icon-button"
                aria-label="重做"
                title="重做"
                onClick={() => tab === "write" ? richRef.current?.redo() : redo()}
                disabled={tab === "write" ? !richHistory.redo : !redoRef.current.length}
              >
                <Redo2 size={16} />
              </button>
            </div>
            <div>
              <div className="font-size-label">
                <span>字号</span>
                <GlassSelect label={<span className="sr-only">编辑器字号</span>} value={String(fontSize)} onValueChange={value => value && setFontSize(Number(value))} options={[16, 18, 20, 22].map(size => ({ value: String(size), label: String(size) }))} className="novel-glass-select editor-compact-glass-select" />
              </div>
              <button
                ref={historyButton}
                className="icon-button"
                aria-label="版本历史"
                aria-haspopup="dialog"
                title="版本历史"
                onClick={() => void openHistory()}
              >
                <History size={16} />
              </button>
              <GlassButton size="sm" material="tinted" className="chapter-delete-trigger !h-7 !w-7 !min-w-7 !gap-0 !px-0 !rounded-lg" aria-label="删除当前章节" title="删除当前章节" disabled={chapterBusy || !!deletion} onClick={() => previewDeletion()}><Trash2 size={14} /></GlassButton>
            </div>
          </div>
          {tab !== "preview" && <div className="markdown-toolbar" role="toolbar" aria-label="Markdown 格式">
            {([
              ["bold", Bold, "粗体 · ⌘B / Ctrl+B"],
              ["italic", Italic, "斜体 · ⌘I / Ctrl+I"],
              ["heading", Heading2, "二级标题"],
              ["quote", Quote, "引用"],
              ["list", List, "无序列表"],
              ["link", Link, "插入链接"],
              ["code", Code, "代码"],
            ] as const).map(([action, Icon, label]) => <button key={action} type="button" className="icon-button" title={label} aria-label={label} onMouseDown={event => event.preventDefault()} onClick={() => applyFormat(action)}><Icon size={15} /></button>)}
            <button type="button" className="editor-assist-trigger" aria-label="对所选文字使用 AI 辅助" title={editorSelection ? "对所选文字使用 AI 辅助" : "先选择一段正文"} disabled={!editorSelection || tab === "preview"} onMouseDown={event => event.preventDefault()} onClick={openEditorAssist}><Sparkles size={14} />AI 辅助</button>
            <span>{tab === "write" ? "Markdown · 即时排版" : "Markdown 源码"}</span>
          </div>}
          <div className={`manuscript-scroll ${tab !== "preview" ? "with-markdown-toolbar" : ""}`}>
            <article
              className={`manuscript ${tab === "split" ? "manuscript-split" : ""}`}
              style={
                { "--editor-font-size": `${fontSize}px` } as React.CSSProperties
              }
            >
              <div className="manuscript-eyebrow">
                CHAPTER {String(currentIndex + 1).padStart(2, "0")}
                <span>·</span>
                {novel.genre}
              </div>
              {tab !== "preview" ? (
                <>
                  <input
                    ref={chapterTitleRef}
                    className="chapter-title-input"
                    aria-label="章节标题"
                    value={chapter.title}
                    maxLength={120}
                    onChange={(event) => edit({ title: event.target.value })}
                  />
                  {tab === "write" ? <MarkdownEditor key={chapter.id} ref={richRef} content={chapter.content} onChange={content => edit({ content })} onHistoryChange={setRichHistory} onSelectionChange={selection => updateEditorSelection(selection, "rich")} /> : <div className={tab === "split" ? "markdown-split-columns" : "markdown-source-column"}>
                    <div className="markdown-source-column">
                      {tab === "split" && <span className="markdown-pane-label">MARKDOWN 原文</span>}
                      <textarea
                    ref={textRef}
                    className="manuscript-input"
                    aria-label="小说正文"
                    value={chapter.content}
                    placeholder="在这里，写下故事的第一句话…"
                    onChange={(event) => edit({ content: event.target.value })}
                    onSelect={event => {
                      const field = event.currentTarget;
                      const from = field.selectionStart;
                      const to = field.selectionEnd;
                      updateEditorSelection(from === to ? null : { text: field.value.slice(from, to), from, to }, "text");
                    }}
                    onKeyDown={event => {
                      if (event.nativeEvent.isComposing || !(event.metaKey || event.ctrlKey) || event.altKey) return;
                      const key = event.key.toLowerCase();
                      if (key === "b" || key === "i") {
                        event.preventDefault();
                        applyFormat(key === "b" ? "bold" : "italic");
                      }
                    }}
                    spellCheck={false}
                  />
                    </div>
                    {tab === "split" && <section className="markdown-live-preview" aria-label="Markdown 实时预览" aria-busy={previewContent !== chapter.content}>
                      <span className="markdown-pane-label">实时预览</span>
                      <MarkdownContent content={previewContent || "*在左侧开始写作，这里会实时呈现排版。*"} className="manuscript-preview" />
                    </section>}
                  </div>}
                </>
              ) : (
                <>
                  <h1 className="chapter-title-preview">{chapter.title}</h1>
                  <MarkdownContent content={chapter.content} className="manuscript-preview" />
                </>
              )}
              <div className="chapter-end-mark">✦</div>
            </article>
          </div>
          <div className="editor-statusbar">
            <span>
              {formatNumber(wordCount)} 字<span>·</span>约{" "}
              {Math.max(1, Math.ceil(wordCount / 400))} 分钟阅读
            </span>
            <div className="editor-status-select">
              <span
                className={`chapter-dot ${chapter.status === "已完成" ? "green" : ""}`}
              />
              <GlassSelect label={<span className="sr-only">章节状态</span>} value={chapter.status} onValueChange={value => value && edit({ status: value })} options={["草稿", "写作中", "已完成"].map(value => ({ value, label: value }))} className="novel-glass-select editor-compact-glass-select" />
            </div>
            <span>⌘ S 保存</span>
          </div>
        </section>
        <aside id="editor-inspector" className={`writing-inspector ${mobilePanel === "inspector" ? "show" : ""}`}>
          <div className="inspector-title">
            <Sparkles size={16} />
            创作伴侣<span className="tiny-label">AGENT</span>
          </div>
          <div className="inspector-intro">
            <div className="small-orb">
              <Sparkles size={22} />
            </div>
            <h3>你的故事，始终有人同行。</h3>
            <p>让 Agent 帮你梳理思路、照看伏笔，把精力留给最重要的创作。</p>
            <GlassButton
              material="tinted"
              className="glass-secondary"
              icon={<ArrowRight />}
              onClick={() => onAgent(novelId, chapter.id)}
            >
              开始协作
            </GlassButton>
          </div>
          <div className="inspector-divider" />
          <div className="inspector-section">
            <h4>
              本书设定 <span>{novel.entities.length}</span>
            </h4>
            {novel.entities.slice(0, 4).map((entity) => (
              <details className="inspector-entity" key={entity.id}>
                <summary>
                  <span className="entity-icon">
                    {entity.kind === "角色"
                      ? "人"
                      : entity.kind === "地点"
                        ? "地"
                        : "设"}
                  </span>
                  <span>{entity.name}</span>
                  <ChevronDown size={13} />
                </summary>
                <MarkdownContent content={entity.content} className="inspector-markdown" />
              </details>
            ))}
          </div>
          <div className="inspector-tip">
            <span>写作小笺</span>
            <p>“不要告诉我月光有多明亮，让我看见碎玻璃上的光。”</p>
            <small>— 安东·契诃夫</small>
          </div>
        </aside>
      </div>
      {history && (
        <div className="history-overlay">
          <section className="history-panel" role="dialog" aria-modal="true" aria-label="版本历史" onKeyDown={event => {
            if (event.key === "Escape") {
              event.preventDefault();
              closeHistory();
            }
          }}>
            <header>
              <h3>
                <History size={17} />
                版本历史
              </h3>
              <button
                autoFocus
                className="icon-button"
                aria-label="关闭版本历史"
                onClick={closeHistory}
              >
                <X size={18} />
              </button>
            </header>
            <p className="muted">共 {history.length} 个版本，自动保存、手动版本、Agent 修改与恢复记录均保留。</p>
            {history.length === 0 ? (
              <div className="empty-state">
                <FileText />
                <p>开始编辑后，历史版本会出现在这里。</p>
              </div>
            ) : (
              <div className="snapshot-layout">
                <div className="snapshot-list">
                  {history.map((snapshot) => (
                    <button
                      key={snapshot.id}
                      onClick={() => { setSelectedSnapshot(snapshot); setVersionLabel(snapshot.label || ""); setCompareVersion(false); }}
                      className={
                        selectedSnapshot?.id === snapshot.id ? "active" : ""
                      }
                    >
                      <Clock3 size={14} />
                      <span>
                        {new Date(snapshot.created_at).toLocaleString("zh-CN")}
                        <small>v{snapshot.revision} · {snapshot.label || versionSourceLabel(snapshot.source)} · {snapshot.title}</small>
                      </span>
                    </button>
                  ))}
                </div>
                <div className="snapshot-preview">
                  {selectedSnapshot ? (
                    <>
                      <h3>{selectedSnapshot.label ? `${selectedSnapshot.label} · ` : ""}v{selectedSnapshot.revision} · {selectedSnapshot.title}</h3>
                      <div className="version-metadata">{new Date(selectedSnapshot.created_at).toLocaleString("zh-CN")} · {versionSourceLabel(selectedSnapshot.source)} · {selectedSnapshot.summary || "无修改摘要"}</div>
                      <div className="version-action-row">
                        <input aria-label="版本标记" maxLength={80} value={versionLabel} onChange={event => setVersionLabel(event.target.value)} placeholder={selectedSnapshot.label || "为这个版本添加标记"} />
                        <button type="button" className="outline-button" disabled={!versionLabel.trim()} onClick={() => void markSelectedVersion()}>标记</button>
                        <button type="button" className="outline-button" onClick={() => setCompareVersion(value => !value)}>{compareVersion ? "查看正文" : "与当前版本对比"}</button>
                      </div>
                      {compareVersion ? <div className="version-diff" aria-label="版本差异">
                        {buildVersionDiff(selectedSnapshot.content, chapter.content).map((line, index) => <div key={`${index}-${line.kind}`} className={`version-diff-line ${line.kind}`}><span>{line.kind === "added" ? "+" : line.kind === "removed" ? "−" : " "}</span><code>{line.text || " "}</code></div>)}
                      </div> : <MarkdownContent content={selectedSnapshot.content || "（空白版本）"} className="snapshot-markdown" />}
                      <GlassButton
                        material="tinted"
                        className="glass-primary"
                        onClick={() => void restoreSelectedVersion()}
                      >
                        恢复为新版本
                      </GlassButton>
                    </>
                  ) : (
                    <p className="muted">选择版本查看内容。</p>
                  )}
                </div>
              </div>
            )}
          </section>
        </div>
      )}
      {assistOpen && assistTarget && (
        <AppDialog
          title="选区 AI 辅助"
          description="建议只会进入审阅区；你可以编辑、重新生成、部分采纳或拒绝。采纳后会记录为独立 Agent 版本。"
          onClose={closeEditorAssist}
          footer={<>
            <button type="button" className="quiet-button" onClick={closeEditorAssist}>拒绝建议</button>
            {assistDraft && <GlassButton material="tinted" className="glass-secondary" disabled={!suggestionSelection || suggestionSelection.from === suggestionSelection.to} onMouseDown={event => event.preventDefault()} onClick={() => void adoptEditorAssist(true)}>采纳选中部分</GlassButton>}
            {assistDraft && <GlassButton material="tinted" className="glass-primary" onClick={() => void adoptEditorAssist(false)}>完整采纳</GlassButton>}
          </>}
        >
          <div className="editor-assist-dialog">
            <section className="editor-assist-selection">
              <span>当前选区 · {formatNumber(assistTarget.text.length)} 字符</span>
              <p>{assistTarget.text}</p>
            </section>
            <GlassSelect label="辅助动作" value={assistAction} onValueChange={value => value && setAssistAction(value as ChapterAssistAction)} options={assistActions.map(action => ({ value: action.value, label: action.label }))} className="novel-glass-select" />
            <label className="editor-assist-instruction">
              <span>补充要求</span>
              <textarea value={assistInstruction} maxLength={1000} rows={3} onPaste={event => {
                const files = Array.from(event.clipboardData.items)
                  .filter(item => item.kind === "file" && item.type.startsWith("image/"))
                  .map(item => item.getAsFile())
                  .filter((file): file is File => file !== null);
                if (files.length) { event.preventDefault(); void addAssistImages(files); }
              }} onChange={event => setAssistInstruction(event.target.value)} placeholder="可选：指定语气、叙事视角或修改边界" />
            </label>
            <div
              className={`editor-assist-attachments${assistImageDropActive ? " is-image-drop-active" : ""}`}
              aria-label="选区辅助参考图片，可在此粘贴或拖放"
              onDragEnter={event => {
                if (Array.from(event.dataTransfer.types).includes("Files")) setAssistImageDropActive(true);
              }}
              onDragOver={event => {
                if (Array.from(event.dataTransfer.types).includes("Files")) {
                  event.preventDefault();
                  event.dataTransfer.dropEffect = "copy";
                  setAssistImageDropActive(true);
                }
              }}
              onDragLeave={event => {
                const nextTarget = event.relatedTarget;
                if (!(nextTarget instanceof Node) || !event.currentTarget.contains(nextTarget)) setAssistImageDropActive(false);
              }}
              onDrop={event => {
                if (Array.from(event.dataTransfer.types).includes("Files")) {
                  event.preventDefault();
                  void addAssistImages(event.dataTransfer.files);
                }
                setAssistImageDropActive(false);
              }}
              onPaste={event => {
                const files = Array.from(event.clipboardData.items)
                  .filter(item => item.kind === "file" && item.type.startsWith("image/"))
                  .map(item => item.getAsFile())
                  .filter((file): file is File => file !== null);
                if (files.length) { event.preventDefault(); void addAssistImages(files); }
              }}
              tabIndex={0}
            >
              {assistImageDropActive && <div className="editor-assist-drop-hint" role="status"><ImagePlus size={14} />松开以添加参考图</div>}
              <input ref={assistImageInputRef} className="sr-only" type="file" accept="image/png,image/jpeg,image/webp" multiple aria-label="选择选区辅助参考图片" onChange={event => void addAssistImages(event.target.files)} tabIndex={-1} />
              <GlassButton size="sm" material="tinted" disabled={!modelConfigured || assistImagesReading || assistImages.length >= 3} onClick={() => assistImageInputRef.current?.click()}>
                <ImagePlus size={13} />{assistImagesReading ? "读取图片…" : "添加参考图"}
              </GlassButton>
              <small>PNG、JPEG、WebP · 最多 3 张，每张 2 MiB、合计 6 MiB、2000 万像素 · 可粘贴或拖入</small>
              <small>图片及原有元数据会发送至当前配置的模型服务。</small>
              {!modelConfigured && <small>配置模型服务后可发送图片。</small>}
              {assistImages.map(image => <div className="editor-assist-image" key={image.id}>
                <Image src={image.dataUrl} alt={image.name} title={image.name} width={42} height={42} unoptimized />
                <button type="button" aria-label={`移除图片 ${image.name}`} title="移除图片" onClick={() => setAssistImages(current => current.filter(item => item.id !== image.id))}><X size={11} /></button>
              </div>)}
            </div>
            <fieldset className="editor-assist-references">
              <legend>{assistAction === "world" ? "选择检查规则与辅助资料（世界规则必选，最多 8 项）" : "关联本书人物与设定（可选，最多 8 项）"}</legend>
              {assistAction === "world" && <p className="editor-assist-reference-hint">世界观冲突检查至少选择一条世界规则；会一并参考该规则当前有效的章节正文依据。</p>}
              {novel.entities.length ? <div>
                {novel.entities.map(entity => <label key={entity.id}>
                  <input type="checkbox" checked={assistEntityIds.includes(entity.id)} disabled={!assistEntityIds.includes(entity.id) && assistEntityIds.length >= 8} onChange={event => setAssistEntityIds(ids => event.target.checked ? [...ids, entity.id].slice(0, 8) : ids.filter(id => id !== entity.id))} />
                  <span>{entity.name}</span><small>{entity.kind}</small>
                </label>)}
              </div> : <p>这本作品还没有可关联的人物或设定。</p>}
            </fieldset>
            <button type="button" className="outline-button editor-assist-generate" disabled={assistBusy || assistImagesReading || (assistAction === "world" && !selectedWorldRule)} onClick={() => void generateEditorAssist()}>
              {assistBusy ? <><Loader2 size={14} className="spin" />正在生成建议…</> : <><Sparkles size={14} />{assistDraft ? "重新生成" : "生成建议"}</>}
            </button>
            {assistError && <p className="form-error" role="alert">{assistError}</p>}
            {assistDraft && <section className="editor-assist-result">
              <div className="editor-assist-analysis"><strong>{assistDraft.action_label} · 分析</strong><p>{assistDraft.analysis || "暂无补充分析。"}</p></div>
              <div className="editor-assist-sources"><strong>参考来源</strong><span>{chapter.title} 邻近正文{assistDraft.context_sources.length ? "、" + assistDraft.context_sources.join("、") : ""}</span></div>
              <label className="editor-assist-suggestion">
                <span>建议正文 · 可直接编辑；选择其中一段后可部分采纳</span>
                <textarea ref={suggestionRef} value={assistDraft.suggestion} rows={9} onSelect={event => setSuggestionSelection({ from: event.currentTarget.selectionStart, to: event.currentTarget.selectionEnd })} onKeyUp={event => setSuggestionSelection({ from: event.currentTarget.selectionStart, to: event.currentTarget.selectionEnd })} onChange={event => { setAssistDraft(current => current ? { ...current, suggestion: event.target.value } : current); setSuggestionSelection(null); }} />
              </label>
            </section>}
          </div>
        </AppDialog>
      )}
      {deletionDialog}
    </div>
  );
}

function shortCount(value: number) {
  return formatNumber(value);
}

function versionSourceLabel(source: ChapterVersion["source"]) {
  const labels: Record<ChapterVersion["source"], string> = {
    system: "系统", editor: "自动保存", manual: "手动保存", agent: "Agent",
    restore: "恢复", import: "导入", migration: "迁移", legacy: "旧版本",
  };
  return labels[source] || source;
}

function buildVersionDiff(before: string, after: string) {
  const beforeLines = before.split("\n");
  const afterLines = after.split("\n");
  const maximumLines = 2500;
  if (beforeLines.length * afterLines.length > 300000) {
    let prefix = 0;
    while (prefix < beforeLines.length && prefix < afterLines.length && beforeLines[prefix] === afterLines[prefix]) prefix += 1;
    let suffix = 0;
    while (suffix < beforeLines.length - prefix && suffix < afterLines.length - prefix && beforeLines[beforeLines.length - suffix - 1] === afterLines[afterLines.length - suffix - 1]) suffix += 1;
    return [
      ...beforeLines.slice(Math.max(0, prefix - 2), prefix).map(text => ({ kind: "context", text })),
      ...beforeLines.slice(prefix, beforeLines.length - suffix).map(text => ({ kind: "removed", text })),
      ...afterLines.slice(prefix, afterLines.length - suffix).map(text => ({ kind: "added", text })),
      ...beforeLines.slice(beforeLines.length - suffix, beforeLines.length - suffix + 2).map(text => ({ kind: "context", text })),
      ...(beforeLines.length - prefix - suffix + afterLines.length - prefix - suffix > maximumLines ? [{ kind: "context", text: "差异较大，已显示共同段落与变更区块。" }] : []),
    ].slice(0, maximumLines);
  }
  const columns = afterLines.length + 1;
  const matrix = new Uint32Array((beforeLines.length + 1) * columns);
  for (let beforeIndex = beforeLines.length - 1; beforeIndex >= 0; beforeIndex -= 1) {
    for (let afterIndex = afterLines.length - 1; afterIndex >= 0; afterIndex -= 1) {
      const cell = beforeIndex * columns + afterIndex;
      matrix[cell] = beforeLines[beforeIndex] === afterLines[afterIndex]
        ? matrix[(beforeIndex + 1) * columns + afterIndex + 1] + 1
        : Math.max(matrix[(beforeIndex + 1) * columns + afterIndex], matrix[beforeIndex * columns + afterIndex + 1]);
    }
  }
  const result: { kind: "context" | "added" | "removed"; text: string }[] = [];
  let beforeIndex = 0;
  let afterIndex = 0;
  while (beforeIndex < beforeLines.length && afterIndex < afterLines.length && result.length < maximumLines) {
    if (beforeLines[beforeIndex] === afterLines[afterIndex]) {
      result.push({ kind: "context", text: beforeLines[beforeIndex] });
      beforeIndex += 1; afterIndex += 1;
    } else if (matrix[(beforeIndex + 1) * columns + afterIndex] >= matrix[beforeIndex * columns + afterIndex + 1]) {
      result.push({ kind: "removed", text: beforeLines[beforeIndex++] });
    } else {
      result.push({ kind: "added", text: afterLines[afterIndex++] });
    }
  }
  while (beforeIndex < beforeLines.length && result.length < maximumLines) result.push({ kind: "removed", text: beforeLines[beforeIndex++] });
  while (afterIndex < afterLines.length && result.length < maximumLines) result.push({ kind: "added", text: afterLines[afterIndex++] });
  if (beforeIndex < beforeLines.length || afterIndex < afterLines.length) result.push({ kind: "context", text: "后续差异已折叠。" });
  return result;
}
