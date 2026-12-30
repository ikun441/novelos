"use client";

import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import Image from "next/image";
import {
  ArrowRight,
  BookOpen,
  BarChart3,
  Bot,
  Check,
  ClipboardCheck,
  ChevronDown,
  CircleHelp,
  Clock3,
  Command,
  Feather,
  Globe2,
  GitBranch,
  GitFork,
  ImagePlus,
  LayoutDashboard,
  Library,
  LibraryBig,
  NotebookPen,
  Loader2,
  Menu,
  Map,
  MoreHorizontal,
  Network,
  Pencil,
  Plus,
  RefreshCw,
  RotateCcw,
  Settings2,
  Sparkles,
  Trash2,
  Users,
  Wand2,
  X,
  Zap,
} from "lucide-react";
import { GlassActionButton } from "@/components/liquid-glass/glass-action-button";
import { WorkspaceAccountButton } from "@/components/workspace-access";
import { GlassButton } from "@/components/liquid-glass/glass-button";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { CreateButton } from "@/components/create-button";
import { followGlass } from "@/components/liquid-glass/glass-layer";
import { GlassTabs } from "@/components/liquid-glass/glass-tabs";
import { GlassToaster, toast } from "@/components/liquid-glass/glass-toast";
import { Editor } from "@/components/editor";
import { DecisionContext } from "@/components/decision-context";
import { AgentTaskMemory } from "@/components/agent-task-memory";
import { AgentProposalTool } from "@/components/agent-proposal-tool";
import { checkProposalReceipt, proposalToolState, toolOutcome, type ToolDraft } from "@/lib/agent-proposal-tool";
import { checkTaskReceipt, taskMemoryProblem, taskMemoryRequest, type TaskDraft, type TaskTarget } from "@/lib/agent-task-memory";
import { ResearchContext } from "@/components/research-context";
import { MapContext } from "@/components/map-context";
import { VersionContext } from "@/components/version-context";
import { contextRecipientsFor, mapRecipientsFor, mapSelectionProblem } from "@/lib/map-context";
import { versionSelectionProblem } from "@/lib/version-context";
import { StoryContext } from "@/components/story-context";
import { ContextPreview, useContextPreview } from "@/components/run-context-preview";
import { researchSelectionProblem, runContextSelection, type RunContextDraft } from "@/lib/research-context";
import { emptyStorySelection, storyRecipientsFor, storySelectionProblem } from "@/lib/story-context";
import { PlanningPage, PlanningView } from "@/components/planning-pages";
import { BackupPanel } from "@/components/backup-panel";
import { GenrePicker } from "@/components/genre-picker";
import { MarkdownContent } from "@/components/markdown-content";
import { MarkdownField } from "@/components/markdown-field";
import { AuthorAvatar, AuthorProfileDialog } from "@/components/author-profile";
import { AppearanceSettings } from "@/components/appearance-settings";
import { applyControlColors, ControlColors, DEFAULT_CONTROL_COLORS, readControlColors } from "@/lib/appearance";
import {
  AppDialog,
  AppDialogClose,
  HelpDialog,
  NoteReader,
  NovelManager,
  ThemeToggle,
  WorldView,
} from "@/components/workspace-tools";
import { Cover, OrbitArtwork } from "@/components/artwork";
import { isRunActive, reconcileRun, summarizeRunTaskProgress } from "@/lib/run-progress";
import { resolveImageRecipientNames } from "@/lib/agent-image-access";
import {
  AgentRole,
  AgentTeam,
  agents,
  api,
  Bootstrap,
  formatNumber,
  Note,
  Novel,
  Run,
  RunCreateRequest,
  RunContextSelection,
  Settings,
  shortNumber,
  statusNames,
  utcOffset,
} from "@/lib/api";
import "./workspace-responsive.css";

type View =
  | "dashboard"
  | "agent"
  | "library"
  | "editor"
  | "world"
  | PlanningView;

type AgentHubSection = "collaboration" | "studio";
type AgentProfileOption = { id: string; revision: number; novel_id: string | null; name: string; role: string; model: string | null; enabled: boolean; capabilities: string[]; provider_id: string | null };
type AgentProviderOption = { id: string; name: string; model: string; has_api_key: boolean };
type AgentRunImage = { id: string; name: string; size: number; dataUrl: string };

const viewLabels: Record<View, string> = {
  dashboard: "工作台",
  library: "作品书架",
  agent: "Agent 协作",
  world: "世界观资料库",
  editor: "章节编辑器",
  characters: "人物工作台",
  map: "世界地图",
  plot: "剧情与时间线",
  studio: "Agent 工作室",
  approvals: "提案与工作流",
  blueprint: "整书蓝图",
  insights: "创作分析中心",
  research: "研究资料库",
  decisions: "创作决策记录",
  branches: "实验分支",
};

function isPlanningView(view: View): view is PlanningView {
  return ["characters", "map", "plot", "studio", "approvals", "blueprint", "insights", "research", "decisions", "branches"].includes(view);
}
const defaultNewNovel = {
  title: "",
  description: "",
  genre: "玄幻",
  cover: "moon",
  target: 80000,
};

function notify(text: string, error = false) {
  if (error) toast.error(text);
  else toast.success(text);
}

