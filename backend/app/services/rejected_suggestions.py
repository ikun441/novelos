"""Suppress rejected suggestions for the same target unless verified excerpts add new evidence."""
import json
from unicodedata import category, normalize

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.decisions import DecisionLink, DecisionRecord
from backend.app.schemas.proposals import ProposalEvidence


def _normalized(value: str) -> str:
    visible = "".join(
        char for char in value
        if not char.isspace() and category(char) not in {"Cf", "Cc"}
        and char != "\u034f" and not "\ufe00" <= char <= "\ufe0f"
        and not "\U000e0100" <= char <= "\U000e01ef"
    )
    return "".join(normalize("NFKC", visible).casefold().split())


def _evidence_text(value: str) -> str:
    return "".join(char for char in _normalized(value) if char.isalnum())


def ensure_new_suggestion(
    session: Session, novel_id: str, target_id: str, suggested_content: str, evidence: list[ProposalEvidence],
    *, target_type: str = "chapter",
) -> None:
    statement = select(DecisionRecord.suggested_content, DecisionRecord.evidence_json).join(DecisionLink).where(
        DecisionRecord.novel_id == novel_id, DecisionRecord.status == "rejected",
        DecisionLink.novel_id == novel_id, DecisionLink.target_type == target_type, DecisionLink.target_id == target_id,
    ).execution_options(yield_per=16)
    suggestion = _normalized(suggested_content)
    unseen = {
        _evidence_text(item.excerpt) for item in evidence if item.source_type in {"chapter", "entity", "note"}
    }
    unseen.discard("")
    if unseen:
        proposal_text = _evidence_text(suggested_content)
        unseen = {excerpt for excerpt in unseen if excerpt not in proposal_text}
    for previous, snapshot in session.execute(statement):
        if _normalized(previous) != suggestion:
            continue
        if unseen:
            for item in json.loads(snapshot):
                if not isinstance(item, dict) or not isinstance(item.get("excerpt"), str):
                    continue
                known = _evidence_text(item["excerpt"])
                unseen = {excerpt for excerpt in unseen if excerpt not in known}
                if not unseen:
                    break
        if not unseen:
            raise HTTPException(409, "此建议已被作者否决，请修改建议或补充新的章节、设定或灵感原文证据。")
