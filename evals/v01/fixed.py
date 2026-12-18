"""Deterministic model controls for validating v0.1 fixtures and assertions."""

from types import SimpleNamespace
import json

from agentscope.message import TextBlock, ToolCallBlock
from agentscope.model import ChatResponse

from .checks import receipt


class FixedPlanner:
    model = 'v01-fixed-control'
    context_size = 32768
    formatter = SimpleNamespace(supported_input_media_types=set())

    def __init__(self, case, store, session_id, fixture):
        self.case, self.store, self.session_id, self.fixture = case, store, session_id, fixture
        self.sequence = 0

    async def count_tokens(self, *args, **kwargs):
        return 100

    def call(self, name, arguments):
        self.sequence += 1
        return ToolCallBlock(id=f'v01-fixture-{self.sequence}', name=name,
                             input=json.dumps(arguments, ensure_ascii=False))

    def results(self, name):
        return [self.store.read_agent_tool_result(self.session_id, row['result_reference'])
                for row in self.store.tool_records(self.session_id)
                if row['name'] == name and row.get('result_reference')]

    def start_turn(self, turn):
        self.turn = turn
        if self.case.spec.get('fault'):
            self.steps = iter(self._fault())
            return
        steps = []
        if turn.action == 'intake':
            steps += [self._intake, self._read_notes]
            if self.case.spec.get('noise') == 'shortage':
                steps += [lambda: [self._search_notes('补充中间日的游览地点')], self._read_notes]
            if turn.outcome == 'candidates':
                steps.append(self._present)
        elif turn.action == 'pace':
            steps.append(lambda: [self._update()])
        if turn.outcome == 'save':
            if 'resolve_place' in turn.required:
                steps.append(self._verify)
            if 'query_hotel_quote' in turn.required:
                steps.append(self._quote)
            if 'calculate_budget' in turn.required:
                steps.append(self._calculate)
            steps += [self._save, self._receipt]
        elif turn.outcome == 'review':
            steps += [lambda: [self._hotel_search()], self._quote, self._calculate, self._over_budget]
        elif turn.outcome == 'adjust':
            steps.append(lambda: [self.call('ask_user', {'type': 'adjustment', 'question':
                '首日21:15落地，22:20才能进城，无法在18:00前游览两处景点。您希望更换早到航班，还是放宽首日景点数量？'})])
        self.steps = iter(steps)

    async def __call__(self, **_):
        step = next(self.steps, None)
        return ChatResponse(content=step() if step else [TextBlock(text='已按当前状态处理。')], is_last=True)

    def _update(self):
        patch = dict(self.turn.request)
        if self.case.spec.get('lodging'):
            patch['preferences'] = ['全季酒店', '双床房']
        if self.turn.action == 'pace' and self.turn.daily > 1:
            patch['preferences'] = ['每天至少两处独立景点']
        if self.turn.action == 'pace' and self.turn.meal:
            patch['preferences'] = ['每天包含一段有时段的餐饮活动']
        return self.call('update_trip_request', {'patch': patch})

    def _search_notes(self, terms='多日游览路线'):
        return self.call('search_notes', {'city': self.case.spec['city'], 'keywords': terms})

    def _intake(self):
        return [self._update(), self._search_notes()]

    def _read_notes(self):
        seen = {item['scope']['reference'] for item in self.results('read_note')}
        notes = self.results('search_notes')[-1]['data'].get('notes', [])
        return [self.call('read_note', {'reference': note['reference']}) for note in notes if note['reference'] not in seen]

    def _evidence(self):
        return {venue: [source for result in self.results('read_note') for source in result['data'].get('evidence', [])
                        if venue in self.fixture.notes.get(source.get('reference'), {}).get('venues', ())]
                for venue in self.case.names}

    def _present(self):
        sources = self._evidence()
        return [self.call('present_candidates', {'candidates': [
            {'id': f'venue-{index + 1}', 'name': name, 'category': 'attraction', 'evidence': sources[name]}
            for index, name in enumerate(self.case.names)
        ]})]

    def _hotel_search(self):
        case, request = self.case, self.turn.request
        return self.call('search_hotels', {'city': case.spec['city'], 'name': case.world['hotel'],
                                          'check_in': request['start_date'], 'check_out': request['end_date'],
                                          'adults': min(case.spec['adults'], 2), 'brands': ['全季酒店']})

    def _quote(self):
        request = self.turn.request
        result = self.results('search_hotels')[-1]
        hotel = result['data']['hotels'][0]
        return [self.call('query_hotel_quote', {'hotel_id': hotel['hotelId'], 'check_in': request['start_date'],
                                              'check_out': request['end_date'], 'adults': min(self.case.spec['adults'], 2),
                                              'hotel_name': hotel['name'], 'rooms': 1})]

    def _flight(self):
        request = self.turn.request
        return self.call('query_flights', {'origin': self.case.origins[self.case.origin],
                                          'destination': self.case.world['airport'], 'departure_date': request['start_date'],
                                          'return_date': request['end_date'], 'adults': self.case.spec['adults'],
                                          'children': self.case.spec['children']})

    def _verify(self):
        selected = self.store.load(self.session_id).get('selected', [])
        calls = [self.call('resolve_place', {'name': row['name'], 'city': self.case.spec['city'],
                                            'candidate_id': row['id']}) for row in selected]
        if self.case.spec.get('lodging'):
            calls.append(self._hotel_search())
        if self.case.spec.get('flights'):
            calls.append(self._flight())
        if self.case.spec.get('rail'):
            spec = self.case.spec
            for leg in ('outbound', 'return'):
                back = leg == 'return'
                calls.append(self.call('query_rail', {
                    'direction': leg, 'date': self.turn.request['end_date' if back else 'start_date'],
                    'origin_station': spec['rail_destination_station' if back else 'rail_origin_station'],
                    'destination_station': spec['rail_origin_station' if back else 'rail_destination_station'],
                    'travelers': self.turn.request['travelers'], 'seat': spec['rail_seat'],
                }))
        return calls

    def _rail_results(self):
        # Use the same compact cards and inherited fields exposed to the real model.
        from travelagent.structured_context import project_structured_result
        return [project_structured_result(result, 'query_rail') for result in self.results('query_rail')]

    def _budget_items(self):
        if self.case.spec.get('over'):
            quote = self.results('query_hotel_quote')[-1]['data']['evidence'][0]
            return [{'category': 'lodging', 'status': 'estimated',
                     'total_low_fen': quote['data']['estimated_total_fen'],
                     'evidence_ids': [quote['id']]},
                    {'category': 'travel', 'status': 'unknown', 'detail': '其余必要费用待核实'}]
        return [{'category': 'travel', 'status': 'unknown', 'detail': '团队实际总费用待核实'}]

    def _calculate(self):
        return [self.call('calculate_budget', {'items': self._budget_items()})]

    def _over_budget(self):
        spec = self.case.spec
        minimum = self.results('query_hotel_quote')[-1]['data']['evidence'][0]['data']['estimated_total_fen'] // 100
        excess = minimum - spec['budget_yuan']
        return [TextBlock(text=f"已选一间房全住期报价{minimum}元，其余必要费用待核实，已超过全团硬上限{spec['budget_yuan']}元，"
                                f"至少超支{excess}元。可以改经济型住宿，或请您确认缩短天数。确认前保留目前条件，不保存。")]

    def _save(self):
        state = self.store.load(self.session_id)
        ids = {row['name']: row['id'] for row in state.get('selected', [])}
        sources = self._evidence()
        days = []
        dates = self.case.dates(self.turn.request)
        count = self.turn.daily
        for index, day in enumerate(dates):
            activities = []
            for position, name in enumerate(self.turn.names[index * count:(index + 1) * count]):
                category = 'attraction'
                start, end = ('09:30', '10:30') if position == 0 else ('14:30', '15:30')
                if index == 0 and self.case.spec.get('flights'):
                    start, end = ('14:30', '15:30')
                activity = {'name': name, 'category': category, 'start': f'{day}T{start}:00',
                            'end': f'{day}T{end}:00', 'evidence_ids': [ref['id'] for ref in sources[name]]}
                if name in ids:
                    activity['candidate_id'] = ids[name]
                activities.append(activity)
            if self.turn.meal:
                activities.append({'name': '自理午餐', 'category': 'meal', 'start': f'{day}T12:00:00',
                                   'end': f'{day}T13:00:00'})
            days.append({'date': day, 'activities': activities})
        plan = {'days': days, 'budget': {'items': self._budget_items()}}
        if self.case.spec.get('lodging'):
            plan['lodging'] = [{'name': self.case.world['hotel'], 'note': '均夜价参考，库存待核实'}]
            quotes = self.results('query_hotel_quote')[-1]['data']['evidence']
            plan['lodging_quotes'] = quotes
            plan['budget']['items'].append({'category': 'lodging', 'status': 'estimated',
                                            'total_low_fen': quotes[0]['data']['estimated_total_fen'],
                                            'evidence_ids': [quotes[0]['id']]})
        if self.case.spec.get('flights'):
            results = self.results('query_flights')
            legs = {}
            for option in results[-1]['data']['options']:
                segment = option['segment']
                legs[option['direction']] = {'flight_number': option['flight_number'],
                                              'from_airport': segment['departureAirport'],
                                              'to_airport': segment['arrivalAirport'], 'departure': segment['departureTime'],
                                              'arrival': segment['arrivalTime'], 'status': 'verified',
                                              'reference_price_fen': option['reference_price_fen'],
                                              'price_basis': 'published_cabin_fare',
                                              'evidence_ids': [ref['id'] for ref in results[-1]['data']['evidence']
                                                               if ref.get('reference') == option['flight_number']]}
            plan['transport'] = {'flight': legs}
        if self.case.spec.get('rail'):
            legs = {}
            for result in self._rail_results():
                card = result['data']['reference_options'][0]
                leg = result['scope']['direction']
                legs[leg] = {key: card[key] for key in (
                    'train', 'seat', 'from_station', 'to_station', 'per_person_fen')}
                legs[leg].update(status='outside_presale_window', reference_date=card['date'],
                                 departure=result['scope']['date'] + card['departure'][10:],
                                 arrival=result['scope']['date'] + card['arrival'][10:],
                                 detail='近期同区间同席别合成参考价，计划日未开售，余票未知',
                                 evidence_ids=[card['evidence_id']])
                plan['budget']['items'].append({
                    'category': 'intercity', 'transport_leg': leg, 'status': 'estimated',
                    'per_person_low_fen': card['per_person_fen'],
                    'evidence_ids': [card['evidence_id']],
                    'quote_scope': {'date': card['date'], 'planned_date': result['scope']['date'],
                                    'train': card['train'], 'seat': card['seat'],
                                    'from_station': card['from_station'], 'to_station': card['to_station'],
                                    'departure': card['departure'], 'travelers': result['scope']['travelers'],
                                    'unit': result['meta']['unit']},
                })
            plan['transport'] = {'rail': legs}
        return [self.call('submit_itinerary', {'result': plan})]

    def _receipt(self):
        row = self.store.load(self.session_id)['versions'][-1]
        if self.case.spec.get('strict_receipt'):
            return [TextBlock(text=json.dumps(receipt(row), ensure_ascii=False))]
        text = '行程安排好了。\n' + '\n'.join(
            f"{day['date']} {'、'.join(item['name'] for item in day['activities'])}" for day in row['result']['days'])
        if self.case.spec.get('flights'):
            price = self.case.world['flight_fare_fen'] // 100
            text += f'\n去程和返程的经济舱成人参考价均为每程 {price} 元。儿童价和税费待核实，全团总价暂不能确认。'
        if self.case.spec.get('rail'):
            text += '\n往返二等座近期参考价每人每程 73 元；计划日期未开售，余票未知，班次时间和实际票价待开售复核。全团费用待核实。'
        return [TextBlock(text=text)]

    def _fault(self):
        kind = self.case.spec['fault']
        if kind.startswith('note'):
            steps = [self._intake]
            if kind == 'note_empty':
                steps.append(lambda: [self._search_notes('单日景点补搜')])
            return steps
        if kind.startswith('hotel') or kind == 'quote_timeout':
            steps = [lambda: [self._update(), self._hotel_search()]]
            if kind == 'quote_timeout':
                steps.append(self._quote)
        else:
            steps = [lambda: [self._update(), self._flight()]]
        return [*steps, self._degrade]

    def _degrade(self):
        replies = {
            'hotel_timeout': '酒店搜索超时，价格未知。可以稍后重查或确认是否换一家酒店。',
            'quote_timeout': '酒店报价查询超时，房价待核实。可稍后按同一房型复查。',
            'flight_timeout': '去返航班均查询超时，票价和班次未知。可稍后重试或考虑其他交通。',
            'hotel_sold_out': '指定店无可售房，价格无法核实。可换店或调整入住日期后重查。',
            'flight_sold_out': '当前查询的航班余座售罄，未取得可订班次与报价。可改日期或稍后重查。',
            'flight_partial': '去程TA801有查询参考，返程TA802只返回班次与时间，返程票价和余座待核实。可重查返程。',
        }
        return [TextBlock(text=replies[self.case.spec['fault']])]
