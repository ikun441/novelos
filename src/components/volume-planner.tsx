"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from "react";
import { ArrowDown, ArrowUp, BookOpen, ChevronLeft, ChevronRight, ListPlus, RefreshCw, Save, Search, Trash2, Undo2 } from "lucide-react";
import { CreateButton } from "@/components/create-button";
import { GlassButton } from "@/components/liquid-glass/glass-button";
import {
  GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogDescription, GlassDialogFooter, GlassDialogTitle,
} from "@/components/liquid-glass/glass-dialog";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { GlassTabs } from "@/components/liquid-glass/glass-tabs";
import { api, formatNumber } from "@/lib/api";
import { editProposalText } from "@/lib/proposal-diff";
import {
  assignChapters, chapterOwners, chapterPageSize, filterChapters, matchesSavedPlan, mergeVolumeDraft, moveVolume,
  newVolume, pointCount, readVolumePlan, removeVolume, toggleChapters, volumeLimit, volumePath, volumePayload,
  volumeProblems, volumesChanged, type ChapterScope, type ChapterView, type VolumeDraft, type VolumePlan, type VolumeSnapshot,
} from "@/lib/volume-planner";
import "./volume-planner.css";

type Props = { novelId: string; onNotify: (message: string) => void; guard?: RefObject<(() => boolean) | null> };
type Session = { base: VolumePlan; volumes: VolumeDraft[]; focus: string | null };
type Busy = "loading" | "checking" | "saving" | "";
const pending = { loading: "正在加载卷结构…", checking: "正在核对目录版本…", saving: "正在保存卷结构…" };
const errorText = (error: unknown) => error instanceof Error && error.message || "请稍后重试。";
const nameOf = (volume: VolumeDraft) => volume.title.trim() || "未命名卷";
const volumePageSize = 24;

export function VolumePlanner(props: Props) {
  if (!props.novelId.trim()) return <p className="planning-footnote" role="status">请先关联书籍，再管理卷结构。</p>;
  return <BookPlanner key={props.novelId} {...props} />;
}

