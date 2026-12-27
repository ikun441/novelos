"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { BookOpen, ChartColumn, ChevronDown, ChevronLeft, ChevronRight, CircleAlert, Download, GitBranch, Info, RefreshCw, Search, Users } from "lucide-react";
import { GlassButton } from "@/components/liquid-glass/glass-button";
import { GlassTabs } from "@/components/liquid-glass/glass-tabs";
import { api, formatNumber, utcOffset } from "@/lib/api";
import {
  chapterEvidence, chapterViews, checkInsights, insightQuery, insightRanges, narrativeStats, offsetLabel, percentage, rate, serializeInsights, snapshotTime, writingTrend,
  type InsightChapter, type InsightChapterView, type InsightDays, type InsightSection, type Insights,
} from "@/lib/insights";
import "./insights-workspace.css";

type Props = { novelId: string; onNotify: (message: string) => void };
type Snapshot = { days: InsightDays; data: Insights | null; error: string };
type ChapterIndex = ReadonlyMap<string, InsightChapterView>;
const sections = [
  { value: "writing", label: "创作统计", icon: <ChartColumn size={14} /> },
  { value: "characters", label: "人物分析", icon: <Users size={14} /> },
  { value: "plot", label: "剧情分析", icon: <GitBranch size={14} /> },
  { value: "narrative", label: "叙事分析", icon: <BookOpen size={14} /> },
] as const;
const ranges = insightRanges.map(days => ({ value: String(days), label: `近 ${days} 天` }));
const pageSize = 12;

export function InsightsWorkspace(props: Props) {
  if (!props.novelId.trim()) return <p role="status" className="planning-footnote">请先关联书籍，再查看创作数据。</p>;
  return <BookInsights key={props.novelId} {...props} />;
}

