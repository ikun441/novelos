import json
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import selectinload

from backend.app.models import Chapter, Run, Setting, WritingLog
from backend.app.repositories.writing import record_values
from backend.app.services.profile import DEFAULT_PROFILE


class SettingsRepository:
    def __init__(self, session):
        self.session = session

    def values(self):
        return dict(self.session.execute(select(Setting.key, Setting.value)).all())

    def save(self, changes):
        for key, value in changes.items():
            statement = insert(Setting).values(key=key, value=value)
            self.session.execute(statement.on_conflict_do_update(
                index_elements=[Setting.key], set_={"value": statement.excluded.value}
            ))


class ProfileRepository:
    def __init__(self, session, audit):
        self.session = session
        self.audit = audit

    def get(self):
        setting = self.session.get(Setting, "author_profile")
        return json.loads(setting.value) if setting else dict(DEFAULT_PROFILE)

    def update(self, nickname, avatar, expected_revision):
        setting = self.session.get(Setting, "author_profile")
        current = json.loads(setting.value) if setting else dict(DEFAULT_PROFILE)
        if current["revision"] != expected_revision:
            raise HTTPException(409, "作者资料已在其他窗口更新，请刷新后重试。")
        result = {"nickname": nickname, "avatar_url": avatar, "revision": expected_revision + 1}
        value = json.dumps(result, ensure_ascii=False)
        if setting is None:
            statement = insert(Setting).values(key="author_profile", value=value)
            statement = statement.on_conflict_do_nothing(index_elements=[Setting.key])
        else:
            statement = update(Setting).where(
                Setting.key == "author_profile", Setting.value == setting.value
            ).values(value=value).execution_options(synchronize_session=False)
        if self.session.execute(statement).rowcount != 1:
            raise HTTPException(409, "作者资料已在其他窗口更新，请刷新后重试。")
        if setting is not None:
            self.session.expire(setting)
        self.audit.record("profile.updated", "profile", "author", {"revision": result["revision"]})
        return result


class RunRepository:
    def __init__(self, session):
        self.session = session

    def recent(self, limit=30):
        runs = self.session.scalars(
            select(Run).options(selectinload(Run.tasks)).order_by(Run.created_at.desc()).limit(limit)
        )
        return [record_values(run) | {
            "tasks": [record_values(task) for task in sorted(run.tasks, key=lambda task: task.position)]
        } for run in runs]


class StatisticsRepository:
    def __init__(self, session):
        self.session = session

    def summary(self, today, daily_goal, novels):
        history = dict(self.session.execute(select(WritingLog.day, WritingLog.count)).all())
        week = [{"day": (today - timedelta(days=6-index)).isoformat(),
                 "count": history.get((today - timedelta(days=6-index)).isoformat(), 0)}
                for index in range(7)]
        streak = 0
        cursor = today if history.get(today.isoformat(), 0) else today - timedelta(days=1)
        while history.get(cursor.isoformat(), 0) > 0:
            streak += 1
            cursor -= timedelta(days=1)
        completed = self.session.scalar(select(func.count()).select_from(Chapter).where(
            Chapter.status == "已完成", Chapter.updated_at >= (today - timedelta(days=6)).isoformat()
        ))
        return {"today": history.get(today.isoformat(), 0), "goal": daily_goal, "week": week,
                "streak": streak, "completed_week": completed,
                "total_words": sum(novel["word_count"] for novel in novels),
                "total_chapters": sum(novel["chapter_count"] for novel in novels)}
