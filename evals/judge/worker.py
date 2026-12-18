"""Run isolated subjective review jobs on the fixed synthetic samples."""

import argparse
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from time import time
from urllib.parse import urlsplit

from pydantic import ValidationError

from .rubric import (
    ACTIVITY_PROMPT_VERSION, Annotations, DIMENSIONS, EvidenceBindingError, MODEL, PROMPT_VERSION,
    TIMING_PROMPT_VERSION, WORKER_PROMPT_VERSIONS, additional_materials, materials, model_comparison_materials,
    render_packet, scope_materials, selective_review_materials, timing_materials, validate_annotations,
)
from .timing_evidence import load_activity_intervals, load_timing_facts
from travelagent.evaluation_store import ledger

CODEX_BACKEND = 'codex-exec-v1'
API_BACKEND = 'anthropic-api-v1'
FIXTURE_BACKEND = 'fixture-v1'
FIXTURE_MODEL = 'test-placeholder'
REVIEW_MODEL_ENV = 'TRAVELAGENT_REVIEW_MODEL_ID'
STRICT_OUTPUT_POLICY = 'strict'
UNSCORED_NULL_POLICY = 'unscored-null-v1'
OUTPUT_POLICIES = (STRICT_OUTPUT_POLICY, UNSCORED_NULL_POLICY)
INSTRUCTIONS = (
    '你是独立旅行行程评审。只依据以下合成材料，不读取文件，不调用工具。'
    '对当前样本的三个维度按约定提交包含 cases 数组的 JSON 对象。'
    '状态为 scored、insufficient 或 not_applicable，无分时 score 为 null。证据编号限于当前样本。\n\n'
)
API_FORMAT_INSTRUCTIONS = (
    '\n只输出符合以下 JSON Schema 的对象。禁止使用 Markdown 代码块。'
    '当 status 为 scored 时，score 必须为 1 至 5 的整数，evidence_ids 至少包含一项，missing 必须为 []。'
    '已评分但有扣分原因时，在 rationale 说明缺项。'
    '只有证据不足到无法给分时才用 insufficient，此时 score 为 null，missing 列出所需证据。'
    '使用 not_applicable 时 score 为 null，missing 为 []。\n'
)
REVIEW_FIELDS = {'cases', 'case_id', *DIMENSIONS, 'status', 'score', 'rationale', 'evidence_ids', 'missing'}
CONTRACT_FIELDS = {
    'scored_requires_score': 'score',
    'scored_requires_evidence': 'evidence_ids',
    'scored_requires_empty_missing': 'missing',
    'unscored_requires_null': 'score',
    'insufficient_requires_missing': 'missing',
}
SCHEMA_CODES = {
    'missing', 'extra_forbidden', 'literal_error', 'string_type', 'string_too_short', 'string_too_long',
    'list_type', 'int_type', 'greater_than_equal', 'less_than_equal', 'model_type', 'json_invalid',
}
UNSCORED_SCORE_FIELDS = {f'$.cases[0].{name}.score': name for name in DIMENSIONS}


class ReviewFailure(Exception):
    """A sanitized failure code suitable for the evaluation ledger."""


