"use client";

import { FormEvent, ReactNode, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { getDarkTheme, setDarkTheme, subscribeAppearance } from "@/lib/appearance";
import {
  Archive,
  ArrowRight,
  BookOpen,
  Check,
  Download,
  FileText,
  Globe2,
  Layers,
  Loader2,
  Moon,
  Pencil,
  Search,
  Shield,
  Sun,
  Tag,
  Trash2,
  X,
} from "lucide-react";
import { GlassButton } from "./liquid-glass/glass-button";
import { CreateButton } from "./create-button";
import {
  GlassDialog,
  GlassDialogContent,
  GlassDialogTitle,
  GlassDialogDescription,
  GlassDialogClose as AppDialogClose,
} from "./liquid-glass/glass-dialog";
import { GlassTabs } from "./liquid-glass/glass-tabs";
import { GlassSelect } from "./liquid-glass/glass-select";
import { api, Entity, EntityImpact, EntityVersion, MapRecord, Note, Novel, NovelDetail, WorldImpactSource, WorldRuleEvidence, WorldRuleEvidenceKind } from "@/lib/api";
import { MarkdownField } from "./markdown-field";
import { MarkdownContent } from "./markdown-content";
import { GenrePicker } from "./genre-picker";

type Notify = (text: string, error?: boolean) => void;
export { AppDialogClose };

const worldCategories = [
  "世界规则", "历史", "地理", "国家", "城市", "组织", "种族", "文化", "宗教",
  "技术", "魔法体系", "经济", "社会制度", "自定义设定",
];

const evidenceKindLabels: Record<WorldRuleEvidenceKind, string> = {
  supports: "支持",
  contradicts: "反例",
  exception: "例外",
};

type WorldImpactCategory = "person" | "place" | "chapter" | "event" | "map" | "setting";
type WorldImpactFilter = "all" | WorldImpactCategory;
type WorldImpactItem = {
  id: string;
  category: WorldImpactCategory;
  targetType: "entity" | "chapter" | "map" | "event";
  targetId: string;
  mapId?: string;
  targetName: string;
  relation: string;
  evidence: string;
  isStale: boolean;
  direction: "incoming" | "outgoing";
  source: WorldImpactSource;
};

const impactSourceLabels: Record<WorldImpactSource["source_type"], string> = {
  entity: "设定条目",
  character_state: "人物动态状态",
  character_knowledge: "人物认知",
  character_appearance: "人物出场",
  character_relationship: "人物关系",
  world_rule_evidence: "规则正文依据",
  map_object: "地图对象绑定",
  chapter_text: "章节正文提及（待核验）",
  story_event: "故事事件关联",
};

const impactSourceDetailLabels: Record<string, string> = {
  story_time: "故事时间", action: "行动", goal: "目标", mental_state: "心理状态",
  location: "所在地点", faction: "所属阵营", recent_event: "最近事件",
  trigger_chapter: "触发章节", next_appearance_chapter: "预计出场章节", variables: "自定义状态",
  title: "认知条目", description: "认知描述", awareness: "认知状态", certainty: "确定度",
  target: "关联目标", source_chapter: "依据章节", reason: "记录原因",
  chapter: "关联章节", event: "关联事件", appearance_type: "出场类型",
  role_in_scene: "场景角色", summary: "场景摘要", left_character: "关系人物一",
  right_character: "关系人物二", relation_type: "关系类型", strength: "关系强度",
  is_public: "双方是否知情", left_perception: "人物一认知", right_perception: "人物二认知",
  start_story_time: "关系开始", end_story_time: "关系结束", change_reason: "关系变化原因",
  status: "记录状态", evidence_type: "证据类型", note: "作者备注",
  chapter_title: "证据章节", quote_start: "摘录起点", quote_end: "摘录终点",
  event_title: "事件名称", event_description: "事件描述",
};

function impactSourceRevisionLabel(source: WorldImpactSource): string {
  if (source.source_type === "world_rule_evidence") {
    return `章节 r${source.chapter_revision ?? source.source_revision} · 规则 r${source.rule_revision ?? "—"}`;
  }
  return `r${source.source_revision}`;
}

const worldImpactCategories: { value: WorldImpactCategory; label: string }[] = [
  { value: "person", label: "人物" },
  { value: "place", label: "地点" },
  { value: "chapter", label: "章节" },
  { value: "event", label: "事件" },
  { value: "map", label: "地图区域" },
  { value: "setting", label: "其他设定" },
];

function impactCategoryForReference(reference: EntityImpact["references"][number]): WorldImpactCategory {
  if (reference.target_type === "event") return "event";
  if (reference.target_type === "chapter") return "chapter";
  if (reference.kind === "角色") return "person";
  if (reference.kind === "事件") return "event";
  if (["地理", "地点", "区域", "国家", "城市"].includes(reference.kind)) return "place";
  return "setting";
}

function normalizeEntity(entity: Entity): Entity {
  const rule = entity.rule;
  return {
    ...entity,
    tags: Array.isArray(entity.tags) ? entity.tags : [],
    relationships: Array.isArray(entity.relationships) ? entity.relationships : [],
    notes: entity.notes ?? "",
    scope: entity.scope ?? "",
    rule: rule
      ? {
          ...rule,
          conditions: Array.isArray(rule.conditions) ? rule.conditions : [],
          exceptions: Array.isArray(rule.exceptions) ? rule.exceptions : [],
          related_rule_ids: Array.isArray(rule.related_rule_ids) ? rule.related_rule_ids : [],
          applicability: rule.applicability ?? "",
          first_chapter_id: rule.first_chapter_id ?? null,
        }
      : null,
    character_profile: entity.character_profile ?? null,
    jung: entity.jung ?? null,
    bazi: entity.bazi ?? null,
  };
}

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
          <GlassSelect label="作品状态" value={form.status} onValueChange={value => value && setForm({ ...form, status: value })} options={["写作中", "已完结"].map(value => ({ value, label: value }))} className="novel-glass-select tools-form-glass-select" />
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
        <GlassSelect label="标签" value={form.tag} onValueChange={value => value && setForm({ ...form, tag: value })} options={Array.from(new Set([form.tag, "随想", "情节", "世界观", "角色", "协作"])).map(value => ({ value, label: value }))} className="novel-glass-select tools-form-glass-select" />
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
  const [form, setForm] = useState({
    name: "",
    kind: "地理",
    content: "",
    status: "草稿" as Entity["status"],
    tagsText: "",
    scope: "",
    notes: "",
    relationships: [] as Entity["relationships"],
    conditionsText: "",
    applicability: "",
    exceptionsText: "",
    relatedRuleIds: [] as string[],
    firstChapterId: "",
  });
  const [busy, setBusy] = useState(false);
  const [impact, setImpact] = useState<EntityImpact | null>(null);
  const [impactBusy, setImpactBusy] = useState(false);
  const [impactFilter, setImpactFilter] = useState<WorldImpactFilter>("all");
  const [impactSelectedId, setImpactSelectedId] = useState("");
  const [impactPreview, setImpactPreview] = useState<WorldImpactItem | null>(null);
  const [impactMapPreview, setImpactMapPreview] = useState<MapRecord | null>(null);
  const [impactPreviewError, setImpactPreviewError] = useState("");
  const impactRequest = useRef<AbortController | null>(null);
  const [ruleEvidence, setRuleEvidence] = useState<WorldRuleEvidence[]>([]);
  const [ruleEvidenceBusy, setRuleEvidenceBusy] = useState(false);
  const [ruleEvidenceSaving, setRuleEvidenceSaving] = useState(false);
  const [ruleEvidenceEditorOpen, setRuleEvidenceEditorOpen] = useState(false);
  const [ruleEvidenceForm, setRuleEvidenceForm] = useState({
    chapterId: "",
    excerpt: "",
    quoteStart: "",
    evidenceType: "supports" as WorldRuleEvidenceKind,
    note: "",
  });
  const [history, setHistory] = useState<EntityVersion[]>([]);
  const [historyEntry, setHistoryEntry] = useState<Entity | null>(null);
  const notifyRef = useRef(notify);
  useEffect(() => { notifyRef.current = notify; }, [notify]);
  async function load() {
    if (!novelId) {
      setDetail(null);
      setImpact(null);
      return;
    }
    try {
      const result = await api<NovelDetail>(`/novels/${novelId}`);
      setDetail({ ...result, entities: (result.entities ?? []).map(normalizeEntity) });
    } catch (error) {
      notify((error as Error).message, true);
    }
  }
  useEffect(() => {
    setDetail(null);
    setImpact(null);
    if (!novelId) return;
    const controller = new AbortController();
    api<NovelDetail>(`/novels/${novelId}`, { signal: controller.signal })
      .then((result) => {
        if (!controller.signal.aborted) {
          setDetail({ ...result, entities: (result.entities ?? []).map(normalizeEntity) });
        }
      })
      .catch((error) => {
        if (!controller.signal.aborted) notifyRef.current((error as Error).message, true);
      });
    return () => controller.abort();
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
  const currentImpact = impact?.entry.id === impactSource?.id && impact?.entry.novel_id === novelId ? impact : null;
  const impactItems = useMemo<WorldImpactItem[]>(() => {
    if (!currentImpact) return [];
    const references = currentImpact.references.map((reference, index) => ({
      id: `reference:${reference.direction}:${reference.target_type}:${reference.target_id}:${index}`,
      category: impactCategoryForReference(reference),
      targetType: reference.target_type,
      targetId: reference.target_id,
      targetName: reference.target_name,
      relation: reference.relation,
      evidence: reference.evidence,
      isStale: Boolean(reference.is_stale),
      direction: reference.direction,
      source: reference,
    }));
    const mapReferences = (currentImpact.map_references ?? []).map((reference, index) => ({
      id: `map:${reference.map_id}:${reference.object_id}:${index}`,
      category: "map" as const,
      targetType: "map" as const,
      targetId: reference.object_id,
      mapId: reference.map_id,
      targetName: `${reference.map_name} · ${reference.object_name || "未命名对象"}`,
      relation: reference.relation,
      evidence: reference.evidence,
      isStale: false,
      direction: "incoming" as const,
      source: reference,
    }));
    return [...references, ...mapReferences];
  }, [currentImpact]);
  const impactFilterOptions = useMemo(() => {
    const counts = new Map<WorldImpactCategory, number>();
    for (const item of impactItems) counts.set(item.category, (counts.get(item.category) ?? 0) + 1);
    return [
      { value: "all" as const, label: <span className="world-impact-filter-label">全部<small>{impactItems.length}</small></span> },
      ...worldImpactCategories.filter(({ value }) => counts.has(value)).map(({ value, label }) => ({
        value,
        label: <span className="world-impact-filter-label">{label}<small>{counts.get(value)}</small></span>,
      })),
    ];
  }, [impactItems]);
  const visibleImpactItems = useMemo(
    () => impactFilter === "all" ? impactItems : impactItems.filter((item) => item.category === impactFilter),
    [impactItems, impactFilter],
  );
  const selectedImpactItem = visibleImpactItems.find((item) => item.id === impactSelectedId) ?? visibleImpactItems[0];
  const impactPreviewTarget = impactPreview?.targetType === "entity"
    ? detail?.entities.find((entity) => entity.id === impactPreview.targetId)
    : impactPreview?.targetType === "chapter"
      ? detail?.chapters.find((chapter) => chapter.id === impactPreview.targetId)
      : null;
  const impactPreviewSourceDetails = Object.entries(impactPreview?.source.source_details ?? {})
    .filter(([, value]) => value !== null && value !== "");
  const impactPreviewObject = impactMapPreview?.document.objects.find((object) => object.id === impactPreview?.targetId);
  useEffect(() => {
    impactRequest.current?.abort();
    impactRequest.current = null;
    setImpact(null);
    setImpactBusy(false);
    setImpactFilter("all");
    setImpactSelectedId("");
    setImpactPreview(null);
    return () => { impactRequest.current?.abort(); };
  }, [novelId, impactSource?.id]);
  useEffect(() => {
    setImpactMapPreview(null);
    setImpactPreviewError("");
    if (impactPreview?.targetType !== "map" || !impactPreview.mapId) return;
    const request = new AbortController();
    api<MapRecord>(`/maps/${encodeURIComponent(impactPreview.mapId)}`, { signal: request.signal })
      .then((result) => {
        if (request.signal.aborted) return;
        if (result.novel_id !== novelId || !result.document.objects.some((object) => object.id === impactPreview.targetId)) {
          throw new Error("地图或对象已发生变化，请重新分析引用关系。");
        }
        setImpactMapPreview(result);
      })
      .catch((error) => { if (!request.signal.aborted) setImpactPreviewError((error as Error).message); });
    return () => { request.abort(); };
  }, [impactPreview, novelId]);
  const chapterRevisionKey = (detail?.chapters ?? []).map((chapter) => `${chapter.id}:${chapter.revision}`).join("|");
  const selectedRuleId = selectedRule?.id;
  useEffect(() => {
    if (section !== "rules" || !selectedRuleId) {
      setRuleEvidence([]);
      setRuleEvidenceBusy(false);
      setRuleEvidenceEditorOpen(false);
      return;
    }
    const controller = new AbortController();
    setRuleEvidence([]);
    setRuleEvidenceBusy(true);
    api<WorldRuleEvidence[]>(`/entities/${selectedRuleId}/rule-evidence`, { signal: controller.signal })
      .then((result) => { if (!controller.signal.aborted) setRuleEvidence(result); })
      .catch((error) => { if (!controller.signal.aborted) notifyRef.current((error as Error).message, true); })
      .finally(() => { if (!controller.signal.aborted) setRuleEvidenceBusy(false); });
    return () => controller.abort();
  }, [section, selectedRuleId, selectedRule?.revision, chapterRevisionKey]);
  function edit(entity: Entity | "new", newKind = "地理") {
    setEditing(entity);
    const rule = entity === "new" ? null : entity.rule;
    setForm({
      name: entity === "new" ? "" : entity.name,
      kind: entity === "new" ? newKind : entity.kind,
      content: entity === "new" ? "" : entity.content,
      status: entity === "new" ? "草稿" : entity.status,
      tagsText: entity === "new" ? "" : entity.tags.join("，"),
      scope: entity === "new" ? "" : entity.scope,
      notes: entity === "new" ? "" : entity.notes,
      relationships: entity === "new" ? [] : entity.relationships,
      conditionsText: rule?.conditions.join("\n") ?? "",
      applicability: rule?.applicability ?? "",
      exceptionsText: rule?.exceptions.join("\n") ?? "",
      relatedRuleIds: rule?.related_rule_ids ?? [],
      firstChapterId: rule?.first_chapter_id ?? "",
    });
  }

  function stageImpactChapterAssociation(item: WorldImpactItem) {
    const sourceEntity = detail?.entities.find((entity) => entity.id === impactSource?.id);
    const chapter = detail?.chapters.find((entry) => entry.id === item.targetId);
    if (!sourceEntity || !chapter) return;
    const alreadyLinked = sourceEntity.relationships.some(
      (relationship) => relationship.target_type === "chapter" && relationship.target_id === chapter.id,
    );
    setSection("knowledge");
    setKind("全部");
    setQuery("");
    setSelectedId(sourceEntity.id);
    edit(sourceEntity);
    if (!alreadyLinked) {
      setForm((current) => ({
        ...current,
        relationships: [...current.relationships, {
          target_type: "chapter",
          target_id: chapter.id,
          relation: "正文名称命中（待作者确认）",
          evidence: item.evidence.slice(0, 1000),
        }],
      }));
    }
    setImpactPreview(null);
  }

  function setRelationshipTargets(targetType: "entity" | "chapter", targetIds: string[]) {
    const existing = form.relationships.filter((item) => item.target_type === targetType);
    const next = targetIds.map((targetId) =>
      existing.find((item) => item.target_id === targetId) ?? {
        target_type: targetType,
        target_id: targetId,
        relation: "关联",
        evidence: "",
      },
    );
    setForm({ ...form, relationships: [...form.relationships.filter((item) => item.target_type !== targetType), ...next] });
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!novelId) return;
    setBusy(true);
    try {
      const payload = {
        name: form.name,
        kind: form.kind,
        content: form.content,
        status: form.status,
        tags: form.tagsText.split(/[，,]/).map((tag) => tag.trim()).filter(Boolean),
        scope: form.scope,
        notes: form.notes,
        relationships: form.relationships,
        rule: form.kind === "世界规则" ? {
          conditions: form.conditionsText.split("\n").map((line) => line.trim()).filter(Boolean),
          applicability: form.applicability,
          exceptions: form.exceptionsText.split("\n").map((line) => line.trim()).filter(Boolean),
          related_rule_ids: form.relatedRuleIds,
          first_chapter_id: form.firstChapterId || null,
        } : null,
        ...(editing !== "new" && editing ? { revision: editing.revision } : {}),
      };
      const saved = await api<Entity>(
        editing === "new"
          ? `/novels/${novelId}/entities`
          : `/entities/${(editing as Entity).id}`,
        {
          method: editing === "new" ? "POST" : "PUT",
          body: JSON.stringify(payload),
        },
      );
      await load();
      setSelectedId(saved.id);
      setImpact(null);
      setEditing(null);
      notify("设定已保存。");
    } catch (error) {
      notify((error as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  async function openHistory(entity: Entity) {
    try {
      setHistory(await api<EntityVersion[]>(`/entities/${entity.id}/versions`));
      setHistoryEntry(entity);
    } catch (error) {
      notify((error as Error).message, true);
    }
  }

  async function restoreVersion(version: EntityVersion) {
    if (!historyEntry) return;
    try {
      const restored = await api<Entity>(`/entities/${historyEntry.id}/versions/${version.id}/restore`, {
        method: "POST",
        body: JSON.stringify({ revision: historyEntry.revision }),
      });
      setHistoryEntry(null);
      await load();
      setSelectedId(restored.id);
      notify(`已恢复到第 ${version.revision} 版，并创建新版本。`);
    } catch (error) {
      notify((error as Error).message, true);
    }
  }

  async function runImpact() {
    if (!impactSource) return;
    impactRequest.current?.abort();
    const request = new AbortController();
    impactRequest.current = request;
    setImpactBusy(true);
    setImpact(null);
    setImpactFilter("all");
    setImpactSelectedId("");
    setImpactPreview(null);
    try {
      const result = await api<EntityImpact>(`/entities/${impactSource.id}/impact`, { signal: request.signal });
      if (!request.signal.aborted && impactRequest.current === request) setImpact(result);
    } catch (error) {
      if (!request.signal.aborted && impactRequest.current === request) notify((error as Error).message, true);
    } finally {
      if (impactRequest.current === request) {
        impactRequest.current = null;
        setImpactBusy(false);
      }
    }
  }

  function openRuleEvidenceEditor() {
    setRuleEvidenceForm({
      chapterId: detail?.chapters[0]?.id ?? "",
      excerpt: "",
      quoteStart: "",
      evidenceType: "supports",
      note: "",
    });
    setRuleEvidenceEditorOpen(true);
  }

  async function saveRuleEvidence(event: FormEvent) {
    event.preventDefault();
    if (!selectedRule) return;
    const chapter = detail?.chapters.find((item) => item.id === ruleEvidenceForm.chapterId);
    if (!chapter) {
      notify("请先选择一章作为规则正文依据。", true);
      return;
    }
    const quoteStart = ruleEvidenceForm.quoteStart.trim() === "" ? undefined : Number(ruleEvidenceForm.quoteStart);
    if (quoteStart !== undefined && (!Number.isInteger(quoteStart) || quoteStart < 0)) {
      notify("原文偏移需要是零或更大的整数。", true);
      return;
    }
    setRuleEvidenceSaving(true);
    try {
      const created = await api<WorldRuleEvidence>(`/entities/${selectedRule.id}/rule-evidence`, {
        method: "POST",
        body: JSON.stringify({
          chapter_id: chapter.id,
          rule_revision: selectedRule.rule_revision,
          chapter_revision: chapter.revision,
          excerpt: ruleEvidenceForm.excerpt,
          ...(quoteStart === undefined ? {} : { quote_start: quoteStart }),
          evidence_type: ruleEvidenceForm.evidenceType,
          note: ruleEvidenceForm.note,
        }),
      });
      setRuleEvidence((current) => [created, ...current]);
      setRuleEvidenceEditorOpen(false);
      notify("规则正文依据已保存。");
    } catch (error) {
      notify((error as Error).message, true);
    } finally {
      setRuleEvidenceSaving(false);
    }
  }

  async function removeRuleEvidence(item: WorldRuleEvidence) {
    if (!selectedRule || !window.confirm("确定移除这条规则正文依据？")) return;
    try {
      await api(`/entities/${selectedRule.id}/rule-evidence/${item.id}`, { method: "DELETE" });
      setRuleEvidence((current) => current.filter((evidence) => evidence.id !== item.id));
      notify("规则正文依据已移除。");
    } catch (error) {
      notify((error as Error).message, true);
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
        <CreateButton onClick={() => edit("new")} disabled={!novelId}>
          新建知识条目
        </CreateButton>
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
        <div className="novel-select world-novel-select">
          <BookOpen size={15} />
          <GlassSelect label={<span className="sr-only">选择世界观资料库所属书籍</span>} value={novelId || null} placeholder="暂无作品" disabled={novels.length === 0 || busy} onValueChange={value => {
              if (value) {
              setEditing(null);
              setHistoryEntry(null);
              setKind("全部");
              setQuery("");
              setSelectedId("");
              onSelectNovel(value);
              }
            }} options={novels.map((novel, index) => ({ value: novel.id, label: `${novel.title}${novel.archived ? "（已归档）" : index === 0 ? "（默认）" : ""}` }))} className="novel-glass-select world-novel-glass-select" />
        </div>
      </div>
      {section === "knowledge" && (
        <div className="world-knowledge-layout">
          <aside className="world-taxonomy">
            <div className="world-panel-caption"><span>分类目录</span><span>{detail?.entities.length ?? 0}</span></div>
            <GlassTabs<string>
              aria-label="世界知识分类"
              orientation="vertical"
              size="sm"
              value={kind}
              onValueChange={setKind}
              className="world-taxonomy-tabs workbench-glass-tabs"
              highlightClassName="workbench-glass-highlight"
              options={categories.map((category) => ({
                value: category,
                label: <span className="world-taxonomy-option"><span>{category}</span><small>{category === "全部" ? detail?.entities.length ?? 0 : detail?.entities.filter((entity) => entity.kind === category).length ?? 0}</small></span>,
              }))}
            />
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
              <GlassTabs<string>
                aria-label="世界知识条目"
                orientation="vertical"
                size="sm"
                value={selectedEntity?.id ?? null}
                onValueChange={setSelectedId}
                className="world-entry-list world-entry-glass-list workbench-glass-tabs"
                highlightClassName="workbench-glass-highlight"
                options={entities.map((entity) => ({
                  value: entity.id,
                  "aria-label": entity.name,
                  label: <span className="world-entry-glass-option"><span className="world-entry-glyph">{entity.name.slice(0, 1)}</span><span className="world-entry-copy"><strong>{entity.name}</strong><small>{entity.kind} · {entity.content.replace(/[#*_\x60>\n]/g, " ").slice(0, 62) || "暂无描述"}</small></span><span className="world-entry-chevron">›</span></span>,
                }))}
              />
            ) : (
              <div className="world-inline-empty"><Globe2 size={20} /><strong>这里还没有知识条目</strong><span>从世界规则、历史、地理或其他分类开始整理。</span></div>
            )}
          </section>
          <section className="world-entry-detail">
            {selectedEntity ? (
              <>
                <div className="world-detail-head">
                  <div className="world-detail-badges"><span className="world-detail-category">{selectedEntity.kind}</span><span className="world-status-pill">{selectedEntity.status}</span></div>
                  <div className="world-detail-actions">
                    <button className="world-quiet-action" onClick={() => void openHistory(selectedEntity)}>历史 · v{selectedEntity.revision}</button>
                    <button className="icon-button" aria-label={`编辑${selectedEntity.name}`} onClick={() => edit(selectedEntity)}><Pencil size={14} /></button>
                    <button className="icon-button" aria-label={`删除${selectedEntity.name}`} onClick={() => void remove(selectedEntity)}><Trash2 size={14} /></button>
                  </div>
                </div>
                <h2>{selectedEntity.name}</h2>
                <p className="world-detail-meta"><BookOpen size={13} />《{detail?.title}》<span>·</span><span>创建于 {new Date(selectedEntity.created_at).toLocaleDateString("zh-CN")}</span></p>
                <div className="world-detail-content"><MarkdownContent content={selectedEntity.content} className="world-markdown" /></div>
                <div className="world-detail-sections">
                  <section className="world-detail-section">
                    <div className="world-subsection-title"><span><Tag size={13} />标签</span><small>{(selectedEntity.tags ?? []).length}</small></div>
                    {(selectedEntity.tags ?? []).length ? <div className="world-tag-list">{(selectedEntity.tags ?? []).map((tag) => <span key={tag}>{tag}</span>)}</div> : <p className="world-muted-empty">尚无标签</p>}
                  </section>
                  <section className="world-detail-section">
                    <div className="world-subsection-title"><span><Layers size={13} />适用范围</span></div>
                    <p className={selectedEntity.scope ? "world-detail-value" : "world-muted-empty"}>{selectedEntity.scope || "尚未指定范围"}</p>
                  </section>
                  <section className="world-detail-section">
                    <div className="world-subsection-title"><span><Globe2 size={13} />关联对象</span><small>{selectedEntity.relationships.filter((item) => item.target_type === "entity").length}</small></div>
                    {selectedEntity.relationships.some((item) => item.target_type === "entity") ? <div className="world-reference-list">{selectedEntity.relationships.filter((item) => item.target_type === "entity").map((item) => <span key={`${item.target_type}:${item.target_id}`}>{detail?.entities.find((target) => target.id === item.target_id)?.name ?? "已删除设定"}<small>{item.relation}</small></span>)}</div> : <p className="world-muted-empty">尚未建立设定关联。</p>}
                  </section>
                  <section className="world-detail-section">
                    <div className="world-subsection-title"><span><BookOpen size={13} />关联章节</span><small>{selectedEntity.relationships.filter((item) => item.target_type === "chapter").length}</small></div>
                    {selectedEntity.relationships.some((item) => item.target_type === "chapter") ? <div className="world-reference-list">{selectedEntity.relationships.filter((item) => item.target_type === "chapter").map((item) => <span key={`${item.target_type}:${item.target_id}`}>{detail?.chapters.find((chapter) => chapter.id === item.target_id)?.title ?? "已删除章节"}<small>{item.relation}</small></span>)}</div> : <p className="world-muted-empty">尚未关联章节。</p>}
                  </section>
                  <section className="world-detail-section world-author-note">
                    <div className="world-subsection-title"><span><Pencil size={13} />作者备注</span></div>
                    <p className={selectedEntity.notes ? "world-detail-value" : "world-muted-empty"}>{selectedEntity.notes || "暂无备注"}</p>
                  </section>
                </div>
                <div className="world-structure-notice">
                  <strong>记录版本 · {selectedEntity.revision}</strong>
                  <p>条目变更会保留最近 50 个版本；关联分析只列出当前作品内可验证的设定与章节引用。</p>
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
              <CreateButton size="sm" disabled={!novelId} onClick={() => edit("new", "世界规则")}>新建规则</CreateButton>
            </div>
            {!novelId ? (
              <div className="world-inline-empty"><BookOpen size={18} /><span>选择一本书后即可查看其世界规则。</span></div>
            ) : !detail ? (
              <div className="world-inline-empty"><Loader2 className="spin" size={18} /><span>正在载入规则…</span></div>
            ) : rules.length ? (
              <GlassTabs<string>
                aria-label="世界规则列表"
                orientation="vertical"
                size="sm"
                value={selectedRule?.id ?? null}
                onValueChange={setSelectedId}
                className="world-rule-list world-rule-glass-list workbench-glass-tabs"
                highlightClassName="workbench-glass-highlight"
                options={rules.map((rule) => ({
                  value: rule.id,
                  "aria-label": rule.name,
                  label: <span className="world-rule-glass-option"><span className="world-rule-mark"><Globe2 size={15} /></span><span><strong>{rule.name}</strong><small>{rule.content.replace(/[#*_\x60>\n]/g, " ").slice(0, 72) || "暂无描述"}</small></span><span className="world-status-pill">{rule.status}</span></span>,
                }))}
              />
            ) : (
              <div className="world-inline-empty world-rules-empty"><Shield size={22} /><strong>还没有世界规则</strong><span>规则条目会与普通设定分开展示，便于后续检索和一致性检查。</span><CreateButton size="sm" onClick={() => edit("new", "世界规则")}>创建第一条规则</CreateButton></div>
            )}
          </section>
          <section className="world-rule-inspector">
            {selectedRule ? <>
              <div className="world-inspector-kicker"><span className="world-detail-category">世界规则</span><span className="world-status-pill">{selectedRule.status}</span></div>
              <h2>{selectedRule.name}</h2>
              <p className="world-detail-meta"><BookOpen size={13} />《{detail?.title}》<span>·</span><span>创建于 {new Date(selectedRule.created_at).toLocaleDateString("zh-CN")}</span></p>
              <div className="world-rule-description"><MarkdownContent content={selectedRule.content} className="world-markdown" /></div>
              <div className="world-rule-attributes">
                <div><span>生效条件</span><small>{selectedRule.rule?.conditions.join("；") || "未填写"}</small></div>
                <div><span>适用范围</span><small>{selectedRule.rule?.applicability || selectedRule.scope || "未填写"}</small></div>
                <div><span>例外情况</span><small>{selectedRule.rule?.exceptions.join("；") || "未填写"}</small></div>
                <div><span>关联规则</span><small>{selectedRule.rule?.related_rule_ids.map((id) => rules.find((rule) => rule.id === id)?.name ?? "已删除规则").join("、") || "未关联"}</small></div>
                <div><span>首次出现章节</span><small>{detail?.chapters.find((chapter) => chapter.id === selectedRule.rule?.first_chapter_id)?.title || "未指定"}</small></div>
                <div><span>正式状态</span><small>{selectedRule.status}</small></div>
              </div>
              <section className="world-rule-evidence" aria-labelledby="world-rule-evidence-title">
                <div className="world-rule-evidence-heading">
                  <div><span className="planning-eyebrow">CHAPTER EVIDENCE</span><strong id="world-rule-evidence-title">正文依据 <small>{ruleEvidence.length}</small></strong></div>
                  <CreateButton size="sm" disabled={!detail?.chapters.length || ruleEvidenceEditorOpen} onClick={openRuleEvidenceEditor}>添加依据</CreateButton>
                </div>
                {ruleEvidenceEditorOpen && (
                  <form className="world-rule-evidence-form" onSubmit={(event) => void saveRuleEvidence(event)}>
                    <GlassSelect
                      label="引用章节"
                      density="compact"
                      value={ruleEvidenceForm.chapterId || null}
                      placeholder="选择章节"
                      disabled={!detail?.chapters.length}
                      onValueChange={(value) => setRuleEvidenceForm((current) => ({ ...current, chapterId: value ?? "" }))}
                      options={(detail?.chapters ?? []).map((chapter) => ({ value: chapter.id, label: chapter.title }))}
                      className="novel-glass-select world-evidence-chapter-select"
                    />
                    <label className="world-evidence-field">
                      精确原文摘录
                      <textarea required maxLength={3000} rows={3} value={ruleEvidenceForm.excerpt} onChange={(event) => setRuleEvidenceForm((current) => ({ ...current, excerpt: event.target.value }))} placeholder="粘贴章节中的连续原文" />
                    </label>
                    <div className="world-evidence-fields-row">
                      <GlassSelect
                        label="依据类型"
                        density="compact"
                        value={ruleEvidenceForm.evidenceType}
                        onValueChange={(value) => value && setRuleEvidenceForm((current) => ({ ...current, evidenceType: value as WorldRuleEvidenceKind }))}
                        options={(Object.entries(evidenceKindLabels) as [WorldRuleEvidenceKind, string][]).map(([value, label]) => ({ value, label }))}
                        className="novel-glass-select world-evidence-type-select"
                      />
                      <label className="world-evidence-field world-evidence-offset">
                        原文偏移 · 可选
                        <input type="number" min={0} step={1} value={ruleEvidenceForm.quoteStart} onChange={(event) => setRuleEvidenceForm((current) => ({ ...current, quoteStart: event.target.value }))} placeholder="自动定位首次匹配" />
                      </label>
                    </div>
                    <label className="world-evidence-field">
                      作者备注 · 可选
                      <textarea maxLength={1000} rows={2} value={ruleEvidenceForm.note} onChange={(event) => setRuleEvidenceForm((current) => ({ ...current, note: event.target.value }))} placeholder="说明这段文字如何支持、反驳或限定规则" />
                    </label>
                    <div className="world-rule-evidence-actions">
                      <button type="button" className="world-quiet-action" disabled={ruleEvidenceSaving} onClick={() => setRuleEvidenceEditorOpen(false)}>取消</button>
                      <CreateButton type="submit" size="sm" disabled={ruleEvidenceSaving || !detail?.chapters.length}>{ruleEvidenceSaving ? "保存中…" : "保存依据"}</CreateButton>
                    </div>
                  </form>
                )}
                {ruleEvidenceBusy ? <div className="world-evidence-empty"><Loader2 className="spin" size={14} />正在读取正文依据…</div> : ruleEvidence.length ? (
                  <div className="world-rule-evidence-list">
                    {ruleEvidence.map((item) => (
                      <article key={item.id} className="world-rule-evidence-item">
                        <div className="world-rule-evidence-item-head">
                          <span className="world-evidence-type">{evidenceKindLabels[item.evidence_type]}</span>
                          <span className="world-evidence-chapter"><FileText size={12} />{item.chapter_title}</span>
                          {item.is_stale && <span className="world-evidence-stale">依据已过期</span>}
                          <button type="button" className="world-evidence-remove" aria-label="移除正文依据" title="移除正文依据" onClick={() => void removeRuleEvidence(item)}><Trash2 size={13} /></button>
                        </div>
                        <blockquote>{item.excerpt}</blockquote>
                        {item.note && <p>{item.note}</p>}
                        {item.is_stale && <small className="world-evidence-stale-reason">{item.stale_reasons.map((reason) => reason === "chapter_updated" ? "章节已更新" : "规则已更新").join(" · ")}</small>}
                      </article>
                    ))}
                  </div>
                ) : <div className="world-evidence-empty">尚未关联正文依据。可从章节中摘录连续原文并标注用途。</div>}
              </section>
              <div className="world-module-note"><Shield size={15} /><span>规则内容可检索并用于一致性分析；系统不会自动修改其他条目或章节。</span></div>
            </> : <div className="world-inline-empty world-rule-empty-detail"><Shield size={22} /><strong>规则详情</strong><span>选择一条规则查看说明，或创建新的世界规则。</span></div>}
          </section>
        </div>
      )}
      {section === "impact" && (
        <div className="world-impact-layout">
          <section className="world-impact-config">
            <div className="world-module-heading"><span className="planning-eyebrow">CHANGE IMPACT</span><h2>检查设定影响范围</h2><p>查看当前作品中显式引用此设定的人物、地点、章节、事件、其他设定和地图区域。</p></div>
            <GlassSelect label="分析对象" value={impactSource?.id ?? null} placeholder="暂无设定" disabled={!detail?.entities.length} onValueChange={value => { setSelectedId(value || ""); setImpact(null); setImpactFilter("all"); }} options={(detail?.entities ?? []).map(entity => ({ value: entity.id, label: `${entity.name} · ${entity.kind}` }))} className="novel-glass-select world-impact-select" />
            <div className="world-impact-scope">
              <div className="world-subsection-title"><span>影响范围</span><small>{currentImpact ? `${impactItems.length} 项显式关联` : "运行分析后可筛选"}</small></div>
              {currentImpact && impactItems.length > 0 && <GlassTabs<WorldImpactFilter> aria-label="按引用类型筛选影响结果" orientation="vertical" value={impactFilter} onValueChange={setImpactFilter} options={impactFilterOptions} className="world-impact-filter-tabs workbench-glass-tabs" highlightClassName="workbench-glass-highlight" size="sm" />}
              {currentImpact && impactItems.length === 0 && <div className="world-impact-scope-empty">当前没有可筛选的显式关联。</div>}
            </div>
            <button className="world-impact-run" disabled={!impactSource || impactBusy} onClick={() => void runImpact()}><Search size={15} />{impactBusy ? "正在分析…" : "分析引用关系"}</button>
            <p className="world-impact-help">结果来自已保存的条目关联、人物领域记录、正文依据和地图绑定；章节名称命中会单独标为待核验候选。分析只读，不会自动改写内容。</p>
          </section>
          <section className="world-impact-results">
            <div className="world-entry-list-head"><div><span className="planning-eyebrow">REFERENCE ANALYSIS</span><strong>影响结果</strong></div><span className="world-status-pill">{currentImpact ? `${visibleImpactItems.length}/${impactItems.length} 项${currentImpact.candidate_count ? ` · ${currentImpact.candidate_count} 条正文提及待核验` : "关联"}` : "尚未分析"}</span></div>
            {impactSource ? <div className="world-impact-source"><span className="world-entry-glyph">{impactSource.name.slice(0, 1)}</span><span><small>当前分析对象</small><strong>{impactSource.name}</strong></span><span className="world-detail-category">{impactSource.kind}</span></div> : null}
            {!currentImpact ? <div className="world-impact-empty" role="status">{impactBusy ? <Loader2 className="spin" size={23} /> : <Globe2 size={23} />}<strong>{impactBusy ? "正在读取显式引用…" : "查看显式引用关系"}</strong><span>{impactSource ? `分析「${impactSource.name}」与人物、章节、地图区域和其他设定的关联。` : "先在世界知识库中创建设定条目。"}</span></div> : impactItems.length ? <>
              <GlassTabs<string>
                aria-label="影响引用列表"
                orientation="vertical"
                value={selectedImpactItem?.id ?? null}
                onValueChange={setImpactSelectedId}
                options={visibleImpactItems.map((item) => ({ value: item.id, label: <span className="world-impact-reference-label"><span><strong>{item.targetName}</strong><small>{worldImpactCategories.find((category) => category.value === item.category)?.label}</small></span><span className="world-impact-reference-meta"><span>{item.relation}{item.source.source_type === "chapter_text" && item.source.mention_count ? ` · ${item.source.mention_count} 处` : ""}</span><small>{item.direction === "incoming" ? "引用此设定" : "此设定引用"}{item.isStale ? " · 依据已过期" : ""}</small></span></span> }))}
                className="world-impact-list workbench-glass-tabs"
                highlightClassName="workbench-glass-highlight"
                size="sm"
              />
              {selectedImpactItem && <div className="world-impact-reference-detail">
                <div className="world-subsection-title"><span>{impactSourceLabels[selectedImpactItem.source.source_type] || "显式关联"}</span><small>{impactSourceRevisionLabel(selectedImpactItem.source)}</small></div>
                <p>{selectedImpactItem.relation}</p>
                {selectedImpactItem.evidence && <blockquote>{selectedImpactItem.evidence}</blockquote>}
                {selectedImpactItem.isStale && <small className="world-evidence-stale">依据已过期，请核对当前规则和章节版本。</small>}
                <button type="button" className="world-quiet-action" onClick={() => setImpactPreview(selectedImpactItem)}>查看引用详情 <ArrowRight size={13} /></button>
              </div>}
            </> : <div className="world-impact-empty"><Globe2 size={23} /><strong>暂时没有可展示的影响关系</strong><span>可以为同一作品的条目或地图对象建立关联后重新分析。</span><button className="world-quiet-action" onClick={() => { setSection("knowledge"); setKind("全部"); setSelectedId(impactSource?.id ?? ""); }}>打开设定详情 <ArrowRight size={13} /></button></div>}
          </section>
        </div>
      )}
      {impactPreview && <AppDialog title={impactPreview.targetName} description="查看引用来源、依据和当前内容" onClose={() => setImpactPreview(null)}>
        <div className="world-impact-preview">
          <div className="world-subsection-title"><span>{impactSourceLabels[impactPreview.source.source_type] || "显式关联"}</span><small>{impactSourceRevisionLabel(impactPreview.source)}</small></div>
          <small className="world-impact-source-path">来源记录 {impactPreview.source.source_id} · 字段 {impactPreview.source.source_field}</small>
          <p>{impactPreview.direction === "incoming" ? `${impactPreview.targetName} → ${impactSource?.name}` : `${impactSource?.name} → ${impactPreview.targetName}`}</p>
          <strong>{impactPreview.relation}</strong>
          {impactPreview.source.source_type === "chapter_text" && <small className="world-impact-candidate-note">这是按名称匹配的正文候选，请核对上下文；系统未将其视为已确认关联。</small>}
          {impactPreview.source.source_type === "chapter_text" && impactPreview.source.mention_count && <small className="world-impact-candidate-note">本章共命中 {impactPreview.source.mention_count} 处，下面显示首次命中的上下文。</small>}
          {impactPreview.source.source_type === "chapter_text" && impactPreviewTarget?.revision !== impactPreview.source.source_revision && <small className="world-impact-candidate-note">章节在分析后已更新，请重新运行分析以刷新候选结果。</small>}
          {impactPreview.evidence && <blockquote>{impactPreview.evidence}</blockquote>}
          {impactPreviewSourceDetails.length > 0 && <dl className="world-impact-source-details">{impactPreviewSourceDetails.map(([key, value]) => <div key={key}><dt>{impactSourceDetailLabels[key] || key}</dt><dd>{typeof value === "boolean" ? value ? "是" : "否" : String(value)}</dd></div>)}</dl>}
          {impactPreview.source.source_type === "chapter_text" && impactPreview.targetType === "chapter" && <button type="button" className="world-quiet-action" onClick={() => stageImpactChapterAssociation(impactPreview)}>{impactSource?.relationships.some((relationship) => relationship.target_type === "chapter" && relationship.target_id === impactPreview.targetId) ? "查看并编辑现有章节关联" : "在表单中审阅章节关联"} <ArrowRight size={13} /></button>}
          {impactPreview.isStale && <small className="world-evidence-stale">这条依据引用的是旧版本，以下为当前内容。</small>}
          {impactPreviewTarget ? <>
            <div className="world-subsection-title"><span>当前{impactPreview.targetType === "chapter" ? "章节" : "条目"}</span><small>r{impactPreviewTarget.revision}</small></div>
            <MarkdownContent content={impactPreviewTarget.content} compact />
            {impactPreview.targetType === "entity" && <button type="button" className="world-quiet-action" onClick={() => { setSelectedId(impactPreview.targetId); setKind("全部"); setQuery(""); setSection("knowledge"); setImpactPreview(null); }}>打开条目 <ArrowRight size={13} /></button>}
          </> : impactPreview.targetType === "event" ? <div className="world-impact-event-preview">
            <div className="world-subsection-title"><span>当前故事事件</span><small>r{impactPreview.source.source_revision}</small></div>
            <p>{typeof impactPreview.source.source_details?.event_description === "string" ? impactPreview.source.source_details.event_description : "尚无事件描述。"}</p>
          </div> : impactPreview.targetType === "map" ? impactPreviewError ? <p role="alert">{impactPreviewError}</p> : impactPreviewObject && impactMapPreview ? <>
            <div className="world-subsection-title"><span>当前地图对象</span><small>r{impactMapPreview.revision}</small></div>
            <p>{impactMapPreview.document.layers.find((layer) => layer.id === impactPreviewObject.layer_id)?.name || "未命名图层"} · {impactPreviewObject.name || "未命名对象"}</p>
            {impactMapPreview.revision !== impactPreview.source.source_revision && <small>地图已更新，当前对象内容可能与分析时不同。</small>}
            {impactPreviewObject.text && <p>{impactPreviewObject.text}</p>}
            <MarkdownContent content={impactPreviewObject.notes || "尚无对象备注。"} compact />
          </> : <p role="status"><Loader2 className="spin" size={14} /> 正在读取地图对象…</p> : <p role="status">引用目标已不可用，请重新分析。</p>}
        </div>
      </AppDialog>}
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
            <GlassSelect label="类型" value={form.kind} onValueChange={value => value && setForm({ ...form, kind: value })} options={[...worldCategories, ...legacyKinds].map(value => ({ value, label: value }))} className="novel-glass-select tools-form-glass-select" />
            <GlassSelect label="正式状态" value={form.status} onValueChange={value => value && setForm({ ...form, status: value as Entity["status"] })} options={["草稿", "待整理", "待确认", "已确认", "已归档"].map(value => ({ value, label: value }))} className="novel-glass-select tools-form-glass-select" />
            <MarkdownField label="描述" required rows={8} value={form.content} onChange={content => setForm({ ...form, content })} />
            <label>
              标签 · 使用逗号分隔
              <input maxLength={500} value={form.tagsText} onChange={(event) => setForm({ ...form, tagsText: event.target.value })} placeholder="例如：主线、旧城区、待核实" />
            </label>
            <label>
              适用范围
              <textarea rows={2} maxLength={2000} value={form.scope} onChange={(event) => setForm({ ...form, scope: event.target.value })} placeholder="说明生效作品、区域、群体或时间范围" />
            </label>
            <label>
              关联设定
              <select className="world-multi-select" multiple size={4} value={form.relationships.filter((item) => item.target_type === "entity").map((item) => item.target_id)} onChange={(event) => setRelationshipTargets("entity", Array.from(event.target.selectedOptions, (option) => option.value))}>
                {(detail?.entities ?? []).filter((entity) => entity.id !== (editing === "new" ? "" : editing?.id)).map((entity) => <option key={entity.id} value={entity.id}>{entity.name} · {entity.kind}</option>)}
              </select>
            </label>
            <label>
              关联章节
              <select className="world-multi-select" multiple size={4} value={form.relationships.filter((item) => item.target_type === "chapter").map((item) => item.target_id)} onChange={(event) => setRelationshipTargets("chapter", Array.from(event.target.selectedOptions, (option) => option.value))}>
                {(detail?.chapters ?? []).map((chapter) => <option key={chapter.id} value={chapter.id}>{chapter.title}</option>)}
              </select>
            </label>
            {form.relationships.filter((item) => item.target_type === "chapter").map((relationship) => {
              const chapter = detail?.chapters.find((entry) => entry.id === relationship.target_id);
              return <div className="world-edit-reference-evidence" key={relationship.target_id}>
                <strong>{chapter?.title ?? "已删除章节"}</strong>
                <small>{relationship.relation}</small>
                {relationship.evidence && <p>{relationship.evidence}</p>}
              </div>;
            })}
            {form.kind === "世界规则" && <>
              <label>
                生效条件 · 每行一条
                <textarea rows={3} maxLength={4000} value={form.conditionsText} onChange={(event) => setForm({ ...form, conditionsText: event.target.value })} placeholder="例如：月潮开始后" />
              </label>
              <label>
                规则适用范围
                <textarea rows={2} maxLength={2000} value={form.applicability} onChange={(event) => setForm({ ...form, applicability: event.target.value })} />
              </label>
              <label>
                例外情况 · 每行一条
                <textarea rows={3} maxLength={4000} value={form.exceptionsText} onChange={(event) => setForm({ ...form, exceptionsText: event.target.value })} />
              </label>
              <label>
                关联规则
                <select className="world-multi-select" multiple size={3} value={form.relatedRuleIds} onChange={(event) => setForm({ ...form, relatedRuleIds: Array.from(event.target.selectedOptions, (option) => option.value) })}>
                  {rules.filter((rule) => rule.id !== (editing === "new" ? "" : editing?.id)).map((rule) => <option key={rule.id} value={rule.id}>{rule.name}</option>)}
                </select>
              </label>
              <GlassSelect label="首次出现章节" value={form.firstChapterId || null} placeholder="未指定" onValueChange={value => setForm({ ...form, firstChapterId: value || "" })} options={(detail?.chapters ?? []).map(chapter => ({ value: chapter.id, label: chapter.title }))} className="novel-glass-select tools-form-glass-select" />
            </>}
            <label>
              作者备注
              <textarea rows={3} maxLength={6000} value={form.notes} onChange={(event) => setForm({ ...form, notes: event.target.value })} placeholder="只供作者整理与后续核对" />
            </label>
            <p className="world-form-footnote">设定、关系和规则字段会随条目版本保存。保存时会检查所有关联对象属于当前作品。</p>
          </form>
        </AppDialog>
      )}
      {historyEntry && (
        <AppDialog title={`${historyEntry.name} · 版本历史`} description={`当前版本 v${historyEntry.revision}；恢复历史版本会新增一个版本。`} onClose={() => setHistoryEntry(null)}>
          <div className="world-history-list">
            {history.length ? history.map((version) => (
              <div key={version.id} className="world-history-row">
                <span><strong>v{version.revision} · {version.snapshot.name}</strong><small>{new Date(version.created_at).toLocaleString("zh-CN")} · {version.snapshot.status}</small></span>
                <button className="world-quiet-action" disabled={busy} onClick={() => void restoreVersion(version)}>恢复此版本</button>
              </div>
            )) : <div className="world-inline-empty"><Archive size={18} /><span>保存修改后，历史版本会显示在这里。</span></div>}
          </div>
        </AppDialog>
      )}
    </div>
  );
}
