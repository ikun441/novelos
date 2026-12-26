export type ProposalChange = {
  kind: "add" | "remove" | "replace";
  originalLine: number;
  suggestedLine: number;
  original: string;
  suggested: string;
  unchangedBefore: string;
};

export type ProposalDiff = {
  changes: ProposalChange[];
  unchangedAfter: string;
  counts: Record<ProposalChange["kind"], number>;
};

function paragraphs(text: string) {
  return text.match(/[^\r\n]+(?:\r\n?|\n)?|\r\n?|\n/g) ?? [];
}

type Anchor = { left: number; right: number };

function shiftTrailingBreaks(lines: string[], start: number) {
  let leading = "";
  for (let index = start; index < lines.length - 1; index++) {
    const line = lines[index];
    const ending = line.endsWith("\r\n") ? "\r\n" : line.slice(-1);
    lines[index] = leading + line.slice(0, -ending.length);
    leading = ending;
  }
  lines[lines.length - 1] = leading + lines[lines.length - 1];
}

function orderedAnchors(left: string[], right: string[], start: number, leftEnd: number, rightEnd: number) {
  const occurrences = new Map<string, { positions: number[]; count: number; cursor: number }>();
  for (let index = rightEnd - 1; index >= start; index--) {
    if (!/\S/.test(right[index])) continue;
    const entry = occurrences.get(right[index]);
    if (entry) entry.positions.push(index);
    else occurrences.set(right[index], { positions: [index], count: 0, cursor: 0 });
  }
  for (let index = start; index < leftEnd; index++) {
    const entry = occurrences.get(left[index]);
    if (entry) entry.count++;
  }

  const candidates: Anchor[] = [];
  const previous: number[] = [];
  const tails: number[] = [];
  function addCandidate(index: number, match: number) {
    let low = 0;
    let high = tails.length;
    while (low < high) {
      const middle = Math.floor((low + high) / 2);
      if (candidates[tails[middle]].right < match) low = middle + 1;
      else high = middle;
    }
    previous.push(low ? tails[low - 1] : -1);
    tails[low] = candidates.length;
    candidates.push({ left: index, right: match });
  }

  const duplicateLimit = 4;
  for (let index = start; index < leftEnd; index++) {
    const entry = occurrences.get(left[index]);
    if (!entry) continue;
    const { positions } = entry;
    if (positions.length <= duplicateLimit && entry.count <= duplicateLimit) {
      for (const match of positions) addCandidate(index, match);
    } else if (entry.cursor < positions.length) {
      addCandidate(index, positions[positions.length - 1 - entry.cursor++]);
    }
  }

  const anchors: Anchor[] = [];
  for (let index = tails.length ? tails[tails.length - 1] : -1; index >= 0; index = previous[index]) {
    anchors.push(candidates[index]);
  }
  return anchors.reverse();
}

export function buildProposalDiff(original: string, suggested: string): ProposalDiff {
  const counts = { add: 0, remove: 0, replace: 0 };
  const changes: ProposalChange[] = [];
  if (original === suggested) return { changes, counts, unchangedAfter: original };

  const left = paragraphs(original);
  const right = paragraphs(suggested);
  let start = 0;
  let leftEnd = left.length;
  let rightEnd = right.length;
  while (start < leftEnd && start < rightEnd && left[start] === right[start]) start++;
  while (leftEnd > start && rightEnd > start && left[leftEnd - 1] === right[rightEnd - 1]) {
    leftEnd--;
    rightEnd--;
  }
  const anchors = orderedAnchors(left, right, start, leftEnd, rightEnd);
  anchors.push({ left: leftEnd, right: rightEnd });
  let leftIndex = start;
  let rightIndex = start;
  let unchangedStart = 0;
  for (const anchor of anchors) {
    let leftStop = anchor.left;
    let rightStop = anchor.right;
    while (leftStop > leftIndex && rightStop > rightIndex && left[leftStop - 1] === right[rightStop - 1]) {
      leftStop--;
      rightStop--;
    }
    if (leftStop === left.length && rightStop === right.length) {
      const paired = Math.min(leftStop - leftIndex, rightStop - rightIndex);
      if (paired > 0 && leftIndex + paired < leftStop && !/[\r\n]$/.test(right[rightEnd - 1])) {
        shiftTrailingBreaks(left, leftIndex + paired - 1);
      }
      if (paired > 0 && rightIndex + paired < rightStop && !/[\r\n]$/.test(left[leftEnd - 1])) {
        shiftTrailingBreaks(right, rightIndex + paired - 1);
      }
    }
    while (leftIndex < leftStop || rightIndex < rightStop) {
      const originalPart = leftIndex < leftStop ? left[leftIndex] : "";
      const suggestedPart = rightIndex < rightStop ? right[rightIndex] : "";
      if (originalPart === suggestedPart) {
        leftIndex++;
        rightIndex++;
        continue;
      }
      const kind = !originalPart ? "add" : !suggestedPart ? "remove" : "replace";
      counts[kind]++;
      changes.push({
        kind,
        originalLine: leftIndex + 1,
        suggestedLine: rightIndex + 1,
        original: originalPart,
        suggested: suggestedPart,
        unchangedBefore: left.slice(unchangedStart, leftIndex).join(""),
      });
      if (leftIndex < leftStop) leftIndex++;
      if (rightIndex < rightStop) rightIndex++;
      unchangedStart = leftIndex;
    }
    leftIndex = anchor.left + 1;
    rightIndex = anchor.right + 1;
  }
  return { changes, counts, unchangedAfter: left.slice(unchangedStart).join("") };
}