function BookPlanner({ novelId, onNotify, guard }: Props) {
  const path = volumePath(novelId);
  const [session, setSession] = useState<Session | null>(null);
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [busy, setBusy] = useState<Busy>("loading");
  const [latest, setLatest] = useState<VolumePlan | null>(null);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [deleting, setDeleting] = useState(false);
  const reading = useRef<AbortController | null>(null);
  const writing = useRef<AbortController | null>(null);
  const titleInput = useRef<HTMLInputElement>(null);
  const dirty = !!session && volumesChanged(session.base, session.volumes);
  const problems = useMemo(() => volumeProblems(session?.volumes ?? []), [session?.volumes]);
  const locked = !!busy || deleting;

  const load = useCallback(async (base?: VolumePlan, message = "") => {
    reading.current?.abort();
    const controller = new AbortController();
    reading.current = controller;
    setBusy(base ? "checking" : "loading");
    setError(message);
    setNote("");
    try {
      const result = await api<VolumeSnapshot>(path, { signal: controller.signal });
      if (controller.signal.aborted) return;
      const plan = readVolumePlan(result, novelId);
      if (!base) {
        setSession(previous => ({
          base: plan, volumes: plan.volumes,
          focus: plan.volumes.find(volume => volume.key === previous?.focus)?.key ?? plan.volumes[0]?.key ?? null,
        }));
        setSelected(new Set());
        setLatest(null);
      } else if (plan.revision > base.revision) {
        setLatest(plan);
        setError("");
      } else if (plan.revision === base.revision) {
        setNote(`目录版本仍为 r${base.revision}，已保留草稿。`);
      } else throw new Error("返回的目录版本早于当前版本。");
    } catch (error) {
      if (!controller.signal.aborted) setError(message + (base ? " 无法核对新版。" : "") + errorText(error));
    } finally {
      if (!controller.signal.aborted) setBusy("");
    }
  }, [novelId, path]);

  useEffect(() => {
    void load();
    return () => {
      reading.current?.abort();
      writing.current?.abort();
    };
  }, [load]);

  useEffect(() => {
    function leave() {
      if (writing.current || deleting) return false;
      return !dirty || window.confirm("离开卷结构管理？尚未保存的卷和章节归属调整将丢失。");
    }
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = true;
    }
    if (guard) guard.current = leave;
    if (dirty || busy === "saving") window.addEventListener("beforeunload", warn);
    return () => {
      if (guard?.current === leave) guard.current = null;
      window.removeEventListener("beforeunload", warn);
    };
  }, [guard, dirty, busy, deleting]);

  if (!session) return <div className="vp-workspace">
    {busy ? <p role="status">{pending[busy]}</p> : <div className="vp-bar vp-warning" role="alert">{error}
      <button type="button" className="vp-btn" onClick={() => void load()}>重新加载</button>
    </div>}
  </div>;

  const { base, volumes, focus } = session;
  const index = volumes.findIndex(volume => volume.key === focus);
  const active = volumes[index];
  const firstProblem = volumes.findIndex(volume => problems.has(volume.key));
  const overLimit = volumes.length > volumeLimit;
  const canSave = dirty && !locked && !latest && !overLimit && !problems.size;

  function update(next: VolumeDraft[], key: string | null, message = "") {
    setSession({ base, volumes: next, focus: key });
    setNote(message);
  }

  function restore(plan: VolumePlan, merged?: VolumeDraft[]) {
    if (!merged && dirty && !window.confirm("放弃全部本地调整，载入已保存的卷结构？")) return;
    const next = merged ?? plan.volumes;
    const changed = volumesChanged(plan, next);
    const current = next.find(volume => volume.key === focus) ?? (merged && !changed ? next[index] : next[0]);
    setSession({ base: plan, volumes: next, focus: current?.key ?? null });
    setSelected(new Set());
    setLatest(null);
    setNote(changed ? "已合并为本地草稿，请核对后保存。" : "已同步保存的目录。");
    setError("");
  }

  async function save() {
    if (!canSave || writing.current) return;
    const controller = new AbortController();
    writing.current = controller;
    setBusy("saving");
    setError("");
    setNote("");
    try {
      const result = await api<VolumeSnapshot>(path, {
        method: "PUT", signal: controller.signal, body: JSON.stringify(volumePayload(base, volumes)),
      });
      if (controller.signal.aborted) return;
      const saved = readVolumePlan(result, novelId);
      if (saved.revision <= base.revision || !matchesSavedPlan(saved, volumes)) throw new Error("保存回执与提交的目录不符。");
      setSession({ base: saved, volumes: saved.volumes, focus: saved.volumes[index]?.key ?? null });
      setSelected(new Set());
      setBusy("");
      onNotify("卷结构已保存，正文和章节顺序未改变。");
    } catch (error) {
      if (!controller.signal.aborted) void load(base, "保存未确认，草稿已保留。" + errorText(error));
    } finally {
      if (writing.current === controller) writing.current = null;
    }
  }

  function add() {
    if (volumes.length >= volumeLimit) return;
    const created = newVolume(volumes);
    update([...volumes, created], created.key);
    requestAnimationFrame(() => titleInput.current?.focus());
  }

  function remove() {
    if (!active) return;
    const next = removeVolume(volumes, active.key);
    setDeleting(false);
    setSelected(new Set());
    update(next, next[Math.min(index, next.length - 1)]?.key ?? null, `已从草稿移除卷，${active.chapter_ids.length} 章回到未分卷。`);
  }

  function assign(ids: Set<string>, target: string | null) {
    const next = assignChapters(volumes, base.chapters, ids, target);
    update(next, target ?? focus, target ? `已将所选 ${ids.size} 章归入目标卷。` : `所选 ${ids.size} 章已回到未分卷。`);
  }

  return <section className="vp-workspace" aria-label="卷结构管理" aria-busy={!!busy}>
    <div className="vp-bar">
      <div className="vp-tools">
        <CreateButton size="sm" disabled={locked || volumes.length >= volumeLimit} onClick={add}>新增卷</CreateButton>
        <small>{volumes.length} / {volumeLimit} 卷 · {formatNumber(base.chapters.length)} 章 · 目录 r{base.revision}</small>
      </div>
      <div className="vp-tools">
        <button className="vp-btn" type="button" disabled={locked} onClick={() => void load(dirty || latest ? base : undefined)}>
          <RefreshCw size={13} />{dirty || latest ? "核对版本" : "刷新"}</button>
        {dirty && !latest && <button className="vp-btn" type="button" disabled={locked} onClick={() => restore(base)}><Undo2 size={13} />还原</button>}
        <GlassButton size="sm" className="glass-primary" material="tinted" icon={<Save size={14} />} iconPosition="start" disabled={!canSave}
          onClick={() => void save()}>保存卷结构</GlassButton>
      </div>
    </div>
    <div className="vp-bar">
      <small role="status">{busy ? pending[busy] : <>{dirty && <strong>有未保存的调整　</strong>}{note || "仅调整卷序和章节归属，不改正文或章节顺序。"}</>}</small>
      {overLimit ? <span className="vp-error" role="alert">合并后超过 500 卷，请先移除多余的卷。</span> : firstProblem >= 0 &&
        <button type="button" className="vp-jump" disabled={locked} onClick={() => {
          update(volumes, volumes[firstProblem].key);
          requestAnimationFrame(() => titleInput.current?.focus());
        }}>{problems.size} 卷待检查 · 定位第 {firstProblem + 1} 卷</button>}
    </div>
    {error && <div className="vp-warning" role="alert">{error}</div>}
    {latest && <Conflict base={base} draft={volumes} latest={latest} disabled={locked} restore={restore} />}
    <div className="vp-layout" inert={deleting || busy === "saving" || busy === "loading"}>
      <VolumeList volumes={volumes} index={index} problems={problems} select={key => update(volumes, key)} />
      <div className="vp-card">
        {active && <VolumeEditor key={active.key} volume={active} index={index} count={volumes.length} titleInput={titleInput}
          problem={problems.get(active.key)} remove={() => setDeleting(true)}
          move={to => update(moveVolume(volumes, active.key, to), active.key)}
          change={patch => update(volumes.map(volume => volume === active ? { ...volume, ...patch } : volume), active.key)} />}
        <ChapterPicker key={JSON.stringify([base.revision, focus])} volumes={volumes} active={active} chapters={base.chapters}
          selected={selected} setSelected={setSelected} assign={assign} />
      </div>
    </div>
    {deleting && active && <GlassDialog alert open onOpenChange={open => { if (!open) setDeleting(false); }}>
      <GlassDialogContent className="vp-dialog">
        <GlassDialogTitle>删除这卷？</GlassDialogTitle>
        <GlassDialogDescription>《{nameOf(active)}》和卷摘要将从草稿移除。所含 {active.chapter_ids.length} 章将回到未分卷，不删除章节。保存卷结构后才生效。</GlassDialogDescription>
        <GlassDialogFooter><GlassDialogClose>取消</GlassDialogClose>
          <GlassDialogClose variant="destructive" onClick={remove}>确认删除卷</GlassDialogClose></GlassDialogFooter>
      </GlassDialogContent>
    </GlassDialog>}
  </section>;
}

