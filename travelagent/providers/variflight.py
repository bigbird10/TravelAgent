"""Read-only VariFlight cabin fare snapshots."""

import ast
import asyncio
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re

from .adapters import LOCAL_ZONE, evidence, query_tool
from .flight_price_compare import SOURCE as SUPPLEMENT_SOURCE, departure_window
from .mcp import ProviderError


FLIGHT_CABINS = ('ECONOMY', 'PREMIUM_ECONOMY', 'BUSINESS', 'FIRST')
FLIGHT_PLACE_KINDS = ('city', 'airport')
FLIGHT_ENDPOINT = 'https://ai.variflight.com/servers/aviation/mcp'
PRICE_TOOL = 'getFlightPriceByCities'
_IATA = re.compile(r'[A-Za-z]{3}', re.ASCII)
_PRICE_PREFIX = 'Flight prices: '
_MAX_QUOTE_TEXT = 1_000_000


def _iata(value):
    return value.upper() if isinstance(value, str) and _IATA.fullmatch(value) else None


def _price_rows(payload):
    if isinstance(payload, str):
        if not payload.startswith(_PRICE_PREFIX) or len(payload) > _MAX_QUOTE_TEXT:
            raise ProviderError('unavailable')
        try:
            payload = ast.literal_eval(payload[len(_PRICE_PREFIX):])
        except (SyntaxError, ValueError, RecursionError):
            raise ProviderError('unavailable') from None
    if not isinstance(payload, dict):
        raise ProviderError('unavailable')
    status = str(payload.get('code'))
    if status != '200':
        raise ProviderError({'401': 'unauthorized', '403': 'unauthorized',
                             '429': 'rate_limited'}.get(status, 'unavailable'))
    rows = payload.get('data')
    if (isinstance(rows, dict) and type(rows.get('error_code')) is int
            and rows.get('error') == '暂无数据'):
        return []
    if not isinstance(rows, list):
        raise ProviderError('unavailable')
    return rows