function BookInsights({ novelId, onNotify }: Props) {
  const [section, setSection] = useState<InsightSection>("writing");
  const [{ days, data, error }, setSnapshot] = useState<Snapshot>({ days: 30, data: null, error: "" });
  const request = useRef<AbortController | null>(null);
  const loading = !data && !error;
  const load = useCallback(async (range: InsightDays, notify?: Props["onNotify"]) => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setSnapshot({ days: range, data: null, error: "" });
    try {
      const query = insightQuery(novelId, range, utcOffset());
      const result = await api<Insights>(query.path, { signal: controller.signal });
      if (controller.signal.aborted) return;
      checkInsights(result, query);
      setSnapshot({ days: range, data: result, error: "" });
    } catch (reason) {
      if (controller.signal.aborted) return;
      setSnapshot({ days: range, data: null, error: reason instanceof Error && reason.message || "暂时无法读取创作数据。" });
      return;
    }
    notify?.("创作数据已刷新。");
  }, [novelId]);

  useEffect(() => {
    void load(30);
    return () => request.current?.abort();
  }, [load]);

  function download() {
    if (!data) return;
    try {
      const blob = new Blob([serializeInsights(data)], { type: "application/json;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      try {
        const link = document.createElement("a");
        link.href = url;
        link.download = `创作数据-${data.writing.daily[data.days - 1].day}-近${data.days}天.json`;
        link.click();
      } finally {
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
      onNotify("已请求下载当前创作数据快照，不含章节正文。");
    } catch {
      onNotify("未能导出快照，请稍后重试。");
    }
  }

  const chapters = useMemo(() => chapterViews(data?.chapters ?? []), [data]);
  const index = useMemo(() => new Map(chapters.map(chapter => [chapter.id, chapter])), [chapters]);
  return <section className="ia-workspace" aria-label="创作数据">
    <div className="ia-bar">
      <GlassTabs<InsightSection> aria-label="创作数据分区" className="workbench-glass-tabs ia-tabs ia-sections" size="sm"
        highlightClassName="workbench-glass-highlight" options={sections} value={section} onValueChange={setSection} />
      <div className="ia-tools">
        {section === "writing" && <GlassTabs aria-label="新增字数统计范围" className="workbench-glass-tabs ia-tabs" size="sm"
          highlightClassName="workbench-glass-highlight" options={ranges} value={String(days)}
          onValueChange={value => {
            const range = insightRanges.find(number => String(number) === value);
            if (range && range !== days) void load(range);
          }} />}
        <button type="button" className="ia-action" disabled={!data} onClick={download}>
          <Download size={13} aria-hidden="true" />导出快照
        </button>
        <GlassButton size="sm" className="ia-refresh" icon={<RefreshCw size={13} />} iconPosition="start"
          disabled={loading} onClick={() => void load(days, onNotify)}>{error ? "重试" : "刷新"}</GlassButton>
      </div>
    </div>
    {loading && <p className="ia-empty" role="status">正在读取创作数据…</p>}
    {error && <p className="ia-note ia-warning" role="alert"><CircleAlert size={15} />{error}</p>}
    {data && <>
      <div className="ia-bar ia-context" role="status">
        <span>{section === "writing" ? "时间范围仅用于新增字数和创作频率。" : "当前全书快照，不受写作统计范围影响。"}</span>
        <span>截至 <time dateTime={data.as_of}>{snapshotTime(data.as_of, data.utc_offset)}</time> · 本次固定偏移 {offsetLabel(data.utc_offset)}</span>
      </div>
      {section === "writing" && <Writing data={data} />}
      {section === "characters" && <Characters data={data} index={index} />}
      {section === "plot" && <Plot data={data} index={index} />}
      {section === "narrative" && <Narrative chapters={chapters} method={data.methods.narrative} />}
    </>}
  </section>;
}

function Method({ text, children }: { text: string; children: ReactNode }) {
  return <div className="ia-method">
    <p className="ia-note"><Info size={14} /><span>{children}</span></p>
    <p><strong>统计口径</strong>　{text.trim() ? text : "未提供补充口径。"}</p>
  </div>;
}

function Metrics({ items }: { items: [string, ReactNode, ReactNode?][] }) {
  return <dl className="ia-metrics">{items.map(([label, value, detail]) => <div key={label}>
    <dt>{label}</dt><dd>{value}</dd>{detail != null && <dd className="ia-muted">{detail}</dd>}
  </div>)}</dl>;
}

function Meter({ value, total }: { value: number; total: number }) {
  if (!total) return null;
  return <span className="ia-meter" aria-hidden="true"><span style={{ width: Math.min(100, value / total * 100) + "%" }} /></span>;
}

function Writing({ data }: { data: Insights }) {
  const { writing, days, utc_offset: offset } = data;
  const { total_words: words, target_words: target, daily, completed_chapters: complete, chapter_count: count } = writing;
  const { delta, change, average, peak } = writingTrend(writing);
  const [cursor, setCursor] = useState(daily.length - 1);
  const selected = daily[cursor];
  const movement = delta > 0 ? "增加" : "减少";
  return <>
    <div className="ia-writing">
      <section className="ia-box ia-trend">
        <div className="ia-bar"><h3>每日新增</h3><span className="ia-muted">{daily[0].day} 至 {daily[days - 1].day}</span></div>
        <div className="ia-tools ia-sum"><strong>{formatNumber(writing.added_words)} <small>字</small></strong>
          <span>前 {days} 天 {formatNumber(writing.previous_words)} 字 · {delta ? movement + " " + formatNumber(Math.abs(delta)) + " 字" : "持平"}
            {delta !== 0 && change && `（${change}）`}</span>
        </div>
        <figure className="ia-figure">
          <figcaption className="ia-bar"><span>选择日期或用方向键查看</span>
            <strong><time dateTime={selected.day}>{selected.day}</time> · {formatNumber(selected.words)} 字</strong>
          </figcaption>
          <div className="ia-chart">
            <div className="ia-scale" aria-hidden="true"><span>{formatNumber(peak)}</span>{peak > 1 && <span>{formatNumber(peak / 2)}</span>}{peak > 0 && <span>0</span>}</div>
            <div className="ia-plot">
              <div className="ia-columns" aria-hidden="true">
                {daily.map((entry, index) => <div key={entry.day} data-selected={index === cursor || undefined}>
                  {entry.words > 0 && <span style={{ height: `${entry.words / peak * 100}%` }} />}
                </div>)}
              </div>
              {!peak && <span className="ia-zero">本期没有可计入的新增字数</span>}
              <input type="range" min={0} max={days - 1} step={1} value={cursor} aria-label="查看每日新增字数"
                aria-valuetext={`${selected.day}，新增 ${selected.words} 字`} onChange={event => setCursor(event.currentTarget.valueAsNumber)}
                onPointerMove={event => {
                  if (event.pointerType !== "mouse" || event.buttons) return;
                  const bounds = event.currentTarget.getBoundingClientRect();
                  setCursor(Math.min(days - 1, Math.max(0, Math.floor((event.clientX - bounds.left) / bounds.width * days))));
                }} />
            </div>
            <div className="ia-axis" aria-hidden="true">
              {[0, Math.floor(days / 2), days - 1].map(index => <span key={index}>{daily[index].day.slice(5)}</span>)}
            </div>
          </div>
        </figure>
        <Metrics items={[
          ["创作频率", `${writing.active_days} / ${days} 天`], ["日均新增", average + " 字"], ["单日最高", formatNumber(peak) + " 字"],
        ]} />
        <details className="ia-daily"><summary>每日明细 · {days} 天</summary>
          <dl tabIndex={0} aria-label="每日新增字数明细">{daily.map(entry => <div key={entry.day}>
            <dt><time dateTime={entry.day}>{entry.day}</time></dt><dd>{formatNumber(entry.words)} 字</dd>
          </div>)}</dl>
        </details>
      </section>
      <section className="ia-box ia-progress">
        <h3>全书进度</h3>
        <div><span className="ia-muted">总字数</span><strong className="ia-total">{formatNumber(words)} <small>字</small></strong></div>
        <div><div className="ia-bar"><span>目标完成率</span><strong>{target ? percentage(words, target) : "未设置目标"}</strong></div>
          <Meter value={words} total={target} />
          {!!target && <small>目标 {formatNumber(target)} 字</small>}
        </div>
        <div><div className="ia-bar"><span>完成章节</span><strong>{formatNumber(complete)} / {formatNumber(count)} 章</strong></div>
          <Meter value={complete} total={count} />
          <small>{count ? "完成率 " + percentage(complete, count) : "暂无章节"}</small>
        </div>
        <div><span className="ia-muted">作品更新时间</span><time dateTime={writing.updated_at}>{snapshotTime(writing.updated_at, offset)}</time></div>
      </section>
    </div>
    {writing.history_gaps > 0 && <p className="ia-note ia-warning" role="status"><CircleAlert size={15} />
      发现 {formatNumber(writing.history_gaps)} 处修订历史缺口，无法比较的部分未计入，新增统计可能偏低。
    </p>}
    <Method text={data.methods.writing}>日均按所选自然日计算。统计日期按本次请求的固定 UTC 偏移划分，包含今天。</Method>
  </>;
}

function searchText(value: string) {
  return value.trim().toLowerCase().replace(/第\s*(\d+)\s*章/g, "第$1章");
}

function Browse<Entry extends { id: string }>({ title, items, search, empty, children }: {
  title: string;
  items: Entry[];
  search: (entry: Entry) => string;
  empty: string;
  children: (entry: Entry) => ReactNode;
}) {
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const term = searchText(query);
  const filtered = term ? items.filter(entry => searchText(search(entry)).includes(term)) : items;
  const pages = Math.ceil(filtered.length / pageSize);
  return <section className="ia-box ia-list" aria-label={title}>
    <div className="ia-bar">
      <h3>{title} <small aria-live="polite">{term ? `${filtered.length} / ` : ""}{items.length}</small></h3>
      {items.length > 0 && <label className="ia-search">
        <Search size={13} aria-hidden="true" />
        <input type="search" placeholder={"筛选" + title} aria-label={"筛选" + title} value={query}
          onChange={event => { setQuery(event.target.value); setPage(0); }} />
      </label>}
    </div>
    {filtered.length ? <ul className="ia-rows">
      {filtered.slice(page * pageSize, (page + 1) * pageSize).map(entry => <li key={entry.id}>{children(entry)}</li>)}
    </ul> : <p className="ia-empty">{term ? "没有匹配的记录。" : empty}</p>}
    {pages > 1 && <div className="ia-tools ia-pager">
      <button type="button" className="ia-action" disabled={!page} aria-label={title + "上一页"} onClick={() => setPage(page - 1)}><ChevronLeft size={14} />上一页</button>
      <span role="status">第 {page + 1} / {pages} 页</span>
      <button type="button" className="ia-action" disabled={page + 1 === pages} aria-label={title + "下一页"} onClick={() => setPage(page + 1)}>下一页<ChevronRight size={14} /></button>
    </div>}
  </section>;
}

function Expand({ summary, children }: { summary: ReactNode; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return <details className="ia-expand" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary><span className="ia-row">{summary}</span><ChevronDown size={15} aria-hidden="true" /></summary>
    {open && <div className="ia-details">{children}</div>}
  </details>;
}

function References({ chapters, missing = [] }: { chapters: InsightChapterView[]; missing?: string[] }) {
  return <div className="ia-references">
    <strong>章节依据 · {chapters.length} 章</strong>
    {!!chapters.length && <ul tabIndex={chapters.length > 4 ? 0 : undefined} aria-label="关联章节与修订版本">
      {chapters.map(chapter => <li key={chapter.id}>
        <span>{chapter.label}</span>
        <span>r{chapter.revision} · {chapter.status || "未标注"} · {formatNumber(chapter.words)} 字</span>
      </li>)}
    </ul>}
    {!chapters.length && !missing.length && <span>未关联章节</span>}
    {missing.length > 0 && <span>当前快照中未找到章节：{missing.join("、")}</span>}
  </div>;
}

function Characters({ data, index }: { data: Insights; index: ChapterIndex }) {
  const { characters, writing } = data;
  return <>
    <Method text={data.methods.characters}>篇幅覆盖率以全书 {formatNumber(writing.total_words)} 字为分母。展开人物查看档案弧光和实际出场章节。</Method>
    <Browse title="人物出场" items={characters} search={person => [person.name, ...person.chapter_ids.map(id => index.get(id)?.label)].join(" ")} empty="暂无人物档案。">
      {person => {
        const { found, missing } = chapterEvidence(person.chapter_ids, index);
        return <Expand summary={<>
          <span className="ia-name"><strong>{person.name || "未命名人物"}</strong><small>档案 r{person.revision}</small></span>
          <span>实际 {formatNumber(person.appearances)} 次<small>计划 {formatNumber(person.planned)} 次</small></span>
          <span>篇幅覆盖 {percentage(person.covered_words, writing.total_words)}<Meter value={person.covered_words} total={writing.total_words} />
            <small>{found.length} 章 · {formatNumber(person.covered_words)} 字</small></span>
          <span>关系 {formatNumber(person.relationships)} 条<small>关系修订 {formatNumber(person.relationship_changes)} 次 · 状态修订 {formatNumber(person.state_changes)} 次</small></span>
        </>}>
          <div><strong>人物弧光 · 档案原文</strong>
            <p className="ia-arc" tabIndex={person.arc.length > 180 ? 0 : undefined}>{person.arc.trim() ? person.arc : "未填写"}</p>
          </div>
          <References chapters={found} missing={missing} />
        </Expand>;
      }}
    </Browse>
  </>;
}

function Plot({ data, index }: { data: Insights; index: ChapterIndex }) {
  const { plot } = data;
  const marks = plot.foreshadowing;
  const turns = plot.turns.map(turn => ({ ...turn, ...chapterEvidence(turn.chapter_ids, index) }))
    .sort((left, right) => (left.found[0]?.ordinal ?? Infinity) - (right.found[0]?.ordinal ?? Infinity));
  return <>
    <section className="ia-box">
      <Metrics items={[
        ["节点完成率", percentage(plot.completed_nodes, plot.node_count), `已完成 ${formatNumber(plot.completed_nodes)} / ${formatNumber(plot.node_count)} 个节点`],
        ["分支点", formatNumber(plot.branch_points), `分支边 ${formatNumber(plot.branch_edges)} 条`],
        ["转折节点", formatNumber(turns.length), `已关联章节 ${turns.filter(turn => turn.found.length).length} 个节点`],
        ["停滞剧情线", `${plot.lines.filter(line => line.stalled).length} / ${plot.lines.length}`, "按剧情线与节点的最近变更计算"],
      ]} />
    </section>
    <Method text={data.methods.plot}>各条线分别计算进度。展开转折节点查看关联章节，未关联的转折单独列在末尾。</Method>
    <Browse title="剧情线" items={plot.lines} search={line => [line.name, line.kind, line.stalled ? "停滞" : ""].join(" ")} empty="暂无剧情线。">
      {line => <div className="ia-row ia-line">
        <span className="ia-name"><strong>{line.name || "未命名剧情线"}</strong><small>{line.kind || "未标注"}</small></span>
        <span>节点 {line.completed} / {line.node_count} · {percentage(line.completed, line.node_count)}<Meter value={line.completed} total={line.node_count} /></span>
        <span>最近变更<small>{snapshotTime(line.last_activity, data.utc_offset)}</small></span>
        <span>{line.stalled && <strong className="ia-flag">停滞</strong>}<small>{line.idle_days === null ? "暂无活动时间" : `${line.idle_days} 天未更新`}</small></span>
      </div>}
    </Browse>
    <section className="ia-box">
      <h3>伏笔回收</h3>
      <Metrics items={[
        ["未回收", formatNumber(marks.open)], ["部分回收", formatNumber(marks.partial)], ["已回收", formatNumber(marks.resolved)],
        ["已放弃", formatNumber(marks.abandoned)], ["其中逾期", formatNumber(marks.overdue)],
      ]} />
      <p className="ia-muted">逾期指未回收或部分回收的伏笔，计划回收章节已早于最后完成的章节，不重复计入总数。</p>
    </section>
    <Browse title="关键转折" items={turns} search={turn => [turn.title, ...turn.found.map(chapter => chapter.label)].join(" ")} empty="暂无转折节点。">
      {turn => <Expand summary={<>
        <strong>{turn.title || "未命名转折"}</strong>
        <span className="ia-muted">{turn.found.length ? `第 ${turn.found.slice(0, 5).map(chapter => chapter.ordinal).join("、")} 章` +
          (turn.found.length > 5 ? `等 ${turn.found.length} 章` : "") : turn.missing.length ? "章节不在快照中" : "未关联章节"}</span>
      </>}>
        <References chapters={turn.found} missing={turn.missing} />
      </Expand>}
    </Browse>
  </>;
}

function TextMetrics({ values }: { values: Pick<InsightChapter, "words" | "paragraphs" | "dialogue_words" | "conflict_nodes" | "scene_breaks"> }) {
  const { words, paragraphs, dialogue_words: dialogue, conflict_nodes: conflicts, scene_breaks: breaks } = values;
  return <Metrics items={[
    ["平均段长（字）", rate(words, paragraphs), `${formatNumber(words)} 字 · ${formatNumber(paragraphs)} 段`],
    ["对话 / 其余文字", `${percentage(dialogue, words)} / ${percentage(words - dialogue, words)}`, `约 ${formatNumber(dialogue)} / ${formatNumber(words - dialogue)} 字`],
    ["冲突节点 / 千字", rate(conflicts, words, 1000), `关联 ${formatNumber(conflicts)} 次`],
    ["场景切换 / 千字", rate(breaks, words, 1000), `分隔符 ${formatNumber(breaks)} 处`],
  ]} />;
}

function Narrative({ chapters, method }: { chapters: InsightChapterView[]; method: string }) {
  const { totals, viewpoints, unmarked } = narrativeStats(chapters);
  const groups = viewpoints.map(group => ({ ...group, id: "name:" + group.name }));
  if (unmarked.length) groups.push({ name: "未标注", id: "unmarked", chapters: unmarked });
  return <>
    {chapters.length > 0 && <section className="ia-box">
      <h3>全书叙事 <small>{chapters.length} 章</small></h3>
      <TextMetrics values={totals} />
    </section>}
    <Method text={method}>全书密度按逐章合计值除以总字数再乘 1,000。非对话字数仅作叙述量参考，字数为零时不计算占比和密度。</Method>
    {!chapters.length ? <p className="ia-empty">暂无章节，无法统计叙事数据。</p> : <>
      <Browse title="视角分布" items={groups} search={group => [group.name, ...group.chapters.map(chapter => chapter.label)].join(" ")} empty="暂无视角标记。">
        {group => <Expand summary={<>
          <strong>{group.name}</strong>
          <span>{group.chapters.length} 章 · {percentage(group.chapters.length, chapters.length)}<Meter value={group.chapters.length} total={chapters.length} /></span>
        </>}><References chapters={group.chapters} /></Expand>}
      </Browse>
      <p className="ia-muted">按标注名称统计关联章节占比。同章同名只计一次，多视角章节可分别计入，合计可能超过 100%。</p>
      <Browse title="章节节奏" items={chapters} search={chapter => [chapter.label, chapter.status, ...chapter.viewpoints].join(" ")} empty="暂无章节。">
        {chapter => <Expand summary={<>
          <span className="ia-name"><strong>{chapter.label}</strong><small>r{chapter.revision} · {chapter.status || "未标注"}</small></span>
          <span>{formatNumber(chapter.words)} 字<small>{formatNumber(chapter.paragraphs)} 段 · 对话 {percentage(chapter.dialogue_words, chapter.words)}</small></span>
          <span>冲突 {formatNumber(chapter.conflict_nodes)} 个<small>场景切换 {formatNumber(chapter.scene_breaks)} 次</small></span>
          <span>视角<small>{chapter.viewpoints.filter(name => name.trim()).join("、") || "未标注"}</small></span>
        </>}><TextMetrics values={chapter} /></Expand>}
      </Browse>
    </>}
  </>;
}
