export const STAGES = ["concept", "world", "characters", "plot", "chapters", "review"] as const;
export type Stage = typeof STAGES[number];
export const stageLabels: Record<Stage, string> = {
  concept: "创意分析", world: "世界观搭建", characters: "人物搭建",
  plot: "剧情架构", chapters: "章节规划", review: "一致性审查",
};

export const briefFields = [
  ["idea", "核心创意", "一句话点明主角、目标和阻碍，或写下详细构想。"],
  ["synopsis", "故事梗概或完整构想", "故事如何开始、转折和收束？"],
  ["world", "世界观资料", "时代、地点、势力与世界规则"],
  ["characters", "人物初稿", "人物关系、动机与成长方向"],
  ["requirements", "创作要求", "叙事视角、风格、篇幅与不可更改的设定"],
] as const;
export const NAME_LIMIT = 100;
export const BRIEF_LIMIT = 3000;
export const MODULE_LIMIT = 32000;
export type BlueprintInput = Record<typeof briefFields[number][0] | "name", string> & {
  profiles: Record<Stage, string>;
};
export type Profile = { id: string; novel_id: string | null; enabled: boolean; name: string };
export type Decision = "pending" | "accepted" | "rejected";
export type RunAction = "pause" | "resume" | "cancel" | "retry";
export const runLabels = {
  queued: "排队中", running: "生成中", paused: "已暂停", interrupted: "已中断",
  completed: "已完成", failed: "生成失败", cancelled: "已取消",
};
export type Blueprint = BlueprintInput & {
  id: string;
  novel_id: string;
  revision: number;
  created_at: string;
  updated_at: string;
  modules: Record<Stage, { content: string; decision: Decision; stale: boolean }>;
  run: {
    id: string; status: keyof typeof runLabels; stage: Stage | null; error: string;
    blueprint_revision: number; in_flight?: boolean; requested_stage?: Stage | null;
  } | null;
  published: { revision: number; created_at: string; modules: Partial<Record<Stage, string>> } | null;
};

export function blankBlueprint(): BlueprintInput {
  return {
    name: "", idea: "", synopsis: "", world: "", characters: "", requirements: "",
    profiles: { concept: "", world: "", characters: "", plot: "", chapters: "", review: "" },
  };
}

export function availableProfiles(profiles: Profile[], novelId: string) {
  return profiles.filter(profile => profile.enabled === true && typeof profile.id === "string" && profile.id.trim() &&
    (profile.novel_id === null || profile.novel_id === novelId));
}

export function assignmentProblem(assignments: BlueprintInput["profiles"], profiles: Profile[]) {
  const available = new Set(profiles.map(profile => profile.id));
  if (available.size < 2) return "请先在 Agent 档案中启用至少两位全局或本书 Agent，再刷新。";
  const selected = STAGES.map(stage => assignments[stage]);
  if (selected.some(id => id && !available.has(id))) return "部分档案已不可用，请检查档案并刷新。";
  if (selected.some(id => !id)) return "请为每个阶段指定 Agent。";
  return new Set(selected).size < 2 ? "六个阶段至少需要两位不同的 Agent。" : "";
}

export function briefProblem(input: BlueprintInput) {
  if (!input.name.trim() || !input.idea.trim()) return "请填写蓝图名称和核心创意。";
  if (Array.from(input.name).length > NAME_LIMIT) return "蓝图名称不能超过 100 字。";
  for (const [field, label] of briefFields) {
    if (Array.from(input[field]).length > BRIEF_LIMIT) return label + "不能超过 3000 字。";
  }
  return "";
}

export function reviewableStages(blueprint: Blueprint) {
  return STAGES.filter(stage => {
    const { content, stale, decision } = blueprint.modules[stage];
    return !stale && decision !== "rejected" && !!content.trim();
  });
}

export function publishableStages(blueprint: Blueprint) {
  return reviewableStages(blueprint).filter(stage => blueprint.modules[stage].decision === "accepted");
}

export function runActions(run: Blueprint["run"]): RunAction[] {
  switch (run?.status) {
    case "queued": case "running": return ["pause", "cancel"];
    case "paused": case "interrupted": return ["resume", "cancel"];
    case "failed": return ["retry"];
    default: return [];
  }
}

export function shouldPoll(run: Blueprint["run"]) {
  return run?.status === "queued" || run?.status === "running" || (run?.status === "paused" && run.in_flight === true);
}

export function outdatedRun({ run, revision }: Blueprint) {
  return !!run && (run.status === "failed" || run.status === "paused" || run.status === "interrupted") && run.blueprint_revision !== revision;
}