def _fen(value):
    try:
        amount = Decimal(str(value))
        if amount.is_finite() and amount >= 0 and amount.adjusted() <= 12:
            return int((amount * 100).to_integral_value(rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        pass
    return None


def _cabin_type(cabin):
    name = cabin.get('classname')
    code = cabin.get('cabinclass')
    if isinstance(name, str) and '经济' in name and any(word in name for word in ('超级', '高端', '优选', '豪华', '特选')):
        return 'PREMIUM_ECONOMY'
    return {'Y': 'ECONOMY', 'W': 'PREMIUM_ECONOMY', 'C': 'BUSINESS',
            'J': 'BUSINESS', 'F': 'FIRST'}.get(code) if isinstance(code, str) else None


def _local_time(value):
    try:
        return datetime.fromtimestamp(int(value), LOCAL_ZONE).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _options(rows, origin_airport, destination_airport, scope):
    options = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        origin = _iata(row.get('flightdepcode'))
        destination = _iata(row.get('flightarrcode'))
        if ((origin_airport and origin_airport != origin)
                or (destination_airport and destination_airport != destination)):
            continue
        number = row.get('flightno')
        dep_time = _local_time(row.get('flightdeptimeplandate'))
        arr_time = _local_time(row.get('flightarrtimeplandate'))
        if (not origin or not destination or not isinstance(number, str) or not number.strip()
                or not dep_time or not arr_time or dep_time[:10] != scope['date'] or arr_time < dep_time):
            continue
        raw_cabins = row.get('cabins')
        cabins = raw_cabins if isinstance(raw_cabins, list) else []
        fares = []
        for cabin in cabins:
            if not isinstance(cabin, dict) or _cabin_type(cabin) != scope['cabin']:
                continue
            seats = cabin.get('seatnum')
            fares.append({
                'cabin_name': cabin.get('classname') if isinstance(cabin.get('classname'), str) else None,
                'cabin_code': cabin.get('cabincode') if isinstance(cabin.get('cabincode'), str) else None,
                'price_fen': _fen(cabin.get('price')),
                'reported_seats': seats if type(seats) is int and seats >= 0 else None,
            })
        status = 'verified' if any(fare['price_fen'] is not None for fare in fares) else 'fare_unavailable'
        options.append({
            'direction': scope['direction'],
            'segment': {'flightNumber': number, 'depTime': dep_time, 'arrTime': arr_time,
                        'depAirport': origin, 'arrAirport': destination},
            'currency': 'CNY', 'price_basis': 'published_cabin_fare',
            'airport_construction_fee_fen': _fen(row.get('tax')),
            'fuel_surcharge_fen': _fen(row.get('oilfee')),
            'fares': fares, 'quote_scope': scope, 'status': status,
        })
    return options


class VariFlight:
    def __init__(self, query, *, supplement=None, tool_timeout=25):
        self.query = query
        self.supplement = supplement
        self.tool_timeout = tool_timeout

    async def search(self, origin, destination, departure_date, adults, children, *, cabin='ECONOMY',
                     origin_kind='city', destination_kind='city', return_date=None,
                     origin_city_code=None, destination_city_code=None, time_pref=None, return_time_pref=None):
        try:
            windows = tuple(map(departure_window, (time_pref, return_time_pref)))
        except (TypeError, ValueError):
            return {'status': 'invalid_arguments', 'missing': [{'category': 'flight',
                    'status': 'invalid_arguments', 'detail': '请使用支持的起飞时段，例如上午、下午或10点。'}]}
        try:
            departure = date.fromisoformat(departure_date)
            returning = date.fromisoformat(return_date) if return_date is not None else None
            valid_dates = (departure.isoformat() == departure_date and
                           (returning is None or (returning > departure and returning.isoformat() == return_date)))
        except (TypeError, ValueError):
            valid_dates = False
        if (not valid_dates or origin_kind not in FLIGHT_PLACE_KINDS or destination_kind not in FLIGHT_PLACE_KINDS
                or cabin not in FLIGHT_CABINS or type(adults) is not int or adults < 1
                or type(children) is not int or children < 0):
            return {'status': 'invalid_arguments', 'missing': [{'category': 'flight',
                    'status': 'invalid_arguments', 'detail': '请核对起降地类型、日期、成人及儿童人数和舱等。'}]}

        places = []
        for field, value, kind, city in (
            ('origin', origin, origin_kind, origin_city_code),
            ('destination', destination, destination_kind, destination_city_code),
        ):
            code = _iata(value)
            city_code = _iata(city) if kind == 'airport' else code
            if not code or not city_code:
                return {'status': 'invalid_arguments', 'missing': [{'category': 'flight_location',
                        'field': field, 'status': 'invalid_arguments',
                        'detail': '请传入已确认的 IATA 三字码。指定机场时同时提供所属城市的 IATA 三字码。'}]}
            places.append((city_code, code if kind == 'airport' else None))

        deadline = asyncio.get_running_loop().time() + self.tool_timeout - 0.5
        legs = [('outbound', departure_date, places, time_pref, windows[0])]
        if returning is not None:
            legs.append(('return', return_date, tuple(reversed(places)), return_time_pref, windows[1]))
        results = []
        result = {'options': [], 'option_count': 0, 'directions': {}, 'evidence': [], 'missing': []}
        for direction, day, ((dep_city, dep_airport), (arr_city, arr_airport)), preference, window in legs:
            scope = {'direction': direction, 'date': day, 'origin_city_code': dep_city,
                     'destination_city_code': arr_city, 'origin_airport': dep_airport,
                     'destination_airport': arr_airport, 'cabin': cabin}
            if preference:
                scope['time_pref'] = preference
            try:
                if self.query is None:
                    raise ProviderError('unavailable')
                rows = _price_rows(await query_tool('variflight', self.query, PRICE_TOOL,
                    {'dep_city': dep_city, 'arr_city': arr_city, 'dep_date': day}))
                options = _options(rows, dep_airport, arr_airport, scope)
                if rows and not options and not (dep_airport or arr_airport):
                    raise ProviderError('unavailable')
                if preference:
                    options = [option for option in options
                               if window[0] <= option['segment']['depTime'][11:16] <= window[1]]
                statuses = {option['status'] for option in options}
                status = 'partial' if len(statuses) > 1 else next(iter(statuses), 'no_results')
            except ProviderError as error:
                status, options = error.status, []
            results.append((scope, preference, window, status, options))

        for scope, preference, window, primary_status, primary in results:
            direction, day = scope['direction'], scope['date']
            secondary, supplement_status = [], None
            if self.supplement and cabin == 'ECONOMY' and (
                    preference or not any(option['status'] == 'verified' for option in primary)):
                supplement_status, secondary = await self._supplement(scope, preference, window, deadline)
            status = primary_status
            if secondary and primary_status not in {'verified', 'partial'}:
                status = 'estimated'
            elif primary_status == 'no_results' and supplement_status not in {None, 'no_results'}:
                status = supplement_status
            entry = {'status': status, 'option_count': len(primary) + len(secondary)}
            if supplement_status is not None:
                entry.update(primary_status=primary_status, supplement_status=supplement_status)
            result['directions'][direction] = entry
            result['option_count'] += entry['option_count']
            if primary_status != 'verified':
                missing_status = primary_status if status == 'estimated' else status
                result['missing'].append({'category': 'flight', 'direction': direction, 'status': missing_status})
            primary.sort(key=lambda option: option['status'] != 'verified')
            ordered = ([(option, 'variflight') for option in primary if option['status'] == 'verified']
                       + [(option, SUPPLEMENT_SOURCE) for option in secondary]
                       + [(option, 'variflight') for option in primary if option['status'] != 'verified'])
            # Explicit time comparisons retain a supplementary quote even if the primary list fills the limit.
            if secondary and all(source == 'variflight' for _, source in ordered[:10]):
                ordered[9] = (secondary[0], SUPPLEMENT_SOURCE)
            for index, (option, source) in enumerate(ordered[:10]):
                reference = f'flight:{day}:{direction}:{option["segment"]["flightNumber"]}:{index}'
                ref = evidence(source, reference, option, option['status'])
                result['evidence'].append(ref)
                result['options'].append({**option, 'evidence': ref})

        statuses = {entry['status'] for entry in result['directions'].values()}
        result['status'] = 'partial' if len(statuses) > 1 else next(iter(statuses))
        if result['options'] and adults + children > 1:
            result['missing'].append({'category': 'flight_group_quote', 'status': 'fare_unavailable'})
        return result

    async def _supplement(self, scope, preference, window, deadline):
        try:
            async with asyncio.timeout_at(min(deadline, asyncio.get_running_loop().time() + 12)):
                if deadline <= asyncio.get_running_loop().time():
                    return 'timeout', []
                options = await self.supplement.search(scope, preference, window)
        except TimeoutError:
            return 'timeout', []
        except ProviderError as error:
            return error.status, []
        return ('estimated' if options else 'no_results'), options