function Pager({ name, page, pages, go }: { name: string; page: number; pages: number; go: (page: number) => void }) {
  if (pages < 2) return null;
  return <nav className="vp-bar vp-pager" aria-label={name + "分页"}>
    <button type="button" className="vp-btn" disabled={!page} onClick={() => go(page - 1)}><ChevronLeft size={13} />上一页</button>
    <small role="status">第 {page + 1} / {pages} 页</small>
    <button type="button" className="vp-btn" disabled={page >= pages - 1} onClick={() => go(page + 1)}>下一页<ChevronRight size={13} /></button>
  </nav>;
}

function VolumeList({ volumes, index, problems, select }: {
  volumes: VolumeDraft[]; index: number; problems: Map<string, string>; select: (key: string) => void;
}) {
  const page = Math.max(0, Math.floor(index / volumePageSize));
  const start = page * volumePageSize;
  const host = useRef<HTMLDivElement>(null);
  const options = useMemo(() => volumes.slice(start, start + volumePageSize).map((volume, offset) => {
    const name = nameOf(volume);
    const issue = problems.get(volume.key);
    const count = volume.chapter_ids.length;
    const order = start + offset + 1;
    return {
      value: volume.key, "aria-label": `第 ${order} 卷 · ${name} · ${count} 章${issue ? " · 待检查" : ""}`,
      label: <span className="vp-row">
        <span className="vp-order">{String(order).padStart(2, "0")}</span>
        <span className="vp-row-info"><strong className="vp-ellipsis" title={name}>{name}</strong>
          <small className={issue ? "vp-error vp-ellipsis" : "vp-ellipsis"}>{issue || volume.summary.trim() || "暂无摘要"}</small>
        </span><span className="vp-count">{count ? formatNumber(count) + " 章" : "空卷"}</span>
      </span>,
    };
  }), [volumes, start, problems]);
  useEffect(() => {
    const list = host.current?.querySelector<HTMLElement>(".vp-list");
    const row = list?.querySelector<HTMLElement>('[aria-checked="true"]');
    if (!list || !row) return;
    const diff = row.getBoundingClientRect().top - list.getBoundingClientRect().top;
    if (diff < 0) list.scrollTop += diff - 5;
    else if (diff + row.offsetHeight > list.clientHeight) list.scrollTop += diff + row.offsetHeight - list.clientHeight + 5;
  }, [index]);
  return <aside className="vp-directory" ref={host} aria-label="卷目录">
    <div className="vp-bar"><h4><BookOpen size={14} />卷目录</h4><small>共 {volumes.length} 卷</small></div>
    {volumes.length ? <GlassTabs<string> key={page} className="workbench-glass-tabs vp-list" highlightClassName="workbench-glass-highlight"
      size="sm" orientation="vertical" aria-label="卷列表" options={options} value={volumes[index]?.key ?? null} onValueChange={select} />
      : <p className="vp-empty" role="status">本书尚未分卷，点击「新增卷」开始整理。</p>}
    <Pager name="卷目录" page={page} pages={Math.ceil(volumes.length / volumePageSize)} go={next => select(volumes[next * volumePageSize].key)} />
  </aside>;
}

