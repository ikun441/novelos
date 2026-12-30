"use client";

import { memo, useId, useMemo, useState } from "react";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { GlassTabs } from "@/components/liquid-glass/glass-tabs";
import {
  buildProposalDiff,
  chooseProposalChange,
  editProposalText,
  proposalContext,
  proposalSelection,
  type ProposalDiff,
} from "@/lib/proposal-diff";
import "./proposal-comparison.css";

export type ProposalComparisonProps = {
  original: string;
  suggested: string;
  value: string;
  onChange: (next: string) => void;
  disabled: boolean;
  current?: string;
  limit?: number;
};

const pageSize = 4;
const kinds = { add: "新增", remove: "删除", replace: "修改" };
const layouts = [
  { value: "changes", label: "逐段差异" },
  { value: "full", label: "全文对照" },
] as const;

type Pair = { id: string; leftLabel: string; left: string; rightLabel: string; right: string };
type Selection = ReturnType<typeof proposalSelection>;

function showText(text: string, visible: boolean) {
  if (!visible) return text;
  return text.replace(/\r\n?|\n|[ \t　]/g, (token) => {
    if (token === " ") return "·";
    if (token === "　") return "□";
    if (token === "\t") return "⇥";
    return token === "\r\n" ? "⟨CRLF⟩\n" : token === "\r" ? "⟨CR⟩\n" : "⟨LF⟩\n";
  });
}

function highlightParts(left: string, right: string, visible: boolean) {
  const before = left.match(/\r\n|./gsu) ?? [];
  const after = right.match(/\r\n|./gsu) ?? [];
  const limit = Math.min(before.length, after.length);
  let start = 0;
  let suffix = 0;
  while (start < limit && before[start] === after[start]) start++;
  while (suffix < limit - start && before[before.length - suffix - 1] === after[after.length - suffix - 1]) suffix++;
  const prefix = before.slice(Math.max(0, start - 80), start).join("");
  const tail = before.slice(before.length - suffix, before.length - suffix + 80).join("");
  return [before, after].map((letters) => {
    if (!letters.length) return null;
    const end = letters.length - suffix;
    const clipped = end - start > 640;
    const middle = letters.slice(start, clipped ? start + 320 : end).join("");
    return <>
      {start > 80 && "…"}{showText(prefix, visible)}
      {middle && <mark>{showText(middle, visible || !/\S/.test(middle))}</mark>}
      {clipped && <>
        <span className="pc-empty">〔中段省略，请查看全文对照〕</span>
        <mark>{showText(letters.slice(end - 320, end).join(""), visible)}</mark>
      </>}
      {showText(tail, visible)}{suffix > 80 && "…"}
    </>;
  });
}

const TextPair = memo(function TextPair({ left, right, leftLabel, rightLabel, visible, leftLine, rightLine, kept }: Omit<Pair, "id"> & {
  visible: boolean;
  leftLine?: number;
  rightLine?: number;
  kept?: boolean;
}) {
  const texts = leftLine ? highlightParts(left, right, visible) : [showText(left, visible), showText(right, visible)];
  return <div className="pc-columns">
    {[leftLabel, rightLabel].map((label, side) => {
      const text = side === 0 ? left : right;
      const line = side === 0 ? leftLine : rightLine;
      const title = line && text ? label + " · 第 " + line + " 行" : label;
      return <div className="pc-side" key={label} data-selected={kept === undefined ? undefined : kept === (side === 0)}>
        <strong>{title}</strong>
        <div className="pc-text" tabIndex={text ? 0 : undefined} role="region" aria-label={title}>
          {text ? texts[side] : <span className="pc-empty">{line ? "此处无文本" : "正文为空"}</span>}
        </div>
      </div>;
    })}
  </div>;
});

