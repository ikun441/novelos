"use client";

import { useMemo } from "react";
import type { Chapter, ForeshadowingRecord } from "@/lib/api";

const statusLabel = { open: "未回收", partial: "部分回收", resolved: "已回收", abandoned: "已放弃" } as const;

type ForeshadowingVisualizationProps = {
  items: ForeshadowingRecord[];
  selectedId: string;
  onSelect: (id: string) => void;
};

export function ForeshadowingNetwork({ items, selectedId, onSelect }: ForeshadowingVisualizationProps) {
  const layout = useMemo(() => {
    const columns = Math.min(4, Math.max(1, Math.ceil(Math.sqrt(items.length * 1.25))));
    const rows = Math.ceil(items.length / columns);
    const rowHeight = 132;
    const height = Math.max(250, rows * rowHeight + 24);
    const points = items.map((item, index) => ({
      item,
      x: ((index % columns) + 0.5) * 1000 / columns,
      y: Math.floor(index / columns) * rowHeight + rowHeight / 2 + 8,
    }));
    const edges: Array<{ from: number; to: number; labels: string[] }> = [];
    for (let from = 0; from < items.length; from += 1) {
      const sourceTargets = new Set(items[from].links.map((link) => `${link.target_type}:${link.target_id}`));
      for (let to = from + 1; to < items.length; to += 1) {
        const shared = items[to].links.filter((link) => sourceTargets.has(`${link.target_type}:${link.target_id}`));
        if (shared.length) edges.push({ from, to, labels: shared.map((link) => link.target_name) });
      }
    }
    return { columns, height, points, edges };
  }, [items]);

  if (!items.length) return <div className="foreshadow-visual-empty">没有符合当前筛选条件的伏笔。</div>;

  return <div className="foreshadow-visualization">
    <div className="foreshadow-visual-heading"><span><strong>伏笔关系网络</strong><small>连线表示两条伏笔共同关联同一人物、事件、时间线或剧情目标。</small></span><em>{layout.edges.length} 条关联</em></div>
    <div className="foreshadow-network-canvas" style={{ height: layout.height }} role="group" aria-label="伏笔关系网络">
      <svg className="foreshadow-network-edges" viewBox={`0 0 1000 ${layout.height}`} preserveAspectRatio="none" aria-hidden="true">
        {layout.edges.map((edge) => {
          const source = layout.points[edge.from];
          const target = layout.points[edge.to];
          return <line key={`${source.item.id}-${target.item.id}`} x1={source.x} y1={source.y} x2={target.x} y2={target.y}><title>{edge.labels.join("、")}</title></line>;
        })}
      </svg>
      {layout.points.map(({ item, x, y }) => <button
        key={item.id}
        type="button"
        className={`foreshadow-network-node status-${item.status} ${selectedId === item.id ? "is-selected" : ""}`}
        style={{ left: `${x / 10}%`, top: y, width: `calc(${100 / layout.columns}% - 14px)` }}
        aria-pressed={selectedId === item.id}
        aria-label={`${item.title}，${statusLabel[item.status]}，${item.links.length} 个关联目标`}
        onClick={() => onSelect(item.id)}
      >
        <span className="foreshadow-network-node-status">{item.is_overdue ? "超期" : statusLabel[item.status]}</span>
        <strong>{item.title}</strong>
        <small>{item.setup_chapter_title || "未标注埋设章节"}{item.planned_resolution_chapter_title ? ` → ${item.planned_resolution_chapter_title}` : ""}</small>
        {item.links.length > 0 && <em>{item.links.length} 个关联目标</em>}
      </button>)}
    </div>
    {layout.edges.length === 0 && <p className="foreshadow-visual-note">当前没有共享关联。给多条伏笔关联同一人物、事件、时间线或剧情目标后，这里会显示它们之间的联系。</p>}
  </div>;
}