function appendPart(parts: string[], part: string) {
  if (!part) return;
  if (part.startsWith("\n") && parts[parts.length - 1]?.endsWith("\r")) parts.push("\r");
  parts.push(part);
}

export function composeProposal(diff: ProposalDiff, kept: ReadonlySet<number>) {
  const parts: string[] = [];
  diff.changes.forEach((change, index) => {
    appendPart(parts, change.unchangedBefore);
    appendPart(parts, kept.has(index) ? change.original : change.suggested);
  });
  appendPart(parts, diff.unchangedAfter);
  return parts.join("");
}

export function proposalSelection(diff: ProposalDiff, keepOriginal = false) {
  const kept = new Set<number>();
  if (keepOriginal) diff.changes.forEach((_, index) => kept.add(index));
  return { kept, text: composeProposal(diff, kept) };
}

export function chooseProposalChange(
  diff: ProposalDiff,
  selection: ReturnType<typeof proposalSelection>,
  value: string,
  disabled: boolean,
  index: number,
  keepOriginal: boolean,
) {
  if (disabled || value !== selection.text || !diff.changes[index] || selection.kept.has(index) === keepOriginal) return null;
  const kept = new Set(selection.kept);
  if (keepOriginal) kept.add(index);
  else kept.delete(index);
  return { kept, text: composeProposal(diff, kept) };
}

export function proposalContext(diff: ProposalDiff, index: number) {
  const before = diff.changes[index].unchangedBefore;
  const after = diff.changes[index + 1]?.unchangedBefore ?? diff.unchangedAfter;
  const end = before.length - (before.endsWith("\r\n") ? 2 : Number(/[\r\n]$/.test(before)));
  const tail = before.slice(Math.max(0, end - 160), end).replace(/^[\uDC00-\uDFFF]/, "");
  const head = after.slice(0, 160).replace(/[\uD800-\uDBFF]$/, "");
  const previous = tail.slice(Math.max(tail.lastIndexOf("\n"), tail.lastIndexOf("\r")) + 1);
  const next = head.split(/[\r\n]/, 1)[0];
  return {
    before: before && ((end > 160 && previous === tail ? "…" : "") + (previous || "（空行）")),
    after: after && ((next || "（空行）") + (after.length > 160 && next === head ? "…" : "")),
  };
}

export function editProposalText(previous: string, input: string) {
  if (!previous.includes("\r")) return input;
  const normalized = previous.replace(/\r\n?/g, "\n");
  if (input === normalized) return previous;
  let start = 0;
  while (start < input.length && input[start] === normalized[start]) start++;
  let end = normalized.length;
  let inputEnd = input.length;
  while (end > start && inputEnd > start && normalized[end - 1] === input[inputEnd - 1]) {
    end--;
    inputEnd--;
  }
  let rawStart = start;
  let rawEnd = end;
  let ending = "";
  const replaced: string[] = [];
  for (const match of previous.matchAll(/\r\n?|\n/g)) {
    const offset = match.index - (rawEnd - end);
    if (offset >= end) {
      ending ||= match[0];
      break;
    }
    ending = match[0];
    if (offset < start) rawStart += ending.length - 1;
    else replaced.push(ending);
    rawEnd += ending.length - 1;
  }
  const parts = [previous.slice(0, rawStart)];
  input.slice(start, inputEnd).split("\n").forEach((line, index) => {
    if (index) appendPart(parts, replaced[index - 1] ?? ending);
    appendPart(parts, line);
  });
  appendPart(parts, previous.slice(rawEnd));
  return parts.join("");
}