function ChangeList({ diff, pair, visible, selection, onChoose, requestedPage, setPage }: {
  diff: ProposalDiff;
  pair: Pair;
  visible: boolean;
  selection?: Selection;
  onChoose?: (index: number, keep: boolean) => void;
  requestedPage: number;
  setPage: (page: number) => void;
}) {
  const pages = Math.ceil(diff.changes.length / pageSize);
  const page = Math.min(requestedPage, pages);
  const start = (page - 1) * pageSize;
  if (!pages) return <p className="pc-empty">{pair.leftLabel}与{pair.rightLabel}完全相同。</p>;
  return <>
    {pages > 1 && <nav className="pc-row pc-pager" aria-label="差异分页">
      <button type="button" disabled={page === 1} onClick={() => setPage(page - 1)}>上一页</button>
      <span role="status">第 {start + 1}–{Math.min(start + pageSize, diff.changes.length)} 处</span>
      <label>第 <input type="number" key={page} defaultValue={page} min={1} max={pages} aria-label="跳转到差异页"
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            event.currentTarget.blur();
          }
        }}
        onBlur={(event) => {
          const target = event.currentTarget;
          if (target.value && target.validity.valid) setPage(target.valueAsNumber);
          else target.value = String(page);
        }} /> / {pages} 页</label>
      <button type="button" disabled={page === pages} onClick={() => setPage(page + 1)}>下一页</button>
    </nav>}
    <div className="pc-list" key={page} role="region" tabIndex={0} aria-label={"第 " + page + " 页差异"}>
      {diff.changes.slice(start, start + pageSize).map((change, offset) => {
        const index = start + offset;
        const kept = selection?.kept.has(index);
        const context = proposalContext(diff, index);
        const title = "第 " + (index + 1) + " 处 · " + kinds[change.kind];
        return <article className="pc-change" aria-label={title} key={index}>
          <div className="pc-row">
            <strong>{title}</strong>
            {onChoose && <div className="pc-choice" role="group" aria-label={title + "的取舍"}>
              <button type="button" disabled={!selection} aria-pressed={kept} onClick={() => onChoose(index, true)}>保留原文</button>
              <button type="button" disabled={!selection} aria-pressed={kept === undefined ? undefined : !kept} onClick={() => onChoose(index, false)}>采用建议</button>
            </div>}
          </div>
          {context.before && <p className="pc-context">上文　{context.before}</p>}
          <TextPair leftLabel={pair.leftLabel} rightLabel={pair.rightLabel} left={change.original} right={change.suggested}
            visible={visible} leftLine={change.originalLine} rightLine={change.suggestedLine} kept={kept} />
          {context.after && <p className="pc-context">下文　{context.after}</p>}
        </article>;
      })}
    </div>
  </>;
}

function startReview(original: string, suggested: string, value: string) {
  const diff = buildProposalDiff(original, suggested);
  return { original, suggested, diff, selection: proposalSelection(diff, value === original) };
}

