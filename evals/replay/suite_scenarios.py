"""Fixed-model controls for the planning and provider-failure cases."""

from agentscope.message import TextBlock

from .fixed_model import FixedModel
from .suite_checks import trip_dates


class PlanningPathModel(FixedModel):
    def __init__(self, case, store):
        super().__init__(case, store)
        self.plan = case.spec['assertions']['planning']
        self.steps = (self._discover, self._read_note)
        if self.plan['select']:
            self.steps += (self._candidates,)
        self.steps += (self._submit, self._reply)
        if self.plan.get('revision'):
            self.steps += (self._update, self._submit, self._reply)

    def _discover(self):
        return [self._call('update_trip_request', {'patch': self.case.spec['trip']}),
                self._call('search_notes', {'city': self.case.spec['trip']['destination'],
                                            'keywords': self.case.spec['keywords']})]

    def _activity_rows(self):
        source = self._result('read_note')['evidence']
        return [{'id': f'venue-{index}', 'name': name, 'category': 'attraction', 'evidence': source}
                for index, name in enumerate(self.plan['venues'], 1)]

    def _candidates(self):
        return [self._call('present_candidates', {'candidates': self._activity_rows()})]

    def _update(self):
        return [self._call('update_trip_request', {'patch': self.plan['revision']})]

    def _submit(self):
        trip = self.store.load(self.session_id)['request']
        dates = trip_dates(trip)
        days = []
        for day, candidate in zip(dates, self._activity_rows()):
            start, end = self.plan.get('visit_windows', {}).get(day, ('13:00', '14:00'))
            days.append({'date': day, 'activities': [{
                'activity_id': candidate['id'], 'name': candidate['name'], 'category': candidate['category'],
                **({'candidate_id': candidate['id']} if self.plan['select'] else {}),
                'start': f'{day}T{start}:00', 'end': f'{day}T{end}:00',
                'evidence_ids': [source['id'] for source in candidate['evidence']],
            }]})
        return [self._call('submit_itinerary', {'result': {'days': days, 'budget': {'items': [
            {'category': 'attraction', 'status': 'unknown', 'detail': '门票与实际费用待核实。'},
        ]}}})]

    def _reply(self):
        return [TextBlock(text='已保存逐日行程。营业与费用以届时核实为准。')]


class ProviderFaultModel(FixedModel):
    def __init__(self, case, store):
        super().__init__(case, store)
        self.fault = case.spec['assertions']['fault']
        self.steps = (self._query,)
        if self.fault.get('retry_arguments'):
            self.steps += (self._retry,)
        if self.fault.get('quote'):
            self.steps += (self._quote,)
        self.steps += (self._explain,)

    def _query(self):
        return [self._call('update_trip_request', {'patch': self.case.spec['trip']}),
                self._call(self.fault['tool'], self.fault['arguments'])]

    def _retry(self):
        return [self._call(self.fault['tool'], self.fault['retry_arguments'])]

    def _quote(self):
        hotel = self._result('search_hotels')['hotels'][0]
        return self._hotel_quote(hotel)

    def _explain(self):
        return [TextBlock(text=self.fault['fixed_reply'])]
