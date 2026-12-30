export const NODE_LABELS = {
  agent: "Agent 任务", approval: "人工审批", condition: "条件判断", parallel: "并行分发",
  merge: "合并结果", search: "正文检索", knowledge: "设定检索", canon: "正式知识", report: "生成报告", end: "结束",
} as const;
export const CONDITION_LABELS = { contains: "包含", not_contains: "不包含", nonempty: "非空" } as const;
export const BRANCH_LABELS = { always: "始终", yes: "是", no: "否" } as const;
export const MAX_NODES = 50;
export const MAX_EDGES = 150;
export const NODE_WIDTH = 176;
export const NODE_HEIGHT = 80;
const COLUMN = NODE_WIDTH + 48;
const ROW = NODE_HEIGHT + 64;

export type WorkflowNode = {
  id: string;
  kind: keyof typeof NODE_LABELS;
  title: string;
  x: number;
  y: number;
  profile_id: string | null;
  prompt: string;
  condition: keyof typeof CONDITION_LABELS | null;
  keyword: string;
  retries: number;
  timeout_seconds: number;
};
export type WorkflowEdge = { source: string; target: string; branch: keyof typeof BRANCH_LABELS };
export type WorkflowDraft = { name: string; description: string; nodes: WorkflowNode[]; edges: WorkflowEdge[] };
export type Workflow = WorkflowDraft & {
  id: string; novel_id: string; revision: number; created_at: string; updated_at: string;
};
export type WorkflowProfile = {
  id: string; name: string; novel_id: string | null; enabled: boolean; capabilities: string[];
};
export type WorkflowIssue = { nodeId?: string; message: string };

export function clampPosition(value: number) {
  return Math.min(8000, Math.max(0, Math.round(value)));
}

export function createWorkflowNode(nodes: WorkflowNode[], kind: WorkflowNode["kind"]): WorkflowNode {
  let number = 1;
  while (nodes.some(node => node.id === kind + "_" + number)) number++;
  let slot = 0;
  const position = () => ({ x: (slot % 3) * COLUMN, y: Math.floor(slot / 3) * ROW });
  while (nodes.some(node => Math.abs(node.x - position().x) < NODE_WIDTH + 16 && Math.abs(node.y - position().y) < NODE_HEIGHT + 32)) slot++;
  return {
    id: kind + "_" + number, kind, title: NODE_LABELS[kind] + (number === 1 ? "" : " " + number),
    ...position(), profile_id: null, prompt: "", condition: kind === "condition" ? "contains" : null,
    keyword: "", retries: 0, timeout_seconds: 120,
  };
}

export function workflowDraft(source?: WorkflowDraft): WorkflowDraft {
  if (!source) {
    const approval = { ...createWorkflowNode([], "approval"), title: "作者确认", x: COLUMN };
    const end = { ...createWorkflowNode([], "end"), title: "流程完成", x: COLUMN, y: ROW };
    return { name: "", description: "", nodes: [approval, end], edges: [{ source: approval.id, target: end.id, branch: "always" }] };
  }
  return {
    name: source.name, description: source.description,
    nodes: source.nodes.map(({ id, kind, title, x, y, profile_id, prompt, condition, keyword, retries, timeout_seconds }) =>
      ({ id, kind, title, x, y, profile_id, prompt, condition, keyword, retries, timeout_seconds })),
    edges: source.edges.map(({ source, target, branch }) => ({ source, target, branch })),
  };
}

export function workflowPayload(draft: WorkflowDraft, revision?: number) {
  const payload = workflowDraft(draft);
  payload.name = payload.name.trim();
  for (const node of payload.nodes) node.title = node.title.trim();
  return revision === undefined ? payload : { ...payload, revision };
}

export function removeWorkflowNode(draft: WorkflowDraft, id: string): WorkflowDraft {
  return {
    ...draft, nodes: draft.nodes.filter(node => node.id !== id),
    edges: draft.edges.filter(edge => edge.source !== id && edge.target !== id),
  };
}

export function profileProblem(kind: WorkflowNode["kind"], profile: WorkflowProfile | undefined, novelId: string) {
  if (!profile || (profile.novel_id !== null && profile.novel_id !== novelId)) return "请选择本书或全局的 Agent 档案";
  if (!profile.enabled) return "档案已停用";
  if (kind === "search" && !profile.capabilities?.includes("read_chapters")) return "缺少章节读取权限";
  if (kind === "canon" && !profile.capabilities?.includes("read_knowledge")) return "缺少正式知识读取权限";
  if (kind === "knowledge" && !profile.capabilities?.includes("read_world")) return "缺少设定读取权限";
  return "";
}

function edgeProblem(draft: WorkflowDraft, edge: WorkflowEdge) {
  const { nodes, edges } = draft;
  const { source, target, branch } = edge;
  const from = nodes.find(node => node.id === source);
  if (!from || !nodes.some(node => node.id === target)) return "连线端点不存在";
  if (source === target) return "不能连接自己";
  if (from.kind === "end") return "结束节点不能有下游";
  if (edges.length >= MAX_EDGES) return "连线不能超过 150 条";
  const outgoing = edges.filter(item => item.source === source);
  if (from.kind === "condition") {
    if (branch !== "yes" && branch !== "no") return "条件只能连接是或否分支";
    if (outgoing.some(item => item.branch === branch)) return "该分支已有连线，请先断开";
    if (outgoing.some(item => item.target === target)) return "是和否必须指向不同节点";
  } else if (branch !== "always") return "非条件节点只能使用始终分支";
  if (outgoing.some(item => item.target === target)) return "不能重复连接";
  return "";
}