type Assignments = BlueprintInput["profiles"];
export type AssignmentEdit = Pick<Blueprint, "novel_id" | "id" | "revision" | "profiles"> & {
  kind: "profiles";
  original: Assignments;
};

function stageAssignments(values: Assignments): Assignments {
  return Object.fromEntries(STAGES.map(stage => [stage, values[stage]])) as Assignments;
}

export function editAssignments({ novel_id, id, revision, profiles }: Blueprint): AssignmentEdit {
  const original = stageAssignments(profiles);
  return { kind: "profiles", novel_id, id, revision, original, profiles: { ...original } };
}

export function sameAssignments(first: Assignments, second: Assignments) {
  return STAGES.every(stage => first[stage] === second[stage]);
}

export function assignmentConflict(item: Blueprint, edit: AssignmentEdit) {
  return item.novel_id !== edit.novel_id || item.id !== edit.id || item.revision !== edit.revision ||
    !sameAssignments(item.profiles, edit.original);
}

export function rebaseAssignments(edit: AssignmentEdit, latest: Blueprint) {
  if (latest.novel_id !== edit.novel_id || latest.id !== edit.id) throw new Error("请先选择原蓝图。");
  if (runActions(latest.run).includes("cancel")) throw new Error("请先结束当前生成任务。");
  const next = editAssignments(latest);
  for (const stage of STAGES) {
    if (edit.profiles[stage] !== edit.original[stage]) next.profiles[stage] = edit.profiles[stage];
  }
  return next;
}

export function assignmentUpdateProblem(item: Blueprint, edit: AssignmentEdit, agents: Profile[] | null) {
  if (runActions(item.run).includes("cancel")) return "请先结束当前生成任务。";
  if (assignmentConflict(item, edit)) return "蓝图已变化，请先核对最新分工。";
  if (!agents) return "Agent 档案加载失败，请刷新蓝图与档案。";
  return assignmentProblem(edit.profiles, availableProfiles(agents, item.novel_id)) ||
    (sameAssignments(item.profiles, edit.profiles) ? "分工未变化。" : "");
}

export function prepareAssignments(item: Blueprint, edit: AssignmentEdit, agents: Profile[] | null, confirmed: boolean) {
  if (confirmed !== true) throw new Error("请先确认保存分工。");
  const problem = assignmentUpdateProblem(item, edit, agents);
  if (problem) throw new Error(problem);
  return { path: "/profiles", method: "PUT", body: {
    revision: edit.revision, profiles: stageAssignments(edit.profiles), confirm_update: true,
  } };
}

export function checkAssignmentResult(result: Blueprint, edit: AssignmentEdit, status: number) {
  checkBlueprint(result, edit.novel_id, edit.id);
  if (status !== 200 || result.revision !== edit.revision + 1 || !sameAssignments(result.profiles, edit.profiles)) {
    throw new Error("分工保存结果不符，请刷新核对。");
  }
}

export type TextBlock = { start: number; end: number };

