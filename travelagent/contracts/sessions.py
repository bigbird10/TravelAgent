"""Shared multi-user contracts for HTTP, execution and SQLite."""

from dataclasses import dataclass
from typing import Literal, NotRequired, TypedDict, get_args

from .execution import RunStatus


PreferenceCategory = Literal["transport", "lodging", "food", "pace", "accessibility", "avoid", "other"]
PREFERENCE_CATEGORIES = get_args(PreferenceCategory)
PREFERENCE_MAX_LENGTH = 160


def normalize_preference(value):
    if isinstance(value, str):
        value = value.strip()
        if 1 <= len(value) <= PREFERENCE_MAX_LENGTH and value.isprintable():
            return value
    raise ValueError("Invalid preference value")


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: str
    login_name: str


@dataclass(frozen=True)
class SessionScope:
    user_id: str
    session_id: str


@dataclass(frozen=True)
class CreateSessionRequest:
    """Creation has an empty body. Its optional key comes from the HTTP header."""

    idempotency_key: str | None = None

    def __post_init__(self):
        key = self.idempotency_key
        if key is not None and (not 1 <= len(key) <= 128 or any(not 33 <= ord(char) <= 126 for char in key)):
            raise ValueError("Invalid Idempotency-Key")


@dataclass(frozen=True)
class SessionCursor:
    """The exclusive lower bound for a page in descending activity order."""

    last_activity_at: float
    session_id: str


class SessionBudgetSummary(TypedDict):
    kind: Literal["hard", "target", "budget", "listed_cost", "legacy_cost"]
    low_fen: int | None
    high_fen: int | None
    scope: NotRequired[Literal["group", "per_person"]]


class SessionTripSummary(TypedDict, total=False):
    start_date: str
    end_date: str
    budget: SessionBudgetSummary


class SessionSummary(TypedDict):
    session_id: str
    title: str
    created_at: float
    last_activity_at: float
    status: RunStatus | Literal["new"]
    trip_summary: NotRequired[SessionTripSummary]


@dataclass(frozen=True)
class SessionPage:
    items: list[SessionSummary]
    next_cursor: SessionCursor | None