export default function Page() {
  const [data, setData] = useState<Bootstrap | null>(null);
  const [view, setView] = useState<View>("dashboard");
  const [activeNovelId, setActiveNovelId] = useState("");
  const [proposalLink, setProposalLink] = useState<{ novelId: string; id: string } | null>(null);
  const [agentNovelId, setAgentNovelId] = useState("");
  const [agentContextChapterId, setAgentContextChapterId] = useState("");
  const [agentHubSection, setAgentHubSection] = useState<AgentHubSection>("collaboration");
  const [showNewNovel, setShowNewNovel] = useState(false);
  const [showSettings, setShowSettings] = useState(false);
  const [showProfile, setShowProfile] = useState(false);
  const [showMobileNav, setShowMobileNav] = useState(false);
  const menuButton = useRef<HTMLButtonElement>(null);
  const closeMenuButton = useRef<HTMLButtonElement>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [showHelp, setShowHelp] = useState(false);
  const [selectedNote, setSelectedNote] = useState<Note | null>(null);
  const [managingNovel, setManagingNovel] = useState<Novel | null>(null);
  const navigationGuard = useRef<(() => Promise<boolean>) | null>(null);
  const planningGuard = useRef<(() => boolean) | null>(null);

  const bootstrapRequest = useRef<AbortController | null>(null);
  const load = useCallback(async () => {
    bootstrapRequest.current?.abort();
    const controller = new AbortController();
    bootstrapRequest.current = controller;
    setRefreshing(true);
    try {
      const bootstrap = await api<Bootstrap>(`/bootstrap?utc_offset=${utcOffset()}`, { signal: controller.signal });
      if (controller.signal.aborted) return;
      setData(bootstrap);
      const defaultNovelId = bootstrap.novels[0]?.id ?? "";
      setActiveNovelId((current) => bootstrap.novels.some((novel) => novel.id === current) ? current : defaultNovelId);
      setAgentNovelId((current) => bootstrap.novels.some((novel) => novel.id === current) ? current : defaultNovelId);
      setLoadError("");
    } catch (error) {
      if (controller.signal.aborted) return;
      setLoadError((error as Error).message);
      notify((error as Error).message, true);
    } finally {
      if (!controller.signal.aborted) {
        bootstrapRequest.current = null;
        setRefreshing(false);
      }
    }
  }, []);
  useEffect(() => {
    void load();
    return () => bootstrapRequest.current?.abort();
  }, [load]);
  useEffect(() => {
    if (!showMobileNav) return;
    const desktop = window.matchMedia("(min-width: 1180px)");
    const trigger = menuButton.current;
    const closeOnDesktop = () => {
      if (desktop.matches) setShowMobileNav(false);
    };
    closeOnDesktop();
    closeMenuButton.current?.focus();
    desktop.addEventListener("change", closeOnDesktop);
    return () => {
      desktop.removeEventListener("change", closeOnDesktop);
      if (!desktop.matches) trigger?.focus({ preventScroll: true });
    };
  }, [showMobileNav]);
  useEffect(() => {
    const listener = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setShowMobileNav(false);
        setShowSettings(true);
      }
    };
    window.addEventListener("keydown", listener);
    return () => window.removeEventListener("keydown", listener);
  }, []);
  async function navigate(next: View, nextNovelId?: string, proposalId?: string) {
    if (
      view === "editor" &&
      (next !== "editor" || nextNovelId !== activeNovelId) &&
      navigationGuard.current &&
      !(await navigationGuard.current())
    )
      return;
    if (next === view && (!nextNovelId || nextNovelId === activeNovelId))
      return;
    if ((isPlanningView(view) || view === "agent") && planningGuard.current?.() === false) return;
    if (nextNovelId) setActiveNovelId(nextNovelId);
    setProposalLink(next === "approvals" && nextNovelId && proposalId ? { novelId: nextNovelId, id: proposalId } : null);
    setView(next);
    setShowMobileNav(false);
    window.scrollTo({ top: 0, behavior: "instant" });
  }
  function openAgent(novelId: string, chapterId?: string) {
    setAgentNovelId(novelId);
    setAgentContextChapterId(chapterId || "");
    void navigate("agent");
  }
  if (!data)
    return (
      <div className="app-loading">
        <div className="loading-orb">
          <Sparkles size={23} />
        </div>
        <h1>NovelOS</h1>
        <p>{loadError || "正在唤醒你的故事工作站…"}</p>
        {loadError ? (
          <button className="outline-button" onClick={() => void load()}>
            重新连接
          </button>
        ) : (
          <div className="loading-line" />
        )}
      </div>
    );
  return (
    <div className="novelos-shell">
      {showMobileNav && (
        <button type="button" className="sidebar-scrim" tabIndex={-1} aria-label="收起导航" onClick={() => setShowMobileNav(false)} />
      )}
      <aside
        id="workspace-navigation"
        className={`app-sidebar ${showMobileNav ? "mobile-open" : ""}`}
        role={showMobileNav ? "dialog" : undefined}
        aria-modal={showMobileNav || undefined}
        aria-label="工作区菜单"
        onKeyDown={event => {
          if (showMobileNav && event.key === "Escape") setShowMobileNav(false);
        }}
      >
        <div className="brand-lockup">
          <div className="brand-mark">
            <Sparkles size={17} />
          </div>
          <div>
            <strong>NovelOS</strong>
            <span>STORY STUDIO</span>
          </div>
          <button
            ref={closeMenuButton}
            className="sidebar-close"
            onClick={() => setShowMobileNav(false)}
            aria-label="关闭导航"
          >
            <X size={18} />
          </button>
        </div>
        <nav
          className="main-nav glass-sidebar-nav"
          aria-label="主导航"
          onClickCapture={event => {
            if (showMobileNav && event.target instanceof Element && event.target.closest('[role="radio"][aria-checked="true"]'))
              setShowMobileNav(false);
          }}
        >
          <GlassTabs<View>
            aria-label="工作区导航"
            orientation="vertical"
            size="lg"
            value={view === "editor" ? null : view}
            onValueChange={(next) => {
              void navigate(next);
            }}
            className="sidebar-glass-tabs w-full rounded-2xl"
            highlightClassName="sidebar-glass-highlight"
            options={[
              {
                value: "dashboard",
                label: <span className="sidebar-nav-label">工作台</span>,
                icon: <LayoutDashboard />,
              },
              {
                value: "library",
                label: (
                  <span className="sidebar-nav-label">
                    作品书架
                    <span className="nav-count">
                      {data.novels.filter((novel) => !novel.archived).length}
                    </span>
                  </span>
                ),
                icon: <Library />,
              },
              {
                value: "agent",
                label: (
                  <span className="sidebar-nav-label">
                    Agent 协作
                    <span className="nav-live" />
                  </span>
                ),
                icon: <Network />,
              },
              {
                value: "world",
                label: <span className="sidebar-nav-label">世界观资料库</span>,
                icon: <Globe2 />,
              },
              {
                value: "characters",
                label: <span className="sidebar-nav-label">人物工作台</span>,
                icon: <Users />,
              },
              {
                value: "map",
                label: <span className="sidebar-nav-label">世界地图</span>,
                icon: <Map />,
              },
              {
                value: "plot",
                label: <span className="sidebar-nav-label">剧情与时间线</span>,
                icon: <GitBranch />,
              },
              {
                value: "approvals",
                label: <span className="sidebar-nav-label">提案与工作流</span>,
                icon: <ClipboardCheck />,
              },
              {
                value: "blueprint",
                label: <span className="sidebar-nav-label">整书蓝图</span>,
                icon: <Wand2 />,
              },
              {
                value: "insights",
                label: <span className="sidebar-nav-label">创作分析中心</span>,
                icon: <BarChart3 />,
              },
              {
                value: "research",
                label: <span className="sidebar-nav-label">研究资料库</span>,
                icon: <LibraryBig />,
              },
              {
                value: "decisions",
                label: <span className="sidebar-nav-label">创作决策记录</span>,
                icon: <NotebookPen />,
              },
              {
                value: "branches",
                label: <span className="sidebar-nav-label">实验分支</span>,
                icon: <GitFork />,
              },
            ]}
          />
        </nav>
        <div className="sidebar-rule" />
        <div className="sidebar-section-label">
          <span>最近作品</span>
          <CreateButton size="sm" className="sidebar-create-icon !h-6 !w-6 !px-0" onClick={() => { setShowMobileNav(false); setShowNewNovel(true); }} aria-label="新建作品" />
        </div>
        <div className="sidebar-novels">
          {data.novels.filter((novel) => !novel.archived).slice(0, 5).map((novel) => (
            <button
              key={novel.id}
              className={
                activeNovelId === novel.id && view === "editor"
                  ? "selected"
                  : ""
              }
              onClick={() => void navigate("editor", novel.id)}
            >
              <span className={`novel-dot ${novel.cover}`} />
              <span>{novel.title}</span>
              <ChevronDown size={13} className="side-chevron" />
            </button>
          ))}
        </div>
        <div className="sidebar-bottom">
          <button onClick={() => { setShowMobileNav(false); setShowSettings(true); }}>
            <Settings2 size={17} />
            设置
          </button>
          <button onClick={() => { setShowMobileNav(false); setShowHelp(true); }}>
            <CircleHelp size={17} />
            帮助中心
          </button>
          <div className="profile-row">
            <button className="profile-identity" onClick={() => { setShowMobileNav(false); setShowProfile(true); }} aria-label="编辑作者资料">
              <AuthorAvatar profile={data.profile} />
              <span className="profile-label"><strong>{data.profile.nickname}</strong><small>本地创作工作区</small></span>
              <MoreHorizontal size={18} />
            </button>
          </div>
        </div>
      </aside>
      <div className="app-main" inert={showMobileNav}>
        <header className="app-header">
          <button
            ref={menuButton}
            className="mobile-menu-button"
            aria-controls="workspace-navigation"
            aria-expanded={showMobileNav}
            aria-haspopup="dialog"
            onClick={() => setShowMobileNav(true)}
            aria-label="打开导航"
          >
            <Menu size={20} />
          </button>
          <div className="breadcrumb">
            <span className="breadcrumb-muted">STORY STUDIO</span>
            <span>/</span>
            <strong>{view === "editor" ? data.novels.find((novel) => novel.id === activeNovelId)?.title : viewLabels[view]}</strong>
          </div>
          <div className="header-actions">
            <span className="connection-status">
              <span />
              {loadError ? "连接异常" : refreshing ? "同步中" : "本地已连接"}
            </span>
            <ThemeToggle />
            <WorkspaceAccountButton />
            <button
              className="icon-button"
              aria-label="刷新数据"
              title="刷新数据"
              onClick={() => void load()}
              disabled={refreshing}
            >
              {refreshing ? (
                <Loader2 size={17} className="spin" />
              ) : (
                <RefreshCw size={17} />
              )}
            </button>
            <button
              className="keyboard-hint"
              aria-label="工作区设置"
              title="工作区设置 · ⌘ K / Ctrl K"
              onClick={() => setShowSettings(true)}
            >
              <Command size={13} />K
            </button>
            <button
              className="author-header-button"
              onClick={() => setShowProfile(true)}
              aria-label="编辑作者资料"
            >
              <AuthorAvatar profile={data.profile} className="header-avatar" />
            </button>
          </div>
        </header>
        <main className="page-content">
          <div
            className="workspace-view"
            onAnimationStart={(event) => followGlass(event.currentTarget)}
            key={view === "editor" || (isPlanningView(view) && view !== "insights" && view !== "research") ? `${view}:${activeNovelId}` : view}
          >
            {view === "dashboard" && (
              <Dashboard
                data={{
                  ...data,
                  novels: data.novels.filter((novel) => !novel.archived),
                }}
                onLibrary={() => void navigate("library")}
                onReadNote={setSelectedNote}
                onOpenNovel={(novelId) => void navigate("editor", novelId)}
                onAgent={openAgent}
                onNew={() => setShowNewNovel(true)}
                onDeleteNote={async (noteId) => {
                  try {
                    await api(`/notes/${noteId}`, { method: "DELETE" });
                    await load();
                    notify("灵感卡片已收起。");
                  } catch (error) {
                    notify((error as Error).message, true);
                  }
                }}
                onNewNote={async (payload) => {
                  try {
                    await api<Note>("/notes", {
                      method: "POST",
                      body: JSON.stringify(payload),
                    });
                    await load();
                    notify("灵感已经保存到灵感库。");
                  } catch (error) {
                    notify((error as Error).message, true);
                    throw error;
                  }
                }}
              />
            )}
            {view === "library" && (
              <LibraryView
                data={data}
                onAgent={openAgent}
                onManage={setManagingNovel}
                onOpenNovel={(novelId) => void navigate("editor", novelId)}
                onNew={() => setShowNewNovel(true)}
              />
            )}
            {view === "agent" && (
              <div className="agent-hub-page">
                <GlassTabs<AgentHubSection>
                  aria-label="Agent 工作区"
                  value={agentHubSection}
                  onValueChange={(next) => {
                    if (next !== agentHubSection && planningGuard.current?.() !== false) setAgentHubSection(next);
                  }}
                  options={[
                    { value: "collaboration", label: "协作运行", icon: <Network size={14} /> },
                    { value: "studio", label: "团队工作室", icon: <Bot size={14} /> },
                  ]}
                  className="planning-tabs agent-hub-tabs"
                  size="sm"
                />
                <div className="agent-hub-content" key={`${agentHubSection}:${agentNovelId}:${agentContextChapterId}`}>
                  {agentHubSection === "collaboration" ? (
                    <AgentWorkspace
                      key={`${agentNovelId}:${agentContextChapterId}`}
                      data={data}
                      novelId={agentNovelId}
                      initialChapterId={agentContextChapterId || undefined}
                      onReview={id => void navigate("approvals", agentNovelId, id)}
                      navigationGuard={planningGuard}
                      onSelectNovel={(id) => { setAgentNovelId(id); setAgentContextChapterId(""); }}
                      notify={notify}
                      onRefresh={load}
                    />
                  ) : (
                    <PlanningPage
                      view="studio"
                      navigationGuard={planningGuard}
                      novels={data.novels}
                      novelId={agentNovelId}
                      novelTitle={data.novels.find((novel) => novel.id === agentNovelId)?.title || "当前作品"}
                      onSelectNovel={(id) => { setAgentNovelId(id); setAgentContextChapterId(""); }}
                      onNotify={notify}
                    />
                  )}
                </div>
              </div>
            )}
            {view === "editor" && (
              <Editor
                key={activeNovelId}
                novelId={activeNovelId}
                modelConfigured={data.settings.has_key}
                onExit={() => void navigate("dashboard")}
                onAgent={openAgent}
                onSaved={() => void load()}
                notify={notify}
                navigationGuard={navigationGuard}
              />
            )}
            {view === "world" && (
              <WorldView
                novels={data.novels}
                novelId={activeNovelId}
                onSelectNovel={setActiveNovelId}
                notify={notify}
              />
            )}
            {isPlanningView(view) && (
              <PlanningPage
                view={view}
                navigationGuard={planningGuard}
                onMerged={() => void load()}
                initialProposalId={proposalLink?.novelId === activeNovelId ? proposalLink.id : undefined}
                novels={data.novels}
                notes={data.notes}
                novelId={activeNovelId}
                novelTitle={data.novels.find((novel) => novel.id === activeNovelId)?.title || "当前作品"}
                onSelectNovel={id => { setProposalLink(null); setActiveNovelId(id); }}
                onNotify={notify}
              />
            )}
          </div>
        </main>
      </div>
      {showNewNovel && (
        <NewNovelModal
          onClose={() => setShowNewNovel(false)}
          onCreated={async (novel) => {
            setShowNewNovel(false);
            await load();
            notify("新作品已建立，开始写下第一章吧。");
            void navigate("editor", novel.id);
          }}
          notify={notify}
        />
      )}
      {showProfile && <AuthorProfileDialog profile={data.profile} onClose={() => setShowProfile(false)} onSaved={load} notify={notify} />}
      {showHelp && <HelpDialog onClose={() => setShowHelp(false)} />}
      {selectedNote && (
        <NoteReader
          note={selectedNote}
          onClose={() => setSelectedNote(null)}
          onSaved={load}
          notify={notify}
        />
      )}
      {managingNovel && (
        <NovelManager
          novel={managingNovel}
          onClose={() => setManagingNovel(null)}
          onSaved={load}
          notify={notify}
        />
      )}
      {showSettings && (
        <SettingsModal
          settings={data.settings}
          novels={data.novels}
          onProfile={() => { setShowSettings(false); setShowProfile(true); }}
          onClose={() => setShowSettings(false)}
          onSaved={async () => {
            setShowSettings(false);
            await load();
            notify("工作区已更新。");
          }}
          notify={notify}
        />
      )}
      <GlassToaster
        side="bottom"
        align="end"
        title="工作区通知"
        labels={{ less: "收起", clear: "清空" }}
        aria-label="通知"
        gather={false}
      />
    </div>
  );
}

