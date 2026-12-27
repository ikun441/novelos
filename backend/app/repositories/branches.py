"""Versioned story experiments. The caller holds a single SQLite snapshot or write lock."""
from __future__ import annotations

import json
from typing import TYPE_CHECKING

from fastapi import HTTPException
from sqlalchemy import select

from backend.app.models import Novel, StoryBranch, StoryBranchVersion
from backend.app.schemas.branches import (
    Action, BranchCreate, BranchDetail, BranchEdit, BranchFork, BranchMerge, BranchRebase, BranchSummary, State,
)
from backend.app.services.branch_sources import apply_source, branch_targets, current_sources, snapshot_sources

if TYPE_CHECKING:
    from backend.app.core.unit_of_work import UnitOfWork


def _encode(records: list[dict]) -> str:
    return json.dumps(records, ensure_ascii=False, separators=(",", ":"))


def _key(item: dict) -> tuple[str, str]:
    return item["kind"], item["target_id"]


def _state(item: dict, current: dict | None) -> State:
    if current is None:
        return "missing"
    moved = item["base_revision"] != current["revision"] or item["base"] != current["content"]
    if item["draft"] == item["base"]:
        return "upstream" if moved else "unchanged"
    if item["draft"] == current["content"]:
        return "identical"
    return "conflict" if moved else "changed"