export function ForeshadowingTimeline({ items, chapters, selectedId, onSelect }: ForeshadowingVisualizationProps & { chapters: Chapter[] }) {
  const chapterIndex = useMemo(() => new Map(chapters.map((chapter, index) => [chapter.id, index])), [chapters]);
  const tickIndexes = useMemo(() => {
    if (chapters.length <= 1) return chapters.map((_, index) => index);
    const step = Math.max(1, Math.ceil((chapters.length - 1) / 5));
    const indexes = new Set([0, chapters.length - 1]);
    for (let index = 0; index < chapters.length; index += step) indexes.add(index);
    return [...indexes].sort((left, right) => left - right);
  }, [chapters]);

  const percentage = (id: string | null) => {
    if (!id || !chapterIndex.has(id) || chapters.length === 0) return null;
    if (chapters.length === 1) return 50;
    return (chapterIndex.get(id)! / (chapters.length - 1)) * 100;
  };

  if (!items.length) return <div className="foreshadow-visual-empty">没有符合当前筛选条件的伏笔。</div>;

  return <div className="foreshadow-visualization foreshadow-timeline-visualization">
    <div className="foreshadow-visual-heading"><span><strong>埋设与回收时间线</strong><small>章节按当前目录顺序排列；悬停标记可查看对应章节。</small></span><em>{chapters.length} 章</em></div>
    {chapters.length > 0 ? <div className="foreshadow-timeline-axis" aria-hidden="true"><span /><div className="foreshadow-timeline-axis-track">{tickIndexes.map((index) => <span key={chapters[index].id} style={{ left: `${percentage(chapters[index].id)}%` }}>{chapterIndexLabel(chapters[index], index)}</span>)}</div><span /></div> : <p className="foreshadow-visual-note">作品尚无章节，时间线将显示已记录的伏笔状态。</p>}
    <div className="foreshadow-timeline-list">{items.map((item) => {
      const setup = percentage(item.setup_chapter_id);
      const planned = percentage(item.planned_resolution_chapter_id);
      const actual = percentage(item.actual_resolution_chapter_id);
      const origin = setup ?? planned ?? actual;
      const destination = actual ?? planned ?? setup;
      const rangeStart = origin === null || destination === null ? null : Math.min(origin, destination);
      const rangeWidth = rangeStart === null ? 0 : Math.max(Math.abs(destination! - origin!), 1.2);
      const details = [
        item.setup_chapter_title && `埋设：${item.setup_chapter_title}${item.setup_paragraph ? ` · 第 ${item.setup_paragraph} 段` : ""}`,
        item.planned_resolution_chapter_title && `计划回收：${item.planned_resolution_chapter_title}`,
        item.actual_resolution_chapter_title && `实际回收：${item.actual_resolution_chapter_title}`,
      ].filter(Boolean).join("；") || "尚未关联章节";
      return <button key={item.id} type="button" className={`foreshadow-timeline-row status-${item.status} ${selectedId === item.id ? "is-selected" : ""}`} aria-pressed={selectedId === item.id} aria-label={`${item.title}。${details}`} onClick={() => onSelect(item.id)}>
        <span className="foreshadow-timeline-label"><strong>{item.title}</strong><small>{details}</small></span>
        <span className="foreshadow-timeline-track">
          {rangeStart !== null && <span className="foreshadow-timeline-range" style={{ left: `${rangeStart}%`, width: `${rangeWidth}%` }} />}
          {setup !== null && <span className="foreshadow-timeline-marker marker-setup" style={{ left: `${setup}%` }} title={`埋设：${item.setup_chapter_title || "章节"}`} />}
          {planned !== null && <span className="foreshadow-timeline-marker marker-planned" style={{ left: `${planned}%` }} title={`计划回收：${item.planned_resolution_chapter_title || "章节"}`} />}
          {actual !== null && <span className="foreshadow-timeline-marker marker-actual" style={{ left: `${actual}%` }} title={`实际回收：${item.actual_resolution_chapter_title || "章节"}`} />}
        </span>
        <span className={`foreshadow-timeline-status ${item.is_overdue ? "is-overdue" : ""}`}>{item.is_overdue ? "超期" : statusLabel[item.status]}</span>
      </button>;
    })}</div>
    <div className="foreshadow-timeline-legend"><span><i className="marker-setup" />埋设</span><span><i className="marker-planned" />计划回收</span><span><i className="marker-actual" />实际回收</span></div>
  </div>;
}

function chapterIndexLabel(chapter: Chapter, index: number) {
  const title = chapter.title.length > 12 ? `${chapter.title.slice(0, 12)}…` : chapter.title;
  return `第 ${index + 1} 章 · ${title}`;
}
