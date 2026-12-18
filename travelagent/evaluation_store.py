"""Read committed run facts and maintain a separate, local evaluation ledger."""

import hashlib
import json
import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from time import time

from .evaluation import FACT_VERSION, FINISHED, RULE_VERSIONS, SOURCE_FAILURES, assess, budget_facts, reply_facts
from .itinerary_evaluation import itinerary_facts
from .evaluation_metrics import METRIC_VERSION, itinerary_metrics, process_metrics

APPLICATION_ID = 0x54413745
REVIEW_REASONS = ('business_record', 'expected_branch', 'ambiguous_intent', 'missing_record',
                  'provider_status', 'execution_status')
OUTCOMES = ('product_issue', 'expected', 'supplier_failure', 'infrastructure_failure', 'insufficient')
FACT_KEYS = {
    'history_compare_write': ('pure_compare',),
    'daily_attraction_minimum': ('itineraries',),
    'independent_activity_overlap': ('itineraries',),
    'save_claim_without_write': ('save_claim', 'claimed_version'),
    'hard_budget_contradiction': ('budgets',),
    'preference_trip_stalled': ('preference_decision', 'preference_outcome', 'trip_pending', 'trip_wait',
                                'original_event_id', 'original_run_id', 'reply_empty', 'source_failure',
                                'tool_count', 'tool_activity_known'),
}


def json_object(value):
    try:
        decoded = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return decoded if isinstance(decoded, dict) else {}


def valid_number(value):
    return type(value) is int and value > 0


def run_versions(state, run, capture):
    versions = state.get('versions')
    if not isinstance(versions, list):
        return [], 'versions' not in state and capture.get('initial_version') == 0
    initial_version = capture.get('initial_version')
    attributed = []
    complete = True
    seen = set()
    for version in versions:
        if not isinstance(version, dict) or not valid_number(version.get('number')):
            complete = False
            continue
        number = version['number']
        if number in seen:
            complete = False
        seen.add(number)
        if version.get('run_id') == run:
            attributed.append(version)
        elif not isinstance(version.get('run_id'), str) and (
                type(initial_version) is not int or number > initial_version):
            complete = False
    if seen and max(seen) != len(seen):
        complete = False
    if type(initial_version) is int and initial_version > max(seen, default=0):
        complete = False
    return attributed, complete


