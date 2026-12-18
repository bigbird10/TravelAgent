"""Independent read-only source operations for the phase-two agent."""

import asyncio
from datetime import date
from math import ceil
import re

from ..telemetry import measured_queue
from .adapters import evidence, nested, nonnegative_number, poi_name, query_tool
from .mcp import ProviderError
from .note_images import public_note_image_url
from .rollinggo import hotel_search_price_fen


ROUTE_MODES = ('walking', 'transit')


def _is_route_coordinate(value):
    if not isinstance(value, str):
        return False
    try:
        longitude, latitude = map(float, value.split(','))
    except ValueError:
        return False
    return -180 <= longitude <= 180 and -90 <= latitude <= 90


def login_ok(value):
    if isinstance(value, dict):
        return value.get('logged_in') is True or value.get('isLoggedIn') is True
    return isinstance(value, str) and '已登录' in value and '未登录' not in value


NOTE_SORTS = ('综合', '最多点赞')
_COMMENT_SIGNAL = re.compile(
    r'预约|限流|排队|营业|开放|闭馆|闭园|歇业|停业|关闭|入口|出口|门票|免费|收费|涨价|价格|退款|'
    r'地铁|公交|打车|停车|步行|接驳|换乘|寄存|地址|搬迁|售罄|无障碍|婴儿车|'
    r'实测|亲测|去过|刚去|刚回来|到场|到店|[0-9０-９]+\s*(?:元|块|分钟|小时|公里|米|点|折)'
)
_COMMENT_QUESTION = re.compile(r'请问|想问|求问|有谁知道|有人知道')
MAX_NOTE_COMMENTS = 10
MAX_COMMENT_REPLIES = 20
MAX_COMMENT_LENGTH = 300


def _comment_text(row):
    text = row.get('content') if isinstance(row, dict) else None
    return ' '.join(text.split())[:MAX_COMMENT_LENGTH] if isinstance(text, str) else ''


def _comment_entry(row, text):
    comment = {'text': text}
    published_at = row.get('createTime')
    if type(published_at) is int:
        comment['published_at'] = published_at
    return comment


def _comment_replies(row):
    rows = row.get('subComments')
    if not isinstance(rows, list):
        return [], False
    replies, seen = [], set()
    truncated = False
    for child in rows:
        text = _comment_text(child)
        if not text or text in seen:
            continue
        seen.add(text)
        if len(replies) == MAX_COMMENT_REPLIES:
            truncated = True
            break
        if len(' '.join(child['content'].split())) > MAX_COMMENT_LENGTH:
            truncated = True
        replies.append(_comment_entry(child, text))
    return replies, truncated


def _note_comments(detail):
    for comments in (nested(detail, 'data', 'data', 'comments'), nested(detail, 'data', 'comments'),
                     nested(detail, 'comments')):
        rows = comments.get('list') if isinstance(comments, dict) else comments
        if isinstance(rows, list):
            break
    else:
        return [], False

    candidates = []
    for row in rows:
        text = _comment_text(row)
        if not text:
            continue
        replies, truncated = _comment_replies(row)
        truncated = truncated or len(' '.join(row['content'].split())) > MAX_COMMENT_LENGTH
        signals = set(_COMMENT_SIGNAL.findall(text))
        for reply in replies:
            signals.update(_COMMENT_SIGNAL.findall(reply['text']))
        if not signals:
            continue
        comment = _comment_entry(row, text)
        if replies:
            comment['replies'] = replies
        # Preserve original ranking; only retained rows contribute truncation metadata.
        candidates.append((bool(_COMMENT_QUESTION.search(text) or text.endswith(('?', '？'))),
                           -len(signals), -len(replies), comment, truncated))
    candidates.sort(key=lambda candidate: candidate[:3])
    selected = {}
    for _, _, _, comment, truncated in candidates:
        selected.setdefault(comment['text'], (comment, truncated))
    kept = list(selected.values())[:MAX_NOTE_COMMENTS]
    return [comment for comment, _ in kept], len(selected) > MAX_NOTE_COMMENTS or any(flag for _, flag in kept)


