"""Model input projections and the complete HTTP session view."""

from copy import deepcopy
import json

from .contracts.execution import AGENT_STATE_FORMAT
from .application_context import APPLICATION_RECEIPT_TOOLS, project_application_receipt
from .interaction_context import INTERACTION_TOOLS, project_interaction_receipt
from .contracts import candidate_for_display
from .note_context import compact_context_note_evidence, project_legacy_note_results
from .search_context import project_search_result
from .image_context import compact_context_image_evidence, is_image_evidence, project_image_result
from .structured_context import (STRUCTURED_TOOLS, compact_context_structured_evidence,
                                 project_structured_result, structured_result_kind, structured_source_kind)
from .suggestion import itinerary_for_display


HISTORICAL_RESULT_MAX_CHARS = 8_000
USER_EVENT_FIELDS = ('event_id', 'type', 'payload', 'waiting_id', 'created_at')


def itinerary_version_index(versions):
    return [{
        'number': version['number'],
        'parent': version.get('parent'),
        **{key: version['result'][key] for key in ('name', 'overview', 'status') if key in version['result']},
    } for version in versions]


def project_business_state(state, operation):
    fields = ('request', 'issues', 'phase', 'candidate_version', 'selected', 'locked')
    projected = {key: state[key] for key in fields if key in state}
    pending = state.get('phase') == 'selection' and not state.get('selected')
    comparing_candidates = operation == 'selection' and (state.get('selection') or {}).get('compare')
    if 'candidates' in state and (pending or comparing_candidates or operation in {'reselect', 'replacement', 'fallback'}):
        projected['candidates'] = state['candidates']
    if operation == 'compare':
        projected['versions'] = itinerary_version_index(state.get('versions', []))
    return compact_context_structured_evidence(compact_context_image_evidence(compact_context_note_evidence(projected)))


def build_agent_context(state, event, *, tool_records=(), auxiliary=None):
    """Prepare run inputs, with a base version fixed at the start of the run."""
    versions = state.get('versions', [])
    payload = event.get('payload', {})
    requested = payload.get('parent', payload.get('version'))
    original = next((v for v in versions if v['number'] == requested), None) if requested is not None else (versions[-1] if versions else None)
    context = {
        "business_state": project_business_state(state, event.get('type')),
        "user_event": event,
        "tool_records": tool_records,
        "auxiliary": auxiliary,
    }
    if original is not None:
        context['base_itinerary'] = {'version': original['number']}
    return context


def _event_text(event):
    payload = {key: event[key] for key in USER_EVENT_FIELDS if key in event} if 'event_id' in event else event
    return json.dumps({'user_event': payload}, ensure_ascii=False, allow_nan=False)


def user_event_message(event):
    from agentscope.message import UserMsg

    return UserMsg(name='user', content=_event_text(event))


def restore_user_history(messages, events):
    """Normalize legacy SDK snapshots and recover events missing from a checkpoint."""
    from agentscope.message import TextBlock

    positions = {event['event_id']: index for index, event in enumerate(events)}
    normalized = []
    present = set()
    for message in messages:
        event_id = None
        if message.role == 'user' and len(message.content) == 1 and isinstance(message.content[0], TextBlock):
            block = message.content[0]
            payload = _json_object(block.text)
            event = payload.get('user_event')
            if isinstance(event, dict):
                event_id = event.get('event_id')
                present.add(event_id)
                if 'business_state' in payload and 'revision_context' in payload:
                    message = message.model_copy(update={'content': [block.model_copy(update={'text': _event_text(event)})]})
        normalized.append((message, event_id))
    missing = iter((index, event) for index, event in enumerate(events) if event['event_id'] not in present)
    extra = next(missing, None)
    restored = []
    for message, event_id in normalized:
        while extra is not None and event_id in positions and extra[0] < positions[event_id]:
            restored.append(user_event_message(extra[1]))
            extra = next(missing, None)
        restored.append(message)
    if extra is not None:
        restored.append(user_event_message(extra[1]))
        restored.extend(user_event_message(event) for _, event in missing)
    return restored


def missing_source_references(messages, records, source_tools):
    from agentscope.message import ToolResultBlock

    present = {block.id for message in messages for block in message.content if isinstance(block, ToolResultBlock)}
    return [{key: record[key] for key in ('name', 'result_reference', 'expires_at', 'arguments') if key in record}
            for record in records if record.get('name') in source_tools and record.get('result_reference')
            and record.get('expires_at') is not None and record.get('tool_call_id') not in present]


def compact_submit_receipt(receipt):
    """Drop the original submission echo from a successful legacy receipt."""
    scope = receipt.get('scope')
    if receipt.get('status') == 'submitted' and isinstance(scope, dict) and 'result' in scope:
        return {**receipt, 'scope': {key: value for key, value in scope.items() if key != 'result'}}
    return receipt