function Dashboard({
  data,
  onOpenNovel,
  onAgent,
  onNew,
  onDeleteNote,
  onNewNote,
  onLibrary,
  onReadNote,
}: {
  data: Bootstrap;
  onLibrary: () => void;
  onReadNote: (note: Note) => void;
  onOpenNovel: (id: string) => void;
  onAgent: (id: string) => void;
  onNew: () => void;
  onDeleteNote: (id: string) => void;
  onNewNote: (payload: {
    title: string;
    content: string;
    tag: string;
    color: string;
  }) => Promise<void>;
}) {
  const [noteForm, setNoteForm] = useState(false);
  const [noteTitle, setNoteTitle] = useState("");
  const [noteContent, setNoteContent] = useState("");
  const [noteTag, setNoteTag] = useState("随想");
  const [noteColor, setNoteColor] = useState("violet");
  const latestNovel = data.novels[0];
  const dateLabel = new Intl.DateTimeFormat("zh-CN", {
    month: "long",
    day: "numeric",
    weekday: "long",
  }).format(new Date());
  async function submitNote(event: FormEvent) {
    event.preventDefault();
    if (!noteTitle.trim() || !noteContent.trim()) return;
    try {
      await onNewNote({
        title: noteTitle.trim(),
        content: noteContent.trim(),
        tag: noteTag,
        color: noteColor,
      });
      setNoteTitle("");
      setNoteContent("");
      setNoteForm(false);
    } catch {
      return;
    }
  }
  return (
    <div className="dashboard-page">
      <section className="welcome-row">
        <div>
          <p className="eyebrow">
            {dateLabel} <span>·</span> 今天也写一点
          </p>
          <h1>
            让故事，<em>生长。</em>
          </h1>
          <p className="lead-copy">
            你好，{data.profile.nickname}。每一段文字，都是通往另一处世界的入口。
          </p>
        </div>
        <div className="welcome-orbit">
          <OrbitArtwork />
        </div>
      </section>
      <section className="stats-grid">
        <StatCard
          icon={<Feather />}
          label="今日创作"
          value={formatNumber(data.stats.today)}
          suffix="字"
          hint={`目标 ${formatNumber(data.stats.goal)} 字`}
          progress={Math.min(
            100,
            (data.stats.today / Math.max(1, data.stats.goal)) * 100,
          )}
          color="violet"
        />
        <StatCard
          icon={<BookOpen />}
          label="作品总字数"
          value={shortNumber(data.stats.total_words)}
          suffix=""
          hint={`${data.novels.length} 部作品`}
          color="sand"
        />
        <StatCard
          icon={<Clock3 />}
          label="连续创作"
          value={formatNumber(data.stats.streak || 0)}
          suffix="天"
          hint="让灵感成为习惯"
          color="blue"
        />
        <StatCard
          icon={<Sparkles />}
          label="本周完成"
          value={formatNumber(data.stats.completed_week || 0)}
          suffix="章"
          hint="继续保持节奏"
          color="green"
        />
      </section>
      <section className="section-heading-row">
        <div>
          <span className="section-kicker">YOUR STORIES</span>
          <h2>最近作品</h2>
        </div>
        <div className="section-actions">
          <button className="text-button" onClick={onLibrary}>
            管理书架 <ArrowRight size={15} />
          </button>
          <CreateButton onClick={onNew}>
            新建作品
          </CreateButton>
        </div>
      </section>
      <section className="novel-grid">
        {data.novels.slice(0, 3).map((novel, index) => (
          <NovelCard
            key={novel.id}
            novel={novel}
            featured={index === 0}
            onOpen={() => onOpenNovel(novel.id)}
            onAgent={() => onAgent(novel.id)}
          />
        ))}
        <button className="new-novel-card" onClick={onNew}>
          <span>
            <Plus size={23} />
          </span>
          <strong>开启一段新故事</strong>
          <small>让灵感有一个家</small>
        </button>
      </section>
      <section className="lower-grid">
        <div className="notes-section">
          <div className="section-heading-row compact">
            <div>
              <span className="section-kicker">SCRATCHPAD</span>
              <h2>灵感随手记</h2>
            </div>
            {noteForm ? (
              <GlassButton
                material="clear"
                size="sm"
                icon={<X size={15} />}
                iconPosition="start"
                onClick={() => setNoteForm(false)}
              >
                关闭
              </GlassButton>
            ) : (
              <CreateButton size="sm" onClick={() => setNoteForm(true)}>
                新建卡片
              </CreateButton>
            )}
          </div>
          {noteForm && (
            <form className="note-form" onSubmit={submitNote}>
              <input
                value={noteTitle}
                onChange={(event) => setNoteTitle(event.target.value)}
                placeholder="卡片标题"
                aria-label="卡片标题"
              />
              <MarkdownField label="卡片内容" value={noteContent} onChange={setNoteContent} rows={3} required maxLength={20000} />
              <div className="note-form-actions">
                <GlassSelect label={<span className="sr-only">卡片标签</span>} value={noteTag} onValueChange={value => value && setNoteTag(value)} options={["随想", "情节", "世界观", "角色"].map(value => ({ value, label: value }))} className="novel-glass-select note-tag-glass-select" />
                <div className="color-dots">
                  {["violet", "sand", "green", "rose"].map((color) => (
                    <button
                      type="button"
                      key={color}
                      className={`color-dot ${color} ${noteColor === color ? "active" : ""}`}
                      onClick={() => setNoteColor(color)}
                      aria-label={`选择${color}色`}
                    />
                  ))}
                </div>
                <GlassButton
                  material="tinted"
                  className="glass-primary"
                  type="submit"
                >
                  保存卡片
                </GlassButton>
              </div>
            </form>
          )}
          <div className="notes-grid">
            {data.notes.map((note) => (
              <NoteCard
                key={note.id}
                note={note}
                onRead={() => onReadNote(note)}
                onDelete={() => onDeleteNote(note.id)}
              />
            ))}
            {!data.notes.length && (
              <div className="empty-inline">
                <Sparkles size={18} />
                <p>把脑海里闪过的光，先放在这里。</p>
              </div>
            )}
          </div>
        </div>
        <aside className="weekly-card">
          <div className="weekly-card-heading">
            <div>
              <span className="section-kicker">CREATIVE RHYTHM</span>
              <h2>创作节奏</h2>
            </div>
            <span className="weekly-pill">本周</span>
          </div>
          <div className="bar-chart">
            {data.stats.week.map((day) => (
              <div className="bar-column" key={day.day}>
                <div
                  className="bar-track"
                  title={`${day.day} · ${formatNumber(day.count)} 字`}
                >
                  <span
                    style={{
                      height: `${Math.min(100, (day.count / Math.max(1, data.stats.goal)) * 100)}%`,
                    }}
                  />
                </div>
                <small>
                  {new Date(`${day.day}T12:00:00`).toLocaleDateString("zh-CN", {
                    weekday: "narrow",
                  })}
                </small>
              </div>
            ))}
          </div>
          <p className="chart-caption">
            <span className="chart-dot" />
            每日创作字数 <strong>{formatNumber(data.stats.today)} 字</strong>
          </p>
        </aside>
      </section>
      <section className="agents-brief">
        <div className="agents-brief-copy">
          <span className="section-kicker">A CREATIVE TEAM IN YOUR POCKET</span>
          <h2>
            一个人写作，
            <br />
            <em>一支队伍思考。</em>
          </h2>
          <p>四位专属 Agent，从大纲到成稿，陪你把灵感变成完整的故事。</p>
          <button
            className="text-button"
            onClick={() => onAgent(latestNovel?.id || "novel-moon")}
          >
            探索 Agent 协作 <ArrowRight size={15} />
          </button>
        </div>
        <div className="agent-orbs">
          {agents.map((agent, index) => (
            <button
              key={agent.role}
              className={`agent-orb agent-orb-${agent.color}`}
              style={{ zIndex: agents.length - index }}
              onClick={() => onAgent(latestNovel?.id || "novel-moon")}
            >
              <span>{agent.letter}</span>
              <small>
                {agent.name.replace("故事", "").replace("文字", "")}
              </small>
            </button>
          ))}
        </div>
      </section>
    </div>
  );
}

function StatCard({
  icon,
  label,
  value,
  suffix,
  hint,
  progress,
  color,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  suffix: string;
  hint: string;
  progress?: number;
  color: string;
}) {
  return (
    <div className={`stat-card stat-${color}`}>
      <div className="stat-top">
        <span className="stat-icon">{icon}</span>
        <span>{label}</span>
        <MoreHorizontal size={16} />
      </div>
      <div className="stat-value">
        {value}
        <small>{suffix}</small>
      </div>
      <div className="stat-bottom">
        {progress !== undefined ? (
          <div className="progress-track">
            <span style={{ width: `${progress}%` }} />
          </div>
        ) : (
          <span className="stat-spark">✦</span>
        )}
        <small>{hint}</small>
      </div>
    </div>
  );
}

function NovelCard({
  novel,
  featured,
  onOpen,
  onAgent,
}: {
  novel: Novel;
  featured: boolean;
  onOpen: () => void;
  onAgent: () => void;
}) {
  const progress = Math.min(
    100,
    (novel.word_count / Math.max(1, novel.target)) * 100,
  );
  return (
    <article className={`novel-card ${featured ? "featured" : ""}`}>
      <button
        className="novel-cover-button"
        onClick={onOpen}
        aria-label={`打开《${novel.title}》`}
      >
        <Cover
          title={novel.title}
          subtitle={novel.subtitle}
          kind={novel.cover}
        />
      </button>
      <div className="novel-card-info">
        <div className="novel-card-meta">
          <span>{novel.genre}</span>
          <span
            className={`status-pill ${novel.status === "已完结" ? "complete" : ""}`}
          >
            <span />
            {novel.status}
          </span>
        </div>
        <button className="novel-title" onClick={onOpen}>
          {novel.title}
        </button>
        <p>{novel.description}</p>
        <div className="novel-progress">
          <div>
            <span>写作进度</span>
            <strong>{Math.round(progress)}%</strong>
          </div>
          <div className="progress-track">
            <span style={{ width: `${progress}%` }} />
          </div>
        </div>
        <div className="novel-card-footer">
          <span>
            {formatNumber(novel.word_count)} 字 <i>·</i> {novel.chapter_count}{" "}
            章
          </span>
          <div>
            <button
              className="mini-icon-button"
              onClick={onAgent}
              aria-label="与 Agent 协作"
              title="与 Agent 协作"
            >
              <Sparkles size={15} />
            </button>
            <button
              className="mini-icon-button"
              onClick={onOpen}
              aria-label="继续写作"
              title="继续写作"
            >
              <Pencil size={15} />
            </button>
          </div>
        </div>
      </div>
    </article>
  );
}

function NoteCard({
  note,
  onDelete,
  onRead,
}: {
  note: Note;
  onDelete: () => void;
  onRead: () => void;
}) {
  return (
    <article className={`note-card note-${note.color}`}>
      <div className="note-card-head">
        <span className="note-tag">{note.tag}</span>
        <button onClick={onDelete} aria-label="删除灵感卡片" title="删除">
          <Trash2 size={14} />
        </button>
      </div>
      <button className="note-open" onClick={onRead}>
        <h3>{note.title}</h3>
        <MarkdownContent content={note.content} compact interactive={false} className="note-markdown" />
      </button>
      <small>
        {new Date(note.created_at).toLocaleDateString("zh-CN", {
          month: "short",
          day: "numeric",
        })}
      </small>
    </article>
  );
}

function LibraryView({
  data,
  onOpenNovel,
  onNew,
  onAgent,
  onManage,
}: {
  data: Bootstrap;
  onOpenNovel: (id: string) => void;
  onNew: () => void;
  onAgent: (id: string) => void;
  onManage: (novel: Novel) => void;
}) {
  const [tab, setTab] = useState("all");
  const [query, setQuery] = useState("");
  const [showArchived, setShowArchived] = useState(false);
  const visibleNovels = data.novels.filter(novel => Boolean(novel.archived) === showArchived);
  const genreOptions = [
    { value: "all", label: "全部" },
    ...Array.from(new Set(visibleNovels.map((novel) => novel.genre))).map(genre => ({ value: `genre:${genre}`, label: genre })),
  ];
  const activeTab = genreOptions.some(option => option.value === tab) ? tab : "all";
  const novels = visibleNovels.filter(
    (novel) =>
      (activeTab === "all" || `genre:${novel.genre}` === activeTab) &&
      (novel.title + novel.description).includes(query),
  );
  return (
    <div className="library-page">
      <div className="page-title-row">
        <div>
          <span className="section-kicker">YOUR LIBRARY</span>
          <h1>作品书架</h1>
          <p>所有故事，都值得被认真保存。</p>
        </div>
        <CreateButton onClick={onNew}>
          新建作品
        </CreateButton>
      </div>
      <div className="world-toolbar">
        <GlassTabs
          aria-label="创作类型"
          value={activeTab}
          onValueChange={setTab}
          options={genreOptions}
        />
        <input
          className="library-search"
          aria-label="搜索作品"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="搜索作品…"
        />
        <button
          className={
            showArchived ? "outline-button selected" : "outline-button"
          }
          onClick={() => setShowArchived(!showArchived)}
        >
          {showArchived ? "返回活跃作品" : "已归档作品"}
        </button>
      </div>
      <div className="library-grid">
        {novels.map((novel) => (
          <div className="managed-novel" key={novel.id}>
            <NovelCard
              novel={novel}
              featured={false}
              onOpen={() => onOpenNovel(novel.id)}
              onAgent={() => onAgent(novel.id)}
            />
            <button
              className="manage-novel-button"
              aria-label={`管理《${novel.title}》`}
              onClick={() => onManage(novel)}
            >
              <Settings2 size={14} />
              作品设置
            </button>
          </div>
        ))}
        {!showArchived && (
          <button className="new-novel-card large" onClick={onNew}>
            <span>
              <Plus size={23} />
            </span>
            <strong>开启一段新故事</strong>
            <small>从一个标题开始</small>
          </button>
        )}
      </div>
      {!novels.length && showArchived && (
        <div className="empty-state">
          <BookOpen />
          <p>还没有归档的作品。</p>
        </div>
      )}
    </div>
  );
}

