"""SDK-independent contracts for the phase-two agent and its host."""

from typing import TYPE_CHECKING, Any, Literal, NotRequired, Protocol, TypedDict

if TYPE_CHECKING:
    from .sessions import SessionScope


ENGINE_VERSION = "harness-v1"
AGENT_STATE_FORMAT = 1
RunStatus = Literal["running", "waiting_user", "completed", "failed", "cancelled", "interrupted"]
RUN_STATUSES = frozenset({"running", "waiting_user", "completed", "failed", "cancelled", "interrupted"})


class UserEvent(TypedDict):
    event_id: str
    session_id: str
    type: str
    payload: dict[str, Any]
    request_id: str | None
    idempotency_key: str | None
    waiting_id: str | None
    created_at: float
    accepted_revision: int
    run_id: str | None


class WaitingInteraction(TypedDict):
    waiting_id: str
    type: Literal["clarification", "candidates", "adjustment", "preference_change"]
    payload: dict[str, Any]


class AgentState(TypedDict):
    format_version: int
    engine_version: str
    data: dict[str, Any]


class RunRecord(TypedDict):
    run_id: str
    session_id: str
    engine_version: str
    event_id: str
    request_id: str | None
    status: RunStatus
    started_at: float
    updated_at: float
    revision: int
    usage: dict[str, Any]
    error_type: str | None


class ToolResult(TypedDict):
    status: str
    data: dict[str, Any]
    evidence_ids: list[str]
    missing: NotRequired[list[Any]]
    warnings: NotRequired[list[dict[str, Any]]]
    queried_at: str
    scope: dict[str, Any]
    validity: NotRequired[dict[str, Any]]
    result_reference: NotRequired[str]
    source: NotRequired[str]
    meta: NotRequired[dict[str, Any]]
    expires_at: NotRequired[float]
    waiting: NotRequired[WaitingInteraction]


class ToolRecord(TypedDict):
    tool_call_id: str
    run_id: str
    name: str
    arguments: dict[str, Any]
    status: Literal["running", "completed", "failed", "cancelled"]
    started_at: float
    finished_at: float | None
    result_reference: str | None
    expires_at: float | None
    error_type: str | None


class RecoveryPoint(TypedDict):
    run_id: str
    event_id: str
    revision: int
    waiting: WaitingInteraction | None
    agent_state: AgentState | None
    tool_references: list[str]


class ToolHost(Protocol):
    """A tool implementation receives only its current execution host."""

    session_id: str
    run_id: str

    async def invoke(self, name: str, arguments: dict[str, Any]) -> ToolResult: ...

    async def publish_waiting(self, interaction: WaitingInteraction) -> None: ...

    async def submit_itinerary(self, result: dict[str, Any], parent: int | None) -> int: ...


class AgentTurn(TypedDict):
    status: Literal["waiting_user", "completed"]
    agent_state: AgentState | None
    waiting: WaitingInteraction | None
    usage: dict[str, Any]
    reply: NotRequired[str]


class AgentRuntime(Protocol):
    async def execute(
        self, context: dict[str, Any], *, checkpoint: AgentState | None, tools: ToolHost,
    ) -> AgentTurn: ...


class EventHandler(Protocol):
    async def handle_event(
        self, session_id: str, event_type: str, payload: dict[str, Any], *,
        expected_revision: int, idempotency_key: str | None = None,
        request_id: str | None = None, waiting_id: str | None = None,
        session_scope: "SessionScope | None" = None,
    ) -> dict[str, Any]: ...