class RunReader:
    def __init__(self, source):
        self.path = Path(source).resolve()

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True, timeout=0.15)) as conn:
            conn.execute('PRAGMA query_only=ON')
            conn.execute('BEGIN')
            yield conn

    def window(self, cursor, limit, end):
        with self.connect() as conn:
            tables = {name for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'agent_runs' not in tables:
                return 0, []
            if end is None:
                end = conn.execute('SELECT coalesce(max(rowid), 0) FROM agent_runs').fetchone()[0]
            rows = conn.execute('''SELECT rowid, run_id FROM agent_runs WHERE rowid > ? AND rowid <= ?
                                    ORDER BY rowid LIMIT ?''', (cursor, end, limit)).fetchall()
            return end, rows

    def snapshot(self, run_id, since, settle_seconds, now):
        with self.connect() as conn:
            tables = {name for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'agent_runs' not in tables:
                return None
            row = conn.execute('SELECT session_id, event_id, status, payload FROM agent_runs WHERE run_id=?',
                               (run_id,)).fetchone()
            if row is None or row[2] not in FINISHED:
                return None
            session_id, event_id, status, record = row
            run = json_object(record)
            started = run.get('started_at')
            if type(started) not in (int, float) or started < since:
                return None
            optional = [('agent_events', 'SELECT payload FROM agent_events WHERE session_id=? AND event_id=? AND run_id=?',
                         (session_id, event_id, run_id)),
                        ('sessions', 'SELECT payload FROM sessions WHERE session_id=?', (session_id,)),
                        ('agent_run_diagnostics', 'SELECT payload FROM agent_run_diagnostics WHERE run_id=?', (run_id,))]
            rows = [conn.execute(sql, args).fetchone() if table in tables else None for table, sql, args in optional]
            event_row, state_row, diagnostics_row = rows
            updated = run.get('updated_at')
            if (diagnostics_row is None and status in {'completed', 'waiting_user'}
                    and type(updated) in (int, float) and now < updated + settle_seconds):
                return None
            count = None
            if 'agent_tools' in tables:
                count = conn.execute('SELECT count(*) FROM agent_tools WHERE session_id=? AND run_id=?',
                                     (session_id, run_id)).fetchone()[0]
        # Decode and evaluate outside the short business read transaction.
        event = json_object(event_row[0]) if event_row else {}
        state = json_object(state_row[0]) if state_row else {}
        capture = run.get('evaluation')
        capture = capture if isinstance(capture, dict) and capture.get('version') == FACT_VERSION else {}
        versions, complete = run_versions(state, run_id, capture)
        complete = complete and bool(state_row) and bool(state)
        event_type = event.get('type')
        if event_type not in ('intake', 'reply', 'compare', 'selection', 'replacement', 'lodging',
                              'retry', 'reselect', 'continue', 'cancel', 'pace', 'delegation', 'fallback'):
            event_type = None
        payload = event.get('payload')
        decision = payload.get('preference_decision') if isinstance(payload, dict) else None
        diagnostics = None
        if diagnostics_row:
            try:
                diagnostics = json.loads(diagnostics_row[0])
            except (ValueError, TypeError):
                pass
        source_failure = None
        if isinstance(diagnostics, list):
            source_failure = any(isinstance(item, dict) and item.get('kind') in ('tool', 'provider_request')
                                 and any(item.get(key) in SOURCE_FAILURES for key in ('status', 'result_status')
                                         if isinstance(item.get(key), str))
                                 for item in diagnostics)
        fields = {key: capture[key] for key in ('pure_compare', 'preference_outcome', 'trip_pending',
                                                'trip_wait', 'original_event_id', 'original_run_id',
                                                'save_claim', 'claimed_version', 'reply_empty') if key in capture}
        if ('save_claim' not in fields and type(run.get('revision')) is int
                and state.get('revision') == run['revision'] and event_type and decision is None):
            fields.update(reply_facts(state.get('agent_reply')))
        usage = run.get('usage') or {}
        cancellation = usage.get('cancel_reason') if isinstance(usage, dict) else None
        return {
            **fields, 'run_id': run_id, 'event_id': event_id, 'session_id': session_id,
            'run_status': status, 'started_at': started, 'event_type': event_type, 'version_history_complete': complete,
            'versions': [{'number': item['number'], 'parent': item['parent'] if valid_number(item.get('parent')) else None}
                         for item in versions],
            'budgets': [budget_facts(item, include_upper=True) for item in versions],
            'itineraries': [itinerary_facts(item) for item in versions],
            'process': process_metrics(count, usage, diagnostics),
            'preference_decision': decision if decision in ('approve', 'reject') else None,
            'source_failure': source_failure, 'tool_count': count, 'tool_activity_known': count is not None,
            'mechanism': (cancellation if status == 'cancelled' and cancellation in ('user', 'replaced', 'external')
                          else status if status in ('failed', 'interrupted', 'cancelled') else None),
        }


def private_database(path, source=None):
    path = Path(path).resolve()
    if source is not None:
        source = Path(source).resolve()
        for suffix in ('', '-wal', '-shm', '-journal', '.lock'):
            protected = Path(str(source) + suffix)
            if path == protected or (path.exists() and protected.exists() and path.samefile(protected)):
                raise ValueError('Use a separate evaluation database')
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        if not path.is_file() or path.stat().st_mode & 0o077:
            raise ValueError('Evaluation database must be a private file')
    else:
        os.close(descriptor)
    return path


@contextmanager
def ledger(path, source=None):
    path = private_database(path, source)
    with closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=0.5)) as conn:
        conn.row_factory = sqlite3.Row
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            identifier = conn.execute('PRAGMA application_id').fetchone()[0]
            if identifier != APPLICATION_ID:
                if identifier or conn.execute("SELECT name FROM sqlite_master LIMIT 1").fetchone():
                    raise ValueError('File is not an evaluation database')
                conn.execute(f'PRAGMA application_id={APPLICATION_ID}')
            conn.execute('''CREATE TABLE IF NOT EXISTS scores (
                id INTEGER PRIMARY KEY, deployment TEXT NOT NULL, run_id TEXT NOT NULL, rule TEXT NOT NULL,
                rule_version INTEGER NOT NULL, fingerprint TEXT NOT NULL, status TEXT NOT NULL, reason TEXT NOT NULL,
                evidence TEXT NOT NULL, evaluated_at REAL NOT NULL,
                UNIQUE(deployment, run_id, rule, rule_version, fingerprint))''')
            conn.execute('''CREATE TABLE IF NOT EXISTS score_heads (
                deployment TEXT NOT NULL, run_id TEXT NOT NULL, rule TEXT NOT NULL, score_id INTEGER NOT NULL,
                PRIMARY KEY(deployment, run_id, rule))''')
            conn.execute('''CREATE TABLE IF NOT EXISTS reviews (
                id INTEGER PRIMARY KEY, score_id INTEGER NOT NULL REFERENCES scores(id),
                outcome TEXT NOT NULL, reason TEXT NOT NULL, contributor TEXT, reviewed_at REAL NOT NULL)''')
            conn.execute('CREATE INDEX IF NOT EXISTS review_by_score ON reviews(score_id, id)')
            conn.execute('''CREATE TABLE IF NOT EXISTS run_metrics (
                id INTEGER PRIMARY KEY, deployment TEXT NOT NULL, run_id TEXT NOT NULL,
                version INTEGER NOT NULL, fingerprint TEXT NOT NULL, payload TEXT NOT NULL,
                UNIQUE(deployment, run_id, version, fingerprint))''')
            conn.execute('''CREATE TABLE IF NOT EXISTS metric_heads (
                deployment TEXT NOT NULL, run_id TEXT NOT NULL, metric_id INTEGER NOT NULL,
                PRIMARY KEY(deployment, run_id))''')
        yield conn


