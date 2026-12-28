import Image from "next/image";

export function AgentAvatar({ name, avatarUrl }: { name: string; avatarUrl?: string | null }) {
  return <span className="agent-studio-avatar avatar-violet" aria-hidden="true">
    {avatarUrl?.startsWith("data:image/webp;base64,")
      ? <Image src={avatarUrl} alt="" width={35} height={35} unoptimized />
      : Array.from(name)[0] || "A"}
  </span>;
}
