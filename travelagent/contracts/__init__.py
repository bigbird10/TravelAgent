"""JSON-compatible business and execution contracts."""

from typing import Any, TypedDict

from .execution import (
    AGENT_STATE_FORMAT, ENGINE_VERSION, AgentRuntime, AgentState, AgentTurn,
    EventHandler, RecoveryPoint, RunRecord, RunStatus, ToolHost, ToolRecord,
    ToolResult, UserEvent, WaitingInteraction,
)


class Evidence(TypedDict):
    source: str
    reference: str
    queried_at: str
    status: str
    data: dict[str, Any]


class Candidate(TypedDict):
    id: str
    name: str
    category: str
    reason: str
    evidence: list[Evidence]


class Selection(TypedDict):
    candidate_version: int
    candidate_ids: list[str]


CANDIDATE_CATEGORY_ALIASES = {
    'sight': 'attraction', 'sightseeing': 'attraction', '景点': 'attraction',
    'food': 'restaurant', 'dining': 'restaurant', '餐厅': 'restaurant', '餐饮': 'restaurant',
    'lodging': 'hotel', 'accommodation': 'hotel', '住宿': 'hotel', '酒店': 'hotel',
}


def candidate_for_display(candidate):
    """Normalize known category spellings without changing candidate identity."""
    return {**candidate, 'category': CANDIDATE_CATEGORY_ALIASES.get(candidate.get('category'), candidate.get('category'))}
