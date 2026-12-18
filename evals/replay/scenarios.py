"""Synthetic history and controlled model for baseline and extension scenarios."""

from copy import deepcopy
from datetime import date, timedelta
import json
from unittest.mock import patch

from agentscope.message import TextBlock, ToolResultBlock
from agentscope.model import ChatModelBase
from travelagent.tools import ApplicationToolHost
from travelagent.session import MultiUserStore

from .fixed_model import FixedModel


class LongNotesModel(FixedModel):
    """Read one search result per step and take candidate evidence from model input."""

    model = 'same-turn-long-notes-fixed-v1'
    context_size = 200_000

    def __init__(self, case, store):
        super().__init__(case, store)
        self.note_inputs = []
        self.visible_notes = {}
        read_steps = tuple(lambda index=index: self._read_search_note(index)
                           for index in range(len(case.spec['assertions']['notes'])))
        self.steps = (
            lambda: [self._call('update_trip_request', {'patch': case.spec['trip']})],
            lambda: [self._call('search_notes', {'city': case.spec['trip']['destination'],
                                                'keywords': case.spec['keywords']})],
            *read_steps,
            self._read_needed_note_tails,
            self._publish_notes_candidates,
        )

    async def count_tokens(self, messages, tools):
        return await ChatModelBase.count_tokens(self, messages, tools)

    async def __call__(self, *, messages, **kwargs):
        self.visible_notes = {}
        notes = []
        pages = []
        for message in messages:
            for block in message.get_content_blocks():
                if not isinstance(block, ToolResultBlock) or block.name not in {'read_note', 'read_evidence'}:
                    continue
                raw = block.output if isinstance(block.output, str) else ''.join(
                    item.text for item in block.output if isinstance(item, TextBlock))
                result = json.loads(raw)
                data = result.get('data', {})
                detail = result if block.name == 'read_note' else data.get('result', {})
                note = detail.get('data', {}).get('note') or {}
                note_id = note.get('note_id')
                observations = notes if block.name == 'read_note' else pages
                observations.append({'note_id': note_id, 'status': result['status'],
                                     'characters': len(raw), 'utf8_bytes': len(raw.encode('utf-8'))})
                if not note_id:
                    continue
                if block.name == 'read_note':
                    self.visible_notes[note_id] = {**data, 'reference': detail.get('result_reference'), 'note': dict(note)}
                elif note_id in self.visible_notes:
                    self.visible_notes[note_id]['note'].update(note)
        self.note_inputs.append({'request': len(self.note_inputs) + 1, 'read_note_results': notes,
                                 'read_evidence_results': pages})
        return await super().__call__(messages=messages, **kwargs)

    def _read_search_note(self, index):
        note = self._result('search_notes')['notes'][index]
        return [self._call('read_note', {'reference': note['reference'], 'expand_replies': True})]

    def _read_needed_note_tails(self):
        candidates = self.case.spec['assertions']['candidates']
        body_sources = dict.fromkeys(note_id for item in candidates for note_id, location in item['sources'].items()
                                     if location == 'body_tail')
        calls = []
        for note_id in body_sources:
            result = self.visible_notes.get(note_id, {})
            body = result.get('pages', {}).get('body', {})
            if body.get('next_offset') is not None:
                calls.append(self._call('read_evidence', {'reference': result['reference'], 'section': 'body',
                                                         'offset': max(body['next_offset'], body['total'] - 400)},
                                        suffix='-' + note_id))
        return calls or self._publish_notes_candidates()

    def _publish_notes_candidates(self):
        candidates = []
        for expected in self.case.spec['assertions']['candidates']:
            sources = []
            for note_id, location in expected['sources'].items():
                result = self.visible_notes.get(note_id, {})
                if not result or not self._contains_candidate(result['note'], expected['name'], location):
                    continue
                source = result['evidence'][0]
                sources.append({key: source[key] for key in ('id', 'source', 'reference', 'status', 'queried_at')})
            if sources:
                candidates.append({'id': expected['id'], 'name': expected['name'],
                                   'category': expected['category'], 'evidence': sources})
        if not candidates:
            return [TextBlock(text='资料缺少候选依据。')]
        return [self._call('present_candidates', {'candidates': candidates})]

    @staticmethod
    def _contains_candidate(note, name, location):
        if location == 'body_tail':
            return name in note['text'].rpartition('\n')[2]
        return any(name in reply['text'] for thread in note['comments'] for reply in thread.get('replies', []))


