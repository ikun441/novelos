import { samePlotStructureGraph, type PlotStructureGraph } from "./plot-edge-operations";
import { plotLineEditSnapshot, type PlotLineEdit, type PlotLineRecord } from "./plot-line-history";

export type PlotLineMember = { node_id: string; version_id: string; created_at: string };
export type PlotLineCommand =
  | { action: "create"; value: PlotLineEdit }
  | { action: "delete"; line_id: string }
  | { action: "restore"; line_id: string; version_id: string; deleted_revision: number; value: PlotLineEdit; members: PlotLineMember[] };
export type PlotLineStructureGraph = Omit<PlotStructureGraph, "nodes" | "plot_lines"> & {
  nodes: (Omit<PlotStructureGraph["nodes"][number], "plot_lines"> & { plot_lines: PlotLineRecord[] })[];
  plot_lines: PlotLineRecord[];
};
export type PlotLineStructureResult = { graph: PlotLineStructureGraph; inverse: Extract<PlotLineCommand, { action: "delete" | "restore" }> };

const validId = (value: unknown): value is string => typeof value === "string" && value.length > 0 && value.length <= 120;
const validTime = (value: unknown): value is string => typeof value === "string" && value.length > 0 && value.length <= 64;
const ordered = <Record extends { id: string }>(records: Record[]) => [...records].sort((first, second) => first.id.localeCompare(second.id));
const sameValue = (first: PlotLineEdit, second: PlotLineEdit) => JSON.stringify(plotLineEditSnapshot(first)) === JSON.stringify(plotLineEditSnapshot(second));
const kinds = new Set(["主线", "人物线", "感情线", "阵营线", "悬疑线", "支线", "隐藏线", "自定义"]);

function lineSnapshot(line: PlotLineRecord) {
  if (!validId(line.id) || !validTime(line.created_at) || !validTime(line.updated_at)
      || typeof line.name !== "string" || !line.name.trim() || line.name.length > 120 || !kinds.has(line.kind)
      || typeof line.description !== "string" || line.description.length > 4000 || !/^#[0-9a-f]{6}$/i.test(line.color)
      || !Number.isSafeInteger(line.position) || line.position < 0 || line.position > 100000
      || !Number.isSafeInteger(line.node_count) || line.node_count < 0) throw new Error("invalid line");
  return { id: line.id, revision: line.revision, node_count: line.node_count, created_at: line.created_at,
    updated_at: line.updated_at, value: plotLineEditSnapshot(line) };
}

function graphSnapshot(graph: PlotLineStructureGraph) {
  if (!samePlotStructureGraph(graph, graph)) throw new Error("invalid graph");
  const lines = new Map(graph.plot_lines.map(line => [line.id, line]));
  for (const node of graph.nodes) {
    if (!validTime(node.created_at) || !validTime(node.updated_at) || new Set(node.plot_lines.map(line => line.id)).size !== node.plot_lines.length) throw new Error("invalid node");
    for (const line of node.plot_lines) {
      const current = lines.get(line.id);
      if (!current || line.novel_id !== graph.novel_id || JSON.stringify(lineSnapshot(line)) !== JSON.stringify(lineSnapshot(current))) throw new Error("invalid membership");
    }
  }
  for (const line of graph.plot_lines) {
    if (line.node_count !== graph.nodes.filter(node => node.plot_lines.some(member => member.id === line.id)).length) throw new Error("invalid count");
  }
  return JSON.stringify({
    lines: ordered(graph.plot_lines).map(lineSnapshot),
    nodes: ordered(graph.nodes).map(node => ({ id: node.id, created_at: node.created_at, updated_at: node.updated_at })),
    edges: ordered(graph.edges).map(edge => ({ id: edge.id, created_at: edge.created_at, updated_at: edge.updated_at })),
  });
}

export function samePlotLineStructureGraph(first: PlotLineStructureGraph, second: PlotLineStructureGraph | null): boolean {
  try { return !!second && samePlotStructureGraph(first, second) && graphSnapshot(first) === graphSnapshot(second); }
  catch { return false; }
}

function checkedMembers(members: PlotLineMember[], expected: string[]) {
  if (!Array.isArray(members) || members.length !== expected.length
      || new Set(members.map(member => member.node_id)).size !== members.length
      || new Set(members.map(member => member.version_id)).size !== members.length
      || members.some(member => Object.keys(member).sort().join() !== "created_at,node_id,version_id"
        || !validId(member.node_id) || !validId(member.version_id) || !validTime(member.created_at))
      || JSON.stringify(members.map(member => member.node_id).sort()) !== JSON.stringify([...expected].sort())) throw new Error("invalid members");
}

export function checkedPlotLineStructure(before: PlotLineStructureGraph, receipt: PlotLineStructureResult, command: PlotLineCommand): PlotLineStructureResult {
  try {
    const after = receipt.graph, inverse = receipt.inverse;
    if (!samePlotLineStructureGraph(before, before) || !samePlotLineStructureGraph(after, after)
        || after.novel_id !== before.novel_id) throw new Error("invalid graph");
    const removed = before.plot_lines.filter(line => !after.plot_lines.some(saved => saved.id === line.id));
    const added = after.plot_lines.filter(line => !before.plot_lines.some(original => original.id === line.id));
    const line = command.action === "delete" ? removed[0] : added[0];
    if (!line) throw new Error("missing line");
    let memberIds: string[];
    if (command.action === "delete") {
      memberIds = before.nodes.filter(node => node.plot_lines.some(member => member.id === line.id)).map(node => node.id);
      if (removed.length !== 1 || added.length || line.id !== command.line_id || inverse.action !== "restore"
          || Object.keys(inverse).sort().join() !== "action,deleted_revision,line_id,members,value,version_id"
          || inverse.line_id !== line.id || !validId(inverse.version_id) || inverse.deleted_revision !== line.revision
          || !sameValue(inverse.value, line)) throw new Error("invalid deletion");
      checkedMembers(inverse.members, memberIds);
    } else {
      memberIds = command.action === "restore" ? command.members.map(member => member.node_id) : [];
      if (command.action === "restore") checkedMembers(command.members, memberIds);
      if (added.length !== 1 || removed.length || inverse.action !== "delete" || inverse.line_id !== line.id
          || Object.keys(inverse).sort().join() !== "action,line_id" || !sameValue(line, command.value)
          || line.revision !== (command.action === "restore" ? command.deleted_revision + 1 : 1)
          || (command.action === "restore" && line.id !== command.line_id) || line.node_count !== memberIds.length) throw new Error("invalid creation");
    }
    if (memberIds.some(identifier => !before.nodes.some(node => node.id === identifier))) throw new Error("missing member");
    const expected: PlotLineStructureGraph = {
      ...before,
      plot_lines: command.action === "delete" ? before.plot_lines.filter(member => member.id !== line.id) : [...before.plot_lines, line],
      nodes: before.nodes.map(node => {
        if (!memberIds.includes(node.id)) return node;
        const saved = after.nodes.find(candidate => candidate.id === node.id);
        if (!saved || !validTime(saved.updated_at)) throw new Error("missing node");
        return { ...node, revision: node.revision + 1, updated_at: saved.updated_at,
          plot_lines: command.action === "delete" ? node.plot_lines.filter(member => member.id !== line.id) : [...node.plot_lines, line] };
      }),
    };
    if (!samePlotLineStructureGraph(expected, after)) throw new Error("unexpected graph change");
    return { graph: after, inverse: structuredClone(inverse) };
  } catch {
    throw new Error("剧情线操作回执与本书、内容、成员归属或图版本不符，请重新载入核对，勿重复提交。");
  }
}