function VolumeEditor({ volume, index, count, titleInput, problem, change, move, remove }: {
  volume: VolumeDraft; index: number; count: number; titleInput: RefObject<HTMLInputElement | null>; problem?: string;
  change: (patch: Partial<Pick<VolumeDraft, "title" | "summary">>) => void; move: (to: number) => void; remove: () => void;
}) {
  const titleSize = pointCount(volume.title);
  const summarySize = pointCount(volume.summary);
  return <section className="vp-stack vp-editor" aria-label="本卷信息">
    <div className="vp-bar">
      <div className="vp-tools"><h3>第 {index + 1} 卷</h3><span className="vp-count">{volume.chapter_ids.length} 章</span>
        {!volume.id && <small>新卷</small>}</div>
      <div className="vp-tools">
        <label className="vp-tools">卷序<input aria-label="调整卷序" type="number" min={1} max={count} defaultValue={index + 1} key={index}
          onKeyDown={event => { if (event.key === "Enter") { event.preventDefault(); event.currentTarget.blur(); } }}
          onBlur={event => {
            const field = event.currentTarget;
            if (field.value && field.validity.valid) move(field.valueAsNumber - 1);
            else field.value = String(index + 1);
          }} /></label>
        <button className="vp-btn" type="button" aria-label="上移本卷" title="上移本卷" disabled={!index} onClick={() => move(index - 1)}><ArrowUp size={14} /></button>
        <button className="vp-btn" type="button" aria-label="下移本卷" title="下移本卷" disabled={index + 1 === count} onClick={() => move(index + 1)}><ArrowDown size={14} /></button>
        <button className="vp-btn vp-remove" type="button" onClick={remove}><Trash2 size={13} />删除卷</button>
      </div>
    </div>
    <label className="vp-field"><span className="vp-bar">卷名 · 必填<small>{titleSize} / 100</small></span>
      <input ref={titleInput} aria-label="卷名" required value={volume.title} placeholder="输入不重复的卷名" aria-invalid={!!problem && !problem.startsWith("摘要")}
        onChange={event => change({ title: event.target.value })} />
    </label>
    <label className="vp-field"><span className="vp-bar">卷摘要<small>{formatNumber(summarySize)} / 4,000</small></span>
      <textarea rows={3} aria-label="卷摘要" placeholder="可选，记录本卷的主线、转折或结局" value={volume.summary.replace(/\r\n?/g, "\n")}
        aria-invalid={summarySize > 4000 || volume.summary.includes("\0")} onChange={event => change({ summary: editProposalText(volume.summary, event.target.value) })} />
    </label>
    {problem && <small className="vp-error" role="alert">{problem}</small>}
  </section>;
}

const scopes = [
  { value: "current", label: "本卷" }, { value: "all", label: "全部" },
  { value: "unassigned", label: "未分卷" }, { value: "selected", label: "已选" },
] as const;

