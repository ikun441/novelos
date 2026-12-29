"use client";

import { useId, useState } from "react";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import {
  cleanStorySelection, emptyStorySelection, initialStoryRange, parseStoryRange, storyLineLimit,
  storyRangeProblem, storySelectionProblem, toggleStoryLine,
  type StoryAxis, type StoryOptions, type StoryRange, type StoryRangeDraft, type StoryRecipients, type StorySelection,
} from "@/lib/story-context";
import "./story-context.css";

type Props = {
  options: StoryOptions | undefined;
  value: StorySelection;
  onChange: (value: StorySelection) => void;
  disabled?: boolean;
  recipients: StoryRecipients;
};

const axes: StoryAxis[] = ["world", "narrative"];
const axisNames = { world: "世界时间", narrative: "叙事顺序" };

function rangeLabel(range: StoryRange | null) {
  if (!range) return "未选时间段";
  return storyRangeProblem(range) ? "时间段无效" : axisNames[range.axis] + " " + range.start + " 至 " + range.end;
}

function TimeSelection({ options, value, onChange, disabled, recipients }: Props) {
  const [draft, setDraft] = useState<StoryRangeDraft | null>(null);
  const editorId = useId();
  const applied = value.time_range;
  const initial = initialStoryRange(options);
  const locked = disabled || !recipients.events.length || !options;
  const bounds = draft && options?.ranges[draft.axis];
  const parsed = draft && parseStoryRange(draft, options);

  function edit(range: StoryRange | null) {
    if (!locked && range) setDraft({ axis: range.axis, start: String(range.start), end: String(range.end) });
  }

  function commit(range: StoryRange | null) {
    if (disabled || (range && locked)) return;
    setDraft(null);
    onChange({ plot_line_ids: value.plot_line_ids, include_plot_graph: value.include_plot_graph, time_range: range });
  }

  return <div className="story-context-time" role="group" aria-label="故事事件时间段">
    <div className="agent-context-list-heading">
      <strong>{applied ? "已应用：" + rangeLabel(applied) : "故事事件 · 未选时间段"}</strong>
      <div className="story-context-actions">
        <button type="button" className="planning-secondary" disabled={disabled || (!draft && (locked || !initial))}
          aria-expanded={!!draft} aria-controls={draft ? editorId : undefined}
          onClick={() => draft ? setDraft(null) : edit(applied && !storyRangeProblem(applied, options) ? applied : initial)}>
          {draft ? "取消编辑" : applied ? "修改时间段" : "添加时间段"}
        </button>
        {applied && <button type="button" className="planning-secondary" disabled={disabled} onClick={() => commit(null)}>移除时间段</button>}
      </div>
    </div>
    {options && !initial && <p className="agent-context-hint">本书暂无填写世界时间排序值或叙事顺序值的事件。</p>}
    {draft && <div id={editorId} className="story-context-editor">
      <div className="story-context-fields">
        <GlassSelect label="时间轴" density="compact" className="novel-glass-select" value={draft.axis} disabled={locked}
          options={axes.map(axis => ({ value: axis, label: axisNames[axis] + (options && !options.ranges[axis] ? "（无事件）" : ""), disabled: !options?.ranges[axis] }))}
          onValueChange={axis => {
            if (axis !== draft.axis && (axis === "world" || axis === "narrative")) edit(initialStoryRange(options, axis));
          }} />
        {(["start", "end"] as const).map(point => <label key={point}>
          <span>{point === "start" ? "起点（含）" : "终点（含）"}</span>
          <input className="agent-context-search" type="text" autoComplete="off" spellCheck={false} disabled={locked}
            aria-invalid={!!parsed?.problem} aria-describedby={editorId + "-hint"} value={draft[point]}
            onKeyDown={event => { if (event.key === "Enter") event.preventDefault(); }}
            onChange={event => setDraft({ ...draft, [point]: event.target.value })} />
        </label>)}
      </div>
      <div className="story-context-apply">
        <div id={editorId + "-hint"} aria-live="polite">
          {bounds && <span>本书事件排序值：{bounds.min} 至 {bounds.max}。仅应用后生效。</span>}
          {parsed?.problem && <span className="agent-context-error">{parsed.problem}</span>}
        </div>
        <button type="button" className="planning-primary" disabled={locked || !parsed?.range}
          onClick={() => { if (parsed?.range) commit(parsed.range); }}>应用时间段</button>
      </div>
    </div>}
  </div>;
}

