"""Shared persistent agent memory.

Agents write small, structured facts (requirements found, topics chosen, decisions
requested from humans, corrections applied). Other agents recall them by keyword
overlap and recency. Memory is scoped to one organisation and campaign so nothing
leaks between hiring processes, and it never stores candidate identity data.
"""
from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import AgentMemory
from .utils import dumps, loads, new_id, now_iso

_STOP = {
    "the", "and", "for", "with", "from", "that", "this", "into", "about", "role",
    "must", "have", "has", "our", "your", "will", "should", "which", "their",
}


def _keywords(text: str) -> set[str]:
    tokens = {
        token for token in re.findall(r"[a-z0-9][a-z0-9+.#-]{2,}", (text or "").lower())
        if token not in _STOP
    }
    return set(sorted(tokens)[:40])


def remember(
    db: Session,
    *,
    org_id: str,
    campaign_id: str,
    agent: str,
    key: str,
    value: Any,
    namespace: str = "fact",
    keywords: list[str] | None = None,
    importance: float = 0.5,
) -> AgentMemory:
    """Create or update one memory entry (idempotent per campaign, agent and key)."""
    key = (key or "").strip()[:160]
    if not key:
        raise ValueError("Memory keys must not be empty.")
    text = dumps(value) if not isinstance(value, str) else value
    words = {w.lower() for w in (keywords or [])} | _keywords(f"{key} {text[:600]}")
    row = db.scalar(
        select(AgentMemory).where(
            AgentMemory.campaign_id == campaign_id,
            AgentMemory.agent == agent,
            AgentMemory.namespace == namespace,
            AgentMemory.memo_key == key,
        )
    )
    if row is None:
        row = AgentMemory(
            id=new_id("mem_"), org_id=org_id, campaign_id=campaign_id, agent=agent,
            namespace=namespace, memo_key=key, created_at=now_iso(), updated_at=now_iso(),
        )
        db.add(row)
    row.value = text[:8000]
    row.keywords = ",".join(sorted(words))[:400]
    row.importance = max(0.0, min(float(importance), 1.0))
    row.updated_at = now_iso()
    db.flush()
    return row


def recall(
    db: Session,
    *,
    org_id: str,
    campaign_id: str,
    query: str = "",
    agent: str = "",
    limit: int = 8,
) -> list[dict]:
    """Return the most relevant memories: keyword overlap first, then importance."""
    rows = db.scalars(
        select(AgentMemory).where(
            AgentMemory.org_id == org_id,
            AgentMemory.campaign_id == campaign_id,
            *( [AgentMemory.agent == agent] if agent else []),
        )
    ).all()
    wanted = _keywords(query)
    scored = []
    for row in rows:
        words = set((row.keywords or "").split(","))
        overlap = len(wanted & words) / max(1, len(wanted)) if wanted else 0.0
        scored.append((overlap * 0.75 + float(row.importance) * 0.25, row))
    scored.sort(key=lambda item: item[0], reverse=True)
    out = []
    for score, row in scored[: max(1, limit)]:
        try:
            value = json.loads(row.value)
        except Exception:
            value = row.value
        out.append({
            "id": row.id, "agent": row.agent, "namespace": row.namespace,
            "key": row.memo_key, "value": value, "relevance": round(score, 3),
            "importance": row.importance, "created_at": row.created_at,
        })
        row.uses += 1
    db.flush()
    return out


def all_memory(db: Session, org_id: str, campaign_id: str) -> list[dict]:
    rows = db.scalars(
        select(AgentMemory).where(AgentMemory.org_id == org_id, AgentMemory.campaign_id == campaign_id)
        .order_by(AgentMemory.updated_at.desc())
    ).all()
    return [
        {"id": r.id, "agent": r.agent, "namespace": r.namespace, "key": r.memo_key,
         "value": loads(r.value, r.value), "importance": r.importance, "uses": r.uses,
         "updated_at": r.updated_at}
        for r in rows
    ]