class AnthropicReviewer:
    def __init__(self, *, endpoint, approved_endpoint, api_key, model, temperature=None):
        try:
            url = urlsplit(endpoint)
            secure = (url.scheme == 'https' and url.hostname and url.port in (None, 443)
                      and url.username is None and url.password is None and not (url.query or url.fragment))
        except ValueError:
            secure = False
        if not secure or endpoint.rstrip('/') != approved_endpoint.rstrip('/'):
            raise ReviewFailure('api_endpoint_not_approved')
        if not api_key:
            raise ReviewFailure('api_key_missing')
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}', model):
            raise ReviewFailure('api_review_model_missing_or_invalid')
        if temperature is not None and (type(temperature) not in (float, int) or not 0 <= temperature <= 1):
            raise ReviewFailure('api_temperature_out_of_range')
        self.endpoint = endpoint.rstrip('/')
        self.api_key = api_key
        self.model = model
        self.temperature = float(temperature) if temperature is not None else None
        self.transport_audit = {}

    def __call__(self, prompt, timeout):
        self.transport_audit = {}
        return asyncio.run(self.request(prompt, timeout))

    async def audit_response(self, response):
        body = json.loads(response.request.content)
        self.transport_audit = {
            'http_status': response.status_code,
            'sent_temperature': 'temperature' in body,
            'temperature_on_wire': body.get('temperature'),
        }

    async def request(self, prompt, timeout):
        if os.environ.get('ANTHROPIC_CUSTOM_HEADERS') or os.environ.get('ANTHROPIC_LOG'):
            raise ReviewFailure('api_sdk_environment_override')
        import anthropic
        from httpx2 import AsyncHTTPTransport

        try:
            async with asyncio.timeout(timeout):
                async with anthropic.DefaultAsyncHttpxClient(
                    follow_redirects=False, trust_env=False, event_hooks={'response': [self.audit_response]},
                    transport=AsyncHTTPTransport(trust_env=False),
                ) as transport:
                    async with anthropic.AsyncAnthropic(
                        api_key=self.api_key, base_url=self.endpoint, timeout=timeout, max_retries=0,
                        http_client=transport, open_telemetry=False,
                    ) as client:
                        reply = await client.messages.create(
                            model=self.model, max_tokens=1800, thinking={'type': 'disabled'},
                            messages=[{'role': 'user', 'content': prompt}],
                            extra_body=None if self.temperature is None else {'temperature': self.temperature},
                        )
        except (TimeoutError, anthropic.APITimeoutError):
            raise ReviewFailure('timeout') from None
        except anthropic.APIConnectionError:
            raise ReviewFailure('api_connection_error') from None
        except anthropic.APIStatusError as failure:
            error = failure.body if isinstance(failure.body, dict) else {}
            details = error.get('error', error)
            if isinstance(details, dict) and isinstance(details.get('message'), str):
                self.transport_audit['server_error_mentions_temperature'] = (
                    'temperature' in details['message'].casefold()
                )
            raise ReviewFailure(f'api_http_{failure.status_code}') from None
        except (anthropic.APIError, ValueError):
            raise ReviewFailure('api_response_error') from None
        if getattr(reply, 'model', None) != self.model:
            raise ReviewFailure('api_response_model_mismatch')
        extras = getattr(reply, 'model_extra', None) or {}
        echoed = extras.get('temperature')
        self.transport_audit['response_model_matches'] = True
        self.transport_audit['response_echoes_temperature'] = 'temperature' in extras
        if type(echoed) in (int, float) and 0 <= echoed <= 1:
            self.transport_audit['echoed_temperature'] = echoed
        if not isinstance(getattr(reply, 'content', None), list):
            raise ReviewFailure('api_response_error')
        try:
            text = ''.join(block.text for block in reply.content if block.type == 'text').strip()
        except (AttributeError, TypeError):
            raise ReviewFailure('api_response_error') from None
        # Some compatible APIs return a single JSON code block even with plaintext instructions.
        fenced = re.fullmatch(r'```(?:json)?\s*\n(.*?)\n```', text, re.DOTALL | re.IGNORECASE)
        return fenced.group(1) if fenced else text