export function ProposalComparison({ original, suggested, value, onChange, disabled, current, limit = 200000 }: ProposalComparisonProps) {
  const [review, setReview] = useState(() => startReview(original, suggested, value));
  const [layout, setLayout] = useState<"changes" | "full">("changes");
  const [comparison, setComparison] = useState("proposal");
  const [page, setPage] = useState(1);
  const [visible, setVisible] = useState(false);
  const hintId = useId();
  const pairs: Pair[] = [{ id: "proposal", leftLabel: "原文", left: original, rightLabel: "建议", right: suggested }];
  if (current !== undefined) {
    pairs.push({ id: "current", leftLabel: "当前稿", left: current, rightLabel: "建议", right: suggested });
    pairs.push({ id: "revisions", leftLabel: "原文", left: original, rightLabel: "当前稿", right: current });
  }
  if (disabled && value !== suggested) pairs.push({ id: "result", leftLabel: "原文", left: original, rightLabel: "最终稿", right: value });
  const pair = pairs.find((item) => item.id === comparison) ?? pairs[0];
  const { id, left, right } = pair;
  const diff = useMemo(() => id === "proposal" ? review.diff : buildProposalDiff(left, right), [id, left, right, review.diff]);
  const length = useMemo(() => {
    let count = 0;
    for (let offset = 0; offset < value.length; count++) {
      offset += (value.codePointAt(offset) ?? 0) > 0xffff ? 2 : 1;
    }
    return count;
  }, [value]);
  if (original !== review.original || suggested !== review.suggested) {
    setReview(startReview(original, suggested, value));
    setComparison("proposal");
    setPage(1);
    setLayout("changes");
    return null;
  }

  const manual = value !== review.selection.text;
  if (manual && (value === suggested || value === original)) {
    setReview({ ...review, selection: proposalSelection(review.diff, value === original) });
    return null;
  }
  const editable = !disabled && id === "proposal";
  const invalid = length > limit ? `最终稿超过 ${limit} 字符，提交前请缩短内容。` : !/\S/.test(value) ? "最终稿不能为空，请补充正文后再提交。" : "";
  const selection = editable && !manual ? review.selection : undefined;
  const choose = (index: number, keep: boolean) => {
    const next = chooseProposalChange(diff, review.selection, value, !editable, index, keep);
    if (!next) return;
    setReview({ ...review, selection: next });
    onChange(next.text);
  };
  const reset = () => {
    if (!editable || !manual) return;
    if (window.confirm("恢复上次逐段选择的全文将丢弃手工修改。确定放弃手改稿吗？")) onChange(review.selection.text);
  };

  return <section className="proposal-comparison" aria-label="提案正文比较">
    <div className="pc-row">
      <GlassTabs<"changes" | "full"> size="sm" aria-label="正文对照方式" value={layout} onValueChange={setLayout} options={layouts}
        className="workbench-glass-tabs pc-tabs" highlightClassName="workbench-glass-highlight" />
      {pairs.length > 1 && <GlassSelect label={<span className="sr-only">选择比较版本</span>} density="compact"
        className="novel-glass-select pc-version-select" value={id}
        onValueChange={(next) => { if (next) { setComparison(next); setPage(1); } }}
        options={pairs.map((item) => ({ value: item.id, label: item.leftLabel + " → " + item.rightLabel }))} />}
      <label className="pc-toggle"><input type="checkbox" checked={visible} onChange={(event) => setVisible(event.target.checked)} />显示空白符</label>
    </div>
    <div className="pc-row pc-summary" role="status">
      <span><strong>{diff.changes.length} 处变更</strong>　新增 {diff.counts.add} · 删除 {diff.counts.remove} · 修改 {diff.counts.replace}</span>
      {!editable ? "只读对照" : selection ? "保留原文 " + selection.kept.size + " · 采用建议 " + (diff.changes.length - selection.kept.size) : "手改稿已保护"}
    </div>
    {layout === "full" ? <div className="pc-full"><TextPair {...pair} visible={visible} /></div> :
      <ChangeList key={id} diff={diff} pair={pair} visible={visible} selection={selection} onChoose={editable ? choose : undefined}
        requestedPage={page} setPage={setPage} />}
    {editable && manual && <div className="pc-row pc-warning" role="status">
      <span>最终稿已手动修改，逐段选择已锁定。继续编辑不会重置全文。</span>
      <button type="button" onClick={reset}>放弃手改，恢复逐段稿</button>
    </div>}
    <label className="pc-editor">
      <span className="pc-row"><strong>最终稿{!editable && "（只读）"}</strong><span>{length} 字符 · 上限 {limit}</span></span>
      <textarea rows={7} value={value.replace(/\r\n?/g, "\n")} readOnly={!editable} aria-label="提案最终稿全文" aria-describedby={hintId}
        aria-invalid={editable && !!invalid}
        onChange={(event) => { if (editable) onChange(editProposalText(value, event.currentTarget.value)); }} />
    </label>
    <div id={hintId}>
      {editable && invalid && <p className="pc-warning" role="alert">{invalid}</p>}
      <p className="pc-hint">{disabled ? "仅供核对，无法修改正文。" : !editable ? "切回原文与建议的对照后才能编辑最终稿。" :
        "逐段选择会更新最终稿。请用「部分接受」或「修改后批准」提交此稿；直接批准会使用整篇建议。"}</p>
    </div>
  </section>;
}
