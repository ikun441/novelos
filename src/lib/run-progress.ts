import type { Run } from "./api";

export function isRunActive(status: string) {
  return status === "queued" || status === "running";
}

export function reconcileRun(current: Run | null, incoming: Run): Run {
  if (!current) return incoming;
  if (incoming.novel_id !== current.novel_id) return current;
  if (current.id !== incoming.id) {
    return incoming.created_at > current.created_at ? incoming : current;
  }
  if (current.applied && !incoming.applied) return current;
  if (!isRunActive(current.status) && isRunActive(incoming.status)) return current;
  if (current.status === "running" && incoming.status === "queued") return current;
  if (current.status === "running" && incoming.status === "running") {
    const states = new Map(incoming.tasks.map(task => [task.id, task.status]));
    if (current.tasks.some(task => {
      const next = states.get(task.id);
      return !next || (task.status !== "queued" && next === "queued") || (!isRunActive(task.status) && isRunActive(next));
    })) return current;
  }
  return incoming.updated_at < current.updated_at ? current : incoming;
}

export type RunTaskProgress = {
  completed: number;
  failed: number;
  skipped: number;
  cancelled: number;
  terminal: number;
  remaining: number;
};

export function summarizeRunTaskProgress(statuses: readonly string[]): RunTaskProgress {
  const completed = statuses.filter((status) => status === "completed").length;
  const failed = statuses.filter((status) => status === "failed").length;
  const skipped = statuses.filter((status) => status === "skipped").length;
  const cancelled = statuses.filter((status) => status === "cancelled").length;
  const terminal = completed + failed + skipped + cancelled;

  return {
    completed,
    failed,
    skipped,
    cancelled,
    terminal,
    remaining: statuses.length - terminal,
  };
}