class BranchRepository:
    def __init__(self, work: UnitOfWork, identifier, now):
        self.work = work
        self.session = work.session
        self.identifier = identifier
        self.now = now

    def _require_novel(self, novel_id: str):
        if self.session.scalar(select(Novel.id).where(Novel.id == novel_id)) is None:
            raise HTTPException(404, "作品不存在，或已被删除。")

    def get(self, novel_id: str, branch_id: str, revision: int | None = None) -> StoryBranch:
        branch = self.session.scalar(select(StoryBranch).where(
            StoryBranch.novel_id == novel_id, StoryBranch.id == branch_id,
        ))
        if branch is None:
            raise HTTPException(404, "本书中找不到该分支。")
        if revision is not None and branch.revision != revision:
            raise HTTPException(409, "分支已在其他窗口更新，请刷新后重新核对。")
        return branch

    def options(self, novel_id: str) -> dict:
        return {"novel_id": novel_id, "targets": branch_targets(self.session, novel_id)}

    def list_branches(self, novel_id: str) -> dict:
        self._require_novel(novel_id)
        columns = [getattr(StoryBranch, field) for field in BranchSummary.model_fields]
        items = self.session.execute(select(*columns).where(StoryBranch.novel_id == novel_id).order_by(
            StoryBranch.updated_at.desc(), StoryBranch.id.desc(),
        )).mappings().all()
        return {"novel_id": novel_id, "items": items}

    def version(self, novel_id: str, branch_id: str, revision: int) -> dict:
        record = self.session.get(StoryBranchVersion, (novel_id, branch_id, revision))
        if record is None:
            raise HTTPException(404, "本书中找不到该分支版本。")
        return {"novel_id": novel_id, "branch_id": branch_id, "revision": revision, "items": json.loads(record.items_json)}

    def _items(self, branch: StoryBranch) -> list[dict]:
        return self.version(branch.novel_id, branch.id, branch.revision)["items"]

    def detail(self, branch: StoryBranch, items: list[dict] | None = None) -> BranchDetail:
        items = self._items(branch) if items is None else items
        current = current_sources(self.session, branch.novel_id, items)
        projected = []
        for item in items:
            source = current.get(_key(item))
            projected.append({
                **item, "state": _state(item, source), "current": source["content"] if source else None,
                "current_revision": source["revision"] if source else None,
            })
        version = StoryBranchVersion
        rows = self.session.execute(select(
            version.revision, version.action, version.created_at, version.targets_json,
        ).where(version.novel_id == branch.novel_id, version.branch_id == branch.id).order_by(version.revision.desc()))
        history = [{"revision": row.revision, "action": row.action, "created_at": row.created_at,
                    "targets": json.loads(row.targets_json)} for row in rows]
        return BranchDetail.model_validate({
            **BranchSummary.model_validate(branch).model_dump(), "items": projected,
            "edges": json.loads(branch.edges_json), "history": history,
        })

    def _append(self, branch: StoryBranch, action: Action, items: list[dict], selected: list[dict]) -> BranchDetail:
        if action not in ("created", "forked"):
            branch.revision += 1
            branch.updated_at = self.now()
        self.session.flush()
        targets = [{"kind": item["kind"], "target_id": item["target_id"]} for item in selected]
        self.session.add(StoryBranchVersion(
            novel_id=branch.novel_id, branch_id=branch.id, revision=branch.revision, action=action,
            items_json=_encode(items), targets_json=_encode(targets), created_at=branch.updated_at,
        ))
        self.work.audit.record(f"branch.{action}", "story_branch", branch.id, {
            "novel_id": branch.novel_id, "revision": branch.revision, "count": len(targets),
        })
        self.session.flush()
        return self.detail(branch, items)

    def _create(self, novel_id: str, name: str, items: list[dict], edges: str,
                parent: StoryBranch | None = None) -> BranchDetail:
        if self.session.scalar(select(StoryBranch.id).where(StoryBranch.novel_id == novel_id, StoryBranch.name == name)):
            raise HTTPException(409, "本书已有同名分支，请换个名称。")
        now = self.now()
        branch = StoryBranch(
            id=self.identifier("branch"), novel_id=novel_id, name=name, revision=1, item_count=len(items),
            edges_json=edges, parent_id=parent.id if parent else None, parent_revision=parent.revision if parent else None,
            created_at=now, updated_at=now,
        )
        self.session.add(branch)
        return self._append(branch, "forked" if parent else "created", items, items)

    def create(self, novel_id: str, payload: BranchCreate) -> BranchDetail:
        self._require_novel(novel_id)
        items, edges = snapshot_sources(self.session, novel_id, [target.model_dump() for target in payload.targets],
                                        payload.include_descendants)
        return self._create(novel_id, payload.name, items, _encode(edges))

    def fork(self, novel_id: str, branch_id: str, payload: BranchFork) -> BranchDetail:
        parent = self.get(novel_id, branch_id, payload.revision)
        return self._create(novel_id, payload.name, self._items(parent), parent.edges_json, parent)

    def edit(self, novel_id: str, branch_id: str, payload: BranchEdit) -> BranchDetail:
        branch = self.get(novel_id, branch_id, payload.revision)
        items = self._items(branch)
        index = {_key(item): item for item in items}
        changed = []
        for change in payload.changes:
            item = index.get(change.key)
            if not item:
                raise HTTPException(422, "只能修改当前分支已有的条目。")
            if item["draft"] != change.draft:
                item["draft"] = change.draft
                changed.append(item)
        if not changed:
            raise HTTPException(409, "实验稿没有改动。")
        return self._append(branch, "edited", items, changed)

    def apply(self, novel_id: str, branch_id: str, payload: BranchMerge | BranchRebase) -> BranchDetail:
        branch = self.get(novel_id, branch_id, payload.revision)
        items = self._items(branch)
        index = {_key(item): item for item in items}
        merging = isinstance(payload, BranchMerge)
        allowed = {"changed"} if merging else {"conflict", "upstream", "identical"}
        selected = []
        for target in payload.targets:
            if target.key not in index:
                raise HTTPException(422, "所选条目不属于此分支。")
            selected.append(index[target.key])
        current = current_sources(self.session, novel_id, selected)
        for target, item in zip(payload.targets, selected, strict=True):
            source = current.get(target.key)
            if not source or source["revision"] != target.current_revision or _state(item, source) not in allowed:
                raise HTTPException(409, "所选条目的正式版本或合并状态已变化，请刷新并重新核对。")
        for item in selected:
            if merging:
                item["base_revision"] = apply_source(self.work, novel_id, item)
                item["base"] = item["draft"]
            else:
                source = current[_key(item)]
                if item["draft"] == item["base"]:
                    item["draft"] = source["content"]
                item.update(base=source["content"], base_revision=source["revision"], title=source["title"])
        return self._append(branch, "merged" if merging else "rebased", items, selected)