def project_historical_messages(messages, current_message_id, records, *, now, compact_large_results=False):
    """Prepare model messages, replacing large history results only under input pressure."""
    from agentscope.message import TextBlock, ToolResultBlock

    boundary = next((i for i, message in enumerate(messages) if message.id == current_message_id), None)
    if boundary is None:
        return messages
    references = {record['tool_call_id']: record for record in records
                  if record.get('tool_call_id') and record.get('result_reference')}
    record_index = {record['result_reference']: record for record in records if record.get('result_reference')}
    projected = []
    for index, message in enumerate(messages):
        blocks = []
        for block in message.content:
            updated = _compact_tool_block(block)
            if isinstance(updated, ToolResultBlock) and updated.name in STRUCTURED_TOOLS | {'search_notes', 'read_note', 'read_note_image', 'read_evidence'}:
                value = _json_object(tool_result_text(updated))
                record = references.get(updated.id, {})
                compact = project_search_result(
                    value, reference=record.get('result_reference') if updated.name == 'search_notes' else None,
                    expires_at=record.get('expires_at') if updated.name == 'search_notes' else None)
                compact = project_legacy_note_results(
                    compact, reference=record.get('result_reference') if updated.name == 'read_note' else None,
                    expires_at=record.get('expires_at') if updated.name == 'read_note' else None)
                compact = project_image_result(
                    compact, reference=record.get('result_reference') if updated.name == 'read_note_image' else None,
                    expires_at=record.get('expires_at') if updated.name == 'read_note_image' else None)
                compact = project_structured_result(
                    compact, tool_name=updated.name,
                    reference=record.get('result_reference') if updated.name in STRUCTURED_TOOLS else None,
                    expires_at=record.get('expires_at') if updated.name in STRUCTURED_TOOLS else None, record_index=record_index, now=now)
                if compact != value:
                    updated = updated.model_copy(update={'output': [TextBlock(text=json.dumps(compact, ensure_ascii=False))]})
            if index >= boundary:
                blocks.append(updated)
                continue
            if isinstance(block, ToolResultBlock) and block.id in references:
                updated = _project_tool_result(updated, references[block.id], now, compact_large_results, record_index)
            blocks.append(updated)
        projected.append(message if all(old is new for old, new in zip(message.content, blocks))
                         else message.model_copy(update={'content': blocks}))
    return messages if all(old is new for old, new in zip(messages, projected)) else projected


def _compact_tool_block(block):
    from agentscope.message import TextBlock, ToolCallBlock, ToolResultBlock

    if isinstance(block, ToolResultBlock) and block.name in INTERACTION_TOOLS | APPLICATION_RECEIPT_TOOLS:
        value = _json_object(tool_result_text(block))
        compact = project_application_receipt(block.name, project_interaction_receipt(block.name, value))
        if compact != value:
            return block.model_copy(update={'output': [TextBlock(text=json.dumps(compact, ensure_ascii=False))]})
    changes = {}
    if isinstance(block, ToolCallBlock) and block.name in {'present_candidates', 'submit_itinerary'}:
        key, text = 'input', block.input
    elif isinstance(block, ToolResultBlock) and block.name in {
            'present_candidates', 'submit_itinerary', 'read_itinerary_version', 'read_evidence'}:
        key, text = 'output', tool_result_text(block)

    else:
        return block
    has_note_detail = text and 'xiaohongshu' in text and '"comments"' in text
    has_image_detail = text and 'xiaohongshu' in text and '"description"' in text
    has_structured = text and any(source in text for source in ('"amap"', '"rollinggo"', '"variflight"', '"flight_price_compare"'))
    has_submit_echo = key == 'output' and block.name == 'submit_itinerary' and text and '"result"' in text
    if has_note_detail or has_image_detail or has_structured or has_submit_echo:
        value = _json_object(text)
        compact = compact_submit_receipt(value) if has_submit_echo else value
        if has_note_detail:
            compact = compact_context_note_evidence(compact)
        if has_image_detail:
            if key == 'output' and block.name == 'read_evidence':
                compact = project_image_result(compact)
            compact = compact_context_image_evidence(
                compact, preserve_single_evidence=key == 'output' and block.name == 'read_evidence')
        if has_structured:
            compact = compact_context_structured_evidence(
                compact, preserve_single_evidence=key == 'output' and block.name == 'read_evidence')
        if compact != value:
            text = json.dumps(compact, ensure_ascii=False)
            changes[key] = text if key == 'input' else [TextBlock(text=text)]
    return block.model_copy(update=changes) if changes else block


def tool_result_text(block):
    from agentscope.message import TextBlock

    output = block.output
    if isinstance(output, str):
        return output
    if len(output) == 1 and isinstance(output[0], TextBlock):
        return output[0].text
    return ''


