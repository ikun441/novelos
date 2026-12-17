"use client";

import { useCallback, useDeferredValue, useEffect, useRef, useState } from "react";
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
  Focus,
  History,
  Heading2,
  Italic,
  Link,
  Code,
  Quote,
  List,
  Loader2,
  Maximize2,
  Minimize2,
  Plus,
  Redo2,
  Save,
  Search,
  Sparkles,
  Undo2,
  X,
} from "lucide-react";
import { GlassButton } from "@/components/liquid-glass/glass-button";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { CreateButton } from "@/components/create-button";
import { GlassTabs } from "@/components/liquid-glass/glass-tabs";
import { MarkdownContent } from "@/components/markdown-content";
import { MarkdownEditor, type MarkdownEditorHandle } from "@/components/markdown-editor";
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
  onExit: () => void;
  onAgent: (novelId: string, chapterId?: string) => void;
  onSaved: () => void;
  notify: (text: string, error?: boolean) => void;
  navigationGuard: React.MutableRefObject<(() => Promise<boolean>) | null>;
};

type EditorSelectionTarget = { text: string; from: number; to: number; surface: "rich" | "text" };
type EditorAssistDraft = ChapterAssistResult & { target: EditorSelectionTarget; revision: number; chapterId: string; baseContent: string };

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
  const [mobileChapters, setMobileChapters] = useState(false);
  const [tab, setTab] = useState("write");
  const previewContent = useDeferredValue(chapter?.content || "");
  const [fontSize, setFontSize] = useState(18);
  const [history, setHistory] = useState<ChapterVersion[] | null>(null);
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
  const assistRequestRef = useRef(0);
  const [richHistory, setRichHistory] = useState({ undo: false, redo: false });
  const notifyRef = useRef(notify);
  const onSavedRef = useRef(onSaved);
  notifyRef.current = notify;
  onSavedRef.current = onSaved;

  useEffect(() => {
    let active = true;
    api<NovelDetail>(`/novels/${novelId}`)
      .then((data) => {
        if (!active) return;
        setNovel(data);
        const current =
          data.chapters.find((item) => item.id === data.last_chapter_id) ||
          data.chapters[0];
        chapterRef.current = current;
        savedRef.current = current;
        setChapter(current);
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
    };
  }, [novelId]);

  const save = useCallback(async (source: "editor" | "manual" | "agent" = "editor", force = false, summary = ""): Promise<boolean> => {
    if (savingRef.current) {
      const success = await savingRef.current;
      if (!success) return false;
    }
    const current = chapterRef.current;
    const saved = savedRef.current;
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
        setSaveStatus("error");
        notifyRef.current((error as Error).message, true);
        return false;
      }
    })();
    savingRef.current = operation;
    const success = await operation;
    savingRef.current = null;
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
    navigationGuard.current = save;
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
      if (event.key === "Escape") setFocus(false);
    };
    window.addEventListener("beforeunload", beforeUnload);
    window.addEventListener("keydown", keydown);
    return () => {
      window.removeEventListener("beforeunload", beforeUnload);
      window.removeEventListener("keydown", keydown);
    };
  }, [save]);

  function edit(patch: Partial<Chapter>, record = true) {
    const current = chapterRef.current;
    if (!current) return;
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
    setAssistTarget(editorSelection);
    setAssistDraft(null);
    setSuggestionSelection(null);
    setAssistError("");
    setAssistOpen(true);
  }

  function closeEditorAssist() {
    assistRequestRef.current += 1;
    setAssistBusy(false);
    setAssistOpen(false);
  }

  async function generateEditorAssist() {
    const target = assistTarget;
    if (!target || !chapterRef.current) return;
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
    if (!(await save())) return false;
    const fresh = await api<NovelDetail>(`/novels/${novelId}`).catch(
      (error) => {
        notify(error.message, true);
        return null;
      },
    );
    if (!fresh) return false;
    const selected = fresh.chapters.find((item) => item.id === next.id);
    if (!selected) return false;
    setNovel(fresh);
    chapterRef.current = selected;
    savedRef.current = selected;
    setChapter(selected);
    undoRef.current = [];
    redoRef.current = [];
    setHistoryTick((value) => value + 1);
    setSaveStatus("saved");
    setMobileChapters(false);
    setSelectedSnapshot(null);
    setHistory(null);
    return true;
  }

  async function addChapter() {
    if (!(await save())) return;
    try {
      const next = await api<Chapter>(`/novels/${novelId}/chapters`, {
        method: "POST",
        body: JSON.stringify({
          title: `第 ${(novel?.chapters.length || 0) + 1} 章 · 未命名章节`,
        }),
      });
      await switchChapter(next);
      onSaved();
      notify("新章节已创建，让故事继续。");
    } catch (error) {
      notify((error as Error).message, true);
    }
  }

  async function reorderChapters(chapterIds: string[]) {
    if (!novel || reordering) return;
    setReordering(true);
    try {
      const result = await api<{ structure_revision: number; chapters: Chapter[] }>(`/novels/${novel.id}/chapters/order`, {
        method: "PUT",
        body: JSON.stringify({ structure_revision: novel.structure_revision, chapter_ids: chapterIds }),
      });
      setNovel(current => current ? { ...current, structure_revision: result.structure_revision, chapters: result.chapters } : current);
      onSavedRef.current();
    } catch (error) {
      notifyRef.current((error as Error).message, true);
      try { setNovel(await api<NovelDetail>(`/novels/${novelId}`)); } catch {}
    } finally {
      setReordering(false);
      setDragChapterId(null);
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
    const query = searchQuery.trim();
    if (!query) { setSearchResults([]); return; }
    try {
      const result = await api<{ results: ChapterSearchResult[] }>(`/novels/${novelId}/search?q=${encodeURIComponent(query)}`);
      setSearchResults(result.results);
      if (!result.results.length) notify("没有找到匹配内容。");
    } catch (error) { notify((error as Error).message, true); }
  }

  async function openSearchResult(result: ChapterSearchResult) {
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

  if (loading)
    return (
      <div className="loading-state">
        <Loader2 className="spin" />
        <p>正在打开你的故事…</p>
      </div>
    );
  if (loadError || !novel || !chapter)
    return (
      <div className="empty-state">
        <BookOpen />
        <h2>暂时无法打开作品</h2>
        <p>{loadError}</p>
        <GlassButton onClick={onExit}>返回工作台</GlassButton>
      </div>
    );

  const wordCount = countWords(chapter.content);
  const currentIndex = novel.chapters.findIndex(
    (item) => item.id === chapter.id,
  );
  void historyTick;

  return (
    <div className={`editor-workspace ${focus ? "focus-mode" : ""} ${tab === "split" ? "editor-split" : ""}`}>
      <div className="editor-topbar">
        <button className="quiet-button" onClick={onExit}>
          <ArrowLeft size={16} />
          <span>{novel.title}</span>
        </button>
        <div className="editor-view-tabs">
          <GlassTabs
            aria-label="编辑器视图"
            value={tab}
            onValueChange={value => { setTab(value); setEditorSelection(null); }}
            options={[
              { value: "write", label: "写作" },
              { value: "source", label: "源码" },
              { value: "split", label: "分栏" },
              { value: "preview", label: "阅读" },
            ]}
          />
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
          <button className="icon-button" aria-label="手动保存版本" title="手动保存一个版本" disabled={saveStatus === "saving"} onClick={() => void save("manual", true)}>
            <Save size={16} />
          </button>
          <button
            className="icon-button"
            aria-label={focus ? "退出专注模式" : "专注模式"}
            title="专注模式 · Esc 退出"
            onClick={() => setFocus(!focus)}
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
      <div className="editor-layout">
        <aside className={`chapter-sidebar ${mobileChapters ? "show" : ""}`}>
          <div className="chapter-list-title">
            <span>
              <List size={15} />
              章节目录 <small>{novel.chapters.length}</small>
            </span>
            <CreateButton
              size="sm"
              className="chapter-create-icon !h-7 !w-7 !px-0"
              onClick={() => void addChapter()}
              aria-label="新增章节"
            />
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
                draggable={!reordering}
                onDragStart={event => { setDragChapterId(item.id); event.dataTransfer.effectAllowed = "move"; event.dataTransfer.setData("text/plain", item.id); }}
                onDragOver={event => event.preventDefault()}
                onDrop={event => { event.preventDefault(); const dragged = event.dataTransfer.getData("text/plain") || dragChapterId; if (dragged) moveChapter(dragged, item.id); }}
                onDragEnd={() => setDragChapterId(null)}
              >
                <button
                  type="button"
                  className={`chapter-item ${item.id === chapter.id ? "active" : ""}`}
                  onClick={() => void switchChapter(item)}
                  aria-current={item.id === chapter.id ? "page" : undefined}
                  title="拖动排序；也可用右侧箭头调整"
                >
                  <span className="chapter-number">{String(index + 1).padStart(2, "0")}</span>
                  <span>
                    <strong>{item.id === chapter.id ? chapter.title : item.title}</strong>
                    <small>
                      {formatNumber(countWords(item.id === chapter.id ? chapter.content : item.content))} 字 <span className={`chapter-dot ${item.status === "已完成" ? "green" : ""}`} /> {item.id === chapter.id ? chapter.status : item.status}
                    </small>
                  </span>
                </button>
                <span className="chapter-order-actions">
                  <button type="button" aria-label={`上移${item.title}`} title="上移章节" disabled={index === 0 || reordering} onClick={() => moveChapter(item.id, novel.chapters[index - 1]?.id)}><ArrowUp size={12} /></button>
                  <button type="button" aria-label={`下移${item.title}`} title="下移章节" disabled={index === novel.chapters.length - 1 || reordering} onClick={() => moveChapter(item.id, novel.chapters[index + 1]?.id)}><ArrowDown size={12} /></button>
                </span>
              </div>
            ))}
          </div>
          <CreateButton
            className="chapter-create-action w-full justify-center"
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
        <section className="manuscript-panel">
          <div className="writing-toolbar">
            <div>
              <button
                className="icon-button mobile-chapter-toggle"
                aria-label="展开章节目录"
                onClick={() => setMobileChapters(!mobileChapters)}
              >
                <List size={17} />
              </button>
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
                className="icon-button"
                aria-label="版本历史"
                title="版本历史"
                onClick={() => void openHistory()}
              >
                <History size={16} />
              </button>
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
        <aside className="writing-inspector">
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
          <section className="history-panel" aria-label="版本历史">
            <header>
              <h3>
                <History size={17} />
                版本历史
              </h3>
              <button
                className="icon-button"
                aria-label="关闭版本历史"
                onClick={() => {
                  setHistory(null);
                  setSelectedSnapshot(null);
                }}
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
                    <p className="muted">选择左侧版本查看内容。</p>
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
              <textarea value={assistInstruction} maxLength={1000} rows={3} onChange={event => setAssistInstruction(event.target.value)} placeholder="可选：指定语气、叙事视角或修改边界" />
            </label>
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
            <button type="button" className="outline-button editor-assist-generate" disabled={assistBusy || (assistAction === "world" && !selectedWorldRule)} onClick={() => void generateEditorAssist()}>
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