export function moduleBlocks(content: string): TextBlock[] {
  const starts: number[] = [];
  const headings: number[] = [];
  let offset = 0;
  let fence = "";
  let previousBlank = true;
  for (const raw of content.split("\n")) {
    const start = offset;
    offset += raw.length + 1;
    const line = raw.trim();
    if (fence) {
      if (line.startsWith(fence) && !line.slice(fence.length).replaceAll(fence[0], "")) fence = "";
      continue;
    }
    if (!line) {
      previousBlank = true;
      continue;
    }
    if (/^ {0,3}##[ \t]+\S/.test(raw)) headings.push(start);
    if (previousBlank || /^(?:#{1,6}\s+|【[^】]+】|(?:[-*+]|\d+[.)、])\s+)/.test(line)) starts.push(start);
    previousBlank = false;
    fence = line.match(/^(?:`{3,}|~{3,})/)?.[0] ?? "";
  }
  if (headings.length && headings[0] > starts[0]) headings.unshift(starts[0]);
  const boundaries = headings.length ? headings : starts;
  return boundaries.map((start, index) => {
    const text = content.slice(start, boundaries[index + 1]).replace(/[\r\n]+$/, "");
    return { start, end: start + text.length };
  });
}

export function replaceBlock(content: string, block: TextBlock, replacement: string) {
  return content.slice(0, block.start) + replacement + content.slice(block.end);
}

export type ModuleEdit = {
  kind: "edit";
  id: string;
  stage: Stage;
  revision: number;
  original: string;
  block: TextBlock | null;
  text: string;
  compare?: boolean;
};

export function editedContent(edit: ModuleEdit) {
  return edit.block ? replaceBlock(edit.original, edit.block, edit.text) : edit.text;
}

export function rebaseEdit(edit: ModuleEdit, latest: Blueprint): ModuleEdit {
  if (latest.id !== edit.id) throw new Error("请先选择原蓝图。");
  const original = latest.modules[edit.stage].content;
  let text = editedContent(edit);
  if (edit.block && original !== edit.original) {
    const fragment = edit.original.slice(edit.block.start, edit.block.end);
    const matches = (source: string) => moduleBlocks(source).filter(part => source.slice(part.start, part.end) === fragment);
    const targets = matches(original);
    if (targets.length === 1 && matches(edit.original).length === 1) {
      text = replaceBlock(original, targets[0], edit.text);
    }
  }
  return { ...edit, original, revision: latest.revision, text, block: null, compare: true };
}

export type BlueprintChange =
  | { kind: "generate"; stage?: Stage }
  | { kind: "actions"; action: RunAction }
  | { kind: "modules"; stage: Stage; content: string; decision: Decision }
  | { kind: "accept-all" }
  | { kind: "publish"; stages: Stage[] };

export function prepareChange(blueprint: Blueprint, change: BlueprintChange) {
  const { revision, run } = blueprint;
  const actions = runActions(run);
  if (change.kind === "actions") {
    const { action } = change;
    if (!run?.id.trim() || !actions.includes(action)) throw new Error("运行状态已改变，请刷新后重试。");
    if ((action === "retry" || action === "resume") && outdatedRun(blueprint)) throw new Error("草稿已修改，请重新生成。");
    const retry = action === "retry" || (action === "resume" && run.status === "interrupted");
    return { path: "/actions", method: "POST", body: { revision, run_id: run.id, action, ...(retry && { confirm_retry: true }) } };
  }
  if (actions.includes("cancel")) throw new Error("请先结束当前生成任务。");
  switch (change.kind) {
    case "generate":
      return { path: "/generate", method: "POST", body: { revision, confirm_run: true, ...(change.stage && { stage: change.stage }) } };
    case "modules": {
      const { stage, content, decision } = change;
      if (!content.trim() || Array.from(content).length > MODULE_LIMIT) throw new Error("模块内容须为 1 至 32000 字。");
      return { path: "/modules/" + stage, method: "PUT", body: { revision, content, decision } };
    }
    case "accept-all":
      if (!reviewableStages(blueprint).length) throw new Error("没有可接受的模块。");
      return { path: "/accept-all", method: "POST", body: { revision } };
    case "publish": {
      const stages = publishableStages(blueprint).filter(stage => change.stages.includes(stage));
      if (!stages.length || stages.length !== change.stages.length) throw new Error("只能发布已接受且无需复核的模块。");
      return { path: "/publish", method: "POST", body: { revision, stages, confirm_publish: true } };
    }
  }
}

export function checkBlueprint(item: Blueprint, novelId: string, id?: string) {
  if (!item || item.novel_id !== novelId || typeof item.id !== "string" || !item.id.trim() ||
    (id !== undefined && item.id !== id) || !Number.isSafeInteger(item.revision) || item.revision < 1 ||
    typeof item.name !== "string" || typeof item.created_at !== "string" || typeof item.updated_at !== "string" ||
    briefFields.some(([field]) => typeof item[field] !== "string") ||
    STAGES.some(stage => {
      const entry = item.modules?.[stage];
      return typeof item.profiles?.[stage] !== "string" || typeof entry?.content !== "string" ||
        !["pending", "accepted", "rejected"].includes(entry.decision) || typeof entry.stale !== "boolean";
    }) || (item.run !== null && (!item.run || typeof item.run.id !== "string" || !item.run.id.trim() ||
      !Number.isSafeInteger(item.run.blueprint_revision) || item.run.blueprint_revision < 1 || !Object.hasOwn(runLabels, item.run.status) ||
      (item.run.in_flight !== undefined && typeof item.run.in_flight !== "boolean") ||
      (item.run.requested_stage != null && !STAGES.includes(item.run.requested_stage)) ||
      (item.run.stage !== null && !STAGES.includes(item.run.stage)) || typeof item.run.error !== "string")) ||
    (item.published !== null && (!item.published?.modules || !Number.isSafeInteger(item.published.revision) || item.published.revision < 1 ||
      typeof item.published.created_at !== "string" || !Object.keys(item.published.modules).length ||
      Object.entries(item.published.modules).some(([key, value]) => !STAGES.some(stage => stage === key) || typeof value !== "string")))) {
    throw new Error("蓝图与当前作品或所选记录不符，或格式无效。");
  }
}
