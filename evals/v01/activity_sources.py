"""Saved activity scope and indirect attribution, without editing Trace evidence."""


def candidate_note_ids(item, name, selected, evidence, note_venues):
    """Only bridge absent inline links via a selected candidate and a saved, observed note."""
    candidate_id = item.get('candidate_id')
    if not candidate_id or item.get('evidence_ids') or not name:
        return []
    matches = [row for row in selected if row.get('id') == candidate_id]
    if len(matches) != 1 or matches[0].get('category') != 'attraction':
        return []
    linked = []
    for ref in matches[0].get('evidence') or []:
        identity = ref.get('id') if isinstance(ref, dict) else None
        source = evidence.get(identity, {})
        note = source.get('data')
        reference = source.get('reference')
        if (identity and reference and source.get('source') == 'xiaohongshu'
                and source.get('status') in {'historical', 'verified', 'available'}
                and isinstance(note, dict) and note.get('note_id') == reference
                and name in note_venues.get(reference, ()) and name in (note.get('text') or '')):
            linked.append(identity)
    return linked


def required_attractions(turn, revision, prior, dates, normalize):
    # The catalog's days revision explicitly retains the beginning and trims the tail.
    if turn.action == 'pace' and revision.get('days') and prior:
        return {normalize(item) for day in prior[-1]['result'].get('days', []) if day.get('date') in dates
                for item in day.get('activities', []) if item.get('category') == 'attraction'}
    return set(turn.names)
