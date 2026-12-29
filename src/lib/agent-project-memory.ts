export type MemoryScope = { novelId: string; profileId: string; profileRevision: number };
export type MemoryDraft = { content: string; enabled: boolean };
export type MemoryRecipient = { origin: string; model: string; api_format: "responses" | "chat_completions"; digest: string };
export type ProjectMemory = MemoryDraft & { revision: number; recipient: MemoryRecipient | null };
export type LongTermMemory = { revision: number; content: string; digest: string | null; shared: boolean };
export type ProfileMemoryScope = MemoryScope & { shared: boolean };

export const projectMemoryLimit = 4000;
export const longTermMemoryLimit = 2000;

function memoryPath(scope: MemoryScope, resource: "project-memory" | "memory-recipient" | "long-term-memory") {
  if (!scope.novelId || !scope.profileId) throw new Error("请先选择作品和 Agent 档案。");
  return `/agent-studio/agents/${encodeURIComponent(scope.profileId)}/${resource}?novel_id=${encodeURIComponent(scope.novelId)}`;
}

export function projectMemoryPath(scope: MemoryScope) {
  return memoryPath(scope, "project-memory");
}

export function memoryRecipientPath(scope: MemoryScope) {
  return memoryPath(scope, "memory-recipient");
}

export function longTermMemoryPath(scope: MemoryScope) {
  return memoryPath(scope, "long-term-memory");
}

export function longTermProblem(content: string) {
  if (Array.from(content).length > longTermMemoryLimit) return "长期记忆不能超过 2000 字。";
  if (content.includes("\u0000")) return "请移除无效字符。";
  return "";
}

export function longTermUpdate(content: string, revision: number, scope: ProfileMemoryScope) {
  return { content: content.trim(), revision, profile_revision: scope.profileRevision, shared: scope.shared };
}

export function checkedLongTermMemory(scope: ProfileMemoryScope, value: unknown, expected?: ReturnType<typeof longTermUpdate>): LongTermMemory {
  const record = value as Partial<LongTermMemory> & { novel_id?: string; profile_id?: string; profile_revision?: number };
  if (!record || record.novel_id !== scope.novelId || record.profile_id !== scope.profileId
    || record.profile_revision !== scope.profileRevision || record.shared !== scope.shared || typeof record.shared !== "boolean") {
    throw new Error("作品、档案或共享范围已变化，请刷新后再核对长期记忆。");
  }
  const { content, revision, digest, shared } = record;
  if (typeof content !== "string" || longTermProblem(content) || content.trim() !== content
    || typeof revision !== "number" || !Number.isSafeInteger(revision) || revision < 0
    || (content ? !revision || typeof digest !== "string" || !/^[0-9a-f]{64}$/.test(digest) : digest !== null)) {
    throw new Error("长期记忆数据无效，请重新载入核对。");
  }
  if (expected && (revision !== expected.revision + 1 || content !== expected.content || shared !== expected.shared
    || scope.profileRevision !== expected.profile_revision)) {
    throw new Error("保存结果不一致，草稿已保留，请重新载入核对。");
  }
  return { content, revision, digest: digest ?? null, shared };
}

export function memoryProblem(draft: MemoryDraft, canEnable: boolean) {
  if (Array.from(draft.content).length > projectMemoryLimit) return "作品记忆不能超过 4000 字。";
  if (draft.content.includes("\u0000")) return "请移除无效字符。";
  if (draft.enabled && !draft.content.trim()) return "启用前请填写作品记忆。";
  if (draft.enabled && !canEnable) return "请先启用此档案并授权读取作品资料。";
  return "";
}

function validOrigin(origin: string) {
  if (!/^https?:\/\/[^\s/?#@%\\]+$/.test(origin) || /\p{C}/u.test(origin) || origin.endsWith(":")) return false;
  try {
    return new URL(origin).port !== "0";
  } catch {
    return false;
  }
}

function checkedRecipient(value: unknown): MemoryRecipient | null {
  if (value === null) return null;
  const recipient = value as Partial<MemoryRecipient>;
  if (!recipient || typeof recipient.origin !== "string" || !validOrigin(recipient.origin)
    || typeof recipient.model !== "string" || !recipient.model.trim() || /\p{C}/u.test(recipient.model)
    || Array.from(recipient.model).length > 120 || (recipient.api_format !== "responses" && recipient.api_format !== "chat_completions")
    || typeof recipient.digest !== "string" || !/^[0-9a-f]{64}$/.test(recipient.digest)) {
    throw new Error("模型接收端信息无效，请重新载入后核对。");
  }
  return { origin: recipient.origin, model: recipient.model, api_format: recipient.api_format, digest: recipient.digest };
}

export function memoryUpdate(draft: MemoryDraft, saved: ProjectMemory, profileRevision: number) {
  if (draft.enabled && !saved.recipient) throw new Error("请先核对有效的模型接收端。");
  return {
    content: draft.content.trim(), enabled: draft.enabled, revision: saved.revision, profile_revision: profileRevision,
    ...(draft.enabled && saved.recipient ? { recipient_digest: saved.recipient.digest } : {}),
  };
}

export function checkedMemoryDestination(scope: MemoryScope, value: unknown) {
  const record = value as { profile_id?: string; novel_id?: string; profile_revision?: number; recipient?: unknown };
  if (!record || record.novel_id !== scope.novelId || record.profile_id !== scope.profileId
    || record.profile_revision !== scope.profileRevision) throw new Error("作品或 Agent 档案已变化，请刷新档案后核对。");
  return checkedRecipient(record.recipient);
}

export function checkedProjectMemory(scope: MemoryScope, value: unknown, expected?: ReturnType<typeof memoryUpdate>): ProjectMemory {
  const recipient = checkedMemoryDestination(scope, value);
  const record = value as Partial<ProjectMemory>;
  const { content, enabled, revision } = record;
  if (typeof content !== "string" || typeof enabled !== "boolean" || typeof revision !== "number"
    || !Number.isSafeInteger(revision) || revision < 0 || (revision === 0 && (content || enabled))
    || (enabled && !recipient) || memoryProblem({ content, enabled }, true)) throw new Error("作品记忆数据无效，请重新载入核对。");
  if (expected && (revision !== expected.revision + 1 || enabled !== expected.enabled || content !== expected.content.trim()
    || (enabled && recipient?.digest !== expected.recipient_digest))) {
    throw new Error("保存结果不一致，草稿已保留，请重新载入核对。");
  }
  return { content, enabled, revision, recipient };
}
