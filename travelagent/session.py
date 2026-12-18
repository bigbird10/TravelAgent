"""SQLite storage for versioned workflow sessions."""

import hashlib
import json
import os
import sqlite3
from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
from uuid import uuid4

from .contracts.execution import ENGINE_VERSION, RUN_STATUSES
from .contracts.sessions import (
    AuthenticatedUser, CreateSessionRequest, PreferenceCategory, SessionBudgetSummary, SessionCursor, SessionPage,
    SessionScope, SessionSummary, SessionTripSummary,
)


_PROCESS_INSTANCE = uuid4().hex
CONTEXT_RETENTION_SECONDS = 7 * 24 * 60 * 60


class StaleState(Exception):
    """The session advanced since the caller loaded it."""


class RequestConflict(Exception):
    """An idempotency key is in use or was bound to a different request."""


class AccountConflict(Exception):
    """The normalized login name is already in use."""


class AccountUnavailable(Exception):
    """The account is missing or disabled."""


class PreferenceRevisionConflict(Exception):
    """A preference changed after the client loaded it."""


class SessionUnavailable(Exception):
    """The session does not exist in the caller's authorized scope."""


class DatabaseInUse(Exception):
    """Another process owns the database's deployment lock."""


@contextmanager
def exclusive_database(path):
    """Hold the deployment lock without initializing or modifying SQLite."""
    import fcntl

    canonical = Path(path).resolve()
    lock_path = canonical.with_name(canonical.name + ".lock")
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise DatabaseInUse("Stop the database's service before running this command") from None
        yield
    finally:
        os.close(fd)


def copy_database(source, target, prepare):
    """Publish a prepared SQLite snapshot without replacing the target."""
    source, target = Path(source).resolve(), Path(target).resolve()
    if source == target or target.exists():
        raise ValueError("Target must be a new database file separate from the source")
    with TemporaryDirectory(prefix=".travelagent-snapshot-", dir=target.parent) as work:
        snapshot = Path(work) / "snapshot.db"
        with (closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as reader,
              closing(sqlite3.connect(snapshot)) as writer):
            reader.backup(writer)
            # The published snapshot is a standalone file, including for WAL sources.
            writer.execute("PRAGMA journal_mode = DELETE")
        prepare(snapshot)
        snapshot.chmod(0o600)
        os.link(snapshot, target)