def review_with_codex(prompt, timeout):
    with TemporaryDirectory(prefix='phase7-review-worker-') as directory:
        working = Path(directory)
        schema = working / 'schema.json'
        result_path = working / 'result.json'
        schema.write_text(json.dumps(Annotations.model_json_schema()), encoding='utf-8')
        command = [
            'codex', 'exec', '--ephemeral', '--ignore-user-config', '--skip-git-repo-check',
            '--sandbox', 'read-only', '--disable', 'shell_tool', '--disable', 'plugins',
            '-c', 'approval_policy="never"', '-c', 'web_search="disabled"',
            '-c', 'model_reasoning_effort="low"', '-m', MODEL, '--json',
            '--output-schema', str(schema), '-o', str(result_path), '-',
        ]
        result = subprocess.run(command, cwd=working, input=prompt, text=True, capture_output=True,
                                timeout=timeout, check=False)
        if result.returncode != 0:
            if 'Operation not permitted' in result.stderr and 'failed to initialize' in result.stderr:
                raise ReviewFailure('cli_initialization_denied')
            raise ReviewFailure('cli_nonzero_exit')
        if not result_path.is_file():
            raise ReviewFailure('missing_output')
        with result_path.open('rb') as stream:
            return stream.read(65_537)


def fixture_output(case_id, evidence_ids):
    dimension = {'status': 'scored', 'score': 3, 'rationale': '合成测试替身输出',
                 'evidence_ids': evidence_ids[:1], 'missing': []}
    return json.dumps({'cases': [{'case_id': case_id, **dict.fromkeys(DIMENSIONS, dimension)}]})


def validate_result(raw, case_id, evidence_ids):
    if not isinstance(raw, (str, bytes)):
        return None, [{'stage': 'schema', 'field': '$', 'code': 'unsupported_output_type'}]
    if len(raw) > 65_536:
        return None, [{'stage': 'size', 'field': '$', 'code': 'output_too_large'}]
    try:
        result = validate_annotations(raw, {case_id: evidence_ids})[case_id]
    except ValidationError as failure:
        diagnostics = []
        for issue in failure.errors(include_url=False, include_context=False, include_input=False)[:12]:
            kind = issue['type']
            stage = 'json' if kind == 'json_invalid' else 'schema'
            path = '$'
            for item in issue['loc']:
                if type(item) is int:
                    path += f'[{item}]'
                else:
                    path += '.' + (item if item in REVIEW_FIELDS else '<unknown>')
            if kind in CONTRACT_FIELDS:
                stage = 'contract'
                path += '.' + CONTRACT_FIELDS[kind]
            code = kind if kind in SCHEMA_CODES or kind in CONTRACT_FIELDS else 'schema_invalid'
            diagnostics.append({'stage': stage, 'field': path, 'code': code})
        return None, diagnostics
    except EvidenceBindingError as failure:
        return None, [{'stage': 'binding', 'field': '$.' + failure.field, 'code': failure.code}]
    return result.model_dump_json(), []


def unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Ambiguous JSON key')
        result[key] = value
    return result


def reject_json_constant(_):
    raise ValueError('Invalid JSON constant')


def fill_unscored_null(raw, case_id, evidence_ids, diagnostics):
    if not diagnostics or any(
        item['stage'] != 'schema' or item['code'] != 'missing' or item['field'] not in UNSCORED_SCORE_FIELDS
        for item in diagnostics
    ):
        return None, [], []
    try:
        payload = json.loads(raw, object_pairs_hook=unique_json_object, parse_constant=reject_json_constant)
    except (ValueError, RecursionError):
        return None, [], [{'stage': 'json', 'field': '$', 'code': 'ambiguous_or_invalid_json'}]
    if len(payload['cases']) != 1:
        return None, [], [{'stage': 'binding', 'field': '$.cases.case_id', 'code': 'case_set_mismatch'}]
    row = payload['cases'][0]
    changes = []
    for item in diagnostics:
        field = item['field']
        dimension = row[UNSCORED_SCORE_FIELDS[field]]
        status = dimension.get('status')
        if ('score' in dimension or status not in ('insufficient', 'not_applicable')
                or (status == 'not_applicable' and dimension.get('missing') != [])):
            return None, [], []
        dimension['score'] = None
        changes.append({'field': field, 'code': 'missing_unscored_score_filled_null'})
    repaired = json.dumps(payload, ensure_ascii=False, separators=(',', ':'))
    result, remaining = validate_result(repaired, case_id, evidence_ids)
    return (result, changes, []) if result is not None else (None, [], remaining)