function ChapterPicker({ volumes, chapters, active, selected, setSelected, assign }: {
  selected: Set<string>; setSelected: (ids: Set<string>) => void;
  volumes: VolumeDraft[]; chapters: ChapterView[]; active?: VolumeDraft; assign: (ids: Set<string>, target: string | null) => void;
}) {
  const owners = useMemo(() => chapterOwners(volumes), [volumes]);
  const unassigned = chapters.length - owners.size;
  const [scope, setScope] = useState<ChapterScope>(active?.chapter_ids.length ? "current" : unassigned ? "unassigned" : "all");
  const [destination, setDestination] = useState(active?.key ?? null);
  const [query, setQuery] = useState("");
  const [requested, setRequested] = useState(0);
  const options = useMemo(() => volumes.map((volume, index) => ({
    value: volume.key, label: <span className="vp-ellipsis" title={nameOf(volume)}>{index + 1} · {nameOf(volume)}</span>,
  })), [volumes]);
  const names = useMemo(() => new Map(volumes.map(volume => [volume.key, nameOf(volume)])), [volumes]);
  const matches = useMemo(() => filterChapters(chapters, owners, scope, active?.key ?? null, selected, query),
    [chapters, owners, scope, active?.key, selected, query]);
  const pages = Math.ceil(matches.length / chapterPageSize);
  const page = Math.min(requested, Math.max(0, pages - 1));
  const visible = matches.slice(page * chapterPageSize, (page + 1) * chapterPageSize);
  const target = destination && names.has(destination) ? destination : active?.key ?? null;
  const checked = visible.filter(chapter => selected.has(chapter.id)).length;
  const hidden = selected.size - matches.filter(chapter => selected.has(chapter.id)).length;
  const toAssign = [...selected].some(id => owners.get(id) !== target);
  const toRelease = [...selected].some(id => owners.has(id));

  function show(next: ChapterScope) {
    setQuery("");
    setScope(next);
    setRequested(0);
  }

  function apply(target: string | null) {
    assign(selected, target);
    setSelected(new Set());
    show(target ? "current" : "unassigned");
  }

  return <section className="vp-stack" aria-label="章节归属">
    <div className="vp-bar"><h4>章节归属</h4>
      <small>已分卷 {formatNumber(owners.size)} 章 · 未分卷 {formatNumber(unassigned)} 章</small></div>
    {!chapters.length ? <p className="vp-empty" role="status">本书还没有章节，可以先保存空卷。</p> : <>
      <div className="vp-filter">
        <GlassTabs<ChapterScope> aria-label="章节范围" size="sm" className="workbench-glass-tabs vp-tabs" highlightClassName="workbench-glass-highlight"
          options={active ? scopes : scopes.slice(1)} value={scope} onValueChange={show} />
        <label className="vp-search"><Search size={14} /><input type="search" aria-label="搜索章节" value={query} placeholder="按章序或标题搜索"
          onChange={event => { setQuery(event.target.value); setRequested(0); }} /></label>
      </div>
      {active && <div className="vp-assign">
        <GlassSelect label={<span className="sr-only">分配到卷</span>} density="compact" className="novel-glass-select" options={options}
          value={target} onValueChange={value => { if (value) setDestination(value); }} />
        <GlassButton size="sm" icon={<ListPlus size={14} />} iconPosition="start" disabled={!target || !toAssign}
          onClick={() => apply(target)}>分配到卷</GlassButton>
        <button type="button" className="vp-btn" disabled={!toRelease} onClick={() => apply(null)}>移出卷</button>
      </div>}
      <div className="vp-bar vp-selection">
        <div className="vp-tools"><label className="vp-tools">
          <input type="checkbox" disabled={!active || !visible.length} checked={!!checked && checked === visible.length}
            ref={field => { if (field) field.indeterminate = !!checked && checked < visible.length; }}
            onChange={event => setSelected(toggleChapters(selected, visible, event.target.checked))} />全选本页</label>
          <small role="status">匹配 {formatNumber(matches.length)} 章 · 已选 {formatNumber(selected.size)} 章{hidden > 0 && `（含筛选外 ${hidden} 章）`}</small>
        </div>
        <div className="vp-tools">
          {active && pages > 1 && <button className="vp-jump" type="button" disabled={selected.size - hidden === matches.length}
            onClick={() => setSelected(toggleChapters(selected, matches, true))}>选择全部匹配</button>}
          {!!selected.size && <button type="button" className="vp-jump" onClick={() => setSelected(new Set())}>清空选择</button>}
        </div>
      </div>
      {selected.size > 0 && <small>操作将应用到所有已选章节。分配到新卷时会自动移出原卷。</small>}
      {visible.length ? <div className="vp-chapter-list" role="group" aria-label="章节列表" key={JSON.stringify([page, scope, query])}>
        {visible.map(chapter => {
          const owner = owners.get(chapter.id);
          const name = owner && names.get(owner);
          const title = chapter.title.trim() || "未命名章节";
          return <label className="vp-chapter" key={chapter.id} data-selected={selected.has(chapter.id)}>
            <input type="checkbox" disabled={!active} checked={selected.has(chapter.id)} aria-label={`第 ${chapter.ordinal} 章 · ${title}`}
              onChange={event => setSelected(toggleChapters(selected, [chapter], event.target.checked))} />
            <span className="vp-ordinal">第 {chapter.ordinal} 章</span>
            <span className="vp-title" title={title}>{title}</span>
            <small>{chapter.status}</small>
            <span className="vp-owner vp-ellipsis" data-empty={!owner} title={name ?? "未分卷"}>{name ?? "未分卷"}</span>
          </label>;
        })}
      </div> : <div className="vp-empty" role="status">
        {query.trim() ? "此范围内没有匹配的章节。" : scope === "selected" ? "尚未选择章节。" : scope === "current" ? "本卷还没有章节。" : "所有章节均已分卷。"}
        {scope !== "all" && <button type="button" className="vp-btn" onClick={() => show("all")}>查看全部章节</button>}
      </div>}
      <Pager name="章节" page={page} pages={pages} go={setRequested} />
    </>}
  </section>;
}