class NoteSearch:
    def __init__(self, store, query=None, *, image_reader=None):
        self.store, self.query = store, query
        self.image_reader = image_reader

    async def search_notes(self, session_id, city, keywords='', preferences=None, page=1, *, timeout=None):
        # The connected search_feeds protocol does not provide pagination.
        if type(page) is not int or page != 1:
            return {'status': 'unsupported_pagination', 'notes': [], 'evidence': []}
        if self.query is None:
            raise ProviderError('unavailable')
        keyword = ' '.join(part for part in [city, keywords, ' '.join(preferences or [])] if part)
        responses = await self._search_all(keyword, timeout)
        notes, refs, missing = [], [], []
        rankings, seen = {}, set()
        for sort, (feeds, status) in zip(NOTE_SORTS, responses, strict=True):
            if status:
                missing.append({'category': 'notes', 'sort_by': sort, 'status': status})
                continue
            for rank, item in enumerate(feeds, 1):
                if not isinstance(item, dict):
                    continue
                note_id = item.get('id')
                if not isinstance(note_id, str) or not note_id:
                    continue
                sort_ranks = rankings.setdefault(note_id, {})
                sort_ranks.setdefault(sort, rank)
                token = item.get('xsecToken') or item.get('xsec_token')
                if note_id in seen or not token:
                    continue
                seen.add(note_id)
                card = item.get('noteCard') or item.get('note_card') or {}
                if not isinstance(card, dict):
                    card = {}
                reference = self.store.save_provider_handle(session_id, {'note_id': note_id, 'token': token})
                note = {
                    'note_id': note_id, 'reference': reference,
                    'title': card.get('displayTitle') or card.get('title') or item.get('title', ''),
                    'published_at': card.get('time') or item.get('time'),
                }
                notes.append({**note, 'sort_ranks': sort_ranks})
                refs.append(evidence('xiaohongshu', note_id, note, 'historical'))
        if len(missing) == len(NOTE_SORTS):
            raise ProviderError(missing[0]['status'])
        status = 'partial' if missing else 'historical' if notes else 'no_results'
        return {'status': status, 'notes': notes, 'evidence': refs, 'missing': missing}

    async def _search_all(self, keyword, timeout):
        loop = asyncio.get_running_loop()
        deadline = None if timeout is None else loop.time() + timeout
        async with asyncio.timeout_at(deadline):
            login = await query_tool('xiaohongshu', self.query, 'check_login_status', {})
        if not login_ok(login):
            raise ProviderError('unauthorized')
        remaining = None if deadline is None else deadline - loop.time()
        if remaining is not None and remaining <= 0:
            raise TimeoutError

        tasks = [asyncio.create_task(self._search(keyword, sort)) for sort in NOTE_SORTS]
        try:
            done, pending = await asyncio.wait(tasks, timeout=remaining)
            if not done:
                raise TimeoutError
            return [([], 'timeout') if task in pending else task.result() for task in tasks]
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _search(self, keyword, sort):
        try:
            raw = await query_tool('xiaohongshu', self.query, 'search_feeds', {
                'keyword': keyword, 'filters': {'sort_by': sort},
            })
        except ProviderError as error:
            return [], error.status
        if not isinstance(raw, dict) or not isinstance(raw.get('feeds'), list):
            return [], 'unavailable'
        return raw['feeds'], None

    async def read_note(self, session_id, reference, expand_replies=False):
        if self.query is None:
            raise ProviderError('unavailable')
        # The store resolves opaque references in the current session and, in
        # multi-user mode, the current supplier credential environment.
        handle = self.store.provider_handle(session_id, reference)
        if not handle or not handle.get('token'):
            return {'status': 'unavailable', 'note': None, 'evidence': []}
        arguments = {'feed_id': handle['note_id'], 'xsec_token': handle['token']}
        if expand_replies:
            arguments.update(load_all_comments=True, click_more_replies=True,
                             limit=MAX_NOTE_COMMENTS, reply_limit=MAX_COMMENT_REPLIES)
        detail = await query_tool('xiaohongshu', self.query, 'get_feed_detail', arguments)
        # Detail may be nested in a second data envelope or returned directly.
        note = (nested(detail, 'data', 'data', 'note') or nested(detail, 'data', 'note')
                or nested(detail, 'note') or detail)
        if isinstance(note, dict):
            note = note.get('noteCard') or note.get('note_card') or note
        if not isinstance(note, dict) or note.get('noteId', handle['note_id']) != handle['note_id']:
            raise ProviderError('unavailable')
        text = note.get('desc') or note.get('description')
        comments, comments_truncated = _note_comments(detail)
        data = {'note_id': handle['note_id'], 'reference': reference, 'title': note.get('title', ''),
                'text': text if isinstance(text, str) else '', 'published_at': note.get('time'),
                'comments': comments}
        if comments_truncated:
            data['comments_truncated_by_collector'] = True
        self._add_images(session_id, note.get('imageList'), data)
        if not isinstance(text, str) and 'image_reference' not in data:
            return {'status': 'no_results', 'note': None, 'evidence': []}
        return {'status': 'historical', 'note': data,
                'evidence': [evidence('xiaohongshu', handle['note_id'], data, 'historical')]}

    def _add_images(self, session_id, images, note):
        if not isinstance(images, list) or not images:
            return
        note['image_count'] = len(images)
        note['image_numbers'] = []
        if not self.image_reader:
            return
        urls = {}
        for number, image in enumerate(images, 1):
            url = public_note_image_url(image) if isinstance(image, dict) else None
            if url:
                urls[str(number)] = url
        note['image_count'] = len(images)
        note['image_numbers'] = [int(number) for number in urls]
        if urls:
            note['image_reference'] = self.store.save_provider_handle(session_id, {
                'note_id': note['note_id'], 'title': note['title'], 'image_urls': urls,
            })

    async def read_note_image(self, session_id, reference, image_number):
        if type(image_number) is not int or image_number < 1:
            return {'status': 'invalid_arguments', 'missing': [{
                'category': 'note_image', 'status': 'invalid_arguments', 'field': 'image_number',
            }]}
        if self.image_reader is None:
            raise ProviderError('unavailable')
        handle = self.store.provider_handle(session_id, reference)
        if not handle or 'image_urls' not in handle:
            raise ProviderError('unavailable')
        url = public_note_image_url({'url': handle['image_urls'].get(str(image_number))})
        if not url:
            return {'status': 'invalid_arguments', 'missing': [{
                'category': 'note_image', 'status': 'invalid_arguments', 'field': 'image_number',
            }]}
        text = await self.image_reader(url)
        data = {'note_id': handle['note_id'], 'title': handle['title'], 'image_number': image_number,
                'description': text, 'content_basis': 'image_model_extraction'}
        reference = f"{handle['note_id']}:image:{image_number}"
        return {'status': 'historical', 'image': data,
                'evidence': [evidence('xiaohongshu', reference, data, 'historical')]}


