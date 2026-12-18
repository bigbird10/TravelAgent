"""Model-facing views of saved Xiaohongshu note details."""

import re

NOTE_BODY_PAGE_CHARS = 1_500
NOTE_BODY_BOUNDARY_START = 1_200
NOTE_COMMENT_PAGE_ITEMS = 6


def _note_locator(note):
    locator = {key: note[key] for key in ('note_id', 'reference') if key in note}
    title = note.get('title')
    locator['title'] = title[:300] if isinstance(title, str) else ''
    published = note.get('published_at')
    locator['published_at'] = published[:64] if isinstance(published, str) else published if type(published) is int else None
    return locator


def compact_note_evidence(evidence):
    data = evidence.get('data')
    if evidence.get('source') == 'xiaohongshu' and isinstance(data, dict) and 'text' in data and 'comments' in data:
        return {**evidence, 'data': _note_locator(data)}
    return evidence


def model_note_evidence(evidence, *, note_id=None):
    """Lightweight detail evidence for model input; complete snapshots stay local."""
    data = evidence.get('data')
    if evidence.get('source') == 'xiaohongshu' and isinstance(data, dict) and (
            'text' in data and 'comments' in data or note_id is not None and data.get('note_id') == note_id):
        return {**{key: evidence[key] for key in ('id', 'source', 'status') if key in evidence},
                'entity_ref': evidence.get('entity_ref') or evidence.get('reference') or data.get('note_id')}
    return evidence


def compact_context_note_evidence(value):
    """Remove embedded note detail from a model-side copy of business data."""
    if isinstance(value, dict):
        return {key: compact_context_note_evidence(item) for key, item in model_note_evidence(value).items()}
    if isinstance(value, list):
        return [compact_context_note_evidence(item) for item in value]
    return value


def _page(offset, limit, total):
    end = min(offset + limit, total)
    return {'offset': offset, 'next_offset': end if end < total else None, 'total': total}


def _comment_page(threads, offset):
    """Count parents and replies separately, repeating a parent for a continued thread."""
    page = []
    start = 0
    stop = offset + NOTE_COMMENT_PAGE_ITEMS
    for thread in threads:
        replies = thread.get('replies', [])
        end = start + 1 + len(replies)
        if offset < end and start < stop:
            parent = {key: value for key, value in thread.items() if key != 'replies'}
            children = replies[max(0, offset - start - 1):max(0, stop - start - 1)]
            if children:
                parent['replies'] = children
            page.append(parent)
        start = end
    return page, _page(offset, NOTE_COMMENT_PAGE_ITEMS, start)


def _body_end(text):
    if len(text) <= NOTE_BODY_PAGE_CHARS:
        return len(text)
    window = text[:NOTE_BODY_PAGE_CHARS]
    for pattern in (r"\r?\n[ \t]*\r?\n", r"(?:[。！？!?；;]|\.(?![0-9]))[”’\"']?(?:[ \t]*\r?\n)?"):
        ends = [match.end() for match in re.finditer(pattern, window)
                if NOTE_BODY_BOUNDARY_START <= match.end() <= NOTE_BODY_PAGE_CHARS]
        if ends:
            return ends[-1]
    return NOTE_BODY_PAGE_CHARS


def _body_outline(text, base=0):
    outline = []
    offset = base
    for line in text.splitlines(keepends=True):
        title = line.strip()
        # Only explicit Markdown headings or standalone numbered section labels.
        if re.fullmatch(r"#{1,6}\s+\S.*", title) or re.fullmatch(
                r"(?:第[一二三四五六七八九十百0-9]+(?:章|节|部分)[^。！？；]{0,50}|(?:[一二三四五六七八九十]+|[0-9]+)[、．.]\s*[^。！？；]{1,50})", title):
            outline.append({'offset': offset + len(line) - len(line.lstrip()), 'title': title[:60]})
            if len(outline) == 8:
                break
        offset += len(line)
    return outline