function Conflict({ base, draft, latest, disabled, restore }: {
  base: VolumePlan; draft: VolumeDraft[]; latest: VolumePlan; disabled: boolean;
  restore: (plan: VolumePlan, merged?: VolumeDraft[]) => void;
}) {
  const merged = useMemo(() => mergeVolumeDraft(base, draft, latest), [base, draft, latest]);
  const [preview, setPreview] = useState(false);
  const matches = matchesSavedPlan(latest, draft);
  return <section className="vp-stack vp-warning" aria-label="目录版本核对">
    <strong role="alert">目录版本已变更（r{base.revision} → r{latest.revision}）。本地草稿已保留。</strong>
    <span>新版共 {latest.volumes.length} 卷、{formatNumber(latest.chapters.length)} 章。{matches ? "新版已包含当前草稿，无需重复提交。" :
      "合并保留本地调整，未改的字段和归属采用新版。已删除的章节不恢复，本地编辑过但新版已删除的卷作为新卷保留。合并后仍需手动保存。"}</span>
    {!matches && <details onToggle={event => setPreview(event.currentTarget.open)}>
      <summary>核对新版与合并预览</summary>
      {preview && <div className="vp-preview">
        <Outline title="服务器新版" volumes={latest.volumes} chapters={latest.chapters} />
        <Outline title="合并后草稿" volumes={merged} chapters={latest.chapters} />
      </div>}
    </details>}
    <div className="vp-tools">
      <button className="vp-btn" type="button" disabled={disabled} onClick={() => restore(latest, merged)}>{matches ? "确认同步新版" : "保留调整，合并新版"}</button>
      {!matches && <button className="vp-btn" type="button" disabled={disabled} onClick={() => restore(latest)}>放弃草稿，载入新版</button>}
    </div>
  </section>;
}

function Outline({ title, volumes, chapters }: { title: string; volumes: VolumeDraft[]; chapters: ChapterView[] }) {
  const labels = useMemo(() => new Map(chapters.map(chapter => [chapter.id, `第 ${chapter.ordinal} 章 · ${chapter.title}`])), [chapters]);
  return <div className="vp-outline" role="region" tabIndex={0} aria-label={title}>
    <strong>{title} · {volumes.length} 卷</strong>
    {volumes.map((volume, index) => <details key={volume.key}>
      <summary>{index + 1} · {nameOf(volume)}（{volume.chapter_ids.length} 章）</summary>
      <p>{volume.summary || "暂无摘要"}</p><p>{volume.chapter_ids.map(id => labels.get(id)).join("\n")}</p>
    </details>)}
  </div>;
}