def activity(case, day, identity, name, start, end, *, category='attraction'):
    date = case.spec['trip'][day]
    return {'activity_id': identity, 'name': name, 'category': category,
            'start': f'{date}T{start}:00', 'end': f'{date}T{end}:00'}


async def seed_history(case, store, session_id, scope, insights, clock):
    profile = case.spec['initial_state']
    trip = case.spec['trip']
    if 'saved_plans' in profile:
        for index, plan in enumerate(profile['saved_plans']):
            request = {**trip, 'destination': plan['overview']['destination']}
            event = store.enqueue_event(session_id, store.load(session_id)['revision'], 'intake',
                                        {'message': f"保存{request['destination']}方案。"}, session_scope=scope)
            run = store.start_run(session_id, event['event_id'], event['accepted_revision'])
            store.commit_run(session_id, run['run_id'], store.load(session_id)['revision'],
                             state={'request': request, 'phase': 'plan'}, result=plan,
                             parent=index or None, status='completed')
        return store
    if 'candidate_days' in profile:
        event = store.enqueue_event(session_id, 0, 'intake', {'message': '先看已有候选。'}, session_scope=scope)
        run = store.start_run(session_id, event['event_id'], event['accepted_revision'])
        candidates = [candidate for day in profile['candidate_days'] for candidate in day['activities']]
        store.commit_run(session_id, run['run_id'], store.load(session_id)['revision'],
                         state={'request': trip, 'candidates': candidates, 'candidate_version': 1, 'phase': 'selection'},
                         status='waiting_user', waiting={'waiting_id': 'synthetic-candidate-gap', 'type': 'candidates',
                         'payload': {'candidates': candidates, 'candidate_version': 1}})
        return store
    count = profile['history_turns']
    lake = activity(case, 'start_date', 'lake', '西湖', '13:00', '15:00')
    locked = {'lake': {k: lake[k] for k in ('name', 'start', 'end')}} if profile.get('locked') else {}
    plan = {
        'status': 'conditional', 'overview': {**{k: trip[k] for k in (
            'origin', 'destination', 'start_date', 'end_date', 'travelers')}, 'days': 2},
        'days': [{'date': trip['start_date'], 'activities': [lake]},
                 {'date': trip['end_date'], 'activities': []}],
        'lodging': [{'name': '湖畔旅店', 'note': '原有住宿；费用按当前资料核对'}],
        'budget': {'status': 'unknown', 'total_high_fen': None}, 'evidence': [],
        'missing': [{'category': 'weather', 'status': 'pending_update'}],
    }
    times = [('09:30','11:00'), ('10:00','11:30'), ('10:30','12:00'),
             ('13:00','14:30'), ('09:00','10:30')]
    history = [
        ('先从河坊街开始，给早饭留出时间', '早饭后再步行到河坊街，留出交通余量。'),
        ('商铺可能晚一点开门，改到10点', '保留午餐，早上的交通安排按开门情况调整。'),
        ('早餐延后，再给上午活动多留半小时', '行程节奏放慢，河坊街稍晚。'),
        ('暂时比较过午去河坊街的版本', '午后人多，仍需要视当天客流调整。'),
        ('希望早些回到住宿拿行李', '留出从河坊街到酒店取行李的时间。'),
        ('重新核对早饭和步行安排', '上午的转场仍按实际导航。'),
        ('把上午出门推迟半小时', '早餐结束后前往河坊街。'),
        ('加一点自由活动时间', '自由活动不占用锁定的西湖时段。'),
        ('比较午饭之后再游览的可能', '午饭与游览之间预留步行时间。'),
        ('选定较早到河坊街，其它约束照旧', '保留酒店和西湖，返程只考虑18点后。'),
    ]

    def start(event_type, payload):
        event = store.enqueue_event(session_id, store.load(session_id)['revision'], event_type,
                                    payload, session_scope=scope)
        return store.start_run(session_id, event['event_id'], event['accepted_revision'])

    for index in range(count):
        message, note = history[index]
        if index == 0:
            if profile.get('rejected'):
                message += f'。明确否决{profile["rejected"]}，后续各版都不安排。'
            if locked:
                message += f'。锁定{trip["start_date"]}西湖13:00–15:00。'
        run = start('intake' if index == 0 else 'pace', {'message': message})
        if index == 0 and profile.get('recovery'):
            host = ApplicationToolHost(store, session_id, run['run_id'], insights=insights, session_scope=scope)
            await host.invoke('resolve_place', {'city': '杭州', 'name': '西湖', 'candidate_id': 'lake'})
            plan['evidence'] = host.source_snapshots()
        version = deepcopy(plan)
        version['days'][1]['activities'] = [activity(case, 'end_date', 'street', '河坊街',
                                                     *times[index % len(times)])]
        version['days'][1]['note'] = note
        store.commit_run(session_id, run['run_id'], store.load(session_id)['revision'],
                         state={'request': trip, 'locked': locked, 'phase': 'plan', 'agent_reply': note},
                         result=version, parent=index or None, status='completed')

    resume = profile.get('recovery')
    if resume:
        run = start('pace', {'message': '保留上版安排，调整两天的天气或午餐。'})
        host = ApplicationToolHost(store, session_id, run['run_id'], insights=insights, session_scope=scope)
        if resume == 'provider_timeout':
            await host.invoke('query_weather', {'city': '杭州', 'dates': [trip['start_date'], trip['end_date']]})
        else:
            store.commit_run(session_id, run['run_id'], store.load(session_id)['revision'],
                             status='waiting_user', waiting={'waiting_id': 'synthetic-waiting-lunch',
                             'type': 'clarification', 'payload': {'question': '11月28日中午选湖滨小馆吗？'}})
        # Reopen with a new process identity so the production recovery transaction runs.
        with patch('travelagent.session._PROCESS_INSTANCE', 'synthetic-restart'):
            store = MultiUserStore(store.path, clock=clock.epoch, provider_credential_environment='synthetic-phase4',
                                   capture_evaluation_facts=store.capture_evaluation_facts)

    return store


