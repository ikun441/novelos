import json

from fastapi import HTTPException
from sqlalchemy import select, update

from backend.app.models import BookBlueprint, BookBlueprintRun, Novel
from backend.app.repositories.mutations import affected_rows
from backend.app.schemas.blueprints import STAGES, BlueprintCreate

ACTIVE = ("queued", "running", "paused", "interrupted")


def empty_modules():
    return {stage: {"content": "", "decision": "pending", "stale": False} for stage in STAGES}


class BlueprintRepository:
    def __init__(self, session, identifier, now, audit):
        self.session = session
        self.identifier = identifier
        self.now = now
        self.audit = audit

    def get(self, novel_id, blueprint_id, revision=None, *, idle=False):
        scope = (BookBlueprint.novel_id == novel_id, BookBlueprint.id == blueprint_id)
        if revision is not None:
            self.session.execute(update(BookBlueprint).where(
                *scope, BookBlueprint.revision == revision,
            ).values(revision=BookBlueprint.revision))
        blueprint = self.session.scalar(select(BookBlueprint).where(*scope).execution_options(populate_existing=True))
        if blueprint is None:
            raise HTTPException(404, "当前作品中不存在此整书蓝图。")
        if revision is not None and blueprint.revision != revision:
            raise HTTPException(409, "蓝图版本已变化，请刷新后比较。")
        if idle:
            self.ensure_idle(blueprint.id)
        return blueprint

    def _validate_novel(self, novel_id):
        if self.session.get(Novel, novel_id) is None:
            raise HTTPException(404, "作品不存在，或已被删除。")

    def latest_run(self, blueprint):
        return self.session.scalar(select(BookBlueprintRun).where(
            BookBlueprintRun.blueprint_id == blueprint.id, BookBlueprintRun.novel_id == blueprint.novel_id,
        ).order_by(BookBlueprintRun.created_at.desc(), BookBlueprintRun.id.desc()).limit(1))

    def view(self, blueprint):
        run = self.latest_run(blueprint)
        return {
            "id": blueprint.id, "novel_id": blueprint.novel_id, "revision": blueprint.revision,
            "name": blueprint.name, "idea": blueprint.idea, "synopsis": blueprint.synopsis,
            "world": blueprint.world, "characters": blueprint.characters,
            "requirements": blueprint.requirements, "profiles": json.loads(blueprint.profiles_json),
            "created_at": blueprint.created_at, "updated_at": blueprint.updated_at,
            "modules": json.loads(blueprint.modules_json),
            "run": None if run is None else {
                "id": run.id, "status": run.status, "stage": run.stage, "error": run.error,
                "in_flight": run.worker_id is not None, "requested_stage": run.requested_stage,
                "blueprint_revision": run.blueprint_revision,
            },
            "published": None if not blueprint.published_json else json.loads(blueprint.published_json),
        }

    def list(self, novel_id):
        self._validate_novel(novel_id)
        return [self.view(item) for item in self.session.scalars(select(BookBlueprint).where(
            BookBlueprint.novel_id == novel_id,
        ).order_by(BookBlueprint.updated_at.desc(), BookBlueprint.id))]

    def create(self, novel_id, payload: BlueprintCreate):
        self._validate_novel(novel_id)
        stamp = self.now()
        blueprint = BookBlueprint(
            id=self.identifier("blueprint"), novel_id=novel_id, revision=1,
            name=payload.name.strip(), idea=payload.idea, synopsis=payload.synopsis,
            world=payload.world, characters=payload.characters, requirements=payload.requirements,
            profiles_json=json.dumps(payload.profiles, ensure_ascii=False, sort_keys=True),
            modules_json=json.dumps(empty_modules(), ensure_ascii=False), published_json=None,
            created_at=stamp, updated_at=stamp,
        )
        self.session.add(blueprint)
        self.session.flush()
        self.audit.record("blueprint.created", "book_blueprint", blueprint.id, {"novel_id": novel_id})
        return self.view(blueprint)

    def update_profiles(self, blueprint, profiles):
        if json.loads(blueprint.profiles_json) == profiles:
            raise HTTPException(409, "阶段分工没有变化。")
        blueprint.profiles_json = json.dumps(profiles, ensure_ascii=False, sort_keys=True)
        blueprint.revision += 1
        blueprint.updated_at = self.now()
        self.audit.record("blueprint.profiles_updated", "book_blueprint", blueprint.id, {
            "novel_id": blueprint.novel_id, "revision": blueprint.revision,
        })

    def create_run(self, blueprint, stage, grants):
        stamp = self.now()
        blueprint.revision += 1
        blueprint.updated_at = stamp
        run = BookBlueprintRun(
            id=self.identifier("blueprint-run"), blueprint_id=blueprint.id, novel_id=blueprint.novel_id,
            blueprint_revision=blueprint.revision, grants_json=json.dumps(grants, ensure_ascii=False, sort_keys=True),
            requested_stage=stage, stage=stage or STAGES[0],
            status="queued", error="", worker_id=None, created_at=stamp, updated_at=stamp,
        )
        self.session.add(run)
        self.session.flush()
        self.audit.record("blueprint_run.started", "book_blueprint_run", run.id, {
            "novel_id": blueprint.novel_id, "blueprint_id": blueprint.id, "revision": blueprint.revision,
        })
        return run

    def ensure_idle(self, blueprint_id):
        if self.session.scalar(select(BookBlueprintRun.id).where(
            BookBlueprintRun.blueprint_id == blueprint_id, BookBlueprintRun.status.in_(ACTIVE),
        )):
            raise HTTPException(409, "该整书蓝图已有活动生成任务，请先处理或取消。")

    def claim(self, run_id):
        token = self.identifier("blueprint-worker")
        changed = self.session.execute(update(BookBlueprintRun).where(
            BookBlueprintRun.id == run_id, BookBlueprintRun.status == "queued", BookBlueprintRun.worker_id.is_(None),
        ).values(worker_id=token, status="running", updated_at=self.now()))
        return token if affected_rows(changed) == 1 else None

    def owned(self, run_id, token):
        changed = self.session.execute(update(BookBlueprintRun).where(
            BookBlueprintRun.id == run_id, BookBlueprintRun.worker_id == token,
            BookBlueprintRun.status.in_(("running", "paused")),
        ).values(updated_at=BookBlueprintRun.updated_at))
        return self.session.get(BookBlueprintRun, run_id) if affected_rows(changed) else None

    def save_run(self, run, **values):
        previous = run.status
        for key, value in values.items():
            setattr(run, key, value)
        run.updated_at = self.now()
        if previous != run.status:
            self.audit.record(f"blueprint_run.{run.status}", "book_blueprint_run", run.id, {
                "novel_id": run.novel_id, "revision": run.blueprint_revision, "status": run.status,
            })

    def update_modules(self, blueprint, stage, content, decision, *, generated=False):
        modules = json.loads(blueprint.modules_json)
        old = modules[stage]
        changed = old["content"] != content
        stale = old["stale"] and not changed and not generated and decision == "pending"
        modules[stage] = {"content": content, "decision": decision, "stale": stale}
        if changed or (old["decision"] == "rejected") != (decision == "rejected"):
            index = STAGES.index(stage)
            for downstream in STAGES[index + 1:]:
                if modules[downstream]["content"] and modules[downstream]["decision"] != "rejected":
                    modules[downstream]["stale"] = True
                    modules[downstream]["decision"] = "pending"
        blueprint.modules_json = json.dumps(modules, ensure_ascii=False)
        blueprint.revision += 1
        blueprint.updated_at = self.now()
        self.audit.record("blueprint.module_updated", "book_blueprint", blueprint.id, {
            "novel_id": blueprint.novel_id, "stage": stage, "revision": blueprint.revision,
        })

    def accept_all(self, blueprint):
        modules = json.loads(blueprint.modules_json)
        accepted = 0
        for entry in modules.values():
            if entry["content"].strip() and not entry["stale"] and entry["decision"] == "pending":
                entry["decision"] = "accepted"
                accepted += 1
        if not accepted:
            raise HTTPException(409, "没有可批量接受的待审阅模块。")
        blueprint.modules_json = json.dumps(modules, ensure_ascii=False)
        blueprint.revision += 1
        blueprint.updated_at = self.now()
        self.audit.record("blueprint.accepted_all", "book_blueprint", blueprint.id, {
            "novel_id": blueprint.novel_id, "revision": blueprint.revision,
        })

    def publish(self, blueprint, stages):
        modules = json.loads(blueprint.modules_json)
        selected = {}
        for stage in stages:
            entry = modules[stage]
            if not entry["content"].strip() or entry["stale"] or entry["decision"] != "accepted":
                raise HTTPException(409, "只能发布已接受且无需复核的非空模块。")
            selected[stage] = entry["content"]
        blueprint.revision += 1
        stamp = self.now()
        blueprint.published_json = json.dumps({"revision": blueprint.revision, "created_at": stamp, "modules": selected}, ensure_ascii=False)
        blueprint.updated_at = stamp
        self.audit.record("blueprint.published", "book_blueprint", blueprint.id, {
            "novel_id": blueprint.novel_id, "revision": blueprint.revision, "stages": list(selected),
        })

    def interrupt_stale_runs(self):
        for run in self.session.scalars(select(BookBlueprintRun).where(
            BookBlueprintRun.status.in_(("queued", "running")) |
            ((BookBlueprintRun.status == "paused") & BookBlueprintRun.worker_id.is_not(None)),
        )).all():
            self.save_run(run, status="interrupted", worker_id=None, error="服务中断，已保留已有模块，请确认后恢复。")
