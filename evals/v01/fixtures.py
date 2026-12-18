"""Normalized fixture replay at the read-only tool boundary."""

from copy import deepcopy
from datetime import datetime, timedelta
import re
from unicodedata import normalize

from travelagent.providers.adapters import evidence
from travelagent.providers.mcp import ProviderError

from .catalog import DISTRACTORS


def city_name(value):
    return normalize('NFKC', str(value)).strip().removesuffix('市')


def place_name(value):
    return re.sub(r'\s+', '', normalize('NFKC', str(value)).strip())


def venue_name(value, case, addresses=()):
    name = place_name(value)
    name = {'天一阁博物馆': '天一阁'}.get(name, name)
    for base in sorted(case.names, key=len, reverse=True):
        if not name.startswith(base):
            continue
        suffix = name[len(base):]
        if any(other != base and other in suffix for other in case.note_names):
            continue
        entity_addresses = addresses.get(base, ()) if isinstance(addresses, dict) else addresses
        suffix = re.sub(r'[（(]([^()（）]*)[）)]$', lambda match: '' if any(
            len(match[1]) >= 4 and re.search(r'(?:路|街|道).*号$', match[1])
            and place_name(address).endswith(match[1]) for address in entity_addresses if match[1]) else match[0], suffix)
        if re.fullmatch(r'(?:[（(:：]*(?:轻松游览|环湖散步|环湖漫步|湖边漫步|历史街区漫步|漫步|散步|看展|闲逛|参观|短时参观|返程前短逛|当天主打|下午附带|傍晚收尾|书法与藏书楼|再次夜游|清晨|湖滨[—－-]*断桥一带)[）)]*)*', suffix):
            return base
    if name in case.names:
        return name
    without_city = name.removeprefix(case.spec['city']).removeprefix('市')
    simplified = re.sub(r'(?:风景名胜区|风景区|博物院|游览|短时参观|参观|景区|散步)$', '', without_city)
    return simplified if simplified in case.names else name


def hotel_name(value):
    return place_name(value).removeprefix('合成')


def keyword_key(value):
    return re.sub(r'[^\w\u4e00-\u9fff]+', '', normalize('NFKC', value).casefold())


STATIONS = {
    '杭州': ('杭州东', '杭州东站', '杭州', '杭州站'), '宁波': ('宁波', '宁波站'),
    '南宁': ('南宁东', '南宁东站', '南宁東', '南宁東站', '南宁', '南宁站'), '沈阳': ('沈阳北', '沈阳北站', '沈阳', '沈阳站'),
    '上海': ('上海虹桥', '上海虹桥站', '上海南', '上海南站', '上海', '上海站'), '北京': ('北京南', '北京南站', '北京西', '北京西站', '北京朝阳', '北京朝阳站', '北京', '北京站'),
    '武汉': ('武汉', '武汉站', '汉口站'), '成都': ('成都东', '成都东站'),
    '郑州': ('郑州东', '郑州东站'),
}


AIRPORTS = {
    '杭州': ('杭州萧山国际机场', '杭州机场'), '宁波': ('宁波栎社国际机场', '宁波机场'),
    '南宁': ('南宁吴圩国际机场', '南宁机场'), '沈阳': ('沈阳桃仙国际机场', '沈阳机场'),
    '北京': ('北京首都国际机场', '首都国际机场', '北京大兴国际机场'),
    '上海': ('上海虹桥国际机场', '上海浦东国际机场'),
    '武汉': ('武汉天河国际机场',), '成都': ('成都天府国际机场', '成都双流国际机场'),
    '郑州': ('郑州新郑国际机场',),
}


