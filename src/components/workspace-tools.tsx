"use client";

import { FormEvent, ReactNode, useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { getDarkTheme, setDarkTheme, subscribeAppearance } from "@/lib/appearance";
import {
  Archive,
  ArrowRight,
  BookOpen,
  Check,
  Download,
  Globe2,
  Layers,
  Loader2,
  Moon,
  Pencil,
  Plus,
  Search,
  Shield,
  Sun,
  Tag,
  Trash2,
  X,
} from "lucide-react";
import { GlassButton } from "./liquid-glass/glass-button";
import {
  GlassDialog,
  GlassDialogContent,
  GlassDialogTitle,
  GlassDialogDescription,
  GlassDialogClose as AppDialogClose,
} from "./liquid-glass/glass-dialog";
import { GlassTabs } from "./liquid-glass/glass-tabs";
import { api, Entity, Note, Novel, NovelDetail } from "@/lib/api";
import { MarkdownField } from "./markdown-field";
import { MarkdownContent } from "./markdown-content";
import { GenrePicker } from "./genre-picker";

type Notify = (text: string, error?: boolean) => void;
export { AppDialogClose };

const worldCategories = [
  "世界规则", "历史", "地理", "国家", "城市", "组织", "种族", "文化", "宗教",
  "技术", "魔法体系", "经济", "社会制度", "自定义设定",
];

export function AppDialog({
  title,
  description,
  onClose,
  children,
  footer,
  accessory,
}: {
  title: string;
  description?: string;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  accessory?: ReactNode;
}) {
  const [open, setOpen] = useState(true);
  return (
    <GlassDialog
      open={open}
      onOpenChange={setOpen}
      onOpenChangeComplete={(visible) => {
        if (!visible) onClose();
      }}
    >
      <GlassDialogContent
        dim={0.14}
        tint={0.58}
        blur={22}
        className="w-[min(36rem,calc(100%-3rem))] dialog-theme"
      >
        <div className="dialog-title-row">
          <GlassDialogTitle>{title}</GlassDialogTitle>
          <button
            className="icon-button"
            aria-label="关闭窗口"
            onClick={() => setOpen(false)}
          >
            <X size={18} />
          </button>
        </div>
        {description && (
          <GlassDialogDescription className="dialog-description">
            {description}
          </GlassDialogDescription>
        )}
        {accessory && <div className="dialog-accessory">{accessory}</div>}
        <div className="dialog-scroll">{children}</div>
        {footer && <div className="dialog-footer modal-actions">{footer}</div>}
      </GlassDialogContent>
    </GlassDialog>
  );
}

export function ThemeToggle() {
  const dark = useSyncExternalStore(subscribeAppearance, getDarkTheme, () => true);
  return (
    <button
      className="icon-button"
      aria-label={dark ? "切换浅色主题" : "切换深色主题"}
      title={dark ? "切换浅色主题" : "切换深色主题"}
      onClick={() => {
        setDarkTheme(!dark);
      }}
    >
      {dark ? <Sun size={17} /> : <Moon size={17} />}
    </button>
  );
}

export function HelpDialog({ onClose }: { onClose: () => void }) {
  return (
    <AppDialog
      title="你的 NovelOS 使用手册"
      description="本地优先的小说创作工作站 · v1.3.1 · MIT License"
      onClose={onClose}
    >
      <div className="help-content">
        <h3>写下一个故事</h3>
        <p>
          从书架创建作品。章节标题、正文和状态会在停止输入约一秒后自动保存。⌘S /
          Ctrl+S 可立即保存，版本历史保留最近 25 次变更。正文支持 Markdown，可切换写作、分栏和阅读视图；选中文本后使用工具栏或 ⌘B / Ctrl+B 添加粗体。
        </p>
        <h3>让世界保持自洽</h3>
        <p>
          在世界观资料库创建和编辑角色、地点、规则。Agent
          会读取当前作品的章节和设定进行协作。
        </p>
        <h3>与四位 Agent 协作</h3>
        <p>
          选择作品与角色，写下目标并启动。各 Agent
          按选择顺序传递产物；输出仅供审阅，采用后会新建草稿章节，保留原稿。
        </p>
        <h3>模型连接与本地模式</h3>
        <p>
          在设置保存 OpenAI 兼容接口、模型名称和 API
          Key。未配置时，提供文本统计、设定提及次数和结构检查；本地模式不生成 AI
          正文。
        </p>
        <h3>保存你的作品</h3>
        <p>
          编辑器支持导出 Markdown。所有内容存储在本机
          backend/data/novelos.sqlite3。支持深浅主题与系统减少动态效果设置。
        </p>
        <div className="help-shortcuts">
          <span>
            ⌘ / Ctrl + K <small>模型设置</small>
          </span>
          <span>
            ⌘ / Ctrl + S <small>保存正文</small>
          </span>
          <span>
            Esc <small>退出专注模式</small>
          </span>
        </div>
      </div>
    </AppDialog>
  );
}

export function NovelManager({
  novel,
  onClose,
  onSaved,
  notify,
}: {
  novel: Novel;
  onClose: () => void;
  onSaved: () => Promise<void>;
  notify: Notify;
}) {
  const [form, setForm] = useState({
    title: novel.title,
    description: novel.description,
    genre: novel.genre,
    target: novel.target,
    status: novel.status,
  });
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      await api(`/novels/${novel.id}`, {
        method: "PATCH",
        body: JSON.stringify(form),
      });
      await onSaved();
      onClose();
      notify("作品信息已更新。");
    } catch (error) {
      notify((error as Error).message, true);
    } finally {
      setBusy(false);
    }
  }
  async function archive() {
    setBusy(true);
    try {
      await api(`/novels/${novel.id}`, {
        method: "PATCH",
        body: JSON.stringify({ archived: !novel.archived }),
      });
      await onSaved();
      onClose();
      notify(
        novel.archived
          ? "作品已回到书架。"
          : "作品已归档，可在书架的归档视图恢复。",
      );
    } catch (error) {
      notify((error as Error).message, true);
    } finally {
      setBusy(false);
    }
  }
  async function removeNovel() {
    setBusy(true);
    try {
      await api(`/novels/${novel.id}`, { method: "DELETE" });
      await onSaved();
      onClose();
      notify("作品及其章节、设定和协作记录已删除。");
    } catch (error) {
      notify((error as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  return confirmDelete ? (
    <AppDialog
      title="永久删除这部作品？"
      description="这会删除作品正文、版本历史、设定与 Agent 协作记录。此操作无法撤销。"
      onClose={() => setConfirmDelete(false)}
      footer={
        <>
          <button
            className="quiet-button"
            type="button"
            disabled={busy}
            onClick={() => setConfirmDelete(false)}
          >
            保留作品
          </button>
          <GlassButton
            type="button"
            disabled={busy}
            material="tinted"
            className="glass-primary"
            onClick={() => void removeNovel()}
          >
            {busy ? "正在删除…" : "永久删除"}
          </GlassButton>
        </>
      }
    >
      <p className="text-sm leading-6 text-[var(--muted)]">作品「{novel.title}」的关联笔记会保留为全局笔记。</p>
      <a className="outline-button mt-4" href={`/api/novels/${novel.id}/backup`}>
        <Download size={14} />删除前下载备份
      </a>
    </AppDialog>
  ) : (
    <AppDialog
      title="作品设置"
      description="修改作品信息、创作目标与完结状态。"
      onClose={onClose}
      footer={
        <>
          <button
            className="quiet-button"
            type="button"
            onClick={() => void archive()}
            disabled={busy}
          >
            <Archive size={15} />
            {novel.archived ? "恢复作品" : "归档作品"}
          </button>
          <a className="outline-button" href={`/api/novels/${novel.id}/export`}>
            <Download size={15} />
            导出
          </a>
          <button
            className="quiet-button"
            type="button"
            disabled={busy}
            onClick={() => setConfirmDelete(true)}
            aria-label="永久删除作品"
          >
            <Trash2 size={15} />
            删除
          </button>
          <GlassButton
            type="submit"
            form="novel-settings-form"
            disabled={busy}
            material="tinted"
            className="glass-primary"
          >
            保存
          </GlassButton>
        </>
      }
    >
      <form id="novel-settings-form" className="tools-form" onSubmit={submit}>
        <label>
          作品名称
          <input
            required
            maxLength={80}
            value={form.title}
            onChange={(event) =>
              setForm({ ...form, title: event.target.value })
            }
          />
        </label>
        <label>
          作品简介
          <textarea
            rows={3}
            value={form.description}
            onChange={(event) =>
              setForm({ ...form, description: event.target.value })
            }
          />
        </label>
        <GenrePicker value={form.genre} onChange={genre => setForm({ ...form, genre })} />
        <div className="form-two-col">
          <label>
            目标字数
            <input
              required
              type="number"
              min={100}
              max={10000000}
              value={form.target}
              onChange={(event) =>
                setForm({ ...form, target: Number(event.target.value) })
              }
            />
          </label>
          <label>
            作品状态
            <select
              value={form.status}
              onChange={(event) =>
                setForm({ ...form, status: event.target.value })
              }
            >
              <option>写作中</option>
              <option>已完结</option>
            </select>
          </label>
        </div>
      </form>
    </AppDialog>
  );
}

export function NoteReader({
  note,
  onClose,
  onSaved,
  notify,
}: {
  note: Note;
  onClose: () => void;
  onSaved: () => Promise<void>;
  notify: Notify;
}) {
  const [form, setForm] = useState({
    title: note.title,
    content: note.content,
    tag: note.tag,
    novel_id: note.novel_id,
    color: note.color,
  });
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      await api(`/notes/${note.id}`, {
        method: "PUT",
        body: JSON.stringify(form),
      });
      await onSaved();
      onClose();
      notify("灵感卡片已更新。");
    } catch (error) {
      notify((error as Error).message, true);
    } finally {
      setBusy(false);
    }
  }
  return (
    <AppDialog
      title="灵感卡片"
      description="记录细节，给每一个想法继续生长的空间。"
      onClose={onClose}
      footer={
        <>
          <AppDialogClose className="quiet-button" type="button">
            取消
          </AppDialogClose>
          <GlassButton
            type="submit"
            form="note-editor-form"
            disabled={busy}
            material="tinted"
            className="glass-primary"
          >
            保存卡片
          </GlassButton>
        </>
      }
    >
      <form id="note-editor-form" className="tools-form" onSubmit={submit}>
        <label>
          标题
          <input
            required
            maxLength={120}
            value={form.title}
            onChange={(event) =>
              setForm({ ...form, title: event.target.value })
            }
          />
        </label>
        <MarkdownField label="内容" required rows={10} maxLength={20000} value={form.content} onChange={content => setForm({ ...form, content })} />
        <label>
          标签
          <select
            value={form.tag}
            onChange={(event) => setForm({ ...form, tag: event.target.value })}
          >
            {Array.from(
              new Set([form.tag, "随想", "情节", "世界观", "角色", "协作"]),
            ).map((tag) => (
              <option key={tag}>{tag}</option>
            ))}
          </select>
        </label>
      </form>
    </AppDialog>
  );
}

export function WorldView({
  novels,
  novelId,
  onSelectNovel,
  notify,
}: {
  novels: Novel[];
  novelId: string;
  onSelectNovel: (novelId: string) => void;
  notify: Notify;
}) {
  const [detail, setDetail] = useState<NovelDetail | null>(null);
  const [kind, setKind] = useState("全部");
  const [section, setSection] = useState<"knowledge" | "rules" | "impact">("knowledge");
  const [query, setQuery] = useState("");
  const [selectedId, setSelectedId] = useState("");
  const [editing, setEditing] = useState<Entity | "new" | null>(null);
  const [form, setForm] = useState({ name: "", kind: "地理", content: "" });
  const [busy, setBusy] = useState(false);
  async function load() {
    if (!novelId) {
      setDetail(null);
      return;
    }
    try {
      setDetail(await api<NovelDetail>(`/novels/${novelId}`));
    } catch (error) {
      notify((error as Error).message, true);
    }
  }
  useEffect(() => {
    let active = true;
    setDetail(null);
    if (!novelId) return () => { active = false; };
    api<NovelDetail>(`/novels/${novelId}`)
      .then((result) => {
        if (active) setDetail(result);
      })
      .catch((error) => {
        if (active) notify((error as Error).message, true);
      });
    return () => {
      active = false;
    };
  }, [novelId]);
  const legacyKinds = useMemo(
    () => [...new Set((detail?.entities ?? []).map((entity) => entity.kind))]
      .filter((entityKind) => !worldCategories.includes(entityKind)),
    [detail?.entities],
  );
  const categories = ["全部", ...worldCategories, ...legacyKinds];
  const entities = useMemo(
    () => (detail?.entities ?? []).filter((entity) =>
      (kind === "全部" || entity.kind === kind) &&
      (entity.name + entity.content).toLocaleLowerCase().includes(query.toLocaleLowerCase()),
    ),
    [detail?.entities, kind, query],
  );
  const selectedEntity = entities.find((entity) => entity.id === selectedId) ?? entities[0];
  const rules = (detail?.entities ?? []).filter((entity) => entity.kind === "世界规则");
  const selectedRule = rules.find((entity) => entity.id === selectedId) ?? rules[0];
  const impactSource = (detail?.entities ?? []).find((entity) => entity.id === selectedId) ?? detail?.entities[0];
  function edit(entity: Entity | "new", newKind = "地理") {
    setEditing(entity);
    setForm(
      entity === "new"
        ? { name: "", kind: newKind, content: "" }
        : { name: entity.name, kind: entity.kind, content: entity.content },
    );
  }
  async function save(event: FormEvent) {
    event.preventDefault();
    if (!novelId) return;
    setBusy(true);
    try {
      const saved = await api<Entity>(
        editing === "new"
          ? `/novels/${novelId}/entities`
          : `/entities/${(editing as Entity).id}`,
        {
          method: editing === "new" ? "POST" : "PUT",
          body: JSON.stringify(form),
        },
      );
      await load();
      setSelectedId(saved.id);
      setEditing(null);
      notify("设定已保存。");
    } catch (error) {
      notify((error as Error).message, true);
    } finally {
      setBusy(false);
    }
  }
  async function remove(entity: Entity) {
    try {
      await api(`/entities/${entity.id}`, { method: "DELETE" });
      await load();
      notify("设定已删除。");
    } catch (error) {
      notify((error as Error).message, true);
    }
  }
  return (
    <div className="world-page">
      <div className="page-title-row">
        <div>
          <span className="section-kicker">WORLDBUILDING</span>
          <h1>世界设定，<em>彼此相连。</em></h1>
          <p>整理知识条目、正式规则与跨域影响，所有内容都属于当前选中的作品。</p>
        </div>
        <GlassButton
          material="tinted"
          className="glass-primary"
          icon={<Plus />}
          onClick={() => edit("new")}
          disabled={!novelId}
        >
          新建知识条目
        </GlassButton>
      </div>
      <div className="world-mainbar">
        <GlassTabs<"knowledge" | "rules" | "impact">
          aria-label="世界观模块"
          value={section}
          onValueChange={setSection}
          options={[
            { value: "knowledge", label: "世界知识库" },
            { value: "rules", label: "世界规则" },
            { value: "impact", label: "影响分析" },
          ]}
          className="planning-tabs world-section-tabs"
          size="sm"
        />
        <label className="novel-select">
          <BookOpen size={15} />
          <select
            aria-label="选择世界观资料库所属书籍"
            value={novelId}
            disabled={novels.length === 0 || busy}
            onChange={(event) => {
              setEditing(null);
              setKind("全部");
              setQuery("");
              setSelectedId("");
              onSelectNovel(event.target.value);
            }}
          >
            {novels.length === 0 && <option value="">暂无作品</option>}
            {novels.map((novel, index) => (
              <option key={novel.id} value={novel.id}>
                {novel.title}{novel.archived ? "（已归档）" : index === 0 ? "（默认）" : ""}
              </option>
            ))}
          </select>
        </label>
      </div>
      {section === "knowledge" && (
        <div className="world-knowledge-layout">
          <aside className="world-taxonomy">
            <div className="world-panel-caption"><span>分类目录</span><span>{detail?.entities.length ?? 0}</span></div>
            {categories.map((category) => {
              const count = category === "全部"
                ? detail?.entities.length ?? 0
                : detail?.entities.filter((entity) => entity.kind === category).length ?? 0;
              return (
                <button
                  key={category}
                  className={kind === category ? "active" : ""}
                  onClick={() => setKind(category)}
                >
                  <span>{category}</span><small>{count}</small>
                </button>
              );
            })}
          </aside>
          <section className="world-entry-list-panel">
            <div className="world-entry-list-head">
              <div><span className="planning-eyebrow">KNOWLEDGE ENTRIES</span><strong>{kind === "全部" ? "全部条目" : kind}</strong></div>
              <label className="world-search">
                <Search size={14} />
                <input
                  aria-label="搜索世界知识条目"
                  placeholder="搜索条目…"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                />
              </label>
            </div>
            {!novelId ? (
              <div className="world-inline-empty"><BookOpen size={18} /><span>先创建一本书，再管理它的世界知识。</span></div>
            ) : !detail ? (
              <div className="world-inline-empty"><Loader2 className="spin" size={18} /><span>正在打开世界知识库…</span></div>
            ) : entities.length ? (
              <div className="world-entry-list">
                {entities.map((entity) => (
                  <button
                    key={entity.id}
                    className={`world-entry-row ${selectedEntity?.id === entity.id ? "selected" : ""}`}
                    onClick={() => setSelectedId(entity.id)}
                  >
                    <span className="world-entry-glyph">{entity.name.slice(0, 1)}</span>
                    <span className="world-entry-copy"><strong>{entity.name}</strong><small>{entity.kind} · {entity.content.replace(/[#*_`>\n]/g, " ").slice(0, 62) || "暂无描述"}</small></span>
                    <span className="world-entry-chevron">›</span>
                  </button>
                ))}
              </div>
            ) : (
              <div className="world-inline-empty"><Globe2 size={20} /><strong>这里还没有知识条目</strong><span>从世界规则、历史、地理或其他分类开始整理。</span></div>
            )}
          </section>
          <section className="world-entry-detail">
            {selectedEntity ? (
              <>
                <div className="world-detail-head">
                  <div className="world-detail-badges"><span className="world-detail-category">{selectedEntity.kind}</span><span className="world-status-pill">自由文本</span></div>
                  <div className="world-detail-actions">
                    <button className="icon-button" aria-label={`编辑${selectedEntity.name}`} onClick={() => edit(selectedEntity)}><Pencil size={14} /></button>
                    <button className="icon-button" aria-label={`删除${selectedEntity.name}`} onClick={() => void remove(selectedEntity)}><Trash2 size={14} /></button>
                  </div>
                </div>
                <h2>{selectedEntity.name}</h2>
                <p className="world-detail-meta"><BookOpen size={13} />《{detail?.title}》<span>·</span><span>创建于 {new Date(selectedEntity.created_at).toLocaleDateString("zh-CN")}</span></p>
                <div className="world-detail-content"><MarkdownContent content={selectedEntity.content} className="world-markdown" /></div>
                <div className="world-detail-sections">
                  <section className="world-detail-section">
                    <div className="world-subsection-title"><span><Tag size={13} />标签</span><small>0</small></div>
                    <p className="world-muted-empty">尚无标签</p>
                  </section>
                  <section className="world-detail-section">
                    <div className="world-subsection-title"><span><Layers size={13} />适用范围</span></div>
                    <p className="world-muted-empty">尚未指定范围</p>
                  </section>
                  <section className="world-detail-section">
                    <div className="world-subsection-title"><span><Globe2 size={13} />关联对象</span><small>0</small></div>
                    <p className="world-muted-empty">人物、地点、组织与剧情节点尚未建立引用。</p>
                  </section>
                  <section className="world-detail-section">
                    <div className="world-subsection-title"><span><BookOpen size={13} />关联章节</span><small>0</small></div>
                    <p className="world-muted-empty">尚未关联章节。</p>
                  </section>
                  <section className="world-detail-section world-author-note">
                    <div className="world-subsection-title"><span><Pencil size={13} />作者备注</span></div>
                    <p className="world-muted-empty">暂无备注</p>
                  </section>
                </div>
                <div className="world-structure-notice">
                  <strong>当前记录状态：自由文本</strong>
                  <p>目前可保存名称、分类与 Markdown 描述。标签、正式状态、适用范围、关联对象、关联章节、作者备注和历史版本将在结构化后端接入后开放。</p>
                </div>
              </>
            ) : (
              <div className="world-inline-empty world-detail-empty"><Globe2 size={21} /><strong>选择一条设定</strong><span>查看完整描述、关联信息与作者备注。</span></div>
            )}
          </section>
        </div>
      )}
      {section === "rules" && (
        <div className="world-rules-layout">
          <section className="world-rule-list-panel">
            <div className="world-entry-list-head">
              <div><span className="planning-eyebrow">WORLD RULES</span><strong>世界规则 <small>{rules.length}</small></strong></div>
              <button className="world-quiet-action" disabled={!novelId} onClick={() => edit("new", "世界规则")}><Plus size={14} />新建规则</button>
            </div>
            {!novelId ? (
              <div className="world-inline-empty"><BookOpen size={18} /><span>选择一本书后即可查看其世界规则。</span></div>
            ) : !detail ? (
              <div className="world-inline-empty"><Loader2 className="spin" size={18} /><span>正在载入规则…</span></div>
            ) : rules.length ? (
              <div className="world-rule-list">{rules.map((rule) => <button key={rule.id} className={`world-rule-row ${selectedRule?.id === rule.id ? "selected" : ""}`} onClick={() => setSelectedId(rule.id)}><span className="world-rule-mark"><Globe2 size={15} /></span><span><strong>{rule.name}</strong><small>{rule.content.replace(/[#*_`>\n]/g, " ").slice(0, 72) || "暂无描述"}</small></span><span className="world-status-pill">自由文本</span></button>)}</div>
            ) : (
              <div className="world-inline-empty world-rules-empty"><Shield size={22} /><strong>还没有世界规则</strong><span>规则条目会与普通设定分开展示，便于后续检索和一致性检查。</span><button className="world-quiet-action" onClick={() => edit("new", "世界规则")}><Plus size={14} />创建第一条规则</button></div>
            )}
          </section>
          <section className="world-rule-inspector">
            {selectedRule ? <>
              <div className="world-inspector-kicker"><span className="world-detail-category">世界规则</span><span className="world-status-pill">自由文本 · 未验证</span></div>
              <h2>{selectedRule.name}</h2>
              <p className="world-detail-meta"><BookOpen size={13} />《{detail?.title}》<span>·</span><span>创建于 {new Date(selectedRule.created_at).toLocaleDateString("zh-CN")}</span></p>
              <div className="world-rule-description"><MarkdownContent content={selectedRule.content} className="world-markdown" /></div>
              <div className="world-rule-attributes">{["生效条件", "适用范围", "例外情况", "关联规则", "首次出现章节", "正式状态"].map((field) => <div key={field}><span>{field}</span><small>待结构化</small></div>)}</div>
              <div className="world-module-note"><Shield size={15} /><span>当前规则描述作为知识条目保存，尚未进入规则引擎，也不会被标记为已验证。</span></div>
            </> : <div className="world-inline-empty world-rule-empty-detail"><Shield size={22} /><strong>规则详情</strong><span>选择一条规则查看说明，或创建新的世界规则。</span></div>}
          </section>
        </div>
      )}
      {section === "impact" && (
        <div className="world-impact-layout">
          <section className="world-impact-config">
            <div className="world-module-heading"><span className="planning-eyebrow">CHANGE IMPACT</span><h2>检查设定影响范围</h2><p>选择一项世界设定，查看引用它的人物、地点、剧情节点、章节、事件与其他设定。</p></div>
            <label className="world-impact-select"><span>分析对象</span><select aria-label="选择要分析的世界设定" value={impactSource?.id ?? ""} disabled={!detail?.entities.length} onChange={(event) => setSelectedId(event.target.value)}>{!detail?.entities.length ? <option value="">暂无设定</option> : detail.entities.map((entity) => <option key={entity.id} value={entity.id}>{entity.name} · {entity.kind}</option>)}</select></label>
            <div className="world-impact-scope"><div className="world-subsection-title"><span>影响范围</span><small>6 类对象</small></div><div className="world-impact-types">{["人物", "地点", "剧情节点", "章节", "事件", "其他设定"].map((target) => <label key={target}><input type="checkbox" defaultChecked disabled /><span>{target}</span></label>)}</div></div>
            <button className="world-impact-run" disabled><Search size={15} />分析引用关系</button>
            <p className="world-impact-help">引用关系模型尚未连接。接入后，系统会先列出影响结果，再由作者决定是否修改关联内容。</p>
          </section>
          <section className="world-impact-results">
            <div className="world-entry-list-head"><div><span className="planning-eyebrow">REFERENCE ANALYSIS</span><strong>影响结果</strong></div><span className="world-status-pill">等待结构化关系</span></div>
            {impactSource ? <div className="world-impact-source"><span className="world-entry-glyph">{impactSource.name.slice(0, 1)}</span><span><small>当前分析对象</small><strong>{impactSource.name}</strong></span><span className="world-detail-category">{impactSource.kind}</span></div> : null}
            <div className="world-impact-empty"><Globe2 size={23} /><strong>暂时没有可展示的影响关系</strong><span>{impactSource ? `「${impactSource.name}」尚未有结构化引用。` : "先在世界知识库中创建设定条目。"}</span><small>接入结构化关系后，这里会按对象类型分组展示引用位置与变更风险。</small>{impactSource && <button className="world-quiet-action" onClick={() => { setSection("knowledge"); setKind("全部"); setSelectedId(impactSource.id); }}>打开设定详情 <ArrowRight size={13} /></button>}</div>
          </section>
        </div>
      )}
      {editing && (
        <AppDialog
          title={editing === "new" ? "新建世界知识条目" : "编辑知识条目"}
          onClose={() => setEditing(null)}
          footer={
            <>
              <AppDialogClose type="button" className="quiet-button">
                取消
              </AppDialogClose>
              <GlassButton
                type="submit"
                form="world-entity-form"
                disabled={busy}
                material="tinted"
                className="glass-primary"
                icon={<Check />}
              >
                保存条目
              </GlassButton>
            </>
          }
        >
          <form id="world-entity-form" className="tools-form" onSubmit={save}>
            <label>
              名称
              <input
                autoFocus
                required
                maxLength={80}
                value={form.name}
                onChange={(event) =>
                  setForm({ ...form, name: event.target.value })
                }
              />
            </label>
            <label>
              类型
              <select
                value={form.kind}
                onChange={(event) =>
                  setForm({ ...form, kind: event.target.value })
                }
              >
                {[...worldCategories, ...legacyKinds].map((category) => <option key={category}>{category}</option>)}
              </select>
            </label>
            <MarkdownField label="描述" required rows={8} value={form.content} onChange={content => setForm({ ...form, content })} />
            <p className="world-form-footnote">当前保存名称、分类与 Markdown 描述。标签、状态、适用范围、对象/章节关联及版本历史将在结构化后端阶段启用。</p>
          </form>
        </AppDialog>
      )}
    </div>
  );
}