def claim(conn, identity, timeout, retry_failed):
    with conn:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute('''CREATE TABLE IF NOT EXISTS subjective_review_jobs (
            id INTEGER PRIMARY KEY, case_id TEXT NOT NULL, prompt_version TEXT NOT NULL,
            backend TEXT NOT NULL, model TEXT NOT NULL, evidence_sha256 TEXT NOT NULL,
            input_sha256 TEXT NOT NULL, result TEXT,
            UNIQUE (case_id, prompt_version, backend, model, evidence_sha256, input_sha256))''')
        conn.execute('''CREATE TABLE IF NOT EXISTS subjective_review_attempts (
            job_id INTEGER NOT NULL REFERENCES subjective_review_jobs(id), number INTEGER NOT NULL,
            started_at REAL NOT NULL, deadline REAL NOT NULL, finished_at REAL, error TEXT,
            PRIMARY KEY (job_id, number))''')
        conn.execute('''INSERT OR IGNORE INTO subjective_review_jobs
            (case_id, prompt_version, backend, model, evidence_sha256, input_sha256) VALUES (?,?,?,?,?,?)''', identity)
        job = conn.execute('''SELECT id, result FROM subjective_review_jobs
            WHERE case_id=? AND prompt_version=? AND backend=? AND model=? AND evidence_sha256=? AND input_sha256=?''',
                           identity).fetchone()
        if job['result'] is not None:
            return 'cached', job['id'], None
        previous = conn.execute('''SELECT * FROM subjective_review_attempts
            WHERE job_id=? ORDER BY number DESC LIMIT 1''', (job['id'],)).fetchone()
        now = time()
        if previous is not None:
            if previous['finished_at'] is None:
                if previous['deadline'] > now:
                    return 'in_progress', job['id'], None
                conn.execute('''UPDATE subjective_review_attempts SET finished_at=?, error='lease_expired'
                    WHERE job_id=? AND number=?''', (now, job['id'], previous['number']))
            elif not retry_failed:
                return previous['error'], job['id'], None
        attempt = previous['number'] + 1 if previous is not None else 1
        conn.execute('''INSERT INTO subjective_review_attempts (job_id, number, started_at, deadline)
            VALUES (?,?,?,?)''', (job['id'], attempt, now, now + timeout + 15))
        return 'claimed', job['id'], attempt


def finish(conn, job, attempt, result, error, diagnostics, output_audit):
    with conn:
        changed = conn.execute('''UPDATE subjective_review_attempts SET finished_at=?, error=?
            WHERE job_id=? AND number=? AND finished_at IS NULL''', (time(), error, job, attempt)).rowcount
        if changed and result is not None:
            conn.execute('UPDATE subjective_review_jobs SET result=? WHERE id=?', (result, job))
        if changed and diagnostics:
            conn.execute('''CREATE TABLE IF NOT EXISTS subjective_review_validation (
                job_id INTEGER NOT NULL, attempt_number INTEGER NOT NULL, details TEXT NOT NULL,
                PRIMARY KEY (job_id, attempt_number),
                FOREIGN KEY (job_id, attempt_number) REFERENCES subjective_review_attempts(job_id, number))''')
            conn.execute('INSERT INTO subjective_review_validation VALUES (?,?,?)',
                         (job, attempt, json.dumps(diagnostics)))
        if changed and output_audit is not None:
            conn.execute('''CREATE TABLE IF NOT EXISTS subjective_review_output_policy (
                job_id INTEGER NOT NULL, attempt_number INTEGER NOT NULL, details TEXT NOT NULL,
                PRIMARY KEY (job_id, attempt_number),
                FOREIGN KEY (job_id, attempt_number) REFERENCES subjective_review_attempts(job_id, number))''')
            conn.execute('INSERT INTO subjective_review_output_policy VALUES (?,?,?)',
                         (job, attempt, json.dumps(output_audit)))
        return bool(changed)


