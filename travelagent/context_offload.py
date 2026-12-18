"""Candidate-aware projections of note results for model requests."""

import json

from .agent_context import tool_result_text
from .note_context import model_note_evidence
from .image_context import note_source_reference


CONTEXT_SOFT_LIMIT_PERCENT = 75
MIN_NOTE_OFFLOAD_CHARS = 1_000


def _evidence_links(item):
    links = {('id', identity) for identity in item.get('evidence_ids') or [] if isinstance(identity, str) and identity}
    for ref in item.get('evidence') or []:
        if not isinstance(ref, dict):
            continue
        identity = ref.get('id')
        source = ref.get('source') or ('xiaohongshu' if ref.get('entity_ref') else None)
        reference = note_source_reference(ref)
        if isinstance(identity, str) and identity:
            links.add(('id', identity))
        if isinstance(source, str) and source and isinstance(reference, str) and reference:
            links.add((source, reference))
    return links


def _itinerary_dependencies(value):
    if isinstance(value, dict):
        yield value
        for key, item in value.items():
            # The top-level evidence catalogue also holds unreferenced sources.
            if key not in {'evidence', 'evidence_ids'}:
                yield from _itinerary_dependencies(item)
    elif isinstance(value, list):
        for item in value:
            yield from _itinerary_dependencies(item)


def _candidate_dependencies(state):
    version = state.get('candidate_version')
    candidates = state.get('candidates', [])
    if type(version) is not int or version < 1 or not candidates:
        return None
    selection = state.get('selection') or {}
    confirmed = set(selection.get('candidate_ids', [])) if selection.get('candidate_version') == version else set()
    saved_ids = {item.get('id') for item in candidates}
    selected = state.get('selected', [])
    revision = state.get('revision_context') or {}
    changes = revision.get('changes') or {}
    required_ids = {item['id'] for item in selected if item.get('id')} or set(confirmed)
    required_names = {item['name'] for item in selected if item.get('name')}
    required_ids.update(changes[key] for key in ('candidate_id', 'replace_id') if changes.get(key))
    if revision.get('operation') == 'lodging' and changes.get('name'):
        required_names.add(changes['name'])
    message = changes.get('message')
    if isinstance(message, str):
        required_names.update(item['name'] for item in candidates if item.get('name') and item['name'] in message)

    versions = state.get('versions', [])
    relevant_versions = {revision.get('parent'), versions[-1]['number'] if versions else None}
    protected = set()
    plan_ids = set()
    for plan in versions:
        if plan['number'] not in relevant_versions:
            continue
        result = plan['result']
        for item in _itinerary_dependencies(result):
            if item.get('candidate_id'):
                plan_ids.add(item['candidate_id'])
            if item.get('name'):
                required_names.add(item['name'])
            protected.update(_evidence_links({'evidence_ids': item.get('evidence_ids', [])}))
        # Link explicitly used evidence IDs to their stable source references.
        used = [ref for ref in result.get('evidence', []) if ('id', ref.get('id')) in protected]
        protected.update(_evidence_links({'evidence': used}))
    required_ids.update(plan_ids)
    plan_bound = (state.get('phase') == 'plan' and revision.get('operation') not in {'selection', 'reselect'}
                  and any(item.get('id') in plan_ids or _evidence_links(item) & protected for item in candidates))
    locks = state.get('locked', {})
    if isinstance(locks, (dict, list)):
        required_ids.update(item for item in locks if isinstance(item, str))
    for item in _itinerary_dependencies(locks):
        if item.get('candidate_id'):
            required_ids.add(item['candidate_id'])
        if item.get('name'):
            required_names.add(item['name'])
        protected.update(_evidence_links(item))

    pending = not (confirmed and confirmed <= saved_ids or plan_bound)
    linked = []
    for item in candidates:
        links = _evidence_links(item)
        if pending or item.get('id') in required_ids or item.get('name') in required_names:
            if not links:
                return None
            protected.update(links)
        linked.append((item, links))
    for item in selected:
        protected.update(_evidence_links(item))
    return protected, linked


def _indexed_note(detail, reference, expires_at, matches):
    note = detail['data']['note']
    data = {key: detail['data'][key] for key in ('pages',) if key in detail['data']}
    data['note'] = {key: note[key] for key in ('note_id', 'title', 'published_at') if key in note}
    data['evidence'] = [model_note_evidence(ref, note_id=note.get('note_id')) for ref in detail['data'].get('evidence', [])]
    data['candidates'] = [{key: item[key] for key in ('id', 'name', 'category') if key in item} for item in matches]
    return {**detail, 'data': data, 'result_reference': reference, 'expires_at': expires_at,
            'detail': '已按候选相关性保留索引。需要正文或评论时，用原 result_reference 调用 read_evidence。'}


def note_offload_groups(messages, current_id, records, current_records, state, *, now, seen):
    """Return replacements in priority order, using persisted source and candidate links."""
    from agentscope.message import TextBlock, ToolResultBlock

    dependencies = _candidate_dependencies(state)
    if dependencies is None or not any(message.id == current_id for message in messages):
        return ()
    protected, linked = dependencies
    catalog_complete = all(links for _, links in linked)
    history = {row['tool_call_id']: row for row in records if row.get('tool_call_id')}
    current = {row['tool_call_id']: row for row in current_records}
    groups = ({}, {})
    current_run = False
    for row, message in enumerate(messages):
        current_run = current_run or message.id == current_id
        for column, block in enumerate(message.content):
            if not isinstance(block, ToolResultBlock) or block.name not in {'read_note', 'read_evidence'}:
                continue
            if current_run and (block.name == 'read_evidence' or block.id not in seen):
                continue
            record = (current if current_run else history).get(block.id) or {}
            expires_at = record.get('expires_at')
            if record.get('status') != 'completed' or not record.get('result_reference') or expires_at is None or expires_at <= now:
                continue
            text = tool_result_text(block)
            if len(text) < MIN_NOTE_OFFLOAD_CHARS:
                continue
            try:
                result = json.loads(text)
            except ValueError:
                continue
            if not isinstance(result, dict):
                continue
            detail = result if block.name == 'read_note' else result.get('data', {}).get('result')
            if not isinstance(detail, dict) or not detail.get('data', {}).get('note'):
                continue
            links = _evidence_links({'evidence': detail['data'].get('evidence', []),
                                     'evidence_ids': detail.get('evidence_ids', [])})
            if not links or links & protected:
                continue
            matches = [item for item, sources in linked if links & sources]
            if not matches and (current_run or not catalog_complete):
                continue
            reference = record['result_reference']
            if block.name == 'read_evidence':
                reference = detail.get('result_reference') or record.get('arguments', {}).get('reference')
            if not reference:
                continue
            index = _indexed_note(detail, reference, expires_at, matches)
            projected = index if block.name == 'read_note' else {**result, 'data': {**result['data'], 'result': index}}
            replacement = json.dumps(projected, ensure_ascii=False)
            if len(replacement) < len(text):
                groups[bool(matches)][row, column] = block.model_copy(update={'output': [TextBlock(text=replacement)]})
    return tuple(group for group in groups if group)


def apply_note_offloads(messages, replacements):
    rows = {row for row, _ in replacements}
    return [message.model_copy(update={'content': [
        replacements.get((row, column), block) for column, block in enumerate(message.content)
    ]}) if row in rows else message for row, message in enumerate(messages)]
