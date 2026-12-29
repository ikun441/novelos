export type MemoryScope = { novelId: string; profileId: string; profileRevision: number };
export type MemoryDraft = { content: string; enabled: boolean };
export type ProjectMemory = MemoryDraft & { revision: number };

export const projectMemoryLimit = 4000;

export function projectMemoryPath(scope: MemoryScope) {
  if (!scope.novelId || !scope.profileId) throw new Error("请先选择作品和 Agent 档案。");
  return `/agent-studio/agents/${encodeURIComponent(scope.profileId)}/project-memory?novel_id=${encodeURIComponent(scope.novelId)}`;
}

export function memoryProblem(draft: MemoryDraft, canEnable: boolean) {
  if (Array.from(draft.content).length > projectMemoryLimit) return "作品记忆不能超过 4000 字。";
  if (draft.content.includes("\u0000")) return "请移除无效字符。";
  if (draft.enabled && !draft.content.trim()) return "启用前请填写作品记忆。";
  if (draft.enabled && !canEnable) return "请先启用此档案并授权读取作品资料。";
  return "";
}

export function checkedProjectMemory(scope: MemoryScope, value: unknown, expected?: ProjectMemory): ProjectMemory {
  const record = value as Partial<ProjectMemory> & { profile_id?: string; novel_id?: string; profile_revision?: number };
  if (!record || record.novel_id !== scope.novelId || record.profile_id !== scope.profileId
    || record.profile_revision !== scope.profileRevision) throw new Error("作品或 Agent 档案已变化，请刷新档案后核对。");
  const { content, enabled, revision } = record;
  if (typeof content !== "string" || typeof enabled !== "boolean" || typeof revision !== "number"
    || !Number.isSafeInteger(revision) || revision < 0 || (revision === 0 && (content || enabled))
    || memoryProblem({ content, enabled }, true)) throw new Error("作品记忆数据无效，请重新载入核对。");
  if (expected && (revision !== expected.revision + 1 || enabled !== expected.enabled || content !== expected.content.trim())) {
    throw new Error("保存结果不一致，草稿已保留，请重新载入核对。");
  }
  return { content, enabled, revision };
}
