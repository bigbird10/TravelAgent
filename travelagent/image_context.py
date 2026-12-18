"""Model-only views of locally saved note image recognition results."""

import re


def _image_data(data):
    return isinstance(data, dict) and ('image_number' in data or data.get('content_basis') == 'image_model_extraction')


def image_entity_reference(evidence):
    """Keep a concrete original image reference; never collapse it to its note."""
    for key in ('entity_ref', 'reference'):
        value = evidence.get(key)
        if isinstance(value, str) and value:
            return value
    data = evidence.get('data')
    data = data if isinstance(data, dict) else {}
    note_id, number = data.get('note_id'), data.get('image_number')
    if isinstance(note_id, str) and note_id and type(number) is int and number > 0:
        return f'{note_id}:image:{number}'
    return None


def note_source_reference(evidence):
    """Resolve new and legacy note/image source links without merging identities."""
    data = evidence.get('data')
    data = data if isinstance(data, dict) else {}
    if _image_data(data):
        return image_entity_reference(evidence)
    return evidence.get('entity_ref') or evidence.get('reference') or data.get('note_id')


def is_image_evidence(evidence):
    return (isinstance(evidence, dict) and evidence.get('source') == 'xiaohongshu'
            and _image_data(evidence.get('data')))


def is_image_index(evidence):
    """Recognize a source-only image index, not readable recognition content."""
    if not isinstance(evidence, dict) or evidence.get('source') not in (None, 'xiaohongshu'):
        return False
    data = evidence.get('data')
    if isinstance(data, dict) and isinstance(data.get('description'), str):
        return False
    if _image_data(data):
        return True
    entity = evidence.get('entity_ref') or evidence.get('reference')
    # This only recognizes the adapter's image marker; it never derives a parent note ID.
    return isinstance(entity, str) and re.search(r':image:[1-9][0-9]*$', entity) is not None


def model_image_evidence(evidence):
    data = evidence.get('data')
    if not is_image_evidence(evidence):
        return evidence
    compact = {key: evidence[key] for key in ('id', 'source', 'status') if key in evidence}
    if entity := image_entity_reference(evidence):
        compact['entity_ref'] = entity
    return compact


def _matches_image(evidence, image):
    if evidence.get('source') != 'xiaohongshu' or not evidence.get('id'):
        return False
    data = evidence.get('data')
    data = data if isinstance(data, dict) else {}
    if (isinstance(image.get('note_id'), str) and image['note_id']
            and type(image.get('image_number')) is int and image['image_number'] > 0
            and data.get('note_id') == image['note_id'] and type(data.get('image_number')) is int
            and data['image_number'] == image['image_number']):
        return True
    # An already projected image links by its saved evidence ID.
    if image.get('evidence_id') == evidence['id']:
        return True
    note_id, number = image.get('note_id'), image.get('image_number')
    return (isinstance(note_id, str) and note_id and type(number) is int and number > 0
            and image_entity_reference(evidence) == f'{note_id}:image:{number}')


def project_image_result(result, reference=None, expires_at=None):
    """Project first reads, replays and nested whole-result reads without mutation."""
    if reference is not None:
        result = {**result, 'result_reference': reference}
    if expires_at is not None:
        result = {**result, 'expires_at': expires_at}
    data = result.get('data')
    if not isinstance(data, dict):
        return result
    nested = data.get('result')
    if isinstance(nested, dict):
        original = nested.get('result_reference') or data.get('reference') or result.get('scope', {}).get('reference')
        original_expiry = nested.get('expires_at') if nested.get('expires_at') is not None else data.get('expires_at')
        projected = project_image_result(nested, original, original_expiry) if isinstance(
            nested.get('data', {}).get('image'), dict) else project_image_result(nested)
        if projected != nested:
            result = {**result, 'data': {**data, 'result': projected}}
            data = result['data']
    image = data.get('image')
    if not isinstance(image, dict):
        return result
    evidence = data.get('evidence', [])
    identities = {ref['id'] for ref in evidence if _matches_image(ref, image)}
    image = {**image, **({'evidence_id': next(iter(identities))} if len(identities) == 1 else {})}
    output = {**result, 'data': {**data, 'image': image,
                               'evidence': [model_image_evidence(ref) for ref in evidence]}}
    for key in ('missing', 'warnings'):
        if output.get(key) == []:
            output.pop(key)
    return output


def compact_context_image_evidence(value, *, preserve_single_evidence=False):
    """Strip embedded image descriptions, preserving explicit single-source reads.

    An explicit image result keeps its data.image. A read_evidence single-source
    receipt keeps that one full source because there is no image-content copy.
    """
    if isinstance(value, dict):
        value = model_image_evidence(value)
        output = {}
        for key, item in value.items():
            if (preserve_single_evidence and key == 'data' and isinstance(item, dict)
                    and isinstance(item.get('evidence'), dict) and _image_data(item['evidence'].get('data'))):
                output[key] = {field: content if field == 'evidence' else compact_context_image_evidence(
                    content, preserve_single_evidence=True) for field, content in item.items()}
            else:
                output[key] = compact_context_image_evidence(item, preserve_single_evidence=preserve_single_evidence)
        return output
    if isinstance(value, list):
        return [compact_context_image_evidence(item, preserve_single_evidence=preserve_single_evidence) for item in value]
    return value