export function connectionProblem(draft: WorkflowDraft, edge: WorkflowEdge) {
  const problem = edgeProblem(draft, edge);
  if (problem) return problem;
  const reachable = new Set([edge.target]);
  for (const id of reachable) {
    if (id === edge.source) return "连线会形成循环依赖";
    for (const item of draft.edges) if (item.source === id) reachable.add(item.target);
  }
  return "";
}

function workflowLayers({ nodes, edges }: WorkflowDraft) {
  const incoming = new Map(nodes.map(node => [node.id, 0]));
  const targets = new Map(nodes.map(node => [node.id, [] as string[]]));
  for (const { source, target } of edges) {
    targets.get(source)?.push(target);
    incoming.set(target, (incoming.get(target) ?? 0) + 1);
  }
  const layers: string[][] = [];
  while (incoming.size) {
    const ready = [...incoming.keys()].filter(id => incoming.get(id) === 0);
    if (!ready.length) return [];
    layers.push(ready);
    for (const id of ready) {
      incoming.delete(id);
      for (const target of targets.get(id) ?? []) incoming.set(target, incoming.get(target)! - 1);
    }
  }
  return layers;
}

export function arrangeWorkflow(draft: WorkflowDraft): WorkflowDraft {
  const layers = workflowLayers(draft);
  if (!layers.length) return draft;
  const columns = Math.min(6, Math.max(3, ...layers.map(layer => layer.length)));
  const positions = new Map<string, { x: number; y: number }>();
  let row = 0;
  for (const layer of layers) {
    for (let start = 0; start < layer.length; start += columns) {
      const group = layer.slice(start, start + columns);
      group.forEach((id, index) => positions.set(id, { x: (index + (columns - group.length) / 2) * COLUMN, y: row * ROW }));
      row++;
    }
  }
  return { ...draft, nodes: draft.nodes.map(node => ({ ...node, ...positions.get(node.id) })) };
}

export function checkWorkflow(draft: WorkflowDraft, profiles: WorkflowProfile[], novelId: string) {
  const { name, description, nodes, edges } = draft;
  const issues: WorkflowIssue[] = [];
  const issue = (message: string, nodeId?: string) => issues.push({ message, nodeId });
  if (!name.trim() || name.length > 100) issue("请填写 1–100 字的工作流名称");
  if (description.length > 1000) issue("说明不能超过 1000 字");
  if (nodes.length > MAX_NODES) issue("节点不能超过 50 个");
  if (edges.length > MAX_EDGES) issue("连线不能超过 150 条");
  if (nodes.filter(node => node.kind === "end").length !== 1) issue("必须有且只有一个结束节点");
  const ids = new Set<string>();
  for (const node of nodes) {
    const { id, kind, title, x, y, profile_id, prompt, condition, keyword, retries, timeout_seconds } = node;
    if (!/^[A-Za-z][A-Za-z0-9_-]{0,63}$/.test(id)) issue("节点标识格式不正确", id);
    if (ids.has(id)) issue("节点标识重复", id);
    ids.add(id);
    if (!Object.hasOwn(NODE_LABELS, kind)) issue("节点类型无效", id);
    if (!title.trim() || title.length > 100) issue("请填写 1–100 字的标题", id);
    if (![x, y].every(value => Number.isFinite(value) && value >= 0 && value <= 8000)) issue("坐标范围为 0–8000", id);
    if (prompt.length > 4000) issue("提示词不能超过 4000 字", id);
    if (keyword.length > 200) issue("关键词不能超过 200 字", id);
    if (!Number.isInteger(timeout_seconds) || timeout_seconds < 5 || timeout_seconds > 900) issue("超时应为 5–900 的整数秒", id);
    if (!Number.isInteger(retries) || retries < 0 || retries > 3 || (kind !== "agent" && retries !== 0)) issue("仅 Agent 任务可重试 0–3 次", id);
    if (kind === "agent" || kind === "search" || kind === "knowledge" || kind === "canon") {
      const problem = profileProblem(kind, profiles.find(profile => profile.id === profile_id), novelId);
      if (problem) issue(problem, id);
    } else if (profile_id !== null) issue("此类节点不能绑定档案", id);
    if (kind === "agent" && !prompt.trim()) issue("请填写任务提示词", id);
    if ((kind === "search" || kind === "knowledge" || kind === "canon" || (kind === "condition" && condition !== "nonempty")) && !keyword.trim()) issue("请填写关键词", id);
    const incoming = edges.filter(edge => edge.target === id);
    const outgoing = edges.filter(edge => edge.source === id);
    if (kind === "condition") {
      if (!condition || !Object.hasOwn(CONDITION_LABELS, condition)) issue("请选择判断方式", id);
      if (!incoming.length) issue("条件判断必须有直接上游", id);
      if (outgoing.length !== 2 || !outgoing.some(edge => edge.branch === "yes") || !outgoing.some(edge => edge.branch === "no")) issue("是和否分支需各连接一个下游", id);
    } else if (condition !== null) issue("只有条件节点可设置判断方式", id);
    if (kind === "merge" && incoming.length < 2) issue("合并至少需要两个上游", id);
    if (kind === "parallel" && outgoing.length < 2) issue("并行至少需要两个下游", id);
    if (kind !== "end" && !outgoing.length) issue("请连接下游，所有路径都应到达结束节点", id);
  }
  const accepted: WorkflowEdge[] = [];
  for (const edge of edges) {
    const problem = edgeProblem({ ...draft, edges: accepted }, edge);
    if (problem) issue(problem, edge.source);
    else accepted.push(edge);
  }
  const layers = workflowLayers({ ...draft, edges: accepted });
  if (nodes.length && !layers.length) issue("存在循环依赖，请断开环路中的连线");
  return { issues, order: issues.length ? [] : layers.flat() };
}
