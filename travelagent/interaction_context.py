"""Model-only receipts; persistent waiting/state retain their full payloads."""

INTERACTION_TOOLS = frozenset({'present_candidates', 'ask_user'})


def project_interaction_receipt(name, result):
    if name not in INTERACTION_TOOLS or result.get('status') != 'waiting_user':
        return result
    if (not isinstance(result.get('data'), dict) or not isinstance(result.get('scope'), dict)
            or 'evidence_ids' in result and not isinstance(result['evidence_ids'], list)):
        return result
    waiting = result.get('waiting')
    if not isinstance(waiting, dict) or not isinstance(waiting.get('waiting_id'), str):
        return result
    kind, payload = waiting.get('type'), waiting.get('payload')
    payload = payload if isinstance(payload, dict) else {}
    short_waiting = {key: waiting[key] for key in ('waiting_id', 'type') if key in waiting}
    if name == 'present_candidates' and kind == 'candidates':
        full = isinstance(payload.get('candidates'), list)
        data = payload if full else result.get('data', {})
        candidates, version = data.get('candidates'), data.get('candidate_version')
        if (not isinstance(candidates, list) or type(version) is not int or version < 1
                or not full and (result.get('scope', {}).get('candidate_count') != len(candidates)
                                 or payload.get('candidate_version') != version)):
            return result
        cards, categories, ids = [], [], []
        for item in candidates:
            if not isinstance(item, dict) or not all(isinstance(item.get(key), str) and item[key]
                                                   for key in ('id', 'name', 'category')):
                return result
            cards.append({key: item[key] for key in ('id', 'name', 'category', 'source_unverified') if key in item})
            if item['category'] not in categories:
                categories.append(item['category'])
            if full:
                sources = item.get('evidence', [])
                if not isinstance(sources, list):
                    return result
                for source in sources:
                    identity = source.get('id') if isinstance(source, dict) else None
                    if isinstance(identity, str) and identity and identity not in ids:
                        ids.append(identity)
        if not full:
            # Short cards no longer contain their sources; retain the original catalogue IDs.
            if not isinstance(result.get('evidence_ids'), list):
                return result
            ids = list(result['evidence_ids'])
        data = {'candidate_version': version, 'candidates': cards}
        scope = {'candidate_count': len(cards), 'categories': categories}
        short_waiting['payload'] = {'candidate_version': version}
    elif kind in {'clarification', 'adjustment'}:
        if isinstance(payload.get('question'), str):
            data = dict(payload)
        elif result.get('scope') == {} and isinstance(result.get('data', {}).get('question'), str):
            data = dict(result['data'])
        else:
            return result
        if 'options' in data and not isinstance(data['options'], list):
            return result
        scope, ids = {}, list(result.get('evidence_ids', []))
    else:
        return result
    output = {**result, 'data': data, 'scope': scope, 'waiting': short_waiting, 'evidence_ids': ids}
    if output.get('missing') == []:
        output.pop('missing')
    return output