def run_case(path, case_id, *, backend, timeout, max_attempts, retry_failed=False,
             reviewer=review_with_codex, prompt_version=PROMPT_VERSION, output_policy=STRICT_OUTPUT_POLICY,
             shared_json_prompt=False):
    evidence = (materials() | additional_materials() | timing_materials() | scope_materials()
                | model_comparison_materials() | selective_review_materials())[case_id]
    supplement = ''
    if prompt_version in (TIMING_PROMPT_VERSION, ACTIVITY_PROMPT_VERSION):
        facts = load_timing_facts(case_id, evidence)
        if facts is not None:
            supplement += '\n## 本例结构化时间核对\n' + json.dumps(facts, ensure_ascii=False) + '\n'
    if prompt_version == ACTIVITY_PROMPT_VERSION:
        intervals = load_activity_intervals(case_id, evidence)
        if intervals is not None:
            supplement += '\n## 本例结构化活动间隔\n' + json.dumps(intervals, ensure_ascii=False) + '\n'
    return _review_evidence(path, case_id, evidence, backend=backend, timeout=timeout, max_attempts=max_attempts,
                            retry_failed=retry_failed, reviewer=reviewer, prompt_version=prompt_version,
                            output_policy=output_policy, shared_json_prompt=shared_json_prompt, supplement=supplement)