def _note_warnings(note):
    warnings = []
    if note.get('comments_truncated_by_collector'):
        warnings.append({'category': 'comments', 'code': 'comments_truncated_by_collector',
                         'detail': '本机评论采集已截断部分符合条件的评论、回复或其文本。'})
    count = note.get('image_count', 0)
    if (isinstance(count, int) and count > 0 and isinstance(note.get('image_numbers'), list)
            and len(note['image_numbers']) < count):
        warnings.append({'category': 'images', 'code': 'images_partially_readable',
                         'detail': '存在没有可用读取引用的配图；可读图号以 image_numbers 为准。'})
    return warnings


def project_note_result(result, reference, expires_at, *, section=None, offset=0):
    """Build the initial preview or one section from the original saved result."""
    data = result['data']
    note = data['note']
    projected = _note_locator(note)
    pages = {}
    if section in {None, 'body'}:
        if isinstance(note.get('image_count'), int) and note['image_count'] > 0:
            projected.update({key: note[key] for key in ('image_count', 'image_numbers', 'image_reference') if key in note})
        text = note['text']
        end = offset + _body_end(text[offset:])
        projected['text'] = text[offset:end]
        pages['body'] = {'offset': offset, 'next_offset': end if end < len(text) else None, 'total': len(text)}
        if outline := _body_outline(text):
            pages['body']['outline'] = outline
    if section in {None, 'comments'}:
        projected['comments'], pages['comments'] = _comment_page(note['comments'], offset)
        projected['comments_sampled'] = True
    output = {**result, 'data': {'note': projected, 'pages': pages,
                                'evidence': [model_note_evidence(ref, note_id=note.get('note_id')) for ref in data['evidence']]}}
    if reference is not None:
        output['result_reference'] = reference
    if expires_at is not None:
        output['expires_at'] = expires_at
    warnings = [*result.get('warnings', []), *data.get('warnings', []), *_note_warnings(note)]
    if warnings:
        output['warnings'] = warnings
    for key in ('missing', 'warnings'):
        if output.get(key) == []:
            output.pop(key)
    return output


def project_legacy_note_results(result, reference=None, expires_at=None):
    """Normalize checkpoint/replayed model pages without losing original offsets.

    Existing pages contain slices, not the full body. Keep their original totals,
    and point continuation at any text omitted by the smaller model page.
    """
    data = result.get('data')
    if not isinstance(data, dict):
        return result
    nested = data.get('result')
    if isinstance(nested, dict):
        original = nested.get('result_reference') or data.get('reference') or result.get('scope', {}).get('reference')
        original_expiry = nested.get('expires_at') if nested.get('expires_at') is not None else data.get('expires_at')
        projected = project_legacy_note_results(nested, original, original_expiry)
        if projected != nested:
            result = {**result, 'data': {**data, 'result': projected}}
            data = result['data']
    note = data.get('note')
    if not isinstance(note, dict):
        return result
    if 'text' in note and 'comments' in note and not data.get('pages'):
        return project_note_result(result, reference or result.get('result_reference'),
                                   expires_at if expires_at is not None else result.get('expires_at'))
    output = {**result, 'data': {**data, 'note': dict(note),
              'evidence': [model_note_evidence(ref, note_id=note.get('note_id')) for ref in data.get('evidence', [])]}}
    note = output['data']['note']
    if 'comments' in note:
        note['comments_sampled'] = True
    if not isinstance(note.get('image_count'), int) or note['image_count'] <= 0:
        for key in ('image_count', 'image_numbers', 'image_reference'):
            note.pop(key, None)
    body = data.get('pages', {}).get('body')
    if isinstance(body, dict) and isinstance(note.get('text'), str):
        text = note['text']
        end = _body_end(text)
        body = dict(body)
        if end < len(text):
            body['next_offset'] = body.get('offset', 0) + end
        note['text'] = text[:end]
        output['data']['pages'] = {**data['pages'], 'body': body}
    if reference is not None:
        output['result_reference'] = reference
    if expires_at is not None:
        output['expires_at'] = expires_at
    warnings = list(result.get('warnings', []))
    for warning in _note_warnings(note):
        if warning not in warnings:
            warnings.append(warning)
    if warnings:
        output['warnings'] = warnings
    for key in ('missing', 'warnings'):
        if output.get(key) == []:
            output.pop(key)
    return output
