"""Transactional persistence for novel-scoped Agent teams."""
import json

from fastapi import HTTPException
from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session, selectinload

from backend.app.models import AgentProfile, AgentTeam, AgentTeamMember, Novel
from backend.app.repositories.mutations import affected_rows
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.agents import AgentTeamCreate, AgentTeamUpdate


class AgentTeamRepository:
    def __init__(self, session: Session, identifier, now, audit: AuditRepository):
        self.session = session
        self.identifier = identifier
        self.now = now
        self.audit = audit

    @staticmethod
    def view(team: AgentTeam) -> dict:
        return {
            "id": team.id, "novel_id": team.novel_id, "name": team.name,
            "description": team.description, "leader_profile_id": team.leader_profile_id,
            "members": [{
                "profile_id": member.profile_id,
                "name": member.profile.name,
                "role": member.profile.role,
                "responsibility": member.responsibility,
                "position": member.position,
                "depends_on": json.loads(member.depends_on_json),
            } for member in team.members],
            "revision": team.revision, "created_at": team.created_at,
            "updated_at": team.updated_at,
        }

    def get(self, team_id: str, novel_id: str) -> AgentTeam:
        team = self.session.scalar(
            select(AgentTeam).options(
                selectinload(AgentTeam.members).selectinload(AgentTeamMember.profile)
            ).where(AgentTeam.id == team_id, AgentTeam.novel_id == novel_id)
        )
        if team is None:
            raise HTTPException(404, "此作品中不存在该 Agent 团队。")
        return team

    def list(self, novel_id: str) -> list[dict]:
        if self.session.get(Novel, novel_id) is None:
            raise HTTPException(404, "作品不存在，或已被删除。")
        teams = self.session.scalars(
            select(AgentTeam).options(
                selectinload(AgentTeam.members).selectinload(AgentTeamMember.profile)
            ).where(AgentTeam.novel_id == novel_id).order_by(AgentTeam.updated_at.desc(), AgentTeam.id)
        )
        return [self.view(team) for team in teams]

    def _validate_members(self, novel_id: str, payload: AgentTeamCreate) -> dict[str, AgentProfile]:
        if self.session.get(Novel, novel_id) is None:
            raise HTTPException(404, "作品不存在，或已被删除。")
        member_ids = {member.profile_id for member in payload.members}
        profiles = list(self.session.scalars(select(AgentProfile).where(
            AgentProfile.id.in_(member_ids),
            or_(AgentProfile.novel_id.is_(None), AgentProfile.novel_id == novel_id),
        )))
        profiles_by_id = {profile.id: profile for profile in profiles}
        if set(profiles_by_id) != member_ids:
            raise HTTPException(422, "团队成员必须是全局档案或当前作品内的 Agent。")
        if payload.leader_profile_id is not None and payload.leader_profile_id not in member_ids:
            raise HTTPException(422, "团队负责人必须是团队成员。")
        dependencies = {member.profile_id: member.depends_on for member in payload.members}
        for profile_id, required_ids in dependencies.items():
            if profile_id in required_ids or set(required_ids) - member_ids:
                raise HTTPException(422, "任务依赖必须指向其他团队成员，且不能依赖自身或团队外 Agent。")
        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(profile_id: str) -> None:
            if profile_id in visiting:
                raise HTTPException(422, "Agent 团队任务依赖不能形成循环。")
            if profile_id in visited:
                return
            visiting.add(profile_id)
            for dependency_id in dependencies[profile_id]:
                visit(dependency_id)
            visiting.remove(profile_id)
            visited.add(profile_id)

        for profile_id in dependencies:
            visit(profile_id)
        return profiles_by_id

    def create(self, payload: AgentTeamCreate) -> dict:
        profiles_by_id = self._validate_members(payload.novel_id, payload)
        stamp = self.now()
        team = AgentTeam(
            id=self.identifier("agent-team"), novel_id=payload.novel_id,
            name=payload.name, description=payload.description,
            leader_profile_id=payload.leader_profile_id, revision=1,
            created_at=stamp, updated_at=stamp,
        )
        team.members = [AgentTeamMember(
            team_id=team.id, profile_id=member.profile_id, novel_id=team.novel_id,
            profile_novel_id=profiles_by_id[member.profile_id].novel_id,
            responsibility=member.responsibility, position=position,
            depends_on_json=json.dumps(member.depends_on, ensure_ascii=False, separators=(",", ":")),
        ) for position, member in enumerate(payload.members)]
        self.session.add(team)
        self.session.flush()
        self.audit.record("agent_team.created", "agent_team", team.id, {
            "novel_id": team.novel_id, "member_count": len(team.members),
            "leader_profile_id": team.leader_profile_id, "revision": team.revision,
        })
        return self.view(self.get(team.id, team.novel_id))

    def update(self, team_id: str, novel_id: str, payload: AgentTeamUpdate) -> dict:
        team = self.get(team_id, novel_id)
        if payload.novel_id != novel_id:
            raise HTTPException(422, "团队不能移动到其他作品。")
        profiles_by_id = self._validate_members(novel_id, payload)
        changed = self.session.execute(update(AgentTeam).where(
            AgentTeam.id == team.id, AgentTeam.novel_id == novel_id,
            AgentTeam.revision == payload.revision,
        ).values(
            name=payload.name, description=payload.description,
            leader_profile_id=payload.leader_profile_id,
            revision=AgentTeam.revision + 1, updated_at=self.now(),
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "Agent 团队已在其他窗口更新，请重新加载后再保存。")
        self.session.execute(delete(AgentTeamMember).where(AgentTeamMember.team_id == team.id))
        for position, member in enumerate(payload.members):
            self.session.add(AgentTeamMember(
                team_id=team.id, profile_id=member.profile_id, novel_id=novel_id,
                profile_novel_id=profiles_by_id[member.profile_id].novel_id,
                responsibility=member.responsibility,
                position=position,
                depends_on_json=json.dumps(member.depends_on, ensure_ascii=False, separators=(",", ":")),
            ))
        self.session.flush()
        self.session.expire_all()
        updated = self.get(team.id, novel_id)
        self.audit.record("agent_team.updated", "agent_team", team.id, {
            "novel_id": novel_id, "member_count": len(updated.members),
            "leader_profile_id": updated.leader_profile_id, "revision": updated.revision,
        })
        return self.view(updated)

    def delete(self, team_id: str, novel_id: str, revision: int) -> None:
        team = self.get(team_id, novel_id)
        changed = self.session.execute(delete(AgentTeam).where(
            AgentTeam.id == team.id, AgentTeam.novel_id == novel_id, AgentTeam.revision == revision,
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "Agent 团队已在其他窗口更新，请重新加载后再删除。")
        self.audit.record("agent_team.deleted", "agent_team", team.id, {
            "novel_id": novel_id, "revision": revision,
        })
