import type { PlotNodeRecord } from "./api";

type CopySource = Pick<PlotNodeRecord, "novel_id" | "id" | "revision">;
type CopyResult = { status: "created"; id: string } | { status: "conflict" | "unknown" };

function validId(value: unknown): value is string {
  return typeof value === "string" && !!value.trim() && value !== "." && value !== ".." && !/[\p{Cc}\p{Cs}]/u.test(value);
}

export async function requestPlotNodeCopy(novelId: string, source: CopySource, signal: AbortSignal): Promise<CopyResult> {
  if (!validId(novelId) || source.novel_id !== novelId || !validId(source.id)) {
    throw new Error("请先选择当前作品中的节点。");
  }
  if (!Number.isSafeInteger(source.revision) || source.revision < 1) throw new Error("源节点版本无效，请重新载入剧情图。");

  const path = "/api/novels/" + encodeURIComponent(novelId) + "/plot-nodes/" + encodeURIComponent(source.id) + "/duplicate";
  const response = await fetch(path, {
    method: "POST", cache: "no-store", signal,
    headers: { "Content-Type": "application/json" }, body: JSON.stringify({ revision: source.revision }),
  }).catch(() => null);
  if (!response) return { status: "unknown" };
  if (response.status === 409) return { status: "conflict" };
  const result = await response.json().catch(() => null);
  if (!response.ok) {
    const message = result?.error?.message ?? result?.detail;
    throw new Error(typeof message === "string" && message ? message : "节点复制失败，请稍后重试。");
  }
  if (response.status !== 201 || result?.novel_id !== novelId || !validId(result.id) || result.id === source.id
    || !Number.isSafeInteger(result.revision) || result.revision < 1 || !Array.isArray(result.plot_lines)) {
    return { status: "unknown" };
  }
  return { status: "created", id: result.id };
}
