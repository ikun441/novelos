export type AgentAvatarSource = { id: string; revision: number };
export type AgentAvatarSaved = AgentAvatarSource & { avatar_url: string | null; updated_at: string };

export function checkedAgentAvatar(source: AgentAvatarSource, value: unknown): AgentAvatarSaved {
  if (!value || typeof value !== "object") throw new Error("头像保存回执无效，请重新载入档案核对。");
  const saved = value as Record<string, unknown>;
  const avatar = saved.avatar_url;
  if (saved.id !== source.id || !Number.isSafeInteger(saved.revision) || saved.revision !== source.revision + 1
    || typeof saved.updated_at !== "string" || !saved.updated_at
    || (avatar !== null && (typeof avatar !== "string" || avatar.length > 500000 || !/^data:image\/webp;base64,[A-Za-z0-9+/]+={0,2}$/.test(avatar)))) {
    throw new Error("头像保存回执不一致，请重新载入档案核对。");
  }
  return { id: source.id, revision: saved.revision as number, avatar_url: avatar as string | null, updated_at: saved.updated_at };
}

export async function readAgentAvatar(file: File, signal: AbortSignal): Promise<string> {
  if (!["image/png", "image/jpeg", "image/webp"].includes(file.type)) throw new Error("请选择 PNG、JPEG 或 WebP 图片。");
  if (!file.size || file.size > 2 * 1024 * 1024) throw new Error("头像须为非空图片，且不能超过 2 MB。");
  return new Promise((resolve, reject) => {
    if (signal.aborted) { reject(new DOMException("头像读取已取消。", "AbortError")); return; }
    const reader = new FileReader();
    const cleanup = () => { signal.removeEventListener("abort", cancel); };
    const cancel = () => { reader.abort(); cleanup(); reject(new DOMException("头像读取已取消。", "AbortError")); };
    reader.onload = () => { cleanup(); resolve(String(reader.result)); };
    reader.onerror = () => { cleanup(); reject(new Error("图片读取失败，请重新选择。")); };
    reader.onabort = () => { cleanup(); reject(new DOMException("头像读取已取消。", "AbortError")); };
    signal.addEventListener("abort", cancel, { once: true });
    try {
      reader.readAsDataURL(file);
    } catch {
      cleanup();
      reject(new Error("图片读取失败，请重新选择。"));
    }
  });
}
