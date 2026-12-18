"""Model-only projection of complete, locally saved note-search results."""


def project_search_result(result, reference=None, expires_at=None):
    """Compact current/legacy searches, including searches nested in read receipts.

    Never mutate the stored result. Card references are private read handles;
    evidence entity_ref values are original supplier note IDs, not handles.
    """
    if reference is not None:
        result = {**result, 'result_reference': reference}
    if expires_at is not None:
        result = {**result, 'expires_at': expires_at}
    data = result.get('data')
    if not isinstance(data, dict):
        return result
    nested = data.get('result')
    if isinstance(nested, dict):
        projected = project_search_result(nested)
        if projected != nested:
            result = {**result, 'data': {**data, 'result': projected}}
            data = result['data']
    if not isinstance(data.get('notes'), list) or not isinstance(data.get('evidence'), list):
        return result
    evidence = []
    by_note = {}
    for ref in data['evidence']:
        if ref.get('source', result.get('source')) != 'xiaohongshu':
            evidence.append(ref)
            continue
        entity = ref.get('entity_ref') or ref.get('reference') or (ref.get('data') or {}).get('note_id')
        compact = {key: ref[key] for key in ('id', 'status') if key in ref}
        if entity:
            compact['entity_ref'] = entity
            if ref.get('id'):
                by_note[entity] = ref['id']
        evidence.append(compact)
    cards = [{**note, **({'evidence_id': by_note[note.get('note_id')]}
                         if note.get('note_id') in by_note else {})} for note in data['notes']]
    projected = {**result, 'source': 'xiaohongshu', 'data': {**data, 'notes': cards, 'evidence': evidence}}
    for key in ('missing', 'warnings'):
        if projected.get(key) == []:
            projected.pop(key)
    return projected