def _json_object(text):
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _project_tool_result(block, record, now, compact_large_results, record_index=None):
    from agentscope.message import TextBlock

    text = tool_result_text(block)
    if not text:
        return block
    expires_at = record.get('expires_at')
    source_record = (record_index or {}).get(record.get('arguments', {}).get('reference'), {}) if block.name == 'read_evidence' else {}
    source_tool = source_record.get('name')
    if source_tool in STRUCTURED_TOOLS and source_record.get('expires_at') is not None:
        expires_at = source_record['expires_at']
    expired = block.name in STRUCTURED_TOOLS | {'read_note', 'read_note_image', 'read_evidence'} and expires_at is not None and expires_at <= now
    large = compact_large_results and len(text) > HISTORICAL_RESULT_MAX_CHARS
    if not large and not expired:
        return block
    result = _json_object(text)
    if not result or 'status' not in result or block.name == 'present_candidates':
        return block
    if expired:
        detail = result if block.name != 'read_evidence' else result.get('data', {}).get('result')
        note_data = detail.get('data', {}) if isinstance(detail, dict) else {}
        single = result.get('data', {}).get('evidence')
        if not isinstance(single, dict):
            single = note_data.get('evidence')
        snapshot = (result.get('status') == 'snapshot' or result.get('data', {}).get('status') == 'snapshot'
                    or isinstance(detail, dict) and detail.get('status') == 'snapshot')
        expired_image_source = is_image_evidence(single) and not snapshot
        expired_structured = not snapshot and (block.name in STRUCTURED_TOOLS or source_tool in STRUCTURED_TOOLS
            or isinstance(detail, dict) and structured_result_kind(detail) or structured_source_kind(single))
        if note_data.get('note') or note_data.get('image') or expired_image_source or expired_structured:
            category = 'read_note_image' if note_data.get('image') or expired_image_source else 'read_note'
            if expired_structured:
                category = block.name if block.name in STRUCTURED_TOOLS else source_tool if source_tool in STRUCTURED_TOOLS else structured_source_kind(single) or structured_result_kind(detail)
            unavailable = {'status': 'unavailable', 'missing': [{'category': category, 'status': 'expired'}],
                           'scope': record.get('arguments', {}), 'expires_at': expires_at}
            return block.model_copy(update={'output': [TextBlock(text=json.dumps(unavailable, ensure_ascii=False))]})
    if not large:
        return block
    if block.name == 'read_itinerary_version':
        reference = {'read_itinerary_version': record.get('arguments', {})}
    else:
        original_reference = record.get('arguments', {}).get('reference') if block.name == 'read_evidence' else None
        reference = {'result_reference': original_reference or record['result_reference'],
                     'expires_at': None if original_reference else record.get('expires_at')}
    summary = {key: result[key] for key in ('status', 'evidence_ids', 'missing', 'queried_at')
               if key in result}
    summary.update(reference, scope=record.get('arguments', {}),
                   detail='历史工具结果按引用保存，需要时通过对应工具回读。')
    replacement = json.dumps(summary, ensure_ascii=False)
    return block.model_copy(update={'output': [TextBlock(text=replacement)]}) if len(replacement) < len(text) else block


def compatible_agent_state(checkpoint, engine_version):
    if not checkpoint:
        return None
    state = checkpoint.get("agent_state")
    if (not state or state.get("format_version") != AGENT_STATE_FORMAT
            or state.get("engine_version") != engine_version):
        return None
    return deepcopy(state)


def session_view(state, run=None, checkpoint=None, *, note_sources=None):
    """Keep existing response fields and add runtime details only when present."""
    view = deepcopy(state)
    view.pop('pending_preference_trip', None)
    for field in ('candidates', 'selected'):
        if field in view:
            view[field] = [candidate_for_display(item) for item in view[field]]
    for item in view.get('candidates', []):
        for entry in item.get('evidence', []):
            note = (note_sources or {}).get(entry.get('id'))
            if note and entry.get('source') in (None, 'xiaohongshu'):
                entry.update(source=note['source'], reference=note['reference'],
                             data={**(entry.get('data') or {}), **{k: v for k, v in note['data'].items() if v}})
    for version in view.get('versions', []):
        version.pop('evaluation_budget', None)
        version.pop('evaluation_daily', None)
        version['result'] = itinerary_for_display(version['result'])
    if run is not None:
        view["run"] = deepcopy(run)
        view["run"].pop("evaluation", None)
        view["waiting"] = deepcopy((checkpoint or {}).get("waiting"))
        if view['waiting'] and view['waiting'].get('type') == 'candidates':
            payload = view['waiting']['payload']
            payload['candidates'] = [candidate_for_display(item) for item in payload.get('candidates', [])]
    return view