class InsightSources:
    def __init__(self, amap_query=None, rail=None, rollinggo=None, *, amap_lock=None, flight=None):
        self.amap_query, self.rail, self.rollinggo = amap_query, rail, rollinggo
        self.flight = flight
        self.amap_lock = amap_lock if amap_lock is not None else asyncio.Lock()

    async def _amap(self, name, arguments):
        if self.amap_query is None:
            raise ProviderError('unavailable')
        with measured_queue('amap', 'amap') as acquired:
            async with self.amap_lock:
                acquired()
                raw = await query_tool('amap', self.amap_query, name, arguments)
        if not isinstance(raw, dict):
            raise ProviderError('unavailable')
        if raw.get('status') == '0':
            code = str(raw.get('infocode', ''))
            raise ProviderError('rate_limited' if code in {'10004', '10014', '10019', '10020', '10021'}
                                else 'unavailable')
        return raw

    async def resolve_place(self, city, name, candidate_id=None):
        raw = await self._amap('maps_text_search', {'keywords': name, 'city': city, 'citylimit': True})
        pois = {p['id']: p for p in raw.get('pois', []) if isinstance(p, dict) and p.get('id')}
        exact = {key: p for key, p in pois.items() if poi_name(p.get('name'), city) == poi_name(name, city)}
        matches = exact or pois
        options = [{key: p.get(key) for key in ('id', 'name', 'address', 'location', 'adname')}
                   for p in matches.values()]
        refs, missing = [], []
        status = 'ambiguous' if len(options) > 1 else 'unknown'
        if len(options) == 1:
            point = options[0]
            try:
                detail = await self._amap('maps_search_detail', {'id': point['id']})
                point.update({k: detail[k] for k in ('address', 'location', 'adname') if detail.get(k)})
                status = 'verified' if point.get('location') else 'unknown'
            except (ProviderError, TimeoutError) as error:
                status = 'partial'
                missing.append({'category': 'place_detail', 'status': getattr(error, 'status', 'timeout')})
        for point in options:
            refs.append(evidence('amap', point['id'], {**point, 'candidate_id': candidate_id},
                                 'verified' if point.get('location') else 'unknown'))
        return {'status': status, 'places': options, 'evidence': refs, 'missing': missing}

    async def query_weather(self, city, dates):
        try:
            valid_dates = bool(dates) and all(date.fromisoformat(day).isoformat() == day for day in dates)
        except (TypeError, ValueError):
            valid_dates = False
        if not valid_dates:
            return {'status': 'invalid_arguments', 'weather': {}, 'evidence': [], 'missing': [
                {'field': 'dates', 'status': 'invalid_arguments', 'detail': '请提供至少一个有效日期，格式 YYYY-MM-DD。'},
            ]}
        raw = await self._amap('maps_weather', {'city': city})
        forecasts = raw.get('forecasts') or []
        first = forecasts[0] if isinstance(forecasts, list) and forecasts else None
        casts = first.get('casts', forecasts) if isinstance(first, dict) else []
        casts = casts if isinstance(casts, list) else []
        fields = ('dayweather', 'nightweather', 'daytemp', 'nighttemp')
        casts_by_date = {
            day['date']: day for day in casts
            if isinstance(day, dict) and day.get('date') in dates
            and any(day.get(field) is not None and str(day[field]).strip() for field in fields)
        }
        weather, refs, missing = {}, [], []
        for day in dict.fromkeys(dates):
            cast = casts_by_date.get(day)
            if cast is None:
                weather[day] = {'status': 'pending_update'}
                missing.append({'category': 'weather', 'date': day, 'status': 'pending_update'})
                continue
            source = evidence('amap', f'weather:{city}:{day}', cast)
            refs.append(source)
            weather[day] = {**cast, **{key: source[key] for key in ('status', 'source', 'reference', 'queried_at')}}
        return {'status': 'partial' if missing and refs else 'verified' if refs else 'unknown',
                'weather': weather, 'evidence': refs, 'missing': missing}

    async def query_route(self, city, origin, destination, mode='walking', at=None,
                          origin_id=None, destination_id=None):
        invalid = [{'field': key, 'status': 'invalid_arguments',
                    'detail': '请提供有效的经度,纬度坐标。'}
                   for key, value in (('origin', origin), ('destination', destination))
                   if not _is_route_coordinate(value)]
        if mode not in ROUTE_MODES:
            invalid.append({'field': 'mode', 'status': 'invalid_arguments',
                            'detail': '步行用 walking，公交用 transit。'})
        if invalid:
            return {'status': 'invalid_arguments', 'routes': [], 'evidence': [], 'missing': invalid}
        if mode == 'transit':
            raw = await self._amap('maps_direction_transit_integrated', {
                'origin': origin, 'destination': destination, 'city': city, 'cityd': city,
            })
            options = raw.get('route', raw).get('transits') or []
        else:
            raw = await self._amap('maps_direction_walking', {'origin': origin, 'destination': destination})
            options = (raw.get('route') or {}).get('paths') or []
        routes = []
        for path in options:
            seconds = nonnegative_number(path.get('duration'))
            if seconds is not None:
                routes.append({'duration_minutes': ceil(seconds / 60), 'distance_meters': nonnegative_number(path.get('distance')),
                               'mode': mode, 'origin': origin, 'destination': destination,
                               'origin_id': origin_id, 'destination_id': destination_id,
                               'requested_at': at, 'time_basis': 'query_snapshot'})
        refs = [evidence('amap', f'route:{origin}:{destination}:{mode}:{i}', route)
                for i, route in enumerate(routes)]
        return {'status': 'verified' if routes else 'unknown', 'routes': routes, 'evidence': refs}

    async def query_rail(self, date, origin_station, destination_station, travelers, direction='outbound',
                         departure_from=None, departure_until=None, train=None, seat=None):
        if self.rail is None:
            raise ProviderError('unavailable')
        window = {key: value for key, value in (('departure_from', departure_from), ('departure_until', departure_until),
                                               ('train', train), ('seat', seat)) if value is not None}
        return await self.rail.query(date, origin_station, destination_station, travelers, direction=direction, **window)

    async def search_hotels(self, city, check_in, check_out, adults, name=None, *,
                            brands=None, chain_only=False, max_nightly_price_fen=None):
        if self.rollinggo is None:
            raise ProviderError('unavailable')
        raw = await self.rollinggo.search_hotels(
            city, name, check_in, check_out, adults,
            brands=brands, chain_only=chain_only, max_nightly_price_fen=max_nightly_price_fen,
        )
        failures = [{'category': 'lodging', **failure} for failure in raw.get('chain_failures', [])]
        if not raw.get('success'):
            return {'status': raw.get('status', 'unavailable'), 'hotels': [], 'evidence': [], 'missing': failures}
        supplier_hotels = [hotel for hotel in raw.get('hotelInformationList', [])
                           if isinstance(hotel, dict) and hotel.get('hotelId')]
        hotels, unpriced, refs = [], [], []
        over_budget = 0
        for hotel in supplier_hotels:
            price = hotel_search_price_fen(hotel)
            if max_nightly_price_fen is not None and price is not None and price > max_nightly_price_fen:
                over_budget += 1
                continue
            entry = {key: hotel.get(key) for key in ('hotelId', 'name', 'address', 'city', 'latitude', 'longitude',
                                                    'brand', 'tags', 'matched_chain_tags')}
            entry['reference_nightly_price_fen'] = price
            if max_nightly_price_fen is not None and price is None:
                unpriced.append(entry)
            else:
                hotels.append(entry)
            refs.append(evidence('rollinggo', str(entry['hotelId']), entry, 'estimated' if price is not None else 'unknown'))
        status = 'partial' if failures else 'available' if hotels else 'price_unknown' if unpriced else 'no_results'
        result = {'status': status,
                  'hotels': hotels,
                  'unpriced_hotels': unpriced, 'excluded_over_budget': over_budget, 'evidence': refs,
                  'missing': failures}
        if unpriced:
            result['missing'].append({'category': 'lodging', 'status': 'price_unknown', 'count': len(unpriced)})
        return result

    async def query_hotel_quote(self, hotel_id, check_in, check_out, adults, rooms=1,
                                candidate_id=None, hotel_name=None):
        if type(adults) is not int or not 1 <= adults <= 2:
            return {'status': 'unsupported_occupancy', 'missing': [{
                'field': 'adults', 'status': 'unsupported_occupancy',
                'detail': '请填写单间参考入住的成人数。标间填 2，单人查价填 1。',
            }]}
        if self.rollinggo is None:
            raise ProviderError('unavailable')
        return await self.rollinggo.quote_hotel(hotel_id, check_in, check_out, adults, rooms=rooms,
                                              candidate_id=candidate_id, hotel_name=hotel_name)

    async def query_flights(self, **arguments):
        if self.flight is None:
            raise ProviderError('unavailable')
        return await self.flight.search(**arguments)