def _review_evidence(path, case_id, evidence, *, backend, timeout, max_attempts, reviewer,
                     retry_failed=False, prompt_version=PROMPT_VERSION, output_policy=STRICT_OUTPUT_POLICY,
                     shared_json_prompt=False, supplement=''):
    if output_policy not in OUTPUT_POLICIES:
        raise ValueError('Unknown review output policy')
    evidence_ids = [item.id for item in evidence]
    evidence_json = json.dumps([item.model_dump() for item in evidence], sort_keys=True, ensure_ascii=False)
    prompt = INSTRUCTIONS + render_packet({case_id: evidence}, version=prompt_version) + supplement
    if backend == API_BACKEND or shared_json_prompt:
        schema = json.dumps(Annotations.model_json_schema(), ensure_ascii=False, separators=(',', ':'))
        prompt += API_FORMAT_INSTRUCTIONS + schema
    sampling = None
    if backend == API_BACKEND:
        model = reviewer.model
        temperature = getattr(reviewer, 'temperature', None)
        sampling = {'temperature_mode': 'omitted' if temperature is None else 'explicit',
                    'requested_temperature': temperature}
        request_identity = f'{reviewer.endpoint}\n{prompt}'
    else:
        model = MODEL if backend == CODEX_BACKEND else FIXTURE_MODEL
        request_identity = prompt
    request_sha256 = sha256(request_identity.encode()).hexdigest()
    identity_parts = [request_sha256, output_policy]
    if sampling and sampling['temperature_mode'] == 'explicit':
        identity_parts.append(sampling)
    input_sha256 = request_sha256 if identity_parts == [request_sha256, STRICT_OUTPUT_POLICY] else sha256(
        json.dumps(identity_parts).encode()).hexdigest()
    identity = (case_id, prompt_version, backend, model, sha256(evidence_json.encode()).hexdigest(), input_sha256)
    with ledger(path) as conn:
        for _ in range(max_attempts):
            status, job, attempt = claim(conn, identity, timeout, retry_failed)
            if status != 'claimed':
                return status
            result = error = None
            diagnostics = []
            output_audit = None
            if output_policy == UNSCORED_NULL_POLICY or sampling is not None:
                output_audit = {'policy': output_policy, 'request_sha256': request_sha256,
                                'raw_format': 'no_response', 'edits': [], 'revalidation': []}
            try:
                raw = (fixture_output(case_id, evidence_ids) if backend == FIXTURE_BACKEND
                       else reviewer(prompt, timeout))
                result, diagnostics = validate_result(raw, case_id, evidence_ids)
                if output_audit is not None:
                    output_audit['raw_format'] = 'valid' if result is not None else 'invalid'
                    if result is None and output_policy == UNSCORED_NULL_POLICY:
                        result, output_audit['edits'], output_audit['revalidation'] = fill_unscored_null(
                            raw, case_id, evidence_ids, diagnostics)
                if result is None:
                    error = 'invalid_output'
            except subprocess.TimeoutExpired:
                error = 'timeout'
            except ReviewFailure as failure:
                error = str(failure)
            except OSError:
                error = 'api_connection_error' if backend == API_BACKEND else 'cli_unavailable'
            except UnicodeError:
                error = 'invalid_output'
                diagnostics = [{'stage': 'json', 'field': '$', 'code': 'output_encoding_invalid'}]
                if output_audit is not None:
                    output_audit['raw_format'] = 'invalid'
            if sampling is not None:
                output_audit['sampling'] = sampling
                output_audit['transport'] = getattr(reviewer, 'transport_audit', {})
            if not finish(conn, job, attempt, result, error, diagnostics, output_audit):
                return 'superseded'
            if error is None:
                return 'completed'
            if (error not in ('timeout', 'cli_nonzero_exit', 'missing_output', 'api_connection_error',
                              'api_http_408', 'api_http_429') and not error.startswith('api_http_5')):
                return error
            retry_failed = True
    return error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ledger', type=Path, required=True)
    parser.add_argument('--backend', choices=(FIXTURE_BACKEND, CODEX_BACKEND, API_BACKEND), required=True)
    parser.add_argument('--api-endpoint', help='Exact approved HTTPS Anthropic base URL for this invocation')
    parser.add_argument('--temperature', type=float, help='Sampling temperature for the Anthropic API backend')
    parser.add_argument('--case', action='append',
                        choices=tuple(materials() | additional_materials() | timing_materials() | scope_materials()
                                      | model_comparison_materials() | selective_review_materials()))
    parser.add_argument('--prompt-version', default=PROMPT_VERSION, choices=WORKER_PROMPT_VERSIONS)
    parser.add_argument('--output-policy', default=STRICT_OUTPUT_POLICY, choices=OUTPUT_POLICIES)
    parser.add_argument('--shared-json-prompt', action='store_true',
                        help='Include the API schema instructions in the CLI user message for offline comparison')
    parser.add_argument('--timeout', type=int, choices=range(1, 121), metavar='SECONDS', default=45)
    parser.add_argument('--max-attempts', type=int, choices=(1, 2, 3), default=1)
    parser.add_argument('--retry-failed', action='store_true')
    args = parser.parse_args()
    if args.temperature is not None and args.backend != API_BACKEND:
        parser.error('--temperature is only supported by the Anthropic API backend')
    reviewer = review_with_codex
    if args.backend == API_BACKEND:
        from dotenv import load_dotenv

        if not args.api_endpoint:
            parser.error('--api-endpoint is required for the Anthropic API backend')
        load_dotenv(Path(__file__).resolve().parents[2] / '.env', override=False)
        try:
            reviewer = AnthropicReviewer(endpoint=os.getenv('ANTHROPIC_BASE_URL', ''),
                                         approved_endpoint=args.api_endpoint, api_key=os.getenv('LLM_API_KEY', ''),
                                         model=os.getenv(REVIEW_MODEL_ENV, ''), temperature=args.temperature)
        except ReviewFailure as failure:
            parser.error(str(failure))
    statuses = {case: run_case(args.ledger, case, backend=args.backend, timeout=args.timeout,
                               max_attempts=args.max_attempts, retry_failed=args.retry_failed, reviewer=reviewer,
                               prompt_version=args.prompt_version, output_policy=args.output_policy,
                               shared_json_prompt=args.shared_json_prompt)
                for case in dict.fromkeys(args.case or materials())}
    print(json.dumps(statuses))
    return 0 if all(status in ('completed', 'cached') for status in statuses.values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
