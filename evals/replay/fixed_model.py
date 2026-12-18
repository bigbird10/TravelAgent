"""Deterministic model for the two starter cases, using persisted tool responses."""

from types import SimpleNamespace

from agentscope.message import TextBlock, ToolCallBlock
from agentscope.model import ChatResponse

from .replay import canonical


class FixedModel:
    model = 'phase4-fixed-v1'
    context_size = 32768
    stream = False
    formatter = SimpleNamespace(supported_input_media_types=set())

    def __init__(self, case, store):
        self.case, self.store, self.session_id = case, store, None
        self.calls = 0
        self.steps = (
            self._intake, self._read_note, self._candidates, self._fact_queries,
            self._hotel_quote, self._itinerary, lambda: [TextBlock(text='行程已保存。')],
        )

    async def count_tokens(self, *args, **kwargs):
        return 100

    async def __call__(self, **kwargs):
        content = self.steps[self.calls]() if self.calls < len(self.steps) else [TextBlock(text='完成。')]
        self.calls += 1
        return ChatResponse(content=content, is_last=True)

    def _call(self, name, arguments, suffix=''):
        return ToolCallBlock(id=f'fixture-{self.calls}-{name}{suffix}', name=name, input=canonical(arguments))

    def _result(self, name, *, direction=None):
        record = next(r for r in self.store.tool_records(self.session_id) if r['name'] == name
                      and (direction is None or r['arguments'].get('direction') == direction))
        return self.store.read_agent_tool_result(self.session_id, record['result_reference'])['data']

    def _intake(self):
        trip = self.case.spec['trip']
        return [
            self._call('update_trip_request', {'patch': trip}),
            self._call('search_notes', {'city': trip['destination'], 'keywords': '西湖 河坊街 湖畔旅店 湖滨小馆'}),
        ]

    def _read_note(self):
        note = self._result('search_notes')['notes'][0]
        return [self._call('read_note', {'reference': note['reference']})]

    def _candidates(self):
        sources = self._result('read_note')['evidence']
        candidates = [{'id': identity, 'name': name, 'category': kind, 'evidence': sources}
                      for identity, name, kind in [('lake', '西湖', 'attraction'), ('street', '河坊街', 'attraction'),
                                                   ('hotel', '湖畔旅店', 'hotel'), ('meal', '湖滨小馆', 'restaurant')]]
        return [self._call('present_candidates', {'candidates': candidates})]

    def _fact_queries(self):
        trip = self.case.spec['trip']
        city, start, end, count = (trip[key] for key in ('destination', 'start_date', 'end_date', 'travelers'))
        origin, destination = trip['rail_origin_station'], trip['rail_destination_station']
        return [
            self._call('query_weather', {'city': city, 'dates': [start, end]}),
            self._call('search_hotels', {'city': city, 'name': '湖畔旅店', 'check_in': start,
                                         'check_out': end, 'adults': count}),
            self._call('query_rail', {'date': start, 'origin_station': origin, 'destination_station': destination,
                                      'travelers': count, 'direction': 'outbound'}, '-out'),
            self._call('query_rail', {'date': end, 'origin_station': destination, 'destination_station': origin,
                                      'travelers': count, 'direction': 'return', 'departure_from': '18:00'}, '-back'),
        ]

    def _hotel_quote(self, hotel=None):
        trip = self.case.spec['trip']
        if hotel is None:
            hotel = self._result('search_hotels')['hotels'][0]
        return [self._call('query_hotel_quote', {'hotel_id': hotel['hotelId'], 'check_in': trip['start_date'],
                                                'check_out': trip['end_date'], 'adults': trip['travelers'],
                                                'rooms': 1, 'hotel_name': hotel['name']})]

    def _itinerary(self):
        trip = self.case.spec['trip']
        count = trip['travelers']
        outbound = self._result('query_rail', direction='outbound')['options'][0]
        returning = self._result('query_rail', direction='return')['options']
        quote = self._result('query_hotel_quote')['lodging_quotes'][0]
        amounts = ('total_low_fen', 'total_high_fen', 'per_person_low_fen', 'per_person_high_fen')
        items, legs = [], {}
        columns = ('train', 'seat', 'from_station', 'to_station', 'departure', 'arrival', 'per_person_fen')
        for direction, option in [('outbound', outbound), ('return', returning[0] if returning else None)]:
            item = {'category': 'intercity', 'transport_leg': direction, 'optional': False}
            if option:
                price = option['per_person_fen']
                item.update(zip(amounts, (price * count, price * count, price, price)))
                item.update(status='verified', evidence_ids=[option['evidence']['id']], quote_scope={
                    key: option[key] for key in ('date', 'departure', 'from_station', 'to_station', 'train',
                                                 'seat', 'travelers', 'unit')
                })
                legs[direction] = {'status': 'verified', **{key: option[key] for key in columns}}
            else:
                item.update(dict.fromkeys(amounts), status='unknown', detail='晚间车次没有适用报价。')
                legs[direction] = {'status': 'fare_unavailable', 'detail': '晚间返程，请以届时报价为准。'}
            items.append(item)
        items.append({'category': 'local_transport', 'transport_leg': 'transfer', 'optional': False,
                      'status': 'unknown', **dict.fromkeys(amounts)})
        total = quote['data']['estimated_total_fen']
        items.append(dict(category='lodging', status='estimated', optional=False, total_low_fen=total,
                          total_high_fen=total, evidence_ids=[quote['id']]))
        listed = sum(item.get('total_low_fen') or 0 for item in items)
        days = [{'date': trip[key], 'activities': [{'candidate_id': venue, 'activity_id': venue,
                 'start': f"{trip[key]}T13:00:00", 'end': f"{trip[key]}T15:00:00"}]}
                for key, venue in (('start_date', 'lake'), ('end_date', 'street'))]
        weather = {day: {key: value for key, value in forecast.items() if key != 'date'}
                   for day, forecast in self._result('query_weather')['weather'].items()}
        quote_fields = ('room_type', 'check_in', 'check_out', 'adults', 'rooms', 'estimated_total_fen', 'cancellation')
        lodging_quote = {**quote, 'data': {key: quote['data'][key] for key in quote_fields if quote['data'].get(key) is not None}}
        result = {
            'status': 'conditional', 'overview': {**{k: trip[k] for k in ('origin', 'destination', 'start_date',
                                                                       'end_date', 'travelers')}, 'days': 2},
            'days': days, 'lodging': [{'name': '湖畔旅店', 'note': '均夜价估算'}], 'lodging_quotes': [lodging_quote],
            'transport': {'rail': legs}, 'weather': weather,
            'budget': {'status': 'unknown', 'total_high_fen': None, 'listed_total_fen': listed, 'items': items},
        }
        return [self._call('submit_itinerary', {'result': result})]
