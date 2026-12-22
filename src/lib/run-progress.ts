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