def record_scores(conn, deployment, facts, now):
    created = 0
    with conn:
        for rule, version in RULE_VERSIONS.items():
            keys = ('run_id', 'event_id', 'session_id', 'event_type', 'run_status', 'mechanism',
                    'started_at', 'versions', 'version_history_complete', *FACT_KEYS[rule])
            evidence = {key: facts[key] for key in keys if key in facts}
            if rule == 'hard_budget_contradiction':
                evidence['budgets'] = [{key: value for key, value in budget.items() if key != 'upper_fen'}
                                       for budget in evidence['budgets']]
            if rule in ('daily_attraction_minimum', 'independent_activity_overlap'):
                dimension = 'daily' if rule == 'daily_attraction_minimum' else 'overlap'
                evidence['itineraries'] = [{key: value for key, value in plan.items()
                                           if key in {'number', 'missing', 'outside', dimension}}
                                          for plan in evidence['itineraries']]
            evidence['fact_version'] = FACT_VERSION
            encoded = json.dumps(evidence, sort_keys=True, separators=(',', ':'))
            fingerprint = hashlib.sha256(encoded.encode()).hexdigest()
            status, reason = assess(rule, facts)
            args = (deployment, facts['run_id'], rule, version, fingerprint)
            row = conn.execute('SELECT id FROM scores WHERE deployment=? AND run_id=? AND rule=? '
                               'AND rule_version=? AND fingerprint=?', args).fetchone()
            if row is None:
                score_id = conn.execute('INSERT OR IGNORE INTO scores (deployment, run_id, rule, rule_version, '
                                        'fingerprint, status, reason, evidence, evaluated_at) VALUES (?,?,?,?,?,?,?,?,?) '
                                        'RETURNING id', (*args, status, reason, encoded, now)).fetchone()
                if score_id is None:
                    score_id = conn.execute('SELECT id FROM scores WHERE deployment=? AND run_id=? AND rule=? '
                                            'AND rule_version=? AND fingerprint=?', args).fetchone()
                else:
                    created += 1
            else:
                score_id = row
            conn.execute('''INSERT INTO score_heads VALUES (?,?,?,?)
                            ON CONFLICT(deployment, run_id, rule) DO UPDATE SET score_id=excluded.score_id
                            WHERE score_heads.score_id != excluded.score_id
                              AND (SELECT rule_version FROM scores WHERE id=score_heads.score_id) <= ?''',
                         (*args[:3], score_id[0], version))
        payload = json.dumps(itinerary_metrics(facts), sort_keys=True, separators=(',', ':'))
        fingerprint = hashlib.sha256(payload.encode()).hexdigest()
        metric_key = (deployment, facts['run_id'], METRIC_VERSION, fingerprint)
        conn.execute('INSERT OR IGNORE INTO run_metrics(deployment,run_id,version,fingerprint,payload) VALUES (?,?,?,?,?)',
                     (*metric_key, payload))
        conn.execute('''INSERT INTO metric_heads
                        SELECT deployment,run_id,id FROM run_metrics
                        WHERE deployment=? AND run_id=? AND version=? AND fingerprint=?
                        ON CONFLICT(deployment, run_id) DO UPDATE SET metric_id=excluded.metric_id
                        WHERE metric_heads.metric_id != excluded.metric_id
                          AND (SELECT version FROM run_metrics WHERE id=metric_heads.metric_id) <= ?''',
                     (*metric_key, METRIC_VERSION))
    return created


def scan_batch(reader, conn, deployment, since, cursor=0, end=None, *, limit=32, settle_seconds=5, clock=time):
    end, rows = reader.window(cursor, limit, end)
    seen = created = 0
    for row_id, run_id in rows:
        now = clock()
        facts = reader.snapshot(run_id, since, settle_seconds, now)
        if facts is not None:
            created += record_scores(conn, deployment, facts, now)
            seen += 1
        cursor = row_id
    return (0 if cursor >= end or not rows else cursor), end, seen, created
