"""Model-only application receipts; hosts retain their complete control objects."""
from .interaction_context import project_interaction_receipt
from .structured_context import compact_context_structured_evidence
from .image_context import compact_context_image_evidence
from .note_context import compact_context_note_evidence

APPLICATION_RECEIPT_TOOLS = frozenset({'read_itinerary_version', 'update_trip_request', 'submit_itinerary'})


def project_application_receipt(name, result):
    if name == 'update_trip_request' and result.get('status') == 'updated' and isinstance(result.get('data'), dict):
        return {**result, 'scope': {}}
    if name == 'read_itinerary_version':
        data = result.get('data')
        if isinstance(data, dict) and 'status' in data and data['status'] == result.get('status'):
            result = {**result, 'data': {key: value for key, value in data.items() if key != 'status'}}
        return compact_context_structured_evidence(compact_context_image_evidence(compact_context_note_evidence(result)))
    if name == 'submit_itinerary':
        waiting = result.get('waiting')
        if (result.get('status') == 'waiting_user' and isinstance(waiting, dict)
                and isinstance(waiting.get('payload'), dict) and waiting['payload'].get('note_source_issue')):
            return project_interaction_receipt('ask_user', result)
        scope = result.get('scope')
        if result.get('status') == 'submitted' and isinstance(scope, dict) and 'result' in scope:
            return {**result, 'scope': {key: value for key, value in scope.items() if key != 'result'}}
    return result
