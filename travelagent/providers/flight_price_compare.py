"""Supplementary domestic flight quotes from FlightPriceCompare 4.0.3."""

import asyncio
from collections import Counter
from datetime import date, datetime, time, timedelta
import json
import re
import sys

from ..telemetry import measured_queue
from .adapters import LOCAL_ZONE, query_tool
from .mcp import McpStdio, ProviderError

SOURCE = 'flight_price_compare'
TOOL = 'flight_compare'
TIME_PERIODS = {
    '早班机': ('06:00', '09:00'), '早班': ('06:00', '09:00'),
    '上午': ('08:00', '11:00'), '中午': ('11:00', '14:00'),
    '下午': ('14:00', '17:00'), '傍晚': ('17:00', '19:00'),
    '晚上': ('18:00', '21:00'), '红眼': ('22:00', '23:59'), '红眼航班': ('22:00', '23:59'),
}
_CLOCK = r'(?:[01]\d|2[0-3]):[0-5]\d'
_ROW = re.compile(rf'^\*\*\d+\. [^*\n]+ ([A-Z0-9]{{2}}\d{{3,4}})\*\*  ({_CLOCK})-({_CLOCK})([^\n]*)(?:\n(   [^\n]+))?', re.M)
_PORTS = re.compile(r'  ([^\s→]{1,40})→([^\s→]{1,40})')
_PRICE = re.compile(r'(途牛|同程|美团) ¥([1-9]\d{0,7})(起)?(?=\s|最低价|（|$)')
_COMMAND = (
    sys.executable, '-I', '-c',
    'import truststore; truststore.inject_into_ssl(); from flight_price_compare_mcp.server import main; main()',
)


def departure_window(preference):
    if preference is None:
        return '00:00', '23:59'
    if preference in TIME_PERIODS:
        return TIME_PERIODS[preference]
    match = re.fullmatch(r'([01]?\d|2[0-3])(?::([0-5]\d))?[点时]', preference)
    if match is None:
        raise ValueError('unsupported departure preference')
    hour, minute = match.groups()
    target = 60 * int(hour) + int(minute or 0)

    def clock(minutes):
        return f'{minutes // 60:02d}:{minutes % 60:02d}'

    return clock(max(0, target - 45)), clock(min(1439, target + 45))


def _airport(label, names):
    label = re.sub(r'(?:航站楼)?T\d+[A-Z]?$', '', label)
    if label in names:
        return label
    matches = [code for code, name in names.items() if name in label]
    return matches[0] if len(matches) == 1 else None


def _options(text, origin, destination, scope, names, window):
    day = scope['date']
    preference = scope.get('time_pref')
    if preference and text == f'未找到{origin}→{destination} {day} {preference}时段的航班':
        return []
    if not isinstance(text, str) or not text.startswith(f'✈️ **{origin}→{destination}** {day} 机票比价\n'):
        # 4.0.3 uses the same message for no inventory, an upstream error and rate limiting.
        raise ProviderError('unavailable')
    records = _ROW.findall(text)
    if not records:
        raise ProviderError('unavailable')
    options = {}
    for number, start, end, details, prices in records:
        if not window[0] <= start <= window[1]:
            continue
        # Booking URLs are presentation data and can contain arbitrary text.
        prices = (prices or details).split(' [去预订→]', 1)[0]
        quotes = [{'platform': platform, 'price_fen': int(amount) * 100, 'starting_price': bool(starting)}
                  for platform, amount, starting in _PRICE.findall(prices)]
        if not quotes:
            continue
        ports = _PORTS.search(details)
        dep, arr = (_airport(label, names) for label in ports.groups()) if ports else (None, None)
        if ((scope['origin_airport'] and dep != scope['origin_airport'])
                or (scope['destination_airport'] and arr != scope['destination_airport'])):
            continue
        departure = datetime.combine(date.fromisoformat(day), time.fromisoformat(start), LOCAL_ZONE)
        arrival = datetime.combine(departure.date(), time.fromisoformat(end), LOCAL_ZONE)
        if arrival < departure:
            arrival += timedelta(days=1)
        best = min(quotes, key=lambda quote: quote['price_fen'])
        options[number] = {
            'direction': scope['direction'],
            'segment': {'flightNumber': number, 'depTime': departure.isoformat(), 'arrTime': arrival.isoformat(),
                        'depAirport': dep, 'arrAirport': arr},
            'currency': 'CNY', 'price_basis': 'platform_reference',
            'reference_price_fen': best['price_fen'], 'platform': best['platform'],
            'starting_price': best['starting_price'], 'platform_quotes': quotes,
            'airport_construction_fee_fen': None, 'fuel_surcharge_fen': None, 'fares': [],
            'quote_scope': {**scope, 'cabin': None}, 'status': 'estimated',
        }
    return sorted(options.values(), key=lambda option: option['reference_price_fen'])


class FlightPriceCompare:
    def __init__(self, city_codes, airport_names):
        counts = Counter(city_codes.values())
        self.cities = {code: city for city, code in city_codes.items() if counts[code] == 1}
        self.cities.update(BJS='北京', PEK='北京', SHA='上海', CTU='成都')
        self.airports = airport_names
        self.lock = asyncio.Lock()
        self.next_request = 0

    async def _query(self, name, arguments):
        loop = asyncio.get_running_loop()
        with measured_queue(SOURCE, 'mcp') as acquired:
            async with self.lock:
                await asyncio.sleep(max(0, self.next_request - loop.time()))
                acquired()
                self.next_request = loop.time() + 6
                # Run the separately versioned package without application credentials in its environment.
                async with McpStdio(_COMMAND, SOURCE, env={'TZ': 'Asia/Shanghai'}) as client:
                    result = await client.call('tools/call', {'name': name, 'arguments': arguments})
        if result.get('isError'):
            raise ProviderError('unavailable')
        content = result['content'][0]['text']
        return json.loads(content)['text'] if content.startswith('{') else content

    async def search(self, scope, preference, window):
        origin = self.cities.get(scope['origin_city_code'])
        destination = self.cities.get(scope['destination_city_code'])
        if not origin or not destination:
            raise ProviderError('unavailable')
        arguments = {'fromCity': origin, 'toCity': destination, 'date': scope['date'], 'sortMode': 'cheapest'}
        if preference:
            arguments['timePref'] = preference
        try:
            text = await query_tool(SOURCE, self._query, TOOL, arguments)
            return _options(text, origin, destination, scope, self.airports, window)
        except (ValueError, TypeError, AttributeError, OSError, OverflowError, KeyError, IndexError):
            raise ProviderError('unavailable') from None