class Store:
    def __init__(self, path, *, clock=time, recover=True):
        self.path = path
        self._clock = clock
        self.capture_evaluation_facts = False
        self._owner = f"{os.getpid()}:{_PROCESS_INSTANCE}"
        self._request = ContextVar("session_request", default=None)
        with closing(self._connect()) as conn, conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    revision INTEGER NOT NULL,
                    payload TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS session_requests (
                    session_id TEXT NOT NULL,
                    request_key TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    owner TEXT,
                    response TEXT,
                    PRIMARY KEY (session_id, request_key)
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS verification_checkpoints (
                    session_id TEXT PRIMARY KEY,
                    revision INTEGER NOT NULL,
                    owner TEXT NOT NULL,
                    previous TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS session_context (
                    session_id TEXT PRIMARY KEY,
                    expires_at REAL NOT NULL,
                    summary TEXT,
                    tool_reference TEXT,
                    expired INTEGER NOT NULL DEFAULT 0,
                    needs_reverification INTEGER NOT NULL DEFAULT 0
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS context_tool_results (
                    session_id TEXT NOT NULL,
                    reference TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    PRIMARY KEY (session_id, reference)
                )
            """)
            self._init_execution_tables(conn)
            if recover:
                self._recover(conn)
                self._expire_context(conn, self._clock())

    def _connect(self):
        return sqlite3.connect(self.path)

    def _recover(self, conn):
        # The supported deployment has one serving process per database.
        conn.execute("BEGIN IMMEDIATE")
        checkpoints = conn.execute("""
            SELECT checkpoint.session_id, checkpoint.revision, checkpoint.previous, sessions.payload
            FROM verification_checkpoints AS checkpoint
            JOIN sessions ON sessions.session_id = checkpoint.session_id
                         AND sessions.revision = checkpoint.revision
            WHERE checkpoint.owner != ?
        """, (self._owner,)).fetchall()
        for session_id, revision, previous, current in checkpoints:
            attempt = json.loads(current).get("verification_attempt")
            if isinstance(attempt, dict):
                recovered = json.loads(previous)
                recovered.pop("verification_attempt", None)
                recovered["retry_verification"] = attempt
                previous = json.dumps(recovered, allow_nan=False)
            conn.execute("""
                UPDATE sessions SET revision = ?, payload = ?
                WHERE session_id = ? AND revision = ?
            """, (revision + 1, previous, session_id, revision))
        for (run_id, session_id, payload) in conn.execute(
            "SELECT run_id, session_id, payload FROM agent_runs WHERE status = 'running' AND owner != ?",
            (self._owner,),
        ).fetchall():
            run = json.loads(payload)
            state = self._read_state(conn, session_id)
            saved = self._write_state(conn, session_id, state['revision'], state)
            run.update(status='interrupted', revision=saved['revision'], updated_at=self._clock(), error_type='ProcessInterrupted')
            conn.execute("UPDATE agent_runs SET status = 'interrupted', payload = ? WHERE run_id = ?",
                         (self._json(run), run_id))
            for (call_id, tool_payload) in conn.execute(
                'SELECT tool_call_id, payload FROM agent_tools WHERE run_id = ?', (run_id,),
            ).fetchall():
                tool = json.loads(tool_payload)
                if tool['status'] == 'running':
                    tool.update(status='cancelled', finished_at=self._clock(), error_type='ProcessInterrupted')
                    conn.execute('UPDATE agent_tools SET payload = ? WHERE run_id = ? AND tool_call_id = ?',
                                 (self._json(tool), run_id, call_id))
        conn.execute("DELETE FROM verification_checkpoints WHERE owner != ?", (self._owner,))
        conn.execute("UPDATE session_requests SET owner = NULL WHERE owner != ?", (self._owner,))

    @staticmethod
    def _expire_context(conn, now):
        conn.execute("DELETE FROM agent_tool_results WHERE expires_at <= ?", (now,))
        conn.execute("DELETE FROM agent_provider_handles WHERE expires_at <= ?", (now,))
        conn.execute("""
            DELETE FROM context_tool_results WHERE session_id IN (
                SELECT session_id FROM session_context WHERE expired = 0 AND expires_at <= ?
            )
        """, (now,))
        conn.execute("""
            UPDATE session_context SET expired = 1, summary = NULL, tool_reference = NULL,
                needs_reverification = 1
            WHERE expired = 0 AND expires_at <= ?
        """, (now,))

    def purge_expired_context(self):
        with closing(self._connect()) as conn, conn:
            self._expire_context(conn, self._clock())

    def context_time(self):
        return self._clock()

    def context(self, session_id):
        now = self._clock()
        with closing(self._connect()) as conn:
            row = conn.execute("""
                SELECT expires_at, summary, tool_reference, expired, needs_reverification
                FROM session_context WHERE session_id = ?
            """, (session_id,)).fetchone()
        if row is None:
            return {"status": "empty"}
        expires_at, summary, reference, expired, needs_reverification = row
        if expired or expires_at <= now:
            if not expired:
                self.purge_expired_context()
            return {"status": "expired", "needs_reverification": True}
        return {
            "status": "active", "summary": json.loads(summary) if summary is not None else None,
            "tool_reference": reference, "needs_reverification": bool(needs_reverification),
            "expires_at": datetime.fromtimestamp(expires_at, timezone.utc).isoformat(),
        }

    def tool_result(self, session_id, reference):
        with closing(self._connect()) as conn:
            row = conn.execute("""
                SELECT result.payload FROM context_tool_results AS result
                JOIN session_context AS context ON context.session_id = result.session_id
                WHERE result.session_id = ? AND result.reference = ? AND context.expired = 0
                  AND context.expires_at > ?
            """, (session_id, reference, self._clock())).fetchone()
        return None if row is None else json.loads(row[0])

    def _save_context(self, conn, session_id, auxiliary):
        now = self._clock()
        self._expire_context(conn, now)
        expires_at = now + CONTEXT_RETENTION_SECONDS
        if auxiliary is None:
            conn.execute("""
                UPDATE session_context SET expires_at = ? WHERE session_id = ? AND expired = 0
            """, (expires_at, session_id))
            return
        summary = json.dumps(auxiliary["summary"], allow_nan=False) if "summary" in auxiliary else None
        reference = None
        if "tool_result" in auxiliary:
            reference = uuid4().hex
            conn.execute("""
                INSERT INTO context_tool_results (session_id, reference, payload) VALUES (?, ?, ?)
            """, (session_id, reference, json.dumps(auxiliary["tool_result"], allow_nan=False)))
        conn.execute("""
            INSERT INTO session_context (session_id, expires_at, summary, tool_reference)
            VALUES (?, ?, ?, ?)
            ON CONFLICT (session_id) DO UPDATE SET
                expires_at = excluded.expires_at,
                summary = coalesce(excluded.summary, session_context.summary),
                tool_reference = coalesce(excluded.tool_reference, session_context.tool_reference),
                expired = 0,
                needs_reverification = CASE WHEN excluded.tool_reference IS NULL
                    THEN session_context.needs_reverification ELSE 0 END
        """, (session_id, expires_at, summary, reference))

    @contextmanager
    def request(self, session_id, key, operation, payload):
        if key is None:
            yield None
            return
        content = json.dumps([operation, payload], sort_keys=True, separators=(",", ":"))
        fingerprint = hashlib.sha256(content.encode()).hexdigest()
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("""
                SELECT fingerprint, owner, response FROM session_requests
                WHERE session_id = ? AND request_key = ?
            """, (session_id, key)).fetchone()
            response = None
            if row is None:
                conn.execute("INSERT INTO session_requests VALUES (?, ?, ?, ?, NULL)",
                             (session_id, key, fingerprint, self._owner))
            else:
                saved_fingerprint, owner, response = row
                if fingerprint != saved_fingerprint:
                    raise RequestConflict("Idempotency key already used for different content")
                if owner is not None:
                    raise RequestConflict("Request is already in progress")
                if response is None:
                    conn.execute("""
                        UPDATE session_requests SET owner = ? WHERE session_id = ? AND request_key = ?
                    """, (self._owner, session_id, key))
        if response is not None:
            yield json.loads(response)
            return
        token = self._request.set((session_id, key))
        try:
            yield None
        finally:
            self._request.reset(token)
            with closing(self._connect()) as conn, conn:
                conn.execute("""
                    UPDATE session_requests SET owner = NULL
                    WHERE session_id = ? AND request_key = ? AND owner = ?
                """, (session_id, key, self._owner))

    def load(self, session_id):
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT revision, payload FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        if row is None:
            return {"revision": 0}
        revision, payload = row
        return {**json.loads(payload), "revision": revision}

    def save(self, session_id, expected_revision, state, *, checkpoint=False, rollback=False,
             user_action=False, auxiliary=None):
        next_revision = expected_revision + 1
        payload = json.dumps({**state, "revision": next_revision}, allow_nan=False)
        with closing(self._connect()) as conn, conn:
            if checkpoint:
                conn.execute("""
                    INSERT INTO verification_checkpoints
                    SELECT session_id, revision + 1, ?, payload FROM sessions
                    WHERE session_id = ? AND revision = ?
                """, (self._owner, session_id, expected_revision))
            if expected_revision == 0:
                result = conn.execute(
                    "INSERT OR IGNORE INTO sessions VALUES (?, ?, ?)",
                    (session_id, next_revision, payload),
                )
            else:
                result = conn.execute(
                    """
                    UPDATE sessions SET revision = ?, payload = ?
                    WHERE session_id = ? AND revision = ?
                    """,
                    (next_revision, payload, session_id, expected_revision),
                )
            if result.rowcount != 1:
                raise StaleState("Session revision does not match")
            if not checkpoint:
                conn.execute("DELETE FROM verification_checkpoints WHERE session_id = ?", (session_id,))
                if not rollback and user_action:
                    self._save_context(conn, session_id, auxiliary)
                request = self._request.get()
                if not rollback and request is not None and request[0] == session_id:
                    conn.execute("""
                        UPDATE session_requests SET response = ?, owner = NULL
                        WHERE session_id = ? AND request_key = ? AND owner = ?
                    """, (payload, session_id, request[1], self._owner))
        return json.loads(payload)

    @staticmethod
    def _init_execution_tables(conn):
        conn.execute("""CREATE TABLE IF NOT EXISTS agent_provider_handles (
            session_id TEXT NOT NULL, reference TEXT NOT NULL,
            expires_at REAL NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY(session_id, reference)
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS agent_events (
            event_id TEXT PRIMARY KEY, session_id TEXT NOT NULL,
            idempotency_key TEXT, fingerprint TEXT NOT NULL, run_id TEXT,
            payload TEXT NOT NULL, UNIQUE(session_id, idempotency_key)
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS agent_runs (
            run_id TEXT PRIMARY KEY, session_id TEXT NOT NULL,
            event_id TEXT NOT NULL UNIQUE, status TEXT NOT NULL,
            owner TEXT NOT NULL, payload TEXT NOT NULL
        )""")
        conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS agent_one_running
            ON agent_runs(session_id) WHERE status = 'running'""")
        conn.execute("""CREATE TABLE IF NOT EXISTS agent_run_diagnostics (
            run_id TEXT PRIMARY KEY, payload TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS agent_checkpoints (
            session_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, payload TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS agent_tools (
            session_id TEXT NOT NULL, run_id TEXT NOT NULL,
            tool_call_id TEXT NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY(run_id, tool_call_id)
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS agent_tool_results (
            session_id TEXT NOT NULL, reference TEXT NOT NULL,
            expires_at REAL NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY(session_id, reference)
        )""")

    @staticmethod
    def _json(value):
        return json.dumps(value, ensure_ascii=False, allow_nan=False)

    @staticmethod
    def _read_state(conn, session_id):
        row = conn.execute("SELECT revision, payload FROM sessions WHERE session_id = ?",
                           (session_id,)).fetchone()
        return {"revision": 0} if row is None else {**json.loads(row[1]), "revision": row[0]}

    def _write_state(self, conn, session_id, expected_revision, state):
        # Called inside BEGIN IMMEDIATE, shared by all phase-two mutations.
        if self._read_state(conn, session_id)["revision"] != expected_revision:
            raise StaleState("Session revision does not match")
        state = {**state, "revision": expected_revision + 1}
        conn.execute("""INSERT INTO sessions VALUES (?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET revision = excluded.revision,
                payload = excluded.payload""",
                     (session_id, state["revision"], self._json(state)))
        return state

    def check_event_scope(self, session_id, session_scope):
        """Phase one and two have no application account scope."""

    def saved_preferences_for_session(self, session_id, session_scope):
        return {}

    def _check_event_scope(self, conn, session_id, session_scope):
        """Subclasses may enforce ownership inside the event transaction."""

    def _record_event_activity(self, conn, session_id, accepted_at):
        """Subclasses may record activity in the event transaction."""

    def enqueue_event(self, session_id, expected_revision, event_type, payload, *,
                      idempotency_key=None, request_id=None, waiting_id=None, session_scope=None):
        """Durably accept an event. Exact keyed replay never advances revision."""
        content = self._json([event_type, payload, waiting_id])
        fingerprint = hashlib.sha256(json.dumps(json.loads(content), sort_keys=True,
                                                allow_nan=False).encode()).hexdigest()
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            self._check_event_scope(conn, session_id, session_scope)
            if idempotency_key is not None:
                row = conn.execute("""SELECT fingerprint, payload FROM agent_events
                    WHERE session_id = ? AND idempotency_key = ?""",
                                   (session_id, idempotency_key)).fetchone()
                if row:
                    if row[0] != fingerprint:
                        raise RequestConflict("Event key already used for different content")
                    return json.loads(row[1])
            state = self._read_state(conn, session_id)
            state = self._write_state(conn, session_id, expected_revision, state)
            event = {
                "event_id": uuid4().hex, "session_id": session_id, "type": event_type,
                "payload": payload, "idempotency_key": idempotency_key,
                "request_id": request_id, "waiting_id": waiting_id,
                "created_at": self._clock(), "accepted_revision": state["revision"], "run_id": None,
            }
            conn.execute("INSERT INTO agent_events VALUES (?, ?, ?, ?, NULL, ?)", (
                event["event_id"], session_id, idempotency_key, fingerprint, self._json(event),
            ))
            self._record_event_activity(conn, session_id, event["created_at"])
        return event

    def events(self, session_id):
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT payload FROM agent_events WHERE session_id = ? ORDER BY rowid",
                                (session_id,)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def start_run(self, session_id, event_id, expected_revision, *, engine_version=ENGINE_VERSION):
        """Consume an event and select its engine in the same transaction."""
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT payload FROM agent_events WHERE session_id = ? AND event_id = ?",
                               (session_id, event_id)).fetchone()
            if row is None:
                raise ValueError("Unknown event")
            event = json.loads(row[0])
            if event["run_id"]:
                return self._get_run(conn, session_id, event["run_id"])
            if conn.execute("SELECT 1 FROM agent_runs WHERE session_id = ? AND status = 'running'",
                            (session_id,)).fetchone():
                raise RequestConflict("Session already has a running execution")
            state = self._read_state(conn, session_id)
            now = self._clock()
            run = {
                "run_id": uuid4().hex, "session_id": session_id, "event_id": event_id,
                "request_id": event["request_id"], "engine_version": engine_version,
                "status": "running", "started_at": now, "updated_at": now,
                "revision": expected_revision + 1, "usage": {}, "error_type": None,
            }
            if self.capture_evaluation_facts:
                from .evaluation import FACT_VERSION, compare_intent
                versions = state.get('versions', [])
                if isinstance(versions, list):
                    numbers = [item['number'] for item in versions
                               if isinstance(item, dict) and type(item.get('number')) is int]
                    run['evaluation'] = {
                        'version': FACT_VERSION,
                        'pure_compare': compare_intent(event['type'], event['payload'], versions),
                        'initial_version': max(numbers, default=0) if len(numbers) == len(versions) else None,
                    }
            self._write_state(conn, session_id, expected_revision, {**state, "engine_version": engine_version})
            conn.execute("INSERT INTO agent_runs VALUES (?, ?, ?, ?, ?, ?)", (
                run["run_id"], session_id, event_id, "running", self._owner, self._json(run),
            ))
            event["run_id"] = run["run_id"]
            conn.execute("UPDATE agent_events SET run_id = ?, payload = ? WHERE event_id = ?",
                         (run["run_id"], self._json(event), event_id))
        return run

    @staticmethod
    def _get_run(conn, session_id, run_id):
        row = conn.execute("SELECT payload FROM agent_runs WHERE session_id = ? AND run_id = ?",
                           (session_id, run_id)).fetchone()
        return None if row is None else json.loads(row[0])

    def run(self, session_id, run_id=None):
        with closing(self._connect()) as conn:
            if run_id is not None:
                return self._get_run(conn, session_id, run_id)
            row = conn.execute("SELECT payload FROM agent_runs WHERE session_id = ? ORDER BY rowid DESC LIMIT 1",
                               (session_id,)).fetchone()
        return None if row is None else json.loads(row[0])

    def save_run_diagnostics(self, session_id, run_id, observations):
        with closing(self._connect()) as conn, conn:
            conn.execute("""INSERT INTO agent_run_diagnostics
                SELECT run_id, ? FROM agent_runs
                WHERE session_id = ? AND run_id = ? AND owner = ? AND status != 'running'
                ON CONFLICT(run_id) DO NOTHING""",
                         (self._json(observations), session_id, run_id, self._owner))

    def _running(self, conn, session_id, run_id):
        run = self._get_run(conn, session_id, run_id)
        if run is None or run["status"] != "running":
            raise StaleState("Execution is no longer running")
        return run

    def checkpoint(self, session_id):
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT payload FROM agent_checkpoints WHERE session_id = ?",
                               (session_id,)).fetchone()
        return None if row is None else json.loads(row[0])

    def commit_run(self, session_id, run_id, expected_revision, *, state=None, status="running",
                   waiting=None, agent_state=None, result=None, parent=None, usage=None, error_type=None,
                   tool_completion=None, tool_result_expires_at=None, preference_decision=None):
        """Atomically save business progress, a recovery point and optional itinerary.

        This enforces storage consistency only; model facts are saved as supplied.
        Terminal runs cannot write again. Keyed event replay reads existing records.
        """
        if status not in RUN_STATUSES:
            raise ValueError("Unknown run status")
        if ((status == "waiting_user" and waiting is None)
                or (waiting is not None and status not in {"running", "waiting_user"})):
            raise ValueError("Waiting status and interaction must be saved together")
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            run = self._running(conn, session_id, run_id)
            if tool_completion is not None:
                call_id, tool_result = tool_completion
                row = conn.execute('SELECT payload FROM agent_tools WHERE run_id = ? AND tool_call_id = ?',
                                   (run_id, call_id)).fetchone()
                if row is None or json.loads(row[0])['status'] != 'running':
                    raise StaleState('Tool call is not running')
                record = json.loads(row[0])
                reference = uuid4().hex
                now = self._clock()
                expires_at = now + CONTEXT_RETENTION_SECONDS
                if tool_result_expires_at is not None:
                    expires_at = min(expires_at, tool_result_expires_at)
                conn.execute('INSERT INTO agent_tool_results VALUES (?, ?, ?, ?)',
                             (session_id, reference, expires_at, self._json(tool_result)))
                record.update(status='completed', finished_at=now, result_reference=reference,
                              expires_at=expires_at)
                conn.execute('UPDATE agent_tools SET payload = ? WHERE run_id = ? AND tool_call_id = ?',
                             (self._json(record), run_id, call_id))
            previous = self._read_state(conn, session_id)
            next_state = {**previous, **(state or {}), "engine_version": run["engine_version"]}
            evaluation = run.get('evaluation') if self.capture_evaluation_facts else None
            if preference_decision is not None:
                scope, waiting_id, decision = preference_decision
                receipt, outcome, point = self._decide_preference(conn, session_id, scope, waiting_id, decision)
                next_state["agent_reply"] = receipt
                if evaluation is not None:
                    pending = point['waiting']['payload'].get('resume_trip')
                    if pending is None and not (state or {}).get('pending_preference_trip'):
                        pending = False
                    evaluation.update(preference_outcome=outcome, trip_pending=pending,
                                      original_event_id=point.get('event_id'),
                                      original_run_id=point.get('run_id'))
                if continuation := (state or {}).get("pending_preference_trip"):
                    next_state["pending_preference_trip"] = {**continuation, "receipt": next_state["agent_reply"]}
            # Only this operation appends versions; a stale caller cannot replace history.
            versions = previous.get("versions", [])
            next_state["versions"] = versions
            if result is not None:
                if parent is not None and not any(item["number"] == parent for item in versions):
                    raise StaleState("Parent itinerary does not exist")
                number = max((item["number"] for item in versions), default=0) + 1
                version = {"number": number, "parent": parent, "result": result,
                           "engine_version": run["engine_version"], "run_id": run_id}
                if evaluation is not None:
                    from .evaluation import budget_context
                    from .itinerary_evaluation import daily_context

                    request = previous.get('request', {})
                    version['evaluation_budget'] = budget_context(request)
                    version['evaluation_daily'] = daily_context(request, lambda: (
                        row[0] for row in conn.execute(
                            'SELECT payload FROM agent_events WHERE session_id=? ORDER BY rowid DESC LIMIT 32',
                            (session_id,))))
                next_state["versions"] = [*versions, version]
            if evaluation is not None and status in {'completed', 'waiting_user'}:
                from .evaluation import reply_facts
                receipt = (next_state['agent_reply'] if preference_decision is not None
                           else (previous.get('pending_preference_trip') or {}).get('receipt'))
                evaluation.update(reply_facts((state or {}).get('agent_reply', receipt), receipt))
                evaluation['trip_wait'] = bool(waiting and waiting.get('type') != 'preference_change')
            saved = self._write_state(conn, session_id, expected_revision, next_state)
            run.update(status=status, updated_at=self._clock(), revision=saved["revision"],
                       usage=run["usage"] if usage is None else usage, error_type=error_type)
            conn.execute("UPDATE agent_runs SET status = ?, payload = ? WHERE run_id = ?",
                         (status, self._json(run), run_id))
            old = conn.execute("SELECT payload FROM agent_checkpoints WHERE session_id = ?",
                               (session_id,)).fetchone()
            old = {} if old is None else json.loads(old[0])
            # Keep the last serializable SDK state when cancelling/failing without a new one.
            point = {
                "run_id": run_id, "event_id": run["event_id"], "revision": saved["revision"],
                "waiting": waiting, "agent_state": agent_state if agent_state is not None else old.get("agent_state"),
                "tool_references": [json.loads(row[0])["result_reference"] for row in conn.execute(
                    "SELECT payload FROM agent_tools WHERE session_id = ? ORDER BY rowid", (session_id,),
                ) if json.loads(row[0]).get("result_reference")],
            }
            conn.execute("""INSERT INTO agent_checkpoints VALUES (?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET run_id = excluded.run_id, payload = excluded.payload""",
                         (session_id, run_id, self._json(point)))
        return saved

    def begin_tool(self, session_id, run_id, name, arguments, *, tool_call_id=None):
        tool_call_id = tool_call_id or uuid4().hex
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            self._running(conn, session_id, run_id)
            row = conn.execute("SELECT payload FROM agent_tools WHERE run_id = ? AND tool_call_id = ?",
                               (run_id, tool_call_id)).fetchone()
            if row:
                record = json.loads(row[0])
                if record["name"] != name or record["arguments"] != arguments:
                    raise RequestConflict("Tool call ID already used for different content")
                return record
            record = {
                "tool_call_id": tool_call_id, "run_id": run_id, "name": name, "arguments": arguments,
                "status": "running", "started_at": self._clock(), "finished_at": None,
                "result_reference": None, "expires_at": None, "error_type": None,
            }
            conn.execute("INSERT INTO agent_tools VALUES (?, ?, ?, ?)",
                         (session_id, run_id, tool_call_id, self._json(record)))
        return record

    def finish_tool(self, session_id, run_id, tool_call_id, *, result=None,
                    status="completed", error_type=None):
        if status not in {"completed", "failed", "cancelled"}:
            raise ValueError("Unknown tool status")
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            self._running(conn, session_id, run_id)
            row = conn.execute("""SELECT payload FROM agent_tools
                WHERE session_id = ? AND run_id = ? AND tool_call_id = ?""",
                               (session_id, run_id, tool_call_id)).fetchone()
            if row is None:
                raise ValueError("Unknown tool call")
            record = json.loads(row[0])
            if record["status"] != "running":
                return record
            now = self._clock()
            if result is not None:
                reference = uuid4().hex
                expires_at = now + CONTEXT_RETENTION_SECONDS
                conn.execute("INSERT INTO agent_tool_results VALUES (?, ?, ?, ?)",
                             (session_id, reference, expires_at, self._json(result)))
                record.update(result_reference=reference, expires_at=expires_at)
            record.update(status=status, finished_at=now, error_type=error_type)
            conn.execute("UPDATE agent_tools SET payload = ? WHERE run_id = ? AND tool_call_id = ?",
                         (self._json(record), run_id, tool_call_id))
        return record

    def tool_records(self, session_id, run_id=None):
        with closing(self._connect()) as conn:
            rows = conn.execute("""SELECT payload FROM agent_tools WHERE session_id = ?
                AND (? IS NULL OR run_id = ?) ORDER BY rowid""", (session_id, run_id, run_id)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def read_agent_tool_result(self, session_id, reference):
        saved = self.read_agent_tool_result_with_expiry(session_id, reference)
        return saved[0] if saved is not None else None

    def read_agent_tool_result_with_expiry(self, session_id, reference):
        with closing(self._connect()) as conn, conn:
            conn.execute("DELETE FROM agent_tool_results WHERE expires_at <= ?", (self._clock(),))
            row = conn.execute("SELECT payload, expires_at FROM agent_tool_results WHERE session_id = ? AND reference = ?",
                               (session_id, reference)).fetchone()
        return None if row is None else (json.loads(row[0]), row[1])

    def candidate_note_sources(self, session_id, evidence_ids):
        if not evidence_ids:
            return {}
        with closing(self._connect()) as conn:
            rows = conn.execute("""
                SELECT json_extract(e.value, '$.id'), json_extract(e.value, '$.reference'),
                       json_extract(e.value, '$.data.note_id'), json_extract(e.value, '$.data.title')
                FROM agent_tool_results AS r, json_each(r.payload, '$.data.evidence') AS e
                WHERE r.session_id = ? AND r.expires_at > ?
                  AND (json_extract(r.payload, '$.data.note') IS NOT NULL
                       OR json_extract(r.payload, '$.data.image') IS NOT NULL
                       OR json_extract(r.payload, '$.data.notes') IS NOT NULL)
                  AND json_extract(e.value, '$.source') = 'xiaohongshu'
                  AND json_extract(e.value, '$.id') IN (SELECT value FROM json_each(?))
            """, (session_id, self._clock(), self._json(sorted(evidence_ids)))).fetchall()
        return {identity: {'source': 'xiaohongshu', 'reference': reference,
                           'data': {'note_id': note_id, 'title': title}}
                for identity, reference, note_id, title in rows}

    def save_provider_handle(self, session_id, payload):
        """Keep supplier detail handles private; never expose them in tool records."""
        reference = uuid4().hex
        with closing(self._connect()) as conn, conn:
            conn.execute("INSERT INTO agent_provider_handles (session_id, reference, expires_at, payload) VALUES (?, ?, ?, ?)", (
                session_id, reference, self._clock() + CONTEXT_RETENTION_SECONDS, self._json(payload),
            ))
        return reference

    def provider_handle(self, session_id, reference):
        with closing(self._connect()) as conn:
            row = conn.execute("""SELECT payload FROM agent_provider_handles
                WHERE session_id = ? AND reference = ? AND expires_at > ?""",
                               (session_id, reference, self._clock())).fetchone()
        return None if row is None else json.loads(row[0])


def _summary_amount(value) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _session_trip_summary(fields: str | None) -> SessionTripSummary:
    request, overview, budget, first_day, last_day = json.loads(fields) if fields else [None] * 5
    request, overview, budget = (value if isinstance(value, dict) else {} for value in (request, overview, budget))
    summary: SessionTripSummary = {}
    for field, fallback in (("start_date", first_day), ("end_date", last_day)):
        for value in (overview.get(field), request.get(field), fallback):
            if isinstance(value, str):
                try:
                    summary[field] = date.fromisoformat(value).isoformat()
                    break
                except ValueError:
                    continue

    for source, context in ((budget, overview), (request, request)):
        scope = context.get("budget_scope")
        amount = _summary_amount(source.get("budget_fen"))
        configured: SessionBudgetSummary = {"kind": "budget", "low_fen": amount, "high_fen": amount}
        if scope == "per_person" and (original := _summary_amount(context.get("budget_input_fen"))) is not None:
            amount = original
            configured.update(low_fen=amount, high_fen=amount, scope="per_person")
        elif scope in ("group", "per_person"):
            configured["scope"] = "group"
        if amount is not None:
            kind = source.get("budget_kind") or context.get("budget_kind")
            if kind in ("hard", "target"):
                configured["kind"] = kind
            summary["budget"] = configured
            return summary

    low = _summary_amount(budget.get("listed_total_fen"))
    high = _summary_amount(budget.get("listed_total_high_fen"))
    if low is not None or high is not None:
        summary["budget"] = {"kind": "listed_cost", "low_fen": low, "high_fen": high, "scope": "group"}
    elif (amount := _summary_amount(budget.get("total_group_fen"))) is not None:
        summary["budget"] = {"kind": "legacy_cost", "low_fen": amount, "high_fen": amount, "scope": "group"}
    else:
        low = _summary_amount(budget.get("total_low_fen"))
        high = _summary_amount(budget.get("total_high_fen"))
        if low is not None or high is not None:
            summary["budget"] = {"kind": "legacy_cost", "low_fen": low, "high_fen": high, "scope": "group"}
    return summary


class MultiUserStore(Store):
    """Account and session directory storage over the existing execution tables."""

    def __init__(self, path, *, clock=time, recover=True, provider_credential_environment=None,
                 capture_evaluation_facts=False):
        self.provider_credential_environment = provider_credential_environment or str(uuid4())
        # Install the directory before recovery calls the overridden state writer.
        super().__init__(path, clock=clock, recover=False)
        self.capture_evaluation_facts = capture_evaluation_facts
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY NOT NULL,
                    login_name TEXT NOT NULL UNIQUE,
                    password_record TEXT NOT NULL,
                    disabled INTEGER NOT NULL DEFAULT 0 CHECK (disabled IN (0, 1))
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS login_tokens (
                    token_digest TEXT PRIMARY KEY NOT NULL,
                    user_id TEXT NOT NULL REFERENCES users(user_id),
                    expires_at REAL NOT NULL
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS login_tokens_user ON login_tokens(user_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS login_tokens_expiry ON login_tokens(expires_at)")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS account_preferences (
                    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                    category TEXT NOT NULL,
                    value TEXT NOT NULL,
                    revision INTEGER NOT NULL DEFAULT 1,
                    PRIMARY KEY (user_id, category)
                )
            """)
            if not any(column[1] == "revision" for column in conn.execute("PRAGMA table_info(account_preferences)")):
                conn.execute("ALTER TABLE account_preferences ADD COLUMN revision INTEGER NOT NULL DEFAULT 1")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS session_directory (
                    session_id TEXT PRIMARY KEY NOT NULL REFERENCES sessions(session_id),
                    user_id TEXT NOT NULL REFERENCES users(user_id),
                    title TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    last_activity_at REAL NOT NULL,
                    UNIQUE(user_id, session_id)
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS session_directory_activity
                ON session_directory(user_id, last_activity_at DESC, session_id DESC)
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS session_creations (
                    user_id TEXT NOT NULL,
                    request_key TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    response TEXT NOT NULL,
                    PRIMARY KEY(user_id, request_key),
                    FOREIGN KEY(user_id, session_id) REFERENCES session_directory(user_id, session_id)
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS agent_runs_session ON agent_runs(session_id)")
            columns = conn.execute("PRAGMA table_info(agent_provider_handles)").fetchall()
            if not any(column[1] == "credential_environment" for column in columns):
                conn.execute("ALTER TABLE agent_provider_handles ADD COLUMN credential_environment TEXT")
        if recover:
            with closing(self._connect()) as conn, conn:
                self._recover(conn)
                self._expire_context(conn, self._clock())

    def _connect(self):
        conn = super()._connect()
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def create_account(self, login_name: str, password_record: str) -> AuthenticatedUser:
        """Store an already normalized login name and opaque derived password record."""
        user = AuthenticatedUser(str(uuid4()), login_name)
        with closing(self._connect()) as conn, conn:
            result = conn.execute("""
                INSERT INTO users (user_id, login_name, password_record) VALUES (?, ?, ?)
                ON CONFLICT(login_name) DO NOTHING
            """, (user.user_id, login_name, password_record))
            if result.rowcount != 1:
                raise AccountConflict("Login name already in use")
        return user

    def find_account(self, login_name: str) -> tuple[AuthenticatedUser, str, bool] | None:
        """Return identity, opaque password record and disabled flag for authentication."""
        with closing(self._connect()) as conn:
            row = conn.execute("""
                SELECT user_id, login_name, password_record, disabled FROM users WHERE login_name = ?
            """, (login_name,)).fetchone()
        return None if row is None else (AuthenticatedUser(row[0], row[1]), row[2], bool(row[3]))

    def update_account_credentials(self, login_name: str, *, password_record: str | None = None):
        """Replace the password or disable the account, revoking its tokens atomically."""
        with closing(self._connect()) as conn, conn:
            if password_record is None:
                updated = conn.execute("UPDATE users SET disabled = 1 WHERE login_name = ?", (login_name,))
            else:
                updated = conn.execute("UPDATE users SET password_record = ? WHERE login_name = ?",
                                       (password_record, login_name))
            if updated.rowcount != 1:
                raise AccountUnavailable("Account unavailable")
            conn.execute("DELETE FROM login_tokens WHERE user_id = (SELECT user_id FROM users WHERE login_name = ?)",
                         (login_name,))

    def save_login_token(self, user_id: str, password_record: str, token_digest: str, lifetime_seconds: int,
                         *, replace_digest: str | None = None) -> bool:
        with closing(self._connect()) as conn, conn:
            now = self._clock()
            conn.execute("DELETE FROM login_tokens WHERE expires_at <= ?", (now,))
            created = conn.execute("""
                INSERT INTO login_tokens (token_digest, user_id, expires_at)
                SELECT ?, user_id, ? FROM users WHERE user_id = ? AND password_record = ? AND disabled = 0
            """, (token_digest, now + lifetime_seconds, user_id, password_record))
            if created.rowcount != 1:
                return False
            if replace_digest is not None:
                conn.execute("DELETE FROM login_tokens WHERE token_digest = ?", (replace_digest,))
        return True

    def user_for_token(self, token_digest: str) -> AuthenticatedUser | None:
        with closing(self._connect()) as conn:
            row = conn.execute("""
                SELECT u.user_id, u.login_name FROM login_tokens AS t
                JOIN users AS u ON u.user_id = t.user_id AND u.disabled = 0
                WHERE t.token_digest = ? AND t.expires_at > ?
            """, (token_digest, self._clock())).fetchone()
        return None if row is None else AuthenticatedUser(*row)

    def revoke_login_token(self, token_digest: str):
        with closing(self._connect()) as conn, conn:
            conn.execute("DELETE FROM login_tokens WHERE token_digest = ?", (token_digest,))

    def account_preferences(self, user: AuthenticatedUser):
        with closing(self._connect()) as conn:
            return self._account_preferences(conn, user.user_id)

    @staticmethod
    def _account_preferences(conn, user_id):
        rows = conn.execute("""
            SELECT p.category, p.value, p.revision FROM account_preferences AS p
            JOIN users AS u ON u.user_id = p.user_id AND u.disabled = 0
            WHERE p.user_id = ? ORDER BY p.category
        """, (user_id,)).fetchall()
        return {
            "preferences": {category: value for category, value, _ in rows if value},
            "revisions": {category: revision for category, _, revision in rows},
        }

    def write_account_preference(self, user: AuthenticatedUser, category: PreferenceCategory,
                                 value: str | None, *, expected_revision: int):
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("SELECT 1 FROM users WHERE user_id = ? AND disabled = 0",
                                (user.user_id,)).fetchone():
                raise AccountUnavailable("Account unavailable")
            return self._write_preference(conn, user.user_id, category, value, expected_revision)

    @staticmethod
    def _write_preference(conn, user_id, category, value, expected_revision):
        # An empty value retains only the latest revision after deletion.
        value = value or ""
        current, revision = conn.execute("""
            SELECT value, revision FROM account_preferences WHERE user_id = ? AND category = ?
        """, (user_id, category)).fetchone() or ("", 0)
        if revision != expected_revision:
            raise PreferenceRevisionConflict("Preference changed")
        if value == current:
            return revision
        revision += 1
        conn.execute("""
            INSERT INTO account_preferences (user_id, category, value, revision) VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id, category) DO UPDATE SET value = excluded.value, revision = excluded.revision
        """, (user_id, category, value, revision))
        return revision

    def _decide_preference(self, conn, session_id, scope, waiting_id, decision):
        self._check_event_scope(conn, session_id, scope)
        row = conn.execute("SELECT payload FROM agent_checkpoints WHERE session_id = ?", (session_id,)).fetchone()
        point = json.loads(row[0]) if row else {}
        waiting = point.get("waiting") or {}
        if waiting.get("type") != "preference_change" or waiting["waiting_id"] != waiting_id:
            raise StaleState("Preference confirmation no longer pending")
        if decision == "reject":
            return "已取消这次长期偏好变更。", "rejected", point
        if decision != "approve":
            raise ValueError("Unknown preference decision")
        proposal = waiting["payload"]
        try:
            self._write_preference(conn, scope.user_id, proposal["category"], proposal["new_value"],
                                   proposal["expected_revision"])
        except PreferenceRevisionConflict:
            return "这条偏好已在别处更新。本次变更未保存，请查看最新偏好后重新提出。", "conflict", point
        receipt = {"remember": "已保存长期偏好。", "update": "已修改长期偏好。",
                   "forget": "已删除长期偏好。"}[proposal["operation"]]
        return receipt, "applied", point

    def preference_snapshot_for_session(self, session_id, scope):
        with closing(self._connect()) as conn:
            self._check_event_scope(conn, session_id, scope)
            return self._account_preferences(conn, scope.user_id)

    def saved_preferences_for_session(self, session_id, session_scope):
        if session_scope is None or session_scope.session_id != session_id:
            return {}
        with closing(self._connect()) as conn:
            return dict(conn.execute("""
                SELECT p.category, p.value FROM session_directory AS d
                JOIN users AS u ON u.user_id = d.user_id AND u.disabled = 0
                JOIN account_preferences AS p ON p.user_id = d.user_id
                WHERE d.session_id = ? AND d.user_id = ? AND p.value <> '' ORDER BY p.category
            """, (session_id, session_scope.user_id)))

    def create_session(self, user: AuthenticatedUser, request: CreateSessionRequest) -> SessionSummary:
        key = request.idempotency_key
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("SELECT 1 FROM users WHERE user_id = ? AND disabled = 0",
                                (user.user_id,)).fetchone():
                raise AccountUnavailable("Account unavailable")
            if key is not None:
                existing = conn.execute("""
                    SELECT response FROM session_creations WHERE user_id = ? AND request_key = ?
                """, (user.user_id, key)).fetchone()
                if existing is not None:
                    return json.loads(existing[0])

            session_id = str(uuid4())
            now = self._clock()
            summary: SessionSummary = {
                "session_id": session_id, "title": "新行程", "created_at": now,
                "last_activity_at": now, "status": "new",
            }
            conn.execute("INSERT INTO sessions VALUES (?, 0, ?)", (session_id, self._json({"revision": 0})))
            conn.execute("""
                INSERT INTO session_directory (session_id, user_id, title, created_at, last_activity_at)
                VALUES (?, ?, ?, ?, ?)
            """, (session_id, user.user_id, summary["title"], now, now))
            if key is not None:
                conn.execute("INSERT INTO session_creations VALUES (?, ?, ?, ?)",
                             (user.user_id, key, session_id, self._json(summary)))
        return summary

    def list_sessions(self, user: AuthenticatedUser, *, cursor: SessionCursor | None = None,
                      limit: int = 20) -> SessionPage:
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Session page size must be between 1 and 100")
        query = """
            SELECT d.session_id, d.title, d.created_at, d.last_activity_at, COALESCE((
                SELECT r.status FROM agent_runs AS r
                WHERE r.session_id = d.session_id ORDER BY r.rowid DESC LIMIT 1
            ), 'new'), CASE WHEN json_valid(s.payload) THEN json_extract(
                s.payload, '$.request', '$.versions[#-1].result.overview', '$.versions[#-1].result.budget',
                '$.versions[#-1].result.days[0].date', '$.versions[#-1].result.days[#-1].date'
            ) END
            FROM session_directory AS d
            JOIN users AS u ON u.user_id = d.user_id AND u.disabled = 0
            JOIN sessions AS s ON s.session_id = d.session_id
            WHERE d.user_id = ?
        """
        parameters = [user.user_id]
        if cursor is not None:
            query += " AND (d.last_activity_at, d.session_id) < (?, ?)"
            parameters.extend((cursor.last_activity_at, cursor.session_id))
        query += " ORDER BY d.last_activity_at DESC, d.session_id DESC LIMIT ?"
        parameters.append(limit + 1)
        with closing(self._connect()) as conn:
            rows = conn.execute(query, parameters).fetchall()
        items: list[SessionSummary] = [
            {"session_id": row[0], "title": row[1], "created_at": row[2],
             "last_activity_at": row[3], "status": row[4]}
            for row in rows[:limit]
        ]
        for item, row in zip(items, rows):
            if summary := _session_trip_summary(row[5]):
                item["trip_summary"] = summary
        next_cursor = SessionCursor(items[-1]["last_activity_at"], items[-1]["session_id"]) if len(rows) > limit else None
        return SessionPage(items, next_cursor)

    def resolve_session(self, user: AuthenticatedUser, session_id: str) -> SessionScope | None:
        with closing(self._connect()) as conn:
            return self._owned_session(conn, user.user_id, session_id)

    @staticmethod
    def _owned_session(conn, user_id, session_id):
        row = conn.execute("""
            SELECT d.user_id, d.session_id FROM session_directory AS d
            JOIN users AS u ON u.user_id = d.user_id AND u.disabled = 0
            JOIN sessions AS s ON s.session_id = d.session_id
            WHERE d.user_id = ? AND d.session_id = ?
        """, (user_id, session_id)).fetchone()
        return None if row is None else SessionScope(*row)

    def check_event_scope(self, session_id, session_scope):
        with closing(self._connect()) as conn:
            self._check_event_scope(conn, session_id, session_scope)

    def _check_event_scope(self, conn, session_id, session_scope):
        if (session_scope is None or session_scope.session_id != session_id
                or self._owned_session(conn, session_scope.user_id, session_id) is None):
            raise SessionUnavailable("Session unavailable")

    def _record_event_activity(self, conn, session_id, accepted_at):
        conn.execute("""
            UPDATE session_directory SET last_activity_at = max(last_activity_at, ?) WHERE session_id = ?
        """, (accepted_at, session_id))

    def _write_state(self, conn, session_id, expected_revision, state):
        saved = super()._write_state(conn, session_id, expected_revision, state)
        request = saved.get("request")
        destination = request.get("destination") if isinstance(request, dict) else None
        if isinstance(destination, str) and destination.strip():
            title = destination.strip()
            conn.execute("UPDATE session_directory SET title = ? WHERE session_id = ? AND title <> ?",
                         (title, session_id, title))
        return saved

    def save_provider_handle(self, session_id, payload):
        reference = uuid4().hex
        with closing(self._connect()) as conn, conn:
            conn.execute("""
                INSERT INTO agent_provider_handles
                    (session_id, reference, expires_at, payload, credential_environment)
                VALUES (?, ?, ?, ?, ?)
            """, (session_id, reference, self._clock() + CONTEXT_RETENTION_SECONDS, self._json(payload),
                  self.provider_credential_environment))
        return reference

    def provider_handle(self, session_id, reference):
        with closing(self._connect()) as conn:
            row = conn.execute("""
                SELECT payload FROM agent_provider_handles
                WHERE session_id = ? AND reference = ? AND expires_at > ? AND credential_environment = ?
            """, (session_id, reference, self._clock(), self.provider_credential_environment)).fetchone()
        return None if row is None else json.loads(row[0])

    @staticmethod
    def migration_preview(path):
        source = Path(path).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(source, uri=True)) as conn:
            sessions = conn.execute("""
                SELECT s.session_id, d.user_id FROM sessions AS s
                LEFT JOIN session_directory AS d ON d.session_id = s.session_id
                ORDER BY s.session_id
            """).fetchall()
            users = conn.execute("SELECT user_id, login_name FROM users WHERE disabled = 0 ORDER BY login_name").fetchall()
        return {
            "sessions": [{"session_id": sid, "user_id": owner} for sid, owner in sessions],
            "users": [{"user_id": uid, "login_name": name} for uid, name in users],
        }

    def assign_legacy_sessions(self, assignments, *, bind_credential_environment=None):
        """Apply explicit ownership to the copied database in a single transaction."""
        added = existing = 0
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            for session_id, user_id in assignments.items():
                row = conn.execute("""
                    SELECT s.payload, d.user_id FROM sessions AS s
                    LEFT JOIN session_directory AS d ON d.session_id = s.session_id
                    WHERE s.session_id = ?
                """, (session_id,)).fetchone()
                if row is None:
                    raise SessionUnavailable(f"Unknown legacy session: {session_id}")
                if not conn.execute("SELECT 1 FROM users WHERE user_id = ? AND disabled = 0", (user_id,)).fetchone():
                    raise AccountUnavailable(f"Invalid target user: {user_id}")
                if row[1] is not None and row[1] != user_id:
                    raise RequestConflict(f"Existing ownership conflicts for session: {session_id}")
                if row[1] is None:
                    state = json.loads(row[0])
                    request = state.get("request")
                    destination = request.get("destination") if isinstance(request, dict) else None
                    title = destination.strip() if isinstance(destination, str) and destination.strip() else "新行程"
                    event_times = [json.loads(event[0])["created_at"] for event in conn.execute(
                        "SELECT payload FROM agent_events WHERE session_id = ?", (session_id,)
                    )]
                    created = min(event_times) if event_times else self._clock()
                    activity = max(event_times) if event_times else created
                    conn.execute("""
                        INSERT INTO session_directory (session_id, user_id, title, created_at, last_activity_at)
                        VALUES (?, ?, ?, ?, ?)
                    """, (session_id, user_id, title, created, activity))
                    added += 1
                else:
                    existing += 1
                if bind_credential_environment is not None:
                    conn.execute("""
                        UPDATE agent_provider_handles SET credential_environment = ?
                        WHERE session_id = ? AND credential_environment IS NULL AND expires_at > ?
                    """, (bind_credential_environment, session_id, self._clock()))
        return {"assigned": added, "already_assigned": existing}