function initialRunSelection(anchor: string | null): RunContextDraft {
  return {
    mode: "current", anchor_chapter_id: anchor,
    chapter_ids: [], neighbor_count: 1, entity_ids: [], decision_ids: [], researchChoices: [], world_map: null,
    ...emptyStorySelection(),
  };
}

function AgentWorkspace({
  data,
  novelId,
  initialChapterId,
  onReview,
  navigationGuard,
  onSelectNovel,
  notify,
  onRefresh,
}: {
  data: Bootstrap;
  novelId: string;
  initialChapterId?: string;
  onReview: (id: string) => void;
  navigationGuard: React.RefObject<(() => boolean) | null>;
  onSelectNovel: (id: string) => void;
  notify: (text: string, error?: boolean) => void;
  onRefresh: () => Promise<void>;
}) {
  const [roles, setRoles] = useState<AgentRole[]>([
    "planner",
    "world",
    "writer",
    "editor",
  ]);
  const [agentProfiles, setAgentProfiles] = useState<AgentProfileOption[]>([]);
  const [agentProviders, setAgentProviders] = useState<AgentProviderOption[]>([]);
  const [agentTeams, setAgentTeams] = useState<AgentTeam[]>([]);
  const [agentTeamId, setAgentTeamId] = useState("");
  const [teamParallel, setTeamParallel] = useState(false);
  const [agentTeamError, setAgentTeamError] = useState("");
  const [agentProfileIds, setAgentProfileIds] = useState<Partial<Record<AgentRole, string>>>({});
  const [agentProfileError, setAgentProfileError] = useState("");
  const [taskDrafts, setTaskDrafts] = useState<TaskDraft[]>([]);
  const [toolDraft, setToolDraft] = useState<ToolDraft | null>(null);
  const [submittingRun, setSubmittingRun] = useState(false);
  const [rosterVersion, setRosterVersion] = useState(0);
  function refreshRecipients() {
    setToolDraft(current => current ? { ...current, consent: undefined } : null);
    setTaskDrafts(current => current.map(draft => ({ ...draft, recipient: null, preference: undefined, confirmed: false })));
    setRosterVersion(current => current + 1);
  }
  const [prompt, setPrompt] = useState(
    "依据当前作品的最新章节和世界观设定，梳理下一章的冲突，检查人物与规则的一致性，并创作一段延续原文风格的正文。结尾留下一条可以回收的线索。",
  );
  const [images, setImages] = useState<AgentRunImage[]>([]);
  const [readingImages, setReadingImages] = useState(false);
  const [imageDropActive, setImageDropActive] = useState(false);
  const [resuming, setResuming] = useState(false);
  const imageInput = useRef<HTMLInputElement>(null);
  const [monitoredRun, setMonitoredRun] = useState<Run | null>(null);
  const [historyRunId, setHistoryRunId] = useState<string | null>(null);
  const [selectedTask, setSelectedTask] = useState<string | null>(null);
  const [contextDraft, setContextSelection] = useState(() => initialRunSelection(initialChapterId || null));
  const contextSelection = useMemo(() => runContextSelection(novelId, contextDraft), [novelId, contextDraft]);
  const { available, preview, loading: contextLoading, issue: previewIssue, empty: contextEmpty } = useContextPreview(novelId, contextSelection);
  const chapters = available?.chapters || [];
  const currentAnchor = contextSelection.anchor_chapter_id || preview?.selection.anchor_chapter_id ||
    chapters.filter(chapter => chapter.status === "写作中").at(-1)?.id || chapters.at(-1)?.id || null;
  const [contextEntityQuery, setContextEntityQuery] = useState("");
  const refreshPreview = () => setContextSelection(current => ({ ...current }));
  useEffect(() => {
    setImages([]);
  }, [novelId]);
  const novel =
    data.novels.find((item) => item.id === novelId) || data.novels[0];
  const history = data.runs.filter(item => item.novel_id === novelId);
  const latest = history[0];
  const run = history.find(item => item.id === historyRunId) ?? monitoredRun;
  const selectedTeam = agentTeams.find((team) => team.id === agentTeamId);
  const selectedTeamProfiles = (selectedTeam?.members || []).map((member) => ({
    member,
    profile: agentProfiles.find((profile) => profile.id === member.profile_id),
  }));
  const roleHasModel = (role: AgentRole) => {
    const profile = agentProfiles.find((item) => item.id === agentProfileIds[role]);
    if (!profile?.provider_id) return data.settings.has_key;
    return agentProviders.some((provider) => provider.id === profile.provider_id && provider.has_api_key);
  };
  const imageRecipientRoles = roles.filter((role) => {
    const profileId = agentProfileIds[role];
    if (!roleHasModel(role)) return false;
    if (!profileId) return true;
    return agentProfiles.find((profile) => profile.id === profileId)?.capabilities.includes("read_images") ?? false;
  });
  const teamModelRecipients = selectedTeamProfiles.filter(({ profile }) => {
    if (!profile?.provider_id) return data.settings.has_key;
    return agentProviders.some((provider) => provider.id === profile.provider_id && provider.has_api_key);
  });
  const teamImageRecipients = teamModelRecipients.filter(({ profile }) => profile?.capabilities.includes("read_images"));
  const taskTargets: TaskTarget[] = [];
  if (selectedTeam) {
    for (const { member, profile } of teamModelRecipients) {
      if (profile?.enabled && profile.capabilities.includes("read_project")) taskTargets.push({
        novelId, profileId: profile.id, profileRevision: profile.revision, shared: profile.novel_id === null,
        teamId: selectedTeam.id, teamRevision: selectedTeam.revision, label: `${member.position + 1} · ${profile.name}`,
      });
    }
  } else if (!agentTeamId) {
    for (const role of roles) {
      const profile = agentProfiles.find(item => item.id === agentProfileIds[role]);
      if (profile?.enabled && roleHasModel(role) && profile.capabilities.includes("read_project")) taskTargets.push({
        novelId, role, profileId: profile.id, profileRevision: profile.revision, shared: profile.novel_id === null,
        label: `${agents.find(agent => agent.role === role)?.name ?? role} · ${profile.name}`,
      });
    }
  }
  const taskIssue = taskMemoryProblem(taskDrafts, taskTargets);
  const modelProfiles = agentTeamId ? teamModelRecipients.map(({ profile }) => profile) :
    roles.filter(roleHasModel).map(role => agentProfiles.find(profile => profile.id === agentProfileIds[role]));
  const proposalWriters = agentTeamId ? modelProfiles : roles.includes("writer") && roleHasModel("writer")
    ? [agentProfiles.find(profile => profile.id === agentProfileIds.writer)] : [];
  const proposalEditors = agentTeamId ? modelProfiles : roles.includes("world") && roleHasModel("world")
    ? [agentProfiles.find(profile => profile.id === agentProfileIds.world)] : [];
  const proposalTool = proposalToolState(novelId, proposalWriters, selectedTeam, chapters, preview, toolDraft,
    proposalEditors, available?.entities);
  const recipients = (capability: string) => modelProfiles.flatMap(profile =>
    profile?.enabled && profile.capabilities.includes(capability) ? [profile.name] : []);
  const decisionRecipients = recipients("read_decisions");
  const researchRecipients = recipients("read_research_documents");
  const researchIssue = researchSelectionProblem(novelId, contextDraft, researchRecipients, preview);
  const mapRecipients = mapRecipientsFor(novelId, modelProfiles);
  const versionRecipients = contextRecipientsFor(novelId, modelProfiles, "read_versions");
  const versionIssue = versionSelectionProblem(contextDraft, versionRecipients.names, preview);
  const mapMaterial = preview && available?.map_selection;
  const mapIssue = mapSelectionProblem(contextDraft, mapRecipients.names, preview, mapMaterial);
  const storyRecipients = storyRecipientsFor(novelId, modelProfiles, contextSelection);
  const storyIssue = storySelectionProblem(contextSelection, available?.story, storyRecipients);
  const effectiveImageRecipientNames = resolveImageRecipientNames(
    Boolean(agentTeamId),
    imageRecipientRoles.map((role) => agents.find((agent) => agent.role === role)?.name ?? role),
    teamImageRecipients.map(({ member }) => member.name),
  );
  const canSendImages = effectiveImageRecipientNames.length > 0;
  const activeModelLabels = [...new Set(agentTeamId ? selectedTeamProfiles.flatMap(({ profile }) => {
    if (!profile) return [];
    if (profile.provider_id) {
      const provider = agentProviders.find((item) => item.id === profile.provider_id);
      return provider?.has_api_key ? [profile.model || provider.model] : [];
    }
    return data.settings.has_key ? [profile.model || data.settings.model] : [];
  }) : roles.flatMap((role) => {
    const profile = agentProfiles.find((item) => item.id === agentProfileIds[role]);
    if (profile?.provider_id) {
      const provider = agentProviders.find((item) => item.id === profile.provider_id);
      return provider?.has_api_key ? [profile.model || provider.model] : [];
    }
    return data.settings.has_key ? [profile?.model || data.settings.model] : [];
  }))];
  useEffect(() => {
    let active = true;
    setAgentProfiles([]);
    setAgentProviders([]);
    setAgentProfileError("");
    void Promise.all([
      api<AgentProfileOption[]>(`/agent-studio/agents?novel_id=${encodeURIComponent(novelId)}`),
      api<AgentProviderOption[]>("/agent-studio/providers"),
    ]).then(([items, providers]) => {
      if (active) {
        setAgentProfiles(items);
        setAgentProviders(providers);
        const available = new Set(items.filter((item) => item.enabled).map((item) => item.id));
        setAgentProfileIds((current) => Object.fromEntries(Object.entries(current).filter(([, profileId]) => profileId && available.has(profileId))));
      }
    }).catch((error) => {
      if (active) setAgentProfileError((error as Error).message);
    });
    return () => { active = false; };
  }, [novelId, rosterVersion]);
  useEffect(() => {
    let active = true;
    setAgentTeams([]);
    setAgentTeamError("");
    void api<AgentTeam[]>(`/agent-studio/teams?novel_id=${encodeURIComponent(novelId)}`)
      .then((teams) => {
        if (active) setAgentTeams(teams);
      })
      .catch((error) => {
        if (active) setAgentTeamError((error as Error).message);
      });
    return () => { active = false; };
  }, [novelId, rosterVersion]);
  useEffect(() => {
    if (latest) setMonitoredRun(current => reconcileRun(current, latest));
  }, [latest]);
  const activeRunId = monitoredRun && isRunActive(monitoredRun.status) ? monitoredRun.id : null;
  useEffect(() => {
    if (!activeRunId) return;
    const controller = new AbortController();
    let timer: number;
    let failures = 0;
    async function poll() {
      try {
        const fresh = await api<Run>(`/runs/${activeRunId}`, { signal: controller.signal });
        if (controller.signal.aborted) return;
        if (fresh.id !== activeRunId || fresh.novel_id !== novelId) throw new Error("协作记录不匹配。");
        failures = 0;
        setMonitoredRun(current => reconcileRun(current, fresh));
        if (isRunActive(fresh.status)) {
          timer = window.setTimeout(poll, 1200);
        } else {
          if (fresh.status === "completed") notify("Agent 协作完成，成果已经可以审阅。");
          await onRefresh();
        }
      } catch {
        if (controller.signal.aborted) return;
        if (++failures < 3) timer = window.setTimeout(poll, 1200 * failures);
        else notify("协作状态连接中断，请刷新数据重新连接。", true);
      }
    }
    timer = window.setTimeout(poll, 1200);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [activeRunId, novelId, notify, onRefresh, latest]);
  const taskProgress = summarizeRunTaskProgress(run?.tasks.map((task) => task.status) || []);
  const activeTask =
    run?.tasks.find((task) => task.status === "running") ||
    run?.tasks.find((task) => task.status === "queued");
  async function addImages(files: FileList | File[] | null) {
    const selectedFiles = files ? Array.from(files) : [];
    if (!selectedFiles.length) return;
    if (!canSendImages) {
      notify("请先配置可用模型密钥；选用 Agent 档案时，还需至少一位获准读取图片。", true);
      if (imageInput.current) imageInput.current.value = "";
      return;
    }
    const imageFiles = selectedFiles.filter((file) => ["image/png", "image/jpeg", "image/webp"].includes(file.type));
    const errors = selectedFiles
      .filter((file) => !["image/png", "image/jpeg", "image/webp"].includes(file.type))
      .map((file) => `${file.name}：仅支持 PNG、JPEG、WebP`);
    if (!imageFiles.length) {
      if (errors.length) notify(`图片未添加：${errors.join("；")}`, true);
      if (imageInput.current) imageInput.current.value = "";
      return;
    }
    if (images.length + imageFiles.length > 3) {
      notify("每轮协作最多发送 3 张图片。", true);
      if (imageInput.current) imageInput.current.value = "";
      return;
    }
    setReadingImages(true);
    const accepted: AgentRunImage[] = [];
    let totalBytes = images.reduce((total, image) => total + image.size, 0);
    try {
      for (const file of imageFiles) {
        if (file.size > 2 * 1024 * 1024) {
          errors.push(`${file.name}：单张不能超过 2 MiB`);
          continue;
        }
        if (totalBytes + file.size > 6 * 1024 * 1024) {
          errors.push(`${file.name}：本轮图片总量不能超过 6 MiB`);
          continue;
        }
        try {
          const dataUrl = await new Promise<string>((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => typeof reader.result === "string" ? resolve(reader.result) : reject(new Error("读取结果无效"));
            reader.onerror = () => reject(new Error("读取失败"));
            reader.readAsDataURL(file);
          });
          await new Promise<void>((resolve, reject) => {
            const preview = new window.Image();
            preview.onload = () => preview.width * preview.height > 20_000_000
              ? reject(new Error("图片像素尺寸不能超过 2000 万"))
              : resolve();
            preview.onerror = () => reject(new Error("无法识别图片内容"));
            preview.src = dataUrl;
          });
          accepted.push({ id: crypto.randomUUID(), name: file.name, size: file.size, dataUrl });
          totalBytes += file.size;
        } catch (error) {
          errors.push(`${file.name}：${(error as Error).message}`);
        }
      }
      if (accepted.length) setImages((current) => [...current, ...accepted]);
      if (errors.length) notify(`部分图片未添加：${errors.join("；")}`, true);
    } finally {
      setReadingImages(false);
      if (imageInput.current) imageInput.current.value = "";
    }
  }
  async function start() {
    if (!novel || !prompt.trim() || (!agentTeamId && !roles.length))
      throw new Error("请填写创作目标，并选择 Agent 角色或团队。");
    if (images.length && !canSendImages)
      throw new Error("当前所选 Agent 档案都未获准读取图片，请在 Agent 工作室开启“本次运行附带图片”权限。");
    if (contextSelection.decision_ids.length && !decisionRecipients.length)
      throw new Error("请为参与角色选择可读取创作决策的模型档案，或清空已选决策。");
    if (researchIssue) throw new Error(researchIssue);
    if (mapIssue) throw new Error(mapIssue);
    if (versionIssue) throw new Error(versionIssue);
    if (storyIssue || previewIssue) throw new Error(storyIssue || previewIssue);
    if (contextLoading || !preview || novel.id !== novelId)
      throw new Error("正在核对上下文，请稍候再启动。");
    if (!preview.can_run)
      throw new Error("所选上下文超过容量，请减少所选资料后再启动。");
    if ((contextSelection.time_range || contextSelection.plot_line_ids.length) && !preview.story_snapshot)
      throw new Error("剧情资料尚未核对，请刷新预览。");
    const taskMemories = taskMemoryRequest(taskDrafts, taskTargets);
    if (proposalTool.issue) throw new Error(proposalTool.issue);
    setSubmittingRun(true);
    try {
      const request: RunCreateRequest = {
        novel_id: novel.id,
        prompt: prompt.trim(),
        roles: agentTeamId ? undefined : roles,
        agent_profile_ids: agentTeamId ? {} : Object.fromEntries(
          roles.flatMap((role) => agentProfileIds[role] ? [[role, agentProfileIds[role]]] : []),
        ),
        context: { ...contextSelection, anchor_chapter_id: preview.selection.anchor_chapter_id },
        expected_story_snapshot: preview.story_snapshot,
        expected_story_recipients: preview.story_snapshot ? storyRecipients.expected : undefined,
        expected_map_snapshot: preview.map_snapshot,
        expected_map_recipients: preview.map_snapshot ? mapRecipients.expected : undefined,
        expected_version_snapshot: preview.version_snapshot,
        expected_version_recipients: preview.version_snapshot ? versionRecipients.expected : undefined,
        ...(taskMemories.length ? { task_memories: taskMemories } : {}),
        ...(proposalTool.request ? { tool_request: proposalTool.request } : {}),
        images: images.map((image) => ({ data_url: image.dataUrl })),
        team_id: agentTeamId || undefined,
        team_parallel: agentTeamId ? teamParallel : undefined,
      };
      const created = await api<Run>("/runs", {
        method: "POST",
        body: JSON.stringify(request),
      });
      checkTaskReceipt(created, taskDrafts);
      checkProposalReceipt(created, novelId, agentTeamId || undefined, proposalTool.request);
      setToolDraft(null);
      if (contextDraft.world_map) setContextSelection(current => current.world_map === contextDraft.world_map
        ? { ...current, world_map: null } : current);
      if (contextDraft.chapter_versions?.length) setContextSelection(current => ({
        ...current, chapter_versions: current.chapter_versions?.filter(choice => !contextDraft.chapter_versions?.includes(choice)),
      }));
      if (taskMemories.length) setTaskDrafts(current => current.filter(draft => !taskDrafts.includes(draft)));
      if (contextDraft.researchChoices.length) setContextSelection(current => ({
        ...current, researchChoices: current.researchChoices.filter(choice => !contextDraft.researchChoices.includes(choice)),
      }));
      setImages([]);
      setMonitoredRun(created);
      setHistoryRunId(null);
      setSelectedTask(null);
      notify(
        created.mode === "local"
          ? "已启动本地创作分析。连接模型后可生成正文。"
          : "Agent 团队已开始工作。",
      );
    } catch (error) {
      if (taskMemories.length || proposalTool.request || preview.story_snapshot || preview.map_snapshot || preview.version_snapshot) refreshRecipients();
      if (preview.story_snapshot || preview.map_snapshot || preview.version_snapshot || contextSelection.research_documents.length || proposalTool.request) refreshPreview();
      throw error;
    } finally {
      setSubmittingRun(false);
    }
  }
  async function cancel() {
    if (!activeRunId) return;
    try {
      const cancelled = await api<Run>(`/runs/${activeRunId}/cancel`, { method: "POST" });
      setMonitoredRun(current => reconcileRun(current, cancelled));
      notify("协作已取消。");
      await onRefresh();
    } catch (error) {
      notify((error as Error).message, true);
    }
  }
  async function resume() {
    if (!run?.can_resume || resuming) return;
    if (!window.confirm("继续原协作？将使用原轮冻结的资料和模型配置，保留已完成产物，仅重试未完成步骤。中断时未返回的模型请求可能已计费，重试可能再次计费。当前输入框的改动不会加入此次续跑。")) return;
    setResuming(true);
    try {
      const continued = await api<Run>(`/runs/${run.id}/resume`, {
        method: "POST", body: JSON.stringify({ novel_id: run.novel_id, confirm_retry: true }),
      });
      setMonitoredRun(continued);
      setHistoryRunId(null);
      setSelectedTask(null);
      notify("已从未完成的 Agent 步骤继续；已完成成果保留在本次记录中。");
      await onRefresh();
    } catch (error) {
      notify((error as Error).message, true);
    } finally {
      setResuming(false);
    }
  }
  async function apply() {
    if (!run) return;
    try {
      const result = await api<{ kind: string }>(`/runs/${run.id}/apply`, {
        method: "POST",
      });
      notify(
        result.kind === "chapter"
          ? "创作成果已保存为新章节。"
          : "协作记录已保存到灵感库。",
      );
      await onRefresh();
    } catch (error) {
      notify((error as Error).message, true);
    }
  }
  function chooseContextMode(mode: RunContextSelection["mode"]) {
    setContextSelection(current => {
      const anchor = current.anchor_chapter_id || currentAnchor;
      const chapterIds = mode === "selected" && !current.researchChoices.length && !current.world_map && !current.chapter_versions?.length
        ? current.chapter_ids.length ? current.chapter_ids : anchor ? [anchor] : []
        : current.chapter_ids;
      return { ...current, mode, anchor_chapter_id: anchor, chapter_ids: chapterIds };
    });
  }
  function toggleContextChapter(chapterId: string) {
    setContextSelection(current => ({
      ...current,
      chapter_ids: current.chapter_ids.includes(chapterId)
        ? current.chapter_ids.filter(id => id !== chapterId)
        : [...current.chapter_ids, chapterId],
    }));
  }
  function toggleContextEntity(entityId: string) {
    setContextSelection(current => ({
      ...current,
      entity_ids: current.entity_ids.includes(entityId)
        ? current.entity_ids.filter(id => id !== entityId)
        : [...current.entity_ids, entityId],
    }));
  }
  const matchingEntities = (available?.entities || []).filter(entity =>
    `${entity.kind} ${entity.name}`.toLocaleLowerCase().includes(contextEntityQuery.trim().toLocaleLowerCase()),
  ).slice(0, 100);
  return (
    <div className="agent-page">
      <section className="agent-hero">
        <div>
          <span className="section-kicker">MULTI-AGENT WORKSPACE</span>
          <h1>
            让一群 Agent，
            <br />
            <em>一起为你写作。</em>
          </h1>
          <p>从灵感到完整章节，让不同视角在同一张创作桌上碰撞。</p>
        </div>
        <div className="agent-network">
          <div className="network-ring ring-one" />
          <div className="network-ring ring-two" />
          <div className="network-core">
            <Sparkles size={28} />
          </div>
          {agents.map((agent, index) => (
            <span key={agent.role} className={`network-node node-${index}`}>
              {agent.letter}
            </span>
          ))}
        </div>
      </section>
      <section
        className={`agent-console${imageDropActive ? " is-image-drop-active" : ""}`}
        onDragEnter={(event) => {
          if (Array.from(event.dataTransfer.types).includes("Files")) {
            event.preventDefault();
            setImageDropActive(true);
          }
        }}
        onDragOver={(event) => {
          if (Array.from(event.dataTransfer.types).includes("Files")) {
            event.preventDefault();
            event.dataTransfer.dropEffect = "copy";
            setImageDropActive(true);
          }
        }}
        onDragLeave={(event) => {
          const nextTarget = event.relatedTarget;
          if (!(nextTarget instanceof Node) || !event.currentTarget.contains(nextTarget)) setImageDropActive(false);
        }}
        onDrop={(event) => {
          if (Array.from(event.dataTransfer.types).includes("Files")) {
            event.preventDefault();
            void addImages(event.dataTransfer.files);
          }
          setImageDropActive(false);
        }}
      >
        {imageDropActive && <div className="agent-image-drop-hint" role="status"><ImagePlus size={18} />松开以添加图片</div>}
        <div className="agent-console-head">
          <div>
            <span className="section-kicker">START A RUN</span>
            <h2>发起一次创作协作</h2>
          </div>
          <div className="novel-select agent-novel-select">
            <BookOpen size={15} />
            <GlassSelect label={<span className="sr-only">选择作品</span>} value={novel?.id || null} disabled={!data.novels.length || submittingRun} onValueChange={value => {
              if (value && value !== novelId && navigationGuard.current?.() !== false) onSelectNovel(value);
            }} options={data.novels.map(item => ({ value: item.id, label: item.title }))} className="novel-glass-select agent-novel-glass-select" />
          </div>
        </div>
        <textarea
          className="agent-prompt"
          value={prompt}
          onChange={(event) => setPrompt(event.target.value)}
          aria-label="协作目标"
          rows={4}
          placeholder="告诉 Agent 你想推进什么…"
          onPaste={(event) => {
            const files = Array.from(event.clipboardData.items)
              .filter((item) => item.kind === "file" && item.type.startsWith("image/"))
              .map((item) => item.getAsFile())
              .filter((file): file is File => file !== null);
            if (files.length) {
              event.preventDefault();
              void addImages(files);
            }
          }}
        />
        <div className="agent-image-attachments" aria-label="本轮协作图片">
          <input
            ref={imageInput}
            className="agent-image-input"
            type="file"
            accept="image/png,image/jpeg,image/webp"
            multiple
            aria-label="选择要发送给 Agent 的图片"
            onChange={(event) => void addImages(event.target.files)}
          />
          <GlassButton
            size="sm"
            icon={readingImages ? <Loader2 className="agent-image-spinner" /> : <ImagePlus />}
            iconPosition="start"
            className="agent-image-add"
            disabled={!canSendImages || readingImages || images.length >= 3}
            onClick={() => imageInput.current?.click()}
          >
            {readingImages ? "读取中" : "添加图片"}
          </GlassButton>
          <small>PNG、JPEG、WebP · 最多 3 张，每张 2 MiB · 可点击、粘贴或拖入 · 仅用于本轮</small>
          {images.length > 0 && effectiveImageRecipientNames.length > 0 && <small role="status">图片将发送给：{effectiveImageRecipientNames.join("、")}。未获授权的 Agent 不会收到图片。</small>}
          {images.length > 0 && effectiveImageRecipientNames.length === 0 && <small className="agent-image-warning" role="status">当前所选 Agent 档案均未获准读取图片；请在 Agent 工作室授予“本次运行附带图片”权限。</small>}
          {images.map((image) => (
            <div className="agent-image-preview" key={image.id}>
              <Image src={image.dataUrl} alt={image.name} title={image.name} width={36} height={36} unoptimized />
              <button
                type="button"
                className="agent-image-remove"
                aria-label={`移除图片 ${image.name}`}
                title="移除图片"
                onClick={() => setImages((current) => current.filter((item) => item.id !== image.id))}
              >
                <X size={11} />
              </button>
            </div>
          ))}
          {!canSendImages && <small className="agent-image-model-hint">请先配置可用模型密钥；使用 Agent 档案或团队时，至少一位参与者需获准读取图片。</small>}
        </div>
        {!agentTeamId && <div className="agent-role-selector">
          <span>参与角色</span>
          {agents.map((agent) => (
            <button
              key={agent.role}
              className={
                roles.includes(agent.role)
                  ? ["role-chip", "workbench-glass-toggle", "selected", agent.color].join(" ")
                  : "role-chip workbench-glass-toggle"
              }
              aria-pressed={roles.includes(agent.role)}
              disabled={submittingRun}
              onClick={() =>
                setRoles((current) =>
                  current.includes(agent.role)
                    ? current.filter((role) => role !== agent.role)
                    : [...current, agent.role],
                )
              }
            >
              <span>{agent.letter}</span>
              {agent.name}
              <Check size={13} />
            </button>
          ))}
        </div>}
        <div className="agent-profile-run-selectors" aria-label="选择运行团队和角色档案">
          {!agentTeamId && <>
          <div><strong>本轮角色配置</strong><small>可为选中的固定角色加载已启用档案；档案内容会在启动时冻结为任务快照。</small></div>
          {agentProfileError ? <p role="status">暂时无法读取 Agent 档案：{agentProfileError}</p> : agentProfiles.filter((item) => item.enabled).length === 0 ? <p>暂无已启用档案，可在 Agent 工作室中新建。</p> : roles.map((role) => {
            const selected = agents.find((item) => item.role === role);
            return <label key={role}><span>{selected?.name ?? role}</span><GlassSelect
              label={<span className="sr-only">为{selected?.name ?? role}选择配置</span>}
              disabled={submittingRun}
              value={agentProfileIds[role] ?? null}
              placeholder="使用内置角色"
              options={[{ value: "__builtin__", label: "使用内置角色" }, ...agentProfiles.filter((item) => item.enabled).map((item) => ({ value: item.id, label: `${item.name} · ${item.role}` }))]}
              onValueChange={(value) => setAgentProfileIds((current) => {
                const next = { ...current };
                if (!value || value === "__builtin__") delete next[role];
                else next[role] = value;
                return next;
              })}
              className="novel-glass-select agent-profile-run-glass-select"
            /></label>;
          })}
          </>}
          <label><span>Agent 团队</span><GlassSelect
            label={<span className="sr-only">选择 Agent 团队</span>}
            disabled={submittingRun}
            value={agentTeamId || "__none__"}
            options={[{ value: "__none__", label: "不使用团队" }, ...agentTeams.map((team) => ({ value: team.id, label: `${team.name} · ${team.members.length} 位成员` }))]}
            onValueChange={(value) => {
              setAgentTeamId(value && value !== "__none__" ? value : "");
              setTeamParallel(false);
            }}
            className="novel-glass-select agent-profile-run-glass-select"
          /></label>
          {selectedTeam && <>
            <label><span>执行方式</span><GlassSelect
              label={<span className="sr-only">团队执行方式</span>} density="compact"
              value={teamParallel ? "parallel" : "sequential"}
              options={[{ value: "sequential", label: "按依赖顺序执行" }, { value: "parallel", label: "并行执行独立任务" }]}
              onValueChange={(value) => setTeamParallel(value === "parallel")}
              className="novel-glass-select agent-profile-run-glass-select"
            /></label>
            <p>{teamParallel ? "最多同时执行 4 个任务，依赖完成后再启动后续成员。" : "按团队依赖和成员顺序逐项执行。"}</p>
          </>}
          {agentTeamError && <p role="status">暂时无法读取 Agent 团队：{agentTeamError}</p>}
          <AgentTaskMemory drafts={taskDrafts} setDrafts={setTaskDrafts} targets={taskTargets} locked={submittingRun}
            issue={taskIssue} guard={navigationGuard} refresh={refreshRecipients} />
        </div>
        <section className="agent-context-manager" aria-label="选择 Agent 创作上下文">
          <div className="agent-context-heading">
            <div><span className="section-kicker">CONTEXT MANAGER</span><h3>本轮参考资料</h3><p>默认选择作品资料和当前章节，各档案按权限取用。</p></div>
            <span className="agent-context-token-count">{contextEmpty ? "待选资料" : contextLoading ? "正在估算…" : preview ? `约 ${formatNumber(preview.estimated_tokens)} tokens` : "请核对选择"}</span>
          </div>
          <div className="agent-context-mode-grid">
            {[
              ["current", "当前章节", "只读取所选章节"],
              ["selected", "手动选择", "章节、设定或参考资料"],
              ["adjacent", "前后章节", "读取邻近章节范围"],
              ["full_book", "整本作品", "尝试读取全书与设定"],
            ].map(([mode, title, description]) => <label key={mode} className={contextSelection.mode === mode ? "selected" : ""}>
              <input type="radio" name="agent-context-mode" checked={contextSelection.mode === mode} onChange={() => chooseContextMode(mode as RunContextSelection["mode"])} />
              <span><strong>{title}</strong><small>{description}</small></span>
            </label>)}
          </div>
          {contextSelection.mode !== "selected" && contextSelection.mode !== "full_book" && <label className="agent-context-anchor">
            <span>{contextSelection.mode === "adjacent" ? "中心章节" : "当前章节"}</span>
            <GlassSelect label={<span className="sr-only">{contextSelection.mode === "adjacent" ? "中心章节" : "当前章节"}</span>} value={currentAnchor} placeholder="暂无章节" disabled={!available?.chapters.length} onValueChange={value => setContextSelection(current => ({ ...current, anchor_chapter_id: value }))} options={(available?.chapters || []).map(chapter => ({ value: chapter.id, label: `${String(chapter.position + 1).padStart(2, "0")} · ${chapter.title}` }))} className="novel-glass-select agent-context-glass-select" />
            {contextSelection.mode === "adjacent" && <GlassSelect label={<span className="sr-only">前后章节数量</span>} value={String(contextSelection.neighbor_count)} onValueChange={value => value && setContextSelection(current => ({ ...current, neighbor_count: Number(value) }))} options={[1, 2, 3, 5].map(count => ({ value: String(count), label: `前后各 ${count} 章` }))} className="novel-glass-select agent-context-glass-select" />}
          </label>}
          {contextSelection.mode === "selected" && <div className="agent-context-checklist" aria-label="选择章节">
            <strong>章节目录</strong>
            {(available?.chapters || []).map(chapter => <label key={chapter.id}><input type="checkbox" checked={contextSelection.chapter_ids.includes(chapter.id)} onChange={() => toggleContextChapter(chapter.id)} /><span>{String(chapter.position + 1).padStart(2, "0")} · {chapter.title}</span><small>{chapter.status}</small></label>)}
          </div>}
          {contextSelection.mode !== "full_book" && <div className="agent-context-checklist agent-context-entities" aria-label="选择人物或世界观">
            <div className="agent-context-list-heading"><strong>人物与世界观</strong><span>{contextSelection.entity_ids.length} 项已选</span></div>
            <input className="agent-context-search" value={contextEntityQuery} onChange={event => setContextEntityQuery(event.target.value)} placeholder="按名称或类别筛选设定" aria-label="筛选人物和设定" />
            {matchingEntities.map(entity => <label key={entity.id}><input type="checkbox" checked={contextSelection.entity_ids.includes(entity.id)} onChange={() => toggleContextEntity(entity.id)} /><span>{entity.name}</span><small>{entity.kind}</small></label>)}
            {(available?.entities.length || 0) > matchingEntities.length && <p className="agent-context-hint">只显示前 100 项；请用上方搜索定位更多内容。</p>}
            {!available?.entities.length && <p className="agent-context-hint">本书还没有人物或设定条目。</p>}
          </div>}
          {contextSelection.mode === "full_book" && <p className="agent-context-hint">此范围会包含所有章节与设定；超过容量时启动会被阻止，并列出超限来源。</p>}
          <StoryContext options={available?.story} recipients={storyRecipients} value={contextSelection} disabled={submittingRun}
            onChange={selection => setContextSelection(current => ({ ...current, ...selection }))} />
          <MapContext novelId={novelId} recipients={mapRecipients.names} draft={contextDraft} setDraft={setContextSelection}
            issue={mapIssue || (previewIssue?.includes("地图") ? previewIssue : undefined)} material={mapMaterial} disabled={submittingRun} />
          <VersionContext key={`versions:${novelId}`} novelId={novelId} chapters={available?.chapters} recipients={versionRecipients.names}
            draft={contextDraft} setDraft={setContextSelection} preview={preview} disabled={submittingRun}
            issue={versionIssue || (previewIssue?.includes("历史") ? previewIssue : undefined)} />
          <DecisionContext novelId={novelId} recipients={decisionRecipients} selected={contextSelection.decision_ids}
            onChange={decision_ids => setContextSelection(current => ({ ...current, decision_ids }))} />
          <ResearchContext key={`research:${novelId}`} novelId={novelId} recipients={researchRecipients} draft={contextDraft} setDraft={setContextSelection}
            issue={researchIssue || (previewIssue?.includes("研究资料") ? previewIssue : undefined)} />
          <ContextPreview empty={contextEmpty} preview={preview} issue={researchIssue || mapIssue || versionIssue || previewIssue || storyIssue} refresh={refreshPreview}
            reset={() => { setContextSelection(initialRunSelection(null)); setContextEntityQuery(""); }} />
          <AgentProposalTool draft={toolDraft} setDraft={setToolDraft} state={proposalTool} locked={submittingRun} />
        </section>
        <div className="agent-console-footer">
          <small>
            <Zap size={14} />
            {activeModelLabels.length
              ? `将使用 ${activeModelLabels.join("、")}${images.length ? ` · ${images.length} 张图片` : ""}`
              : "当前使用本地分析模式"}
          </small>
          {activeRunId ? (
            <GlassButton
              material="tinted"
              className="bg-rose-500/20 text-rose-200"
              onClick={() => void cancel()}
            >
              停止协作
            </GlassButton>
          ) : (
            <GlassActionButton
              material="tinted"
              className="glass-primary agent-start-action"
              pendingLabel="正在启动"
              successLabel="已启动"
              errorLabel="请检查后重试"
              resetAfter={1800}
              resetKey={`${novelId}:${contextSelection.mode}:${contextSelection.anchor_chapter_id || ""}`}
              disabled={readingImages || !preview?.can_run || !!storyIssue || !!mapIssue || !!versionIssue || !!researchIssue || !!taskIssue || !!proposalTool.issue || submittingRun}
              onActionError={(error) =>
                notify(
                  error instanceof Error
                    ? error.message
                    : "启动失败，请检查目标与模型设置。",
                  true,
                )
              }
              onAction={async () => {
                await start();
              }}
              icon={<ArrowRight />}
            >
              启动协作
            </GlassActionButton>
          )}
        </div>
      </section>
      <section className="run-board">
        <div className="run-history-select">
          <span className="section-kicker">协作记录</span>
          <GlassSelect label={<span className="sr-only">切换协作记录</span>} value={run?.id || null} placeholder="暂无协作记录"
            onValueChange={value => {
              setHistoryRunId(value === monitoredRun?.id ? null : value);
              setSelectedTask(null);
            }}
            options={[
              ...(monitoredRun && !history.some(item => item.id === monitoredRun.id) ? [{ value: monitoredRun.id, label: "本次协作" }] : []),
              ...history.map(item => ({ value: item.id, label: `${new Date(item.created_at).toLocaleString("zh-CN")} · ${item.prompt.slice(0, 22)}` })),
            ]}
            className="novel-glass-select run-history-glass-select" />
        </div>
        <div className="run-board-head">
          <div>
            <span className="section-kicker">RUN MONITOR</span>
            <h2>{run?.agent_team ? run.agent_team.name + (run.team_parallel ? " · 并行" : " · 顺序") : run ? "本次协作进度" : "还没有进行中的协作"}</h2>
          </div>
          {run && (
            <div className={`run-status status-${run.status}`}>
              <span />
              {statusNames[run.status] || run.status}
            </div>
          )}
        </div>
        {run ? (
          <>
            <div className="run-progress">
              <div className="run-progress-bar">
                <span
                  style={{
                    width: `${run.tasks.length ? (taskProgress.terminal / run.tasks.length) * 100 : 0}%`,
                  }}
                />
              </div>
              <span>
                {taskProgress.completed} 已完成
                {taskProgress.failed > 0 && ` · ${taskProgress.failed} 失败`}
                {taskProgress.skipped > 0 && ` · ${taskProgress.skipped} 已跳过`}
                {taskProgress.cancelled > 0 && ` · ${taskProgress.cancelled} 已取消`}
                {taskProgress.remaining > 0 && ` · ${taskProgress.remaining} 待完成`}
              </span>
            </div>
            {run.context?.selected?.length ? <div className="run-context-summary" aria-label="本次协作实际使用的上下文">
              <div><strong>本次实际使用的上下文</strong><span>{formatNumber(run.context.chars)} 字符 · 估算 {formatNumber(run.context.estimated_tokens)} tokens</span></div>
              <p>{run.context.selected.map(item => item.source).join("、")}</p>
              {run.context.excluded_count > 0 && <small>未发送 {run.context.excluded_count} 项资料{run.context.excluded_capacity_count ? `（${run.context.excluded_capacity_count} 项超过容量）` : ""}。</small>}
            </div> : null}
            <div className="task-grid">
              {run.tasks.map((task) => {
                const defaultAgent = agents.find((item) => item.role === task.role);
                const agent = {
                  name: task.agent_profile?.name ?? defaultAgent?.name ?? task.role,
                  color: defaultAgent?.color ?? "blue",
                  letter: task.agent_profile?.name.slice(0, 1) ?? defaultAgent?.letter ?? "A",
                };
                return (
                  <button
                    className={`task-card task-${task.status} ${selectedTask === task.id ? "selected" : ""}`}
                    key={task.id}
                    onClick={() => setSelectedTask(task.id)}
                  >
                    <div className={`task-avatar ${agent.color}`}>
                      {agent.letter}
                      {task.status === "running" && (
                        <Loader2 size={13} className="task-spinner spin" />
                      )}
                    </div>
                    <div>
                      <strong>{agent.name}</strong>
                      <small>
                        {task.status === "running"
                          ? "正在思考…"
                          : statusNames[task.status] || task.status}
                      </small>
                    </div>
                    <span className="task-check">
                      {task.status === "completed" ? (
                        <Check size={15} />
                      ) : task.status === "failed" ? (
                        <X size={15} />
                      ) : task.status === "running" ? (
                        <span className="pulse-dot" />
                      ) : (
                        <Clock3 size={14} />
                      )}
                    </span>
                  </button>
                );
              })}
            </div>
            {activeTask && (
              <div className="active-task-line">
                <span className="pulse-dot" />
                {
                  activeTask.agent_profile?.name ?? agents.find((agent) => agent.role === activeTask.role)?.name
                }{" "}
                {activeTask.status === "running" ? "正在整理材料…" : "即将开始"}
              </div>
            )}
            {run.status === "interrupted" && !run.can_resume && !run.agent_tool && (
              <p className="run-recovery-hint" role="status">
                {run.resumed_as_id ? "此记录已有独立续跑记录，请在协作记录中查看后续进度。" : run.task_memory_requested
                  ? "本轮附带了任务记忆或长期偏好，不能续跑。请重新发起协作并重新选择所需材料。"
                  : run.images_requested
                  ? "原图片只在运行期间使用，不会保存；请重新发起协作并附加图片。"
                  : "此历史记录不满足安全续跑条件，请按当前 Agent 配置重新发起协作。"}
              </p>
            )}
            {run.resumed_from_id && <p className="run-recovery-hint">此为中断协作的独立续跑记录，已完成步骤沿用原轮产物。</p>}
            {run.can_resume && !activeRunId && (
              <div className="run-apply-row">
                <p><Clock3 size={16} />服务中断前已完成的角色成果会保留，只重试尚未完成的步骤。</p>
                <GlassButton size="sm" disabled={resuming} onClick={() => void resume()}>
                  {resuming ? "正在安全恢复…" : "继续未完成步骤"}
                </GlassButton>
              </div>
            )}
            {selectedTask && (
              <TaskOutput
                run={run}
                taskId={selectedTask}
                onClose={() => setSelectedTask(null)}
              />
            )}
            {run.is_proposal_review && <p className="planning-footnote">请在提案收件箱中核对复核稿并单独审批。</p>}
            {run.agent_tool && <div className="run-apply-row agent-tool-result">
              <p role="status">{toolOutcome[run.agent_tool.status]}</p>
              {run.agent_tool.status === "created" && run.agent_tool.proposal_id &&
                <GlassButton size="sm" tempo="quick" onClick={() => {
                  if (run.agent_tool?.proposal_id) onReview(run.agent_tool.proposal_id);
                }}>审阅提案</GlassButton>}
            </div>}
            {run.status === "completed" && !run.applied && !run.is_proposal_review && !run.agent_tool && (
              <div className="run-apply-row">
                <p>
                  <Sparkles size={16} />
                  成果已经准备好，先审阅每位 Agent 的输出，再决定如何保存。
                </p>
                <GlassButton
                  material="tinted"
                  className="glass-primary"
                  onClick={() => void apply()}
                >
                  保存协作成果
                </GlassButton>
              </div>
            )}
          </>
        ) : (
          <div className="no-run-state">
            <div className="empty-orb">
              <Network size={23} />
            </div>
            <p>写下一个明确的创作目标，四位 Agent 会从各自的角度开始工作。</p>
          </div>
        )}
      </section>
    </div>
  );
}

function TaskOutput({
  run,
  taskId,
  onClose,
}: {
  run: Run;
  taskId: string;
  onClose: () => void;
}) {
  const task = run.tasks.find((item) => item.id === taskId);
  const defaultAgent = agents.find((item) => item.role === task?.role);
  if (!task) return null;
  const agent = {
    name: task.agent_profile?.name ?? defaultAgent?.name ?? task.role,
    color: defaultAgent?.color ?? "blue",
    letter: task.agent_profile?.name.slice(0, 1) ?? defaultAgent?.letter ?? "A",
    subtitle: defaultAgent?.subtitle ?? task.role,
  };
  return (
    <div className="task-output">
      <div className="task-output-head">
        <div className={`task-avatar ${agent.color}`}>{agent.letter}</div>
        <div>
          <span className="section-kicker">{task.agent_profile ? `${agent.subtitle} · 配置 revision ${task.agent_profile.revision}` : agent.subtitle}</span>
          <h3>{agent.name}</h3>
        </div>
        <button className="icon-button" onClick={onClose} aria-label="关闭输出">
          <X size={17} />
        </button>
      </div>
      {task.status === "completed" ? (
        <MarkdownContent content={task.output} className="task-markdown" />
      ) : (
        <p className="muted">
          {task.error || "这个 Agent 还没有产出可审阅的内容。"}
        </p>
      )}
    </div>
  );
}

function NewNovelModal({
  onClose,
  onCreated,
  notify,
}: {
  onClose: () => void;
  onCreated: (novel: Novel) => Promise<void>;
  notify: (text: string, error?: boolean) => void;
}) {
  const [form, setForm] = useState(defaultNewNovel);
  const [saving, setSaving] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!form.title.trim()) return;
    setSaving(true);
    try {
      const novel = await api<Novel>("/novels", {
        method: "POST",
        body: JSON.stringify(form),
      });
      await onCreated(novel);
    } catch (error) {
      notify((error as Error).message, true);
    } finally {
      setSaving(false);
    }
  }
  return (
    <AppDialog
      title="开启一段新故事"
      description="先给它一个名字，其他的可以慢慢长出来。"
      onClose={onClose}
      footer={
        <>
          <AppDialogClose type="button" className="quiet-button">
            取消
          </AppDialogClose>
          <CreateButton
            type="submit"
            form="new-novel-form"
            disabled={saving}
            icon={saving ? (
              <Loader2 size={16} className="spin" />
            ) : (
              <Plus size={16} />
            )}
          >
            创建作品
          </CreateButton>
        </>
      }
    >
      <form id="new-novel-form" className="tools-form" onSubmit={submit}>
        <GenrePicker value={form.genre} onChange={genre => setForm({ ...form, genre })} />
        <label>
          作品名称
          <input
            autoFocus
            value={form.title}
            onChange={(event) =>
              setForm({ ...form, title: event.target.value })
            }
            required
            maxLength={80}
            placeholder="例如：月亮的第十三面"
          />
        </label>
        <label>
          一句话简介
          <textarea
            value={form.description}
            onChange={(event) =>
              setForm({ ...form, description: event.target.value })
            }
            rows={3}
            placeholder="当全世界都遗忘了一段记忆…"
          />
        </label>
        <label>
          目标字数
          <input type="number" min={100} max={10000000} step={100} required value={form.target} onChange={event => setForm({ ...form, target: Number(event.target.value) })} />
        </label>
        <fieldset>
          <legend>选择封面氛围</legend>
          <div className="cover-choice-row">
            {["moon", "sea", "mountain", "rose"].map((cover) => (
              <button
                type="button"
                key={cover}
                className={
                  form.cover === cover ? "cover-choice active" : "cover-choice"
                }
                onClick={() => setForm({ ...form, cover })}
              >
                <span className={`cover-choice-swatch ${cover}`} />
                <span>
                  {cover === "moon"
                    ? "月光"
                    : cover === "sea"
                      ? "长夜"
                      : cover === "mountain"
                        ? "山川"
                        : "玫瑰"}
                </span>
                <Check size={14} />
              </button>
            ))}
          </div>
        </fieldset>
      </form>
    </AppDialog>
  );
}

