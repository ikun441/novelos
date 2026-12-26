import type { AgentTeam, AgentTeamMember } from "@/lib/api";

export const TEAM_MEMBER_LIMIT = 64;

type DraftMember = Omit<AgentTeamMember, "position">;
export type AgentTeamDraft = Pick<AgentTeam, "name" | "description" | "leader_profile_id"> & {
  source: Pick<AgentTeam, "id" | "revision"> | null;
  members: DraftMember[];
};

export function teamDraft(team?: AgentTeam): AgentTeamDraft {
  return {
    source: team ? { id: team.id, revision: team.revision } : null,
    name: team?.name ?? "",
    description: team?.description ?? "",
    leader_profile_id: team?.leader_profile_id ?? null,
    members: [...(team?.members ?? [])]
      .sort((first, second) => first.position - second.position)
      .map(({ profile_id, name, role, responsibility, depends_on }) => ({
        profile_id, name, role, responsibility, depends_on: [...depends_on],
      })),
  };
}

export function teamPayload(novelId: string, draft: AgentTeamDraft) {
  return {
    novel_id: novelId,
    name: draft.name.trim(),
    description: draft.description.trim(),
    leader_profile_id: draft.leader_profile_id,
    members: draft.members.map(({ profile_id, responsibility, depends_on }) => ({
      profile_id, responsibility: responsibility.trim(), depends_on,
    })),
    ...(draft.source && { revision: draft.source.revision }),
  };
}

export function removeTeamMember(draft: AgentTeamDraft, profileId: string): AgentTeamDraft {
  return {
    ...draft,
    leader_profile_id: draft.leader_profile_id === profileId ? null : draft.leader_profile_id,
    members: draft.members.filter(member => member.profile_id !== profileId).map(member => ({
      ...member, depends_on: member.depends_on.filter(id => id !== profileId),
    })),
  };
}

export function moveTeamMember(draft: AgentTeamDraft, index: number, step: -1 | 1): AgentTeamDraft {
  const target = index + step;
  if (!draft.members[index] || !draft.members[target]) return draft;
  const members = [...draft.members];
  [members[index], members[target]] = [members[target], members[index]];
  return { ...draft, members };
}

export function teamSchedule(draft: AgentTeamDraft): { order: DraftMember[]; error: string } {
  const invalid = (error: string) => ({ order: [], error });
  if (!draft.members.length) return invalid("请至少添加一位成员。");
  if (draft.members.length > TEAM_MEMBER_LIMIT) return invalid(`团队最多可添加 ${TEAM_MEMBER_LIMIT} 位成员。`);
  const remaining = new Map(draft.members.map(member => [member.profile_id, member]));
  if (remaining.size !== draft.members.length) return invalid("团队成员不能重复。");
  if (draft.leader_profile_id !== null && !remaining.has(draft.leader_profile_id)) {
    return invalid("负责人必须是团队成员。");
  }
  for (const member of draft.members) {
    const dependencies = new Set(member.depends_on);
    if (dependencies.size !== member.depends_on.length) return invalid("同一成员的依赖不能重复。");
    if (dependencies.has(member.profile_id)) return invalid(`${member.name} 不能依赖自己。`);
    if (member.depends_on.some(id => !remaining.has(id))) return invalid("依赖只能指向团队成员。");
  }

  const order: DraftMember[] = [];
  while (remaining.size) {
    const pending = [...remaining.values()];
    const ready = pending.find(member => member.depends_on.every(id => !remaining.has(id)));
    if (!ready) {
      const path: DraftMember[] = [];
      let current = pending[0];
      while (!path.includes(current)) {
        path.push(current);
        const dependency = current.depends_on.find(id => remaining.has(id))!;
        current = remaining.get(dependency)!;
      }
      const cycle = [...path.slice(path.indexOf(current)), current].map(member => member.name);
      return invalid(`循环依赖：${cycle.join(" → ")}。请取消其中一项依赖。`);
    }
    order.push(ready);
    remaining.delete(ready.profile_id);
  }
  return { order, error: "" };
}
