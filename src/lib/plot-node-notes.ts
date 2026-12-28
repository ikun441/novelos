import type { PlotNodeNotes, PlotNodeRecord } from "./api";

export const plotNodeNoteLimit = 4000;

const noteFields = {
  author_notes: { label: "作者备注", placeholder: "给自己留一条写作提醒" },
  agent_notes: { label: "Agent 备注", placeholder: "手动记下值得保留的建议" },
  plot_logic: { label: "剧情逻辑", placeholder: "什么原因促成了这次变化？" },
  creative_intent: { label: "创作意图", placeholder: "希望读者在这里感受到什么？" },
} satisfies Record<keyof PlotNodeNotes, { label: string; placeholder: string }>;

const noteKeys = Object.keys(noteFields) as (keyof PlotNodeNotes)[];

export function readPlotNodeNotes(node: Partial<PlotNodeNotes> = {}): PlotNodeNotes {
  const { author_notes = "", agent_notes = "", plot_logic = "", creative_intent = "" } = node;
  return { author_notes, agent_notes, plot_logic, creative_intent };
}

export function describePlotNodeNotes(notes: PlotNodeNotes) {
  return noteKeys.map((key) => {
    const source = notes[key];
    const value = typeof source === "string" ? source : "";
    const count = Array.from(value).length;
    let error = "";
    if (typeof source !== "string") error = "备注必须是字符串。";
    else if (value.includes("\u0000")) error = "请移除空字符（NUL）。";
    else if (count > plotNodeNoteLimit) error = "已超出 " + (count - plotNodeNoteLimit) + " 个字符。";
    return { key, ...noteFields[key], value, count, error };
  });
}

export function plotNodeNotesForSave(notes: PlotNodeNotes, original: Partial<PlotNodeNotes> | null) {
  const previous = original && readPlotNodeNotes(original);
  const changes: Partial<PlotNodeNotes> = {};
  for (const key of noteKeys) {
    if (!previous || previous[key] !== notes[key]) changes[key] = notes[key];
  }
  return changes;
}

export function preserveLayoutNotes<Node extends PlotNodeRecord>(before: Node[], saved: Node[]) {
  const previous = new Map(before.map((node) => [node.id, node]));
  return saved.map((node) => ({ ...readPlotNodeNotes(previous.get(node.id)), ...node }));
}

export function withoutPlotNodeNotes<Node extends PlotNodeRecord>(node: Node) {
  const copy = { ...node };
  for (const key of noteKeys) delete copy[key];
  return copy;
}