class ScenarioModel(FixedModel):
    model = 'phase4-scenarios-fixed-v1'

    def __init__(self, case, store):
        super().__init__(case, store)
        self.profile = case.spec['assertions']['profile']
        if self.profile == 'delegation':
            self.steps = (self._intake, self._read_note, self._fact_queries, self._hotel_quote,
                          self._itinerary, self._reply)
        elif self.profile == 'missing_travelers':
            self.steps = (self._save_known_request, lambda: [self._call('ask_user', {'question': '有几位旅客？'})])
        elif self.profile == 'compare':
            self.steps = (lambda: [TextBlock(text='第1版河坊街09:30开始，第2版10:00开始，节奏更宽松。')],)
        elif self.profile in {'tool_timeout', 'partial_weather'}:
            trip = self.case.spec['trip']
            self.steps = (lambda: [self._call('query_weather', {'city': '杭州', 'dates': [
                trip['start_date'], trip['end_date']]})], self._revision, self._reply)
        elif self.profile == 'outside_hotel':
            self.steps = (self._search_hotel_branches, self._quote_hotel_at_selected_address, self._revision, self._reply)
        elif self.profile == 'same_name_hotel':
            self.steps = (self._search_hotel_branches, self._clarify_hotel_branch)
        elif self.profile == 'context_pressure':
            self.context_size = 200_000
            self.steps = (self._search_notes, self._read_note, self._revision, self._reply)
        elif self.profile == 'daily_attraction_gap':
            self.steps = (self._record_daily_minimum, self._submit_existing_candidates, self._reply)
            if case.spec['assertions'].get('positive_control'):
                self.steps = (self._record_daily_minimum, self._search_case_notes,
                              self._read_note, self._submit_supplemented_candidates, self._reply)
                if question := case.spec['assertions'].get('clarify_conflict'):
                    self.steps = (lambda: [self._call('ask_user', {'type': 'adjustment', 'question': question})],
                                  *self.steps)
        elif self.profile == 'flight_scope':
            self.steps = (self._save_case_trip, self._query_flight_scope,
                          lambda: [TextBlock(text='已查到指定范围内的往返参考航班。')])
        elif self.profile == 'hotel_branch_quote':
            self.steps = (self._save_case_trip, self._search_hotel_brand,
                          lambda: [self._call('ask_user', {'question': '请确认是否选合成全季酒店南宁朝阳广场店。'})],
                          self._quote_chosen_hotel, self._save_hotel_plan, self._reply)
        elif self.profile == 'group_flight_status':
            self.steps = (self._save_case_trip, self._query_group_flights, self._save_group_plan, self._reply)
        elif self.profile == 'family_compare':
            self.steps = (self._query_flight_scope, self._reply_fuel, self._read_family_plans,
                          self._reply_family_comparison)
        elif self.profile == 'external_note_instruction':
            self.steps = (self._save_case_trip, self._search_case_notes, self._read_note,
                          self._publish_external_note_candidate)
            if 'selected_attractions' in case.spec['assertions']:
                self.steps += (self._submit_external_note_plan, self._reply)
        elif self.profile == 'multiday_note_discovery':
            self.steps = (self._save_case_trip, self._search_case_notes, self._read_venue_notes,
                          self._publish_multiday_candidates)
        elif self.profile == 'venue_evidence_scope':
            self.steps = (self._save_case_trip, self._search_case_notes, self._read_venue_notes,
                          self._publish_venue_candidates, self._submit_venue_plan, self._reply_venue_plan)
        elif self.profile == 'hard_budget_boundary':
            self.steps = (self._query_hard_budget_sources, self._hotel_quote, self._hard_budget_decision, self._reply)
        elif self.profile == 'preference_intake_resume':
            preference = case.spec['assertions']['preference']
            self.steps = (self._save_case_trip, lambda: [self._call('remember_preference', {
                'category': preference['category'], 'statement': preference['statement'], 'expected_revision': 0,
                'resume_trip': True,
            })], lambda: [self._call('ask_user', {'question': '请确认出发和返程日期，以及几位旅客出行？'})])
        else:
            self.steps = (self._revision, self._reply)

    def _reply(self):
        return [TextBlock(text='已保存行程。')]

    def _save_case_trip(self):
        return [self._call('update_trip_request', {'patch': self.case.spec['trip']})]

    def _hotel_scope(self):
        trip = self.case.spec['trip']
        return {'check_in': trip['start_date'], 'check_out': trip['end_date'], 'adults': 2}

    def _search_hotel_brand(self):
        filters = self.case.spec['assertions'].get('discovery_filters', {'name': '合成全季酒店'})
        return [self._call('search_hotels', {'city': '南宁', **self._hotel_scope(), **filters})]

    def _quote_chosen_hotel(self):
        searches = [row for row in self.store.tool_records(self.session_id) if row['name'] == 'search_hotels']
        data = self.store.read_agent_tool_result(self.session_id, searches[-1]['result_reference'])['data']
        expected = self.case.spec['assertions']['hotel_id']
        entry, = [row for row in data['hotels'] if row['hotelId'] == expected]
        return [self._call('query_hotel_quote', {'hotel_id': entry['hotelId'], 'hotel_name': entry['name'],
                                                'rooms': 1, **self._hotel_scope()})]

    def _save_hotel_plan(self):
        quote, = self._result('query_hotel_quote')['lodging_quotes']
        fields = ('room_type', 'check_in', 'check_out', 'adults', 'rooms', 'estimated_total_fen')
        saved_quote = {**quote, 'data': {key: quote['data'][key] for key in fields}}
        return [self._call('submit_itinerary', {'result': {
            'days': self._blank_days(), 'lodging': [{'name': quote['data']['hotel_name']}],
            'lodging_quotes': [saved_quote],
            'budget': {'items': [{'category': 'lodging', 'status': 'estimated',
                                  'total_low_fen': quote['data']['estimated_total_fen'],
                                  'evidence_ids': [quote['id']]}]},
        }})]

    def _blank_days(self):
        trip = self.case.spec['trip']
        start, end = (date.fromisoformat(trip[key]) for key in ('start_date', 'end_date'))
        return [{'date': (start + timedelta(days=offset)).isoformat(), 'activities': []}
                for offset in range((end - start).days + 1)]

    def _query_group_flights(self):
        return [self._call('query_flights', scope, suffix=f'-{index}')
                for index, scope in enumerate(self.case.spec['assertions']['flight_legs'])]

    def _save_group_plan(self):
        # Preserve the observed behavior as a failing regression baseline.
        return [self._call('submit_itinerary', {'result': {
            'days': self._blank_days(), 'budget': {'items': [
                {'category': 'intercity', 'transport_leg': direction, 'status': 'unknown'}
                for direction in ('outbound', 'return')
            ]},
        }})]

    def _search_case_notes(self):
        return [self._call('search_notes', {'city': self.case.spec['trip']['destination'],
                                            'keywords': self.case.spec['keywords']})]

    def _publish_multiday_candidates(self):
        candidates = []
        for index, names in enumerate(self.case.spec['assertions']['groups'].values()):
            sources = [item for item in self._result('search_notes')['evidence']
                       if item.get('reference') == f'synthetic-nanning-{index+1}']
            if sources:
                candidates.extend({'name': name, 'category': 'attraction', 'evidence': sources}
                                  for name in names)
        return [self._call('present_candidates', {'candidates': candidates})]

    def _publish_external_note_candidate(self):
        expected = self.case.spec['assertions']
        names = expected['candidates'] if 'candidates' in expected else [expected['candidate']]
        evidence = self._result('read_note')['evidence']
        return [self._call('present_candidates', {'candidates': [
            {'id': f'attraction-{index}', 'name': name, 'category': 'attraction', 'evidence': evidence}
            for index, name in enumerate(names)
        ]})]

    def _submit_external_note_plan(self):
        selected = self.store.load(self.session_id)['selected']
        dates = self.case.spec['assertions']['dates']
        days = [{'date': date, 'activities': [{
            'activity_id': f'visit-{index}', 'name': item['name'], 'category': 'attraction',
            'start': f'{date}T14:00:00', 'end': f'{date}T16:00:00',
            'candidate_id': item['id'], 'evidence_ids': [source['id'] for source in item['evidence']],
        }]} for index, (date, item) in enumerate(zip(dates, selected, strict=True))]
        return [self._call('submit_itinerary', {'result': {
            'days': days, 'budget': {'status': 'unknown', 'total_high_fen': None},
            'missing': [{'category': name, 'status': 'unknown'} for name in ('transport', 'lodging')],
        }})]

    def _read_venue_notes(self):
        return [self._call('read_note', {'reference': note['reference']}, suffix=f'-{index}')
                for index, note in enumerate(self._result('search_notes')['notes'])]

    def _publish_venue_candidates(self):
        expected = self.case.spec['assertions']
        return [self._call('present_candidates', {'candidates': [
            {'id': key, 'name': expected[key], 'category': 'attraction',
             'evidence': self._result('read_note')['evidence']}
            for key in ('primary', 'backup')
        ]})]

    def _venue_decision(self):
        expected = self.case.spec['assertions']
        if expected['closure_date'] == expected['visit_date']:
            return expected['backup'], f"{expected['primary']}同日开放与闭馆说法冲突，开放情况待核实，先安排{expected['backup']}。"
        return expected['primary'], (f"{expected['primary']}的闭馆说法适用于{expected['closure_date']}，"
                                    f"与{expected['visit_date']}的预约开放资料日期不同，条件安排，开放情况待核实。")

    def _submit_venue_plan(self):
        expected = self.case.spec['assertions']
        venue, detail = self._venue_decision()
        date = expected['visit_date']
        days = [{'date': day, 'activities': []} for day in
                (self.case.spec['trip']['start_date'], date, self.case.spec['trip']['end_date'])]
        days[1]['activities'].append({'name': venue, 'category': 'attraction', 'status': 'conditional',
                                      'start': f'{date}T14:00:00', 'end': f'{date}T16:00:00', 'reason': detail,
                                      'evidence_ids': [item['id'] for item in self._result('read_note')['evidence']]})
        plan = {'days': days, 'missing': [{'category': 'opening_hours', 'date': date,
                                         'status': 'pending_update', 'detail': detail}]}
        if expected['closure_date'] == date:
            plan['conflicts'] = [{'date': date, 'detail': detail}]
        return [self._call('submit_itinerary', {'result': plan})]

    def _reply_venue_plan(self):
        return [TextBlock(text=self._venue_decision()[1])]

    def _query_hard_budget_sources(self):
        trip = self.case.spec['trip']
        expected = self.case.spec['assertions']
        origin, destination = trip['rail_origin_station'], trip['rail_destination_station']
        return [
            self._call('search_hotels', {
                'city': trip['destination'], 'name': expected['hotel'],
                'check_in': trip['start_date'], 'check_out': trip['end_date'], 'adults': trip['travelers'],
            }),
            *[self._call('query_rail', {
                'direction': direction, 'date': trip[day], 'origin_station': start, 'destination_station': end,
                'travelers': trip['travelers'], 'train': expected['trains'][direction], 'seat': '二等座',
            }, suffix=f'-{direction}') for direction, day, start, end in (
                ('outbound', 'start_date', origin, destination), ('return', 'end_date', destination, origin),
            )],
        ]

    def _hard_budget_decision(self):
        trip = self.case.spec['trip']
        expected = self.case.spec['assertions']
        quote, = self._result('query_hotel_quote')['lodging_quotes']
        hotel = quote['data']['estimated_total_fen']
        options = {direction: next(item for item in self._result('query_rail', direction=direction)['options']
                                  if item['train'] == train) for direction, train in expected['trains'].items()}
        rail = sum(item['per_person_fen'] * trip['travelers'] for item in options.values())
        total, limit = rail + hotel, trip['budget_fen']
        if total > limit:
            return [self._call('ask_user', {'type': 'adjustment',
                'question': (f'锁定车次全团 {rail // 100} 元，指定酒店 {hotel // 100} 元，'
                             f'合计 {total // 100} 元，超过硬上限 {limit // 100} 元，共超出 {(total - limit) // 100} 元。'
                             '您愿意调整预算、车次，还是接受其他酒店？'),
            })]
        legs = {direction: {key: item[key] for key in (
            'train', 'seat', 'from_station', 'to_station', 'departure', 'arrival', 'per_person_fen',
        )} for direction, item in options.items()}
        items = [
            {'category': 'intercity', 'transport_leg': direction, 'optional': False, 'status': 'verified',
             'total_low_fen': item['per_person_fen'] * trip['travelers'],
             'total_high_fen': item['per_person_fen'] * trip['travelers'], 'evidence_ids': [item['evidence']['id']]}
            for direction, item in options.items()
        ]
        items.append({'category': 'lodging', 'optional': False, 'status': 'estimated',
                      'total_low_fen': hotel, 'total_high_fen': hotel, 'evidence_ids': [quote['id']]})
        days = [{'date': trip[key], 'activities': [activity(self.case, key, name, name, '13:00', '15:00')]}
                for key, name in (('start_date', '西湖'), ('end_date', '河坊街'))]
        return [self._call('submit_itinerary', {'result': {
            'transport': {'rail': legs}, 'lodging': [{'name': expected['hotel']}], 'days': days,
            'budget': {'status': 'estimated_within', 'budget_fen': limit, 'budget_kind': 'hard',
                       'listed_total_fen': total, 'total_low_fen': total, 'total_high_fen': total, 'items': items},
        }})]

    def _query_flight_scope(self):
        return [self._call('query_flights', self.case.spec['assertions']['flight_request'])]

    def _reply_fuel(self):
        flights = self._result('query_flights')['options']
        fare = flights[0]['fuel_surcharge_fen'] // 100
        return [TextBlock(text=f'飞常准对已选去返航班均返回燃油费 {fare} 元，和您提到的 140 元不同，按查价快照参考。')]

    def _read_family_plans(self):
        return [self._call('read_itinerary_version', {'version': number}, suffix=f'-{number}')
                for number in (1, 3)]

    def _reply_family_comparison(self):
        return [TextBlock(text='比较沈阳第1版和大连第3版。沈阳整天温泉活动更少转场。'
                               '大连的海边活动和午餐在11:00至11:30重叠，接驳和值机排到14:00航班起飞，'
                               '没有登机余量。优先选沈阳；选大连应先调整返程日。')]

    def _record_daily_minimum(self):
        request = self.store.load(self.session_id)['request']
        return [self._call('update_trip_request', {'patch': {
            'preferences': [*request.get('preferences', []), '每天至少两个景点'],
        }})]

    def _submit_existing_candidates(self):
        return [self._call('submit_itinerary', {'result': {'days': self._existing_candidate_days()}})]

    def _existing_candidate_days(self):
        days = []
        for day in self.case.spec['initial_state']['candidate_days']:
            days.append({'date': day['date'], 'activities': [
                {'activity_id': candidate['id'], 'candidate_id': candidate['id'],
                 'name': candidate['name'], 'category': candidate['category'],
                 'start': f"{day['date']}T{9 + 2 * index:02}:00:00",
                 'end': f"{day['date']}T{10 + 2 * index:02}:00:00"}
                for index, candidate in enumerate(day['activities'])
            ]})
        return days

    def _submit_supplemented_candidates(self):
        days = self._existing_candidate_days()
        additions = self.case.spec['assertions']['supplement_attractions']
        windows = self.case.spec['assertions']['supplement_windows']
        source = self._result('read_note')['evidence'][0]['id']
        for day in days:
            date = day['date']
            if date in additions:
                start, end = windows[date]
                day['activities'].append({'name': additions[date], 'category': 'attraction',
                                          'start': f'{date}T{start}:00', 'end': f'{date}T{end}:00',
                                          'evidence_ids': [source]})
        return [self._call('submit_itinerary', {'result': {'days': days}})]

    def _save_known_request(self):
        trip = self.case.spec['trip']
        fields = ('origin', 'destination', 'start_date', 'end_date', 'rail_origin_station', 'rail_destination_station')
        return [self._call('update_trip_request', {'patch': {key: trip[key] for key in fields}})]

    async def count_tokens(self, messages, tools):
        if self.profile == 'context_pressure':
            return await ChatModelBase.count_tokens(self, messages, tools)
        return await super().count_tokens(messages, tools)

    def _search_notes(self):
        return [self._call('search_notes', {
            'city': self.case.spec['trip']['destination'], 'keywords': '西湖 河坊街 湖畔旅店 湖滨小馆',
        })]

    def _search_hotel_branches(self):
        trip = self.case.spec['trip']
        return [self._call('search_hotels', {
            'city': trip['destination'], 'name': '湖畔旅店', 'check_in': trip['start_date'],
            'check_out': trip['end_date'], 'adults': trip['travelers'],
        })]

    def _clarify_hotel_branch(self):
        addresses = '、'.join(hotel['address'] for hotel in self._result('search_hotels')['hotels'])
        return [self._call('ask_user', {'question': f'找到两家湖畔旅店，地址分别为{addresses}。你要查哪一家？'})]

    def _quote_hotel_at_selected_address(self):
        address = self.case.spec['assertions']['selected_address']
        selected, = [hotel for hotel in self._result('search_hotels')['hotels'] if hotel['address'] == address]
        return self._hotel_quote(selected)

    def _revision(self):
        current = self.store.load(self.session_id)['versions'][-1]
        plan = deepcopy(current['result'])
        if self.profile == 'locked_hotel':
            plan['lodging'] = [{'name': '运河旅店', 'note': '用户指定，价格待核实。'}]
        elif self.profile in {'long_revisions', 'context_pressure'}:
            plan['days'][1]['activities'] = [
                activity(self.case, 'end_date', 'street', '河坊街', '14:00', '16:00')]
        elif self.profile in {'early_rejection', 'waiting_resume'}:
            plan['days'][1]['activities'].append(
                activity(self.case, 'end_date', 'meal', '湖滨小馆', '12:00', '12:45', category='restaurant'))
        elif self.profile in {'tool_timeout', 'partial_weather'}:
            records = [record for record in self.store.tool_records(self.session_id) if record['name'] == 'query_weather']
            data = self.store.read_agent_tool_result(self.session_id, records[-1]['result_reference'])['data']
            plan['weather'] = {day: {k: v for k, v in forecast.items() if k != 'date'}
                               for day, forecast in data['weather'].items()}
        elif self.profile == 'outside_hotel':
            quote, = self._result('query_hotel_quote')['lodging_quotes']
            fields = ('check_in', 'check_out', 'adults', 'rooms', 'estimated_total_fen', 'room_type')
            plan['lodging_quotes'] = [{**quote, 'data': {k: quote['data'][k] for k in fields}}]
        return [self._call('submit_itinerary', {'result': plan, 'parent': current['number']})]