type WorkspaceProvider = {
  id: string;
  name: string;
  base_url: string;
  model: string;
  api_format: Settings["api_format"];
  streaming: boolean;
  has_api_key: boolean;
  revision: number;
};

function ProviderManager({ notify }: { notify: (text: string, error?: boolean) => void }) {
  const [providers, setProviders] = useState<WorkspaceProvider[]>([]);
  const [editing, setEditing] = useState<WorkspaceProvider | null>(null);
  const [draft, setDraft] = useState({
    name: "", base_url: "https://openminds.one/v1", model: "",
    api_format: "responses" as Settings["api_format"], streaming: true, api_key: "",
  });
  const [busy, setBusy] = useState(false);
  const [testingId, setTestingId] = useState("");

  async function refresh() {
    setProviders(await api<WorkspaceProvider[]>("/agent-studio/providers"));
  }

  useEffect(() => {
    let active = true;
    api<WorkspaceProvider[]>("/agent-studio/providers")
      .then((items) => { if (active) setProviders(items); })
      .catch((error: Error) => { if (active) notify(error.message, true); });
    return () => { active = false; };
  }, [notify]);

  function beginEdit(provider: WorkspaceProvider) {
    setEditing(provider);
    setDraft({
      name: provider.name, base_url: provider.base_url, model: provider.model,
      api_format: provider.api_format, streaming: provider.streaming, api_key: "",
    });
  }

  function resetDraft() {
    setEditing(null);
    setDraft({ name: "", base_url: "https://openminds.one/v1", model: "", api_format: "responses", streaming: true, api_key: "" });
  }

  async function saveProvider(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    try {
      const { api_key, ...values } = draft;
      const saved = await api<WorkspaceProvider>(
        editing ? `/agent-studio/providers/${encodeURIComponent(editing.id)}` : "/agent-studio/providers",
        {
          method: editing ? "PUT" : "POST",
          body: JSON.stringify(editing ? { ...values, revision: editing.revision } : values),
        },
      );
      if (api_key.trim()) {
        await api(`/agent-studio/providers/${encodeURIComponent(saved.id)}/secret`, {
          method: "PUT", body: JSON.stringify({ api_key }),
        });
      }
      await refresh();
      resetDraft();
      notify(editing ? "Provider 配置已更新。" : "Provider 已添加。");
    } catch (error) {
      notify((error as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  async function testProvider(provider: WorkspaceProvider) {
    setTestingId(provider.id);
    try {
      await api(`/agent-studio/providers/${encodeURIComponent(provider.id)}/test`, { method: "POST" });
      notify(`${provider.name} 连接成功。`);
    } catch (error) {
      notify((error as Error).message, true);
    } finally {
      setTestingId("");
    }
  }

  async function clearProviderKey(provider: WorkspaceProvider) {
    if (!window.confirm(`确定清除「${provider.name}」已保存的 API Key 吗？`)) return;
    try {
      await api(`/agent-studio/providers/${encodeURIComponent(provider.id)}/secret`, { method: "DELETE" });
      await refresh();
      notify("Provider API Key 已从本机密钥文件移除。");
    } catch (error) {
      notify((error as Error).message, true);
    }
  }

  async function removeProvider(provider: WorkspaceProvider) {
    if (!window.confirm(`确定删除 Provider「${provider.name}」吗？正在使用它的 Agent 必须先解除关联。`)) return;
    try {
      await api(`/agent-studio/providers/${encodeURIComponent(provider.id)}?revision=${provider.revision}`, { method: "DELETE" });
      await refresh();
      if (editing?.id === provider.id) resetDraft();
      notify("Provider 已删除。");
    } catch (error) {
      notify((error as Error).message, true);
    }
  }

  return (
    <section className="provider-manager" aria-labelledby="provider-manager-heading">
      <div className="provider-manager-heading"><div><span className="planning-eyebrow">NAMED PROVIDERS</span><h3 id="provider-manager-heading">独立模型 Provider</h3><p>密钥保存在本机受限配置文件中；Agent 可选择自己的模型服务。</p></div></div>
      <form className="tools-form provider-manager-form" onSubmit={saveProvider}>
        <div className="provider-manager-fields">
          <label>名称<input required maxLength={120} value={draft.name} onChange={(event) => setDraft({ ...draft, name: event.target.value })} placeholder="例如：主力写作模型" /></label>
          <label>API Base URL<input required type="url" maxLength={2048} value={draft.base_url} onChange={(event) => setDraft({ ...draft, base_url: event.target.value })} /></label>
          <label>模型名称<input required maxLength={120} value={draft.model} onChange={(event) => setDraft({ ...draft, model: event.target.value })} placeholder="模型 ID" /></label>
          <GlassSelect label="请求格式" value={draft.api_format} onValueChange={(value) => value && setDraft({ ...draft, api_format: value as Settings["api_format"] })} options={[{ value: "responses", label: "Responses API" }, { value: "chat_completions", label: "Chat Completions API" }]} className="novel-glass-select settings-glass-select" />
          <label className="model-stream-setting"><span>启用流式请求</span><input type="checkbox" checked={draft.streaming} onChange={(event) => setDraft({ ...draft, streaming: event.target.checked })} /></label>
          <label>API Key<input type="password" autoComplete="new-password" value={draft.api_key} onChange={(event) => setDraft({ ...draft, api_key: event.target.value })} placeholder={editing?.has_api_key ? "已保存；留空保持不变" : "保存到本机密钥文件"} /></label>
        </div>
        <div className="provider-manager-actions">
          {editing && <button type="button" className="quiet-button" onClick={resetDraft}>取消编辑</button>}
          <button type="submit" className="glass-primary" disabled={busy}>{busy ? <Loader2 size={14} className="spin" /> : <Plus size={14} />}{editing ? "保存 Provider" : "添加 Provider"}</button>
        </div>
      </form>
      <div className="provider-manager-list">
        {providers.length ? providers.map((provider) => (
          <article className="provider-manager-card" key={provider.id}>
            <div className="provider-manager-copy"><strong>{provider.name}</strong><small>{provider.model} · {provider.api_format === "responses" ? "Responses" : "Chat Completions"}</small><small>{provider.base_url}</small></div>
            <span className={`provider-key-status${provider.has_api_key ? " is-ready" : ""}`}>{provider.has_api_key ? "密钥已保存" : "需配置密钥"}</span>
            <div className="provider-manager-actions"><button type="button" className="quiet-button" onClick={() => beginEdit(provider)}>编辑</button><button type="button" className="quiet-button" disabled={!provider.has_api_key || testingId === provider.id} onClick={() => void testProvider(provider)}>{testingId === provider.id ? <Loader2 size={13} className="spin" /> : <Zap size={13} />}测试</button>{provider.has_api_key && <button type="button" className="quiet-button" onClick={() => void clearProviderKey(provider)}>清除密钥</button>}<button type="button" className="quiet-button" onClick={() => void removeProvider(provider)}><Trash2 size={13} />删除</button></div>
          </article>
        )) : <p className="planning-empty">还没有命名 Provider。现有工作区默认模型设置保持不变。</p>}
      </div>
    </section>
  );
}

function SettingsModal({
  settings,
  novels,
  onProfile,
  onClose,
  onSaved,
  notify,
}: {
  settings: Settings;
  novels: Novel[];
  onProfile: () => void;
  onClose: () => void;
  onSaved: () => Promise<void>;
  notify: (text: string, error?: boolean) => void;
}) {
  const [settingsTab, setSettingsTab] = useState("appearance");
  const [controlColors, setControlColors] = useState(readControlColors);
  function changeControlColors(colors: ControlColors) {
    setControlColors(colors);
    applyControlColors(colors, true);
  }
  const [form, setForm] = useState({
    base_url: settings.base_url,
    model: settings.model,
    api_format: settings.api_format,
    streaming: settings.streaming,
    api_key: "",
    daily_goal: settings.daily_goal,
  });
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  async function save(event?: FormEvent) {
    event?.preventDefault();
    setSaving(true);
    try {
      await api("/settings", {
        method: "PUT",
        body: JSON.stringify({ ...form, api_key: form.api_key || undefined }),
      });
      await onSaved();
    } catch (error) {
      notify((error as Error).message, true);
    } finally {
      setSaving(false);
    }
  }
  async function test() {
    setTesting(true);
    try {
      await api("/settings", {
        method: "PUT",
        body: JSON.stringify({ ...form, api_key: form.api_key || undefined }),
      });
      await api("/settings/test", { method: "POST" });
      notify("模型连接成功，可以开始 Agent 协作。");
    } catch (error) {
      notify((error as Error).message, true);
    } finally {
      setTesting(false);
    }
  }
  return (
    <AppDialog
      title="工作区设置"
      description={settingsTab === "appearance" ? "让工作台更符合你的创作习惯。" : settingsTab === "backup" ? "让每个故事都有一份安心的本地副本。" : "使用 OpenAI 兼容接口，让 Agent 直接参与创作。"}
      onClose={onClose}
      accessory={
        <GlassTabs aria-label="设置分类" value={settingsTab} onValueChange={setSettingsTab}
          options={[{ value: "appearance", label: "外观" }, { value: "backup", label: "备份" }, { value: "model", label: "模型" }]}
          className="settings-tabs w-full" highlightClassName="control-tab-highlight"
        />
      }
      footer={
        settingsTab !== "model" ? (
          <>
            {settingsTab === "appearance" && <button className="quiet-button" type="button" onClick={() => changeControlColors({ ...DEFAULT_CONTROL_COLORS })}><RotateCcw size={14} /> 恢复黑白默认</button>}
            <AppDialogClose className="glass-primary">完成</AppDialogClose>
          </>
        ) : (<>
          <AppDialogClose type="button" className="quiet-button">
            取消
          </AppDialogClose>
          <button
            type="button"
            className="outline-button"
            onClick={() => void test()}
            disabled={testing}
          >
            {testing ? (
              <Loader2 size={15} className="spin" />
            ) : (
              <Zap size={15} />
            )}
            测试连接
          </button>
          <GlassButton
            material="tinted"
            className="glass-primary"
            type="submit"
            form="model-settings-form"
            disabled={saving}
          >
            {saving ? (
              <Loader2 size={16} className="spin" />
            ) : (
              <Check size={16} />
            )}
            保存设置
          </GlassButton>
        </>)
      }
    >
      {settingsTab === "appearance" ? (
        <div className="appearance-settings">
          <div className="appearance-toolbar"><button className="quiet-button" onClick={onProfile}>编辑作者资料</button><ThemeToggle /></div>
          <AppearanceSettings colors={controlColors} onChange={changeControlColors} />
        </div>
      ) : settingsTab === "backup" ? (
        <BackupPanel novels={novels} notify={notify} onRestored={onSaved} />
      ) : (
      <div className="settings-model-panel"><form id="model-settings-form" className="tools-form" onSubmit={save}>
        <div className="settings-callout">
          <Globe2 size={17} />
          <span>
            API Key 保存在权限受限的本机配置文件中，不会出现在作品备份里。
          </span>
        </div>
        <div className="theme-settings-row">
          <span>外观主题</span>
          <ThemeToggle />
        </div>
        <label>
          API Base URL
          <input
            required
            type="url"
            value={form.base_url}
            onChange={(event) =>
              setForm({ ...form, base_url: event.target.value })
            }
            placeholder="https://openminds.one/v1"
          />
        </label>
        <label>
          模型名称
          <input
            required
            value={form.model}
            onChange={(event) =>
              setForm({ ...form, model: event.target.value })
            }
            placeholder="gpt-6.1-sol"
          />
        </label>
        <GlassSelect label="请求格式" value={form.api_format} onValueChange={value => value && setForm({ ...form, api_format: value as Settings["api_format"] })} options={[{ value: "responses", label: "Responses API" }, { value: "chat_completions", label: "Chat Completions API" }]} className="novel-glass-select settings-glass-select" />
        <label className="model-stream-setting">
          <span>启用流式请求</span>
          <input
            type="checkbox"
            checked={form.streaming}
            onChange={(event) => setForm({ ...form, streaming: event.target.checked })}
          />
        </label>
        <label>
          API Key
          <input
            type="password"
            value={form.api_key}
            onChange={(event) =>
              setForm({ ...form, api_key: event.target.value })
            }
            placeholder={settings.has_key ? "已保存，留空表示保持不变" : "sk-…"}
            autoComplete="off"
          />
        </label>
        <label>
          每日创作目标
          <input
            type="number"
            min={100}
            step={100}
            value={form.daily_goal}
            onChange={(event) =>
              setForm({ ...form, daily_goal: Number(event.target.value) })
            }
          />
        </label>
      </form><ProviderManager notify={notify} /></div>
      )}
    </AppDialog>
  );
}