export function StoryContext({ options, value, onChange, disabled = false, recipients }: Props) {
  const [query, setQuery] = useState("");
  const selected = new Set(value.plot_line_ids);
  const period = rangeLabel(value.time_range);
  const problem = storySelectionProblem(value, options, recipients);
  const cleaned = cleanStorySelection(value, options);
  const stale = cleaned.plot_line_ids.length !== selected.size || cleaned.time_range !== value.time_range;
  const needle = query.trim().toLowerCase();
  const lines = options?.plot_lines.filter(line => !needle || (line.name + " " + line.kind).toLowerCase().includes(needle));
  const canAdd = !disabled && recipients.lines.length > 0 && selected.size < storyLineLimit;

  return <details className="agent-decision-context story-context">
    <summary>剧情线与时间段 · {selected.size} / {storyLineLimit} 条已选 · {period}{problem && <span className="agent-context-error"> · 需核对</span>}</summary>
    <p className="agent-context-hint">勾选剧情线默认只带入概览。时段事件包含起止两端。选择「整本作品」不会自动添加这些资料。</p>
    <dl className="story-recipients" aria-label="有可用模型的接收档案" aria-live="polite">
      <dt>剧情线概览</dt><dd>{recipients.lines.join("、") || "暂无可用档案"}</dd>
      <dt>节点与连线</dt><dd>{recipients.graph.join("、") || "暂无可用档案"}</dd>
      <dt>时段事件</dt><dd>{recipients.events.join("、") || "暂无可用档案"}</dd>
    </dl>
    {problem && <div className="story-context-warning">
      <span className="agent-context-error" role="alert">{problem}</span>
      {stale && <button type="button" className="planning-secondary" disabled={disabled} onClick={() => onChange(cleaned)}>清空失效选择</button>}
      <button type="button" className="planning-secondary" disabled={disabled} onClick={() => onChange(emptyStorySelection())}>清空全部选择</button>
    </div>}
    <div className="agent-context-checklist agent-context-entities" role="group" aria-label="选择剧情线">
      <input type="search" className="agent-context-search" value={query} aria-label="筛选剧情线" placeholder="按名称或类型筛选剧情线"
        disabled={disabled || !options?.plot_lines.length} maxLength={120} onChange={event => setQuery(event.target.value)}
        onKeyDown={event => { if (event.key === "Enter") event.preventDefault(); }} />
      {!lines ? <p className="agent-context-hint">剧情线与时间轴预览暂不可用。</p> :
        !lines.length ? <p className="agent-context-hint">{needle ? "没有匹配的剧情线。" : "本书暂无剧情线。"}</p> :
          lines.map(line => <label key={line.id} title={line.name}>
            <input type="checkbox" checked={selected.has(line.id)} disabled={disabled || (!canAdd && !selected.has(line.id))}
              onChange={() => onChange(toggleStoryLine(value, line.id, options, recipients.lines))} />
            <span>{line.name}</span><small>{line.kind} · r{line.revision}</small>
          </label>)}
    </div>
    <div className="agent-context-list-heading">
      <strong aria-live="polite">{selected.size >= storyLineLimit ? "已达剧情线上限，取消勾选后可换选。" : "已选 " + selected.size + " 条剧情线"}</strong>
      <button type="button" className="planning-secondary" disabled={disabled || !selected.size}
        onClick={() => onChange({ ...emptyStorySelection(), time_range: value.time_range })}>清空剧情线</button>
    </div>
    {selected.size > 0 && <label className="story-graph-choice">
      <input type="checkbox" checked={value.include_plot_graph} disabled={disabled || (!recipients.graph.length && !value.include_plot_graph)}
        onChange={event => onChange({ plot_line_ids: value.plot_line_ids, include_plot_graph: event.target.checked, time_range: value.time_range })} />
      附带所选线的节点与内部连线
    </label>}
    <TimeSelection key={period} options={options} value={value} onChange={onChange} disabled={disabled} recipients={recipients} />
  </details>;
}
