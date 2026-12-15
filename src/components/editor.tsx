"use client";

import { useCallback, useDeferredValue, useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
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
  Sparkles,
  Undo2,
  X,
} from "lucide-react";
import { GlassButton } from "@/components/liquid-glass/glass-button";
import { CreateButton } from "@/components/create-button";
import { GlassTabs } from "@/components/liquid-glass/glass-tabs";
import { MarkdownContent } from "@/components/markdown-content";
import { MarkdownEditor, type MarkdownEditorHandle } from "@/components/markdown-editor";
import { formatMarkdown, type MarkdownAction } from "@/lib/markdown-edit";
import {
  api,
  Chapter,
  countWords,
  formatNumber,
  NovelDetail,
  Snapshot,
  utcOffset,
} from "@/lib/api";

type EditorProps = {
  novelId: string;
  onExit: () => void;
  onAgent: (novelId: string) => void;
  onSaved: () => void;
  notify: (text: string, error?: boolean) => void;
  navigationGuard: React.MutableRefObject<(() => Promise<boolean>) | null>;
};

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
  const [history, setHistory] = useState<Snapshot[] | null>(null);
  const [selectedSnapshot, setSelectedSnapshot] = useState<Snapshot | null>(
    null,
  );
  const chapterRef = useRef<Chapter | null>(null);
  const savedRef = useRef<Chapter | null>(null);
  const savingRef = useRef<Promise<boolean> | null>(null);
  const undoRef = useRef<string[]>([]);
  const redoRef = useRef<string[]>([]);
  const [historyTick, setHistoryTick] = useState(0);
  const textRef = useRef<HTMLTextAreaElement>(null);
  const richRef = useRef<MarkdownEditorHandle>(null);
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

  const save = useCallback(async (): Promise<boolean> => {
    if (savingRef.current) {
      const success = await savingRef.current;
      if (!success) return false;
    }
    const current = chapterRef.current;
    const saved = savedRef.current;
    if (
      !current ||
      !saved ||
      (current.content === saved.content &&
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
      return save();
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

  async function switchChapter(next: Chapter) {
    if (!(await save())) return;
    const fresh = await api<NovelDetail>(`/novels/${novelId}`).catch(
      (error) => {
        notify(error.message, true);
        return null;
      },
    );
    if (!fresh) return;
    const selected = fresh.chapters.find((item) => item.id === next.id);
    if (!selected) return;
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

  async function openHistory() {
    if (!chapter || !(await save())) return;
    try {
      setHistory(await api<Snapshot[]>(`/chapters/${chapter.id}/history`));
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
            onValueChange={setTab}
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
          <div className="chapter-items">
            {novel.chapters.map((item, index) => (
              <button
                key={item.id}
                className={`chapter-item ${item.id === chapter.id ? "active" : ""}`}
                onClick={() => void switchChapter(item)}
              >
                <span className="chapter-number">
                  {String(index + 1).padStart(2, "0")}
                </span>
                <span>
                  <strong>
                    {item.id === chapter.id ? chapter.title : item.title}
                  </strong>
                  <small>
                    {formatNumber(
                      countWords(
                        item.id === chapter.id ? chapter.content : item.content,
                      ),
                    )}{" "}
                    字{" "}
                    <span
                      className={`chapter-dot ${item.status === "已完成" ? "green" : ""}`}
                    />
                    {item.id === chapter.id ? chapter.status : item.status}
                  </small>
                </span>
              </button>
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
              <label className="font-size-label">
                <span>字号</span>
                <select
                  aria-label="编辑器字号"
                  value={fontSize}
                  onChange={(event) => setFontSize(Number(event.target.value))}
                >
                  <option value={16}>16</option>
                  <option value={18}>18</option>
                  <option value={20}>20</option>
                  <option value={22}>22</option>
                </select>
              </label>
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
                    className="chapter-title-input"
                    aria-label="章节标题"
                    value={chapter.title}
                    maxLength={120}
                    onChange={(event) => edit({ title: event.target.value })}
                  />
                  {tab === "write" ? <MarkdownEditor key={chapter.id} ref={richRef} content={chapter.content} onChange={content => edit({ content })} onHistoryChange={setRichHistory} /> : <div className={tab === "split" ? "markdown-split-columns" : "markdown-source-column"}>
                    <div className="markdown-source-column">
                      {tab === "split" && <span className="markdown-pane-label">MARKDOWN 原文</span>}
                      <textarea
                    ref={textRef}
                    className="manuscript-input"
                    aria-label="小说正文"
                    value={chapter.content}
                    placeholder="在这里，写下故事的第一句话…"
                    onChange={(event) => edit({ content: event.target.value })}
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
            <label>
              <span
                className={`chapter-dot ${chapter.status === "已完成" ? "green" : ""}`}
              />
              <select
                aria-label="章节状态"
                value={chapter.status}
                onChange={(event) => edit({ status: event.target.value })}
              >
                <option>草稿</option>
                <option>写作中</option>
                <option>已完成</option>
              </select>
            </label>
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
              onClick={() => onAgent(novelId)}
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
            <p className="muted">每次自动保存保留一个版本，最多保留 25 个。</p>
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
                      onClick={() => setSelectedSnapshot(snapshot)}
                      className={
                        selectedSnapshot?.id === snapshot.id ? "active" : ""
                      }
                    >
                      <Clock3 size={14} />
                      <span>
                        {new Date(snapshot.created_at).toLocaleString("zh-CN")}
                        <small>
                          {countWords(snapshot.content)} 字 · {snapshot.title}
                        </small>
                      </span>
                    </button>
                  ))}
                </div>
                <div className="snapshot-preview">
                  {selectedSnapshot ? (
                    <>
                      <h3>{selectedSnapshot.title}</h3>
                      <MarkdownContent content={selectedSnapshot.content || "（空白版本）"} className="snapshot-markdown" />
                      <GlassButton
                        material="tinted"
                        className="glass-primary"
                        onClick={() => {
                          edit({
                            title: selectedSnapshot.title,
                            content: selectedSnapshot.content,
                          });
                          setHistory(null);
                          setSelectedSnapshot(null);
                          notify("历史版本已恢复，可撤销或等待自动保存。");
                        }}
                      >
                        恢复此版本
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
    </div>
  );
}

function shortCount(value: number) {
  return formatNumber(value);
}
