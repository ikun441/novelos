"use client";

import { FormEvent, ReactNode, useEffect, useState, useSyncExternalStore } from "react";
import { getDarkTheme, setDarkTheme, subscribeAppearance } from "@/lib/appearance";
import {
  Archive,
  BookOpen,
  Check,
  Download,
  Globe2,
  Loader2,
  Moon,
  Pencil,
  Plus,
  Search,
  Sun,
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
import { api, Entity, Note, Novel, NovelDetail, ProjectType } from "@/lib/api";
import { CustomFields, customFieldsToDrafts, prepareCustomFields } from "./custom-fields";
import { GenrePicker } from "./genre-picker";

type Notify = (text: string, error?: boolean) => void;
export { AppDialogClose };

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
      description="本地优先的小说创作工作站 · v1.2.0 · MIT License"
      onClose={onClose}
    >
      <div className="help-content">
        <h3>写下一个故事</h3>
        <p>
          从书架创建作品。章节标题、正文和状态会在停止输入约一秒后自动保存。⌘S /
          Ctrl+S 可立即保存，版本历史保留最近 25 次变更。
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
  const [customFields, setCustomFields] = useState<Record<string, unknown>>(novel.custom_fields || {});
  const [projectType, setProjectType] = useState<ProjectType | null>(null);
  useEffect(() => {
    if (novel.project_type_id) void api<ProjectType[]>("/project-types?include_archived=true").then(types => {
      const type = types.find(type => type.id === novel.project_type_id) || null;
      setProjectType(type);
      if (type) setCustomFields(customFieldsToDrafts(type.fields, novel.custom_fields || {}));
    }).catch(error => notify((error as Error).message, true));
  }, [novel.project_type_id]);
  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      await api(`/novels/${novel.id}`, {
        method: "PATCH",
        body: JSON.stringify({ ...form, ...(projectType ? { custom_fields: prepareCustomFields(projectType.fields, customFields), type_revision: projectType.revision } : {}) }),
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
  return (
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
        {projectType && <div className="project-type-assignment"><BookOpen size={16}/><span>作品模板 · {projectType.name}{projectType.archived ? " · 已归档模板" : ""}<small>{projectType.description}</small></span></div>}
        {projectType && <CustomFields fields={projectType.fields} values={customFields} onChange={setCustomFields} novelId={novel.id}/>}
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
        <label>
          内容
          <textarea
            required
            rows={12}
            maxLength={20000}
            value={form.content}
            onChange={(event) =>
              setForm({ ...form, content: event.target.value })
            }
          />
        </label>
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
  notify,
}: {
  novels: Novel[];
  notify: Notify;
}) {
  const [novelId, setNovelId] = useState(novels[0]?.id || "");
  const [detail, setDetail] = useState<NovelDetail | null>(null);
  const [kind, setKind] = useState("全部");
  const [query, setQuery] = useState("");
  const [editing, setEditing] = useState<Entity | "new" | null>(null);
  const [form, setForm] = useState({ name: "", kind: "角色", content: "" });
  const [busy, setBusy] = useState(false);
  async function load() {
    try {
      setDetail(await api<NovelDetail>(`/novels/${novelId}`));
    } catch (error) {
      notify((error as Error).message, true);
    }
  }
  useEffect(() => {
    let active = true;
    setDetail(null);
    api<NovelDetail>(`/novels/${novelId}`)
      .then((result) => {
        if (active) setDetail(result);
      })
      .catch((error) => notify(error.message, true));
    return () => {
      active = false;
    };
  }, [novelId]);
  const entities =
    detail?.entities.filter(
      (entity) =>
        (kind === "全部" || entity.kind === kind) &&
        (entity.name + entity.content).includes(query),
    ) || [];
  function edit(entity: Entity | "new") {
    setEditing(entity);
    setForm(
      entity === "new"
        ? { name: "", kind: "角色", content: "" }
        : { name: entity.name, kind: entity.kind, content: entity.content },
    );
  }
  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      await api(
        editing === "new"
          ? `/novels/${novelId}/entities`
          : `/entities/${(editing as Entity).id}`,
        {
          method: editing === "new" ? "POST" : "PUT",
          body: JSON.stringify(form),
        },
      );
      await load();
      setEditing(null);
      notify("设定已保存，Agent 将在下次协作读取。");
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
          <h1>
            每个世界，<em>都有自己的规则。</em>
          </h1>
          <p>在同一处管理角色、地点与设定，让你的故事始终自洽。</p>
        </div>
        <GlassButton
          material="tinted"
          className="glass-primary"
          icon={<Plus />}
          onClick={() => edit("new")}
        >
          新建设定
        </GlassButton>
      </div>
      <div className="world-toolbar">
        <GlassTabs
          aria-label="设定类型"
          value={kind}
          onValueChange={setKind}
          options={["全部", "角色", "地点", "设定"].map((value) => ({
            value,
            label: value,
          }))}
        />
        <label className="world-search">
          <Search size={15} />
          <input
            aria-label="搜索设定"
            placeholder="搜索这个世界…"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
        </label>
        <label className="novel-select">
          <BookOpen size={15} />
          <select
            aria-label="资料库作品"
            value={novelId}
            onChange={(event) => setNovelId(event.target.value)}
          >
            {novels.map((novel) => (
              <option key={novel.id} value={novel.id}>
                {novel.title}
              </option>
            ))}
          </select>
        </label>
      </div>
      {detail ? (
        <div className="world-grid">
          {entities.map((entity) => (
            <article
              key={entity.id}
              className={`world-card world-${entity.kind}`}
            >
              <div className="world-card-top">
                <span className="world-letter">{entity.name.slice(0, 1)}</span>
                <span className="note-tag">{entity.kind}</span>
                <button
                  className="icon-button"
                  aria-label={`编辑${entity.name}`}
                  onClick={() => edit(entity)}
                >
                  <Pencil size={15} />
                </button>
              </div>
              <h3>{entity.name}</h3>
              <p>{entity.content}</p>
              <footer>
                <span>{detail.title}</span>
                <button
                  className="icon-button"
                  aria-label={`删除${entity.name}`}
                  onClick={() => void remove(entity)}
                >
                  <Trash2 size={14} />
                </button>
              </footer>
            </article>
          ))}
          {!entities.length && (
            <div className="empty-state">
              <Globe2 size={25} />
              <h3>世界从一个设定开始。</h3>
              <p>添加主角、故事发生的地方，或一条独特的规则。</p>
            </div>
          )}
        </div>
      ) : (
        <div className="loading-state">
          <Loader2 className="spin" />
          正在打开世界观资料库…
        </div>
      )}
      {editing && (
        <AppDialog
          title={editing === "new" ? "为世界添加一笔" : "编辑设定"}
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
                保存设定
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
                <option>角色</option>
                <option>地点</option>
                <option>设定</option>
              </select>
            </label>
            <label>
              描述
              <textarea
                required
                rows={6}
                value={form.content}
                onChange={(event) =>
                  setForm({ ...form, content: event.target.value })
                }
              />
            </label>
          </form>
        </AppDialog>
      )}
    </div>
  );
}