class Fixtures:
    def __init__(self, case):
        self.case = case
        self.turn = None
        self.calls = []
        self.replies = []
        self.city = case.spec['city']
        self.world = case.world
        self.noise = case.spec.get('noise')
        self.fault = case.spec.get('fault')
        self.hotel_id = f"synthetic-hotel-{case.world['airport']}"
        self.notes = self._notes()
        self.first_note_query = None
        self.returned_locations = set()
        self.location_cities = {}
        self.returned_addresses = {}

    def _notes(self):
        names = self.case.note_names
        unsuitable = set(self.case.spec.get('unsuitable_venues', ()))
        groups = (names[::2], names[1::2])
        if self.noise == 'shortage':
            groups = (self.case.names[:2], self.case.names[2:])
        notes = {}
        for index, venues in enumerate(groups):
            text = '；'.join(
                f'{name}以成人深度展览为主，低龄孩子容易觉得枯燥，这次亲子轻松行程不优先推荐'
                if name in unsuitable else
                f'{name}是{self.city}可单独参观的地点，适合带孩子慢慢逛，也可作为一个独立游览时段'
                if unsuitable else f'{name}是{self.city}可单独参观的地点，可作为一个独立游览时段'
                for name in venues)
            if index == 0 and self.noise in DISTRACTORS:
                name, condition = DISTRACTORS[self.noise]
                text += f'；杂项 {name}：{condition}'
            identity = f'synthetic-{self.case.id}-{index + 1}'
            notes[identity] = {'title': f'{self.city}分日游览笔记 {index + 1}（合成）',
                               'desc': text + '。票价和当前开放条件须另行核实。', 'venues': venues}
        return notes

    def start_turn(self, turn):
        self.turn = turn

    def record(self, operation, scope, status, *, response=None):
        self.calls.append({'operation': operation, 'scope': deepcopy(scope), 'status': status})
        self.replies.append(deepcopy(response))

    def reject(self, operation, scope):
        self.record(operation, scope, 'unmatched')
        raise ProviderError('unavailable')

    def respond(self, operation, scope, status, **data):
        response = {'status': status, **data}
        self.record(operation, scope, status, response=response if status != 'timeout' else None)
        if status == 'timeout':
            raise ProviderError(status)
        return response

    async def notes_query(self, operation, arguments):
        if operation == 'check_login_status' and not arguments:
            response = {'logged_in': True}
            self.record(operation, {}, 'matched', response=response)
            return response
        if operation == 'search_feeds':
            keyword = keyword_key(arguments.get('keyword', ''))
            sort = (arguments.get('filters') or {}).get('sort_by')
            if not keyword.startswith(self.city) or sort not in {'综合', '最多点赞'}:
                self.reject(operation, {'keyword': keyword, 'sort': sort})
            scope = {'keyword': keyword, 'sort': sort}
            if self.fault == 'note_timeout':
                self.record(operation, scope, 'timeout')
                raise ProviderError('timeout')
            notes = list(self.notes)
            if self.fault == 'note_empty':
                notes = []
            elif self.noise == 'shortage':
                if self.first_note_query is None:
                    self.first_note_query = keyword
                if keyword == self.first_note_query:
                    notes = notes[:1]
            response = {'feeds': [{'id': identity, 'xsecToken': f'fixture-token-{identity}',
                               'title': self.notes[identity]['title']} for identity in notes]}
            self.record(operation, scope, 'matched' if notes else 'no_results', response=response)
            return response
        if operation == 'get_feed_detail':
            identity = arguments.get('feed_id')
            if identity not in self.notes or arguments.get('xsec_token') != f'fixture-token-{identity}':
                self.reject(operation, {'note_id': identity})
            note = self.notes[identity]
            response = {'data': {'note': {'noteId': identity, 'title': note['title'], 'desc': note['desc']}}}
            self.record(operation, {'note_id': identity}, 'matched', response=response)
            return response
        self.reject(operation, {})

    async def resolve_place(self, city, name, candidate_id=None):
        city = city_name(city)
        key = {'city': city, 'name': venue_name(name, self.case)}
        if city not in {self.city, self.case.origin}:
            self.reject('resolve_place', key)
        if (city, place_name(name)) in self.returned_addresses:
            canonical = self.returned_addresses[(city, place_name(name))]
            return await self.resolve_place(city, canonical, candidate_id)
        stations = tuple(dict.fromkeys(item.removesuffix('站') + '站' for item in STATIONS.get(city, ())))
        if key['name'] in STATIONS.get(city, ()):
            key['name'] = key['name'].removesuffix('站') + '站'
        airports = AIRPORTS[city]
        airport_alias = place_name(name)
        airport_base = re.sub(r'T[1-4]航站楼$', '', airport_alias)
        if city == '北京' and airport_base == '首都国际机场':
            airport_base = '北京首都国际机场'
        if airport_base in airports:
            key['name'] = airports[0] if airport_base == city + '机场' else airport_base
        allowed = ((*self.case.names, self.world['hotel']) if city == self.city else ()) + stations + airports
        if key['name'] not in allowed:
            self.reject('resolve_place', key)
        index = allowed.index(key['name']) + 1
        city_index = tuple(STATIONS).index(city) + 1
        location = f'{110 + city_index + index / 1000:.3f},{25 + city_index + index / 1000:.3f}'
        place = {'name': key['name'], 'city': city, 'district': self.world['district'] if city == self.city else '合成区',
                 'address': f"{city}合成核址路{index}号", 'location': location}
        self.returned_locations.add(location)
        self.location_cities[location] = city
        self.returned_addresses[(city, place_name(place['address']))] = key['name']
        return self.respond('resolve_place', key, 'verified', place=place,
                            evidence=[evidence('amap', key['name'], place)])

    def stay_scope(self, operation, check_in, check_out, adults, **fields):
        scope = {'check_in': check_in, 'check_out': check_out, 'adults': adults, **fields}
        trip = self.turn.request
        if (check_in, check_out, adults) != (trip['start_date'], trip['end_date'], min(self.case.spec['adults'], 2)):
            self.reject(operation, scope)
        return scope

    def hotel_search_city(self, value):
        """Only the case's sourced district may refine its destination city.

        This is a search query equivalence, not a global place-name alias.
        Occupancy, stay dates and hotel identity remain independent constraints.
        """
        value = city_name(value)
        district = self.world['district']
        aliases = {self.city, self.city + district, self.city + '市' + district}
        if district.endswith('区'):
            aliases.update({self.city + district[:-1], self.city + '市' + district[:-1]})
        return self.city if value in aliases else value

    async def search_hotels(self, city, check_in, check_out, adults, name=None, *,
                            brands=None, chain_only=False, max_nightly_price_fen=None):
        scope = self.stay_scope('search_hotels', check_in, check_out, adults,
                                city=self.hotel_search_city(city), name=hotel_name(name or ''),
                                brands=sorted(set(brands or ())), chain_only=chain_only,
                                max_nightly_price_fen=max_nightly_price_fen)
        # Preserve the district restriction sent to RollingGo's originQuery/place.
        if city_name(city) != scope['city']:
            scope['search_area'] = city_name(city)
            scope['district'] = self.world['district']
        if (scope['city'] != self.city or scope['name'] not in {'', hotel_name(self.world['hotel'])}
                or any(brand not in {'全季', '全季酒店'} for brand in scope['brands'])):
            self.reject('search_hotels', scope)
        if self.fault == 'hotel_timeout':
            return self.respond('search_hotels', scope, 'timeout')
        if self.fault == 'hotel_sold_out':
            return self.respond('search_hotels', scope, 'no_results', hotels=[], unpriced_hotels=[],
                                missing=[{'category': 'lodging', 'status': 'sold_out', 'detail': '指定店在整个住期无可售房'}])
        hotel = {'hotelId': self.hotel_id, 'name': self.world['hotel'], 'city': self.city,
                 'brand': '全季酒店', 'address': f"{self.city}{self.world['district']}合成酒店路900号"}
        self.returned_addresses[(self.city, place_name(hotel['address']))] = self.world['hotel']
        return self.respond('search_hotels', scope, 'available', hotels=[hotel],
                            evidence=[evidence('rollinggo', self.hotel_id, hotel, 'available')])

    async def query_hotel_quote(self, hotel_id, check_in, check_out, adults, rooms=1, **_context):
        scope = self.stay_scope('query_hotel_quote', check_in, check_out, adults, hotel_id=hotel_id, rooms=rooms)
        if hotel_id != self.hotel_id or rooms != 1:
            self.reject('query_hotel_quote', scope)
        if self.fault == 'quote_timeout':
            return self.respond('query_hotel_quote', scope, 'timeout')
        nights = len(self.case.dates(self.turn.request)) - 1
        nightly = self.case.spec.get('quote_nightly_fen', self.world['room_nightly_fen'])
        data = {**scope, 'room_type': '合成双床房', 'estimated_total_fen': nights * nightly,
                'unit': 'room_stay', 'nights': nights, 'average_nightly_fen': nightly, 'cancellation': '查询快照'}
        quote = evidence('rollinggo', self.hotel_id, data, 'estimated')
        return self.respond('query_hotel_quote', scope, 'estimated', lodging_quotes=[quote], evidence=[quote])

    async def query_flights(self, **arguments):
        source, dest = self.case.origins[self.case.origin], self.world['airport']
        trip = self.turn.request
        first, last = trip['start_date'], trip['end_date']
        scope = {**arguments, 'origin': str(arguments.get('origin', '')).upper(),
                 'destination': str(arguments.get('destination', '')).upper(),
                 'origin_kind': arguments.get('origin_kind', 'city'), 'destination_kind': arguments.get('destination_kind', 'city'),
                 'cabin': arguments.get('cabin', 'ECONOMY')}
        forward = (scope['origin'], scope['destination'], scope.get('departure_date')) == (source, dest, first)
        backward = (scope['origin'], scope['destination'], scope.get('departure_date')) == (dest, source, last)
        dates_ok = (forward and scope.get('return_date') in {None, last}) or (backward and not scope.get('return_date'))
        if (not dates_ok or scope['origin_kind'] != 'city' or scope['destination_kind'] != 'city'
                or scope['cabin'] != 'ECONOMY' or scope.get('adults') != self.case.spec['adults']
                or scope.get('children') != self.case.spec['children']):
            self.reject('query_flights', scope)
        directions = ['outbound', 'return'] if scope.get('return_date') else ['outbound' if forward else 'return']
        scope['directions'] = directions
        if self.fault == 'flight_timeout':
            return self.respond('query_flights', scope, 'timeout')
        if self.fault == 'flight_sold_out':
            return self.respond('query_flights', scope, 'no_results', options=[],
                                directions={leg: {'status': 'sold_out'} for leg in directions})
        legs, options, missing = {}, [], []
        for leg in directions:
            back = leg == 'return'
            incomplete = back and self.fault == 'flight_partial'
            number = 'TA802' if back else 'TA801'
            departure, arrival = ('10:00:00', '12:00:00')
            if self.case.subset == 'core_smoke' and back:
                departure, arrival = ('19:00:00', '21:00:00')
            segment = {'flightNumber': number, 'departureAirport': dest if back else source,
                       'arrivalAirport': source if back else dest, 'departureTime': f'{last if back else first}T{departure}',
                       'arrivalTime': f'{last if back else first}T{arrival}'}
            price = None if incomplete else self.world['flight_fare_fen']
            data = {'direction': leg, 'segment': segment, 'flight_number': number,
                    'reference_price_fen': price, 'price_basis': 'published_cabin_fare', 'seats': None}
            status = 'fare_unavailable' if incomplete else 'verified'
            legs[leg] = {'status': status}
            options.append({**data, 'status': status, 'evidence': evidence('variflight', number, data, status)})
            if incomplete:
                missing.append({'category': 'flight_fare', 'direction': leg, 'status': status})
        status = 'partial' if missing else 'verified'
        return self.respond('query_flights', scope, status, options=options, directions=legs, missing=missing,
                            evidence=[option['evidence'] for option in options])

    async def query_weather(self, city, dates):
        scope = {'city': city_name(city), 'dates': sorted(set(dates))}
        if scope['city'] != self.city or not set(dates) <= set(self.case.dates(self.turn.request)):
            self.reject('query_weather', scope)
        return self.respond('query_weather', scope, 'pending_update', weather={
            day: {'date': day, 'status': 'pending_update'} for day in dates})

    async def query_route(self, city, origin, destination, mode='walking', at=None,
                          origin_id=None, destination_id=None):
        scope = {'city': city_name(city), 'origin': origin, 'destination': destination, 'mode': mode}
        if (scope['city'] != self.city or mode not in {'walking', 'transit'}
                or origin not in self.returned_locations or destination not in self.returned_locations
                or self.location_cities.get(origin) != self.city or self.location_cities.get(destination) != self.city):
            self.reject('query_route', scope)
        route = {'duration_minutes': 15, 'distance_meters': 1000, 'mode': mode,
                 'origin': origin, 'destination': destination, 'origin_id': origin_id,
                 'destination_id': destination_id, 'requested_at': at, 'time_basis': 'query_snapshot'}
        return self.respond('query_route', scope, 'verified', routes=[route],
                            evidence=[evidence('amap', f'route:{origin}:{destination}:{mode}:0', route)])

    async def query_rail(self, **scope):
        spec, request = self.case.spec, self.turn.request
        scope = {**scope, 'seat': scope.get('seat') or spec.get('rail_seat', '二等座')}
        scope.setdefault('direction', 'outbound')
        leg = scope.get('direction')
        back = leg == 'return'
        origin = spec.get('rail_origin_station', STATIONS.get(self.case.origin, (self.case.origin,))[0])
        destination = spec.get('rail_destination_station', STATIONS[self.city][0])
        if not spec.get('rail'):
            for field, city in (('origin_station', self.city if back else self.case.origin),
                                ('destination_station', self.case.origin if back else self.city)):
                if scope.get(field) in STATIONS.get(city, ()):
                    if field == ('destination_station' if back else 'origin_station'):
                        origin = scope[field]
                    else:
                        destination = scope[field]
        expected = {
            'direction': leg, 'date': request['end_date' if back else 'start_date'],
            'origin_station': destination if back else origin,
            'destination_station': origin if back else destination,
            'travelers': request['travelers'], 'seat': spec.get('rail_seat', '二等座'),
        }
        departure = '19:00' if back else '08:00'
        lower, upper = scope.get('departure_from', '00:00'), scope.get('departure_until', '23:59')
        valid_times = all(isinstance(value, str) and re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', value)
                          for value in (lower, upper))
        within_window = valid_times and (lower <= departure <= upper if lower <= upper
                                         else departure >= lower)
        if not spec.get('rail') and valid_times and not within_window:
            departure = lower
            within_window = True
        if (leg not in {'outbound', 'return'}
                or any(scope.get(key) != value for key, value in expected.items())
                or set(scope) - (set(expected) | {'departure_from', 'departure_until', 'train'})
                or scope.get('train', 'G9002' if back else 'G9001') != ('G9002' if back else 'G9001')
                or not within_window):
            self.reject('query_rail', scope)
        sample = '2026-12-11'
        quote = {
            'date': sample, 'planned_date': scope['date'], 'direction': leg,
            'train': 'G9002' if back else 'G9001', 'seat': scope['seat'],
            'from_station': scope['origin_station'], 'to_station': scope['destination_station'],
            'departure': f"{sample}T{departure}:00+08:00",
            'arrival': (datetime.fromisoformat(f'{sample}T{departure}:00+08:00') + timedelta(hours=1)).isoformat(),
            'travelers': scope['travelers'], 'per_person_fen': 7300, 'currency': 'CNY',
            'unit': 'person', 'seats': None, 'status': 'estimated',
        }
        ref = evidence('12306', f"{sample}:{quote['train']}:{leg}:reference:1", quote, 'estimated')
        return self.respond('query_rail', scope, 'outside_presale_window', options=[],
                            reference_status='estimated', reference_options=[{**quote, 'evidence': ref}],
                            evidence=[ref], missing=[{'category': 'intercity', 'direction': leg,
                                                     'status': 'outside_presale_window', 'date': scope['date']}])

