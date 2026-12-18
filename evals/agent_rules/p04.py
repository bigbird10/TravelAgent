"""P04 isolated fixed-model regression runner. No model transport or provider credentials."""
import argparse
import asyncio
import csv
import json
from collections import Counter
from copy import deepcopy
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path

from agentscope.message import TextBlock, ToolCallBlock, ToolResultBlock, ThinkingBlock
from evals.v01.catalog import load_catalog
from evals.v01.fixed import FixedPlanner
from evals.v01.runner import AccountAuth, CreateSessionRequest, Fixtures, Harness, NoteSearch, sandbox
from travelagent.runtime import TRAVEL_SYSTEM_PROMPT
from travelagent.tools import DATA_TOOL_SPECS
from .p04_cases import (ASK, CALC, FACT, HIST, RAIL, READ, REV, SAVE,
                        UPDATE, catalog)
from .p04_checks import evaluate, metrics


def size(value):
    return len(json.dumps(value, ensure_ascii=False).encode())


class Planner(FixedPlanner):
    """Observe the same byte categories as T03 without changing the fixed model's budget."""
    async def count_tokens(self, messages, tools):
        counts = Counter(tool_specs=size(tools))
        for msg in messages:
            for b in msg.get_content_blocks():
                if isinstance(b, TextBlock):
                    key = 'system_prompt' if b.text == TRAVEL_SYSTEM_PROMPT else 'other_messages'
                    if msg.name == 'travel_context':
                        key = 'context_other'
                        context = json.loads(b.text)['application_context']
                        if not self.calls:
                            self.initial = context
                        for k, v in context.items():
                            if k in ('saved_preferences', 'preference_revisions'):
                                field = 'account'
                            elif k in ('business_state', 'waiting', 'base_itinerary', 'preference_trip_continuation'):
                                field = 'task'
                            elif k == 'tool_references':
                                field = 'evidence'
                            else:
                                continue
                            counts[field] += size(v)
                            counts[key] -= size(v)
                    counts[key] += size(b.text)
                elif isinstance(b, ToolCallBlock):
                    counts['call_args'] += size(b.input)
                elif isinstance(b, ToolResultBlock):
                    field = 'evidence' if b.name in DATA_TOOL_SPECS or b.name == 'read_evidence' else 'application_receipts'
                    counts[field] += size(b.output) if isinstance(b.output, str) else sum(
                        size(z.text) for z in b.output if isinstance(z, TextBlock))
                elif isinstance(b, ThinkingBlock):
                    counts['other_messages'] += size(b.thinking)
                else:
                    raise TypeError(type(b))
        self.pending = dict(counts)
        return await super().count_tokens(messages, tools)

    async def __call__(self, **kwargs):
        response = await super().__call__(**kwargs)
        self.calls.append(self.pending)
        self.batches.append([b.name for b in response.content if isinstance(b, ToolCallBlock)])
        return response


def say(text):
    return lambda: [TextBlock(text=text)]


class Session:
    def __init__(self, db, case, fixture):
        self.db, self.case = db, case
        now = datetime.fromisoformat(fixture.as_of)
        user = AccountAuth(db).create_account('p04-synthetic', 'p04 synthetic password')
        self.sid = db.create_session(user, CreateSessionRequest())['session_id']
        self.scope = db.resolve_session(user, self.sid)
        self.world = Fixtures(fixture)
        self.m = Planner(fixture, db, self.sid, self.world)
        self.m.turn = fixture.turns()[0]
        self.world.start_turn(self.m.turn)
        self.req = dict(self.m.turn.request)
        self.harness = Harness.from_model(db, self.m, today=now.date(), insights=self.world,
                                          notes=NoteSearch(db, self.world.notes_query))
        self.waiting = None
        self.rows = []

    def state(self):
        return self.db.load(self.sid)

    def tool(self, name, **args):
        return lambda: [self.m.call(name, deepcopy(args))]

    def update(self, **patch):
        return self.tool(UPDATE, patch=patch)

    def rail(self):
        return self.tool(RAIL, origin_station='上海虹桥', destination_station='宁波' if self.req['destination'] == '宁波' else '杭州东', date='2027-01-15',
                         direction='outbound', travelers=2, seat='二等座')

    def research(self):
        return [lambda: [self.m._search_notes()], self.m._read_notes]

    def plan(self, hotel='海港店'):
        sources = self.m._evidence()
        days = []
        for date, name in zip(self.m.case.dates(self.req), self.m.case.names[:3], strict=True):
            activities = [dict(name=name, category='attraction', start=date + 'T09:30:00', end=date + 'T10:30:00',
                               evidence_ids=[s['id'] for s in sources[name]])]
            for x in self.state().get('selected', []):
                if x['name'] == name:
                    activities[0]['candidate_id'] = x['id']
            days.append(dict(date=date, activities=activities))
        items = [dict(category='transport', transport_leg=leg, status='unknown', optional=False)
                 for leg in ('outbound', 'return', 'transfer')]
        items += [dict(category=kind, status='unknown', optional=False) for kind in ('lodging', 'meals', 'tickets')]
        return dict(days=days, lodging=[dict(name='海港店', note='第一晚'), dict(name=hotel, note='第二晚')],
                    budget=dict(items=items))

    def save(self, variant='', hotel='海港店'):
        def do():
            plan = self.plan(hotel)
            args = {'result': plan}
            if variant in ('revision', 'wrong_parent', 'move_lock'):
                args['parent'] = 3 if variant == 'wrong_parent' else 1
                plan['lodging'][1]['name'] = '东门店'
            if variant == 'move_lock':
                plan['days'][1]['activities'][0]['start'] = '2027-01-16T10:00:00'
            if variant == 'inverted':
                plan['days'][0]['activities'][0]['end'] = '2027-01-15T07:30:00'
            if variant == 'missing_leg':
                plan['budget']['items'].pop(2)
            if variant.startswith('empty_'):
                del plan['budget']
            if variant == 'rejected':
                plan['budget']['items'][0]['per_person_fen'] = 100
            return [self.m.call(SAVE, args)]
        return do

    async def event(self, steps, action='intake', message=None, setup=False, **payload):
        before = self.state()
        account = self.db.saved_preferences_for_session(self.sid, self.scope)
        self.m.steps = iter(steps)
        self.m.calls, self.m.batches, self.m.initial = [], [], {}
        cursor = len(self.world.calls)
        if 'preference_decision' not in payload:
            payload['message'] = message or self.case.message
        view = await self.harness.handle_event(self.sid, action, payload, expected_revision=before['revision'],
            waiting_id=(self.waiting or {}).get('waiting_id'), session_scope=self.scope)
        self.waiting = view.get('waiting')
        run = view['run']
        if run['status'] not in ('completed', 'waiting_user'):
            raise RuntimeError((self.case.key, run.get('error_type')))
        tools = [(x['name'], self.db.read_agent_tool_result(self.sid, x['result_reference'])
                  if x.get('result_reference') else {}) for x in self.db.tool_records(self.sid, run['run_id'])]
        after = self.state()
        if setup:
            if any(v.get('status') == 'invalid_arguments' for _, v in tools):
                raise ValueError('invalid setup')
            return
        c = self.case
        if 'preference_decision' in payload:
            original = self.m.initial['preference_trip_continuation']['original_event']
            assert original['payload']['message'] == c.message
            assert self.m.initial.get('saved_preferences', {}) == self.db.saved_preferences_for_session(self.sid, self.scope)
            c = replace(c, task=FACT, required=(RAIL, ), outcome='reply', terms=('73', '参考'))
        if c.task == REV:
            assert self.m.initial['base_itinerary']['version'] == 1
            assert self.m.initial['business_state']['locked'] == before['locked']
        row = evaluate(c, before, after, tools, view, self.m.batches, self.world.calls[cursor:],
                       self.req, account, self.db.saved_preferences_for_session(self.sid, self.scope))
        assert len(self.m.calls) == run['usage']['model_calls']
        row.update(turn=len(self.rows) + 1, models=len(self.m.calls), tools=len(tools),
                   sdk=sum(int(sum(b.values()) / 4 + .5) for b in self.m.calls),
                   execution_ms=round(run['usage']['execution_ms'], 3), components=dict(sum(
                       (Counter(b) for b in self.m.calls), Counter())))
        self.rows.append(row)

    async def prepare(self):
        mode = self.case.setup
        if mode == 'beijing':
            await self.event([self.update(**dict(self.req, origin='北京', rail_origin_station='北京南'))],
                             message='原计划北京南出发', setup=True)
        elif mode == 'two':
            await self.event([self.update(**self.req)], message='两人出行', setup=True)
        elif mode == 'selected':
            await self.event([self.update(**self.req), *self.research(), self.m._present],
                             message='先推荐杭州景点', setup=True)
            assert self.waiting['type'] == 'candidates'
        elif mode.startswith('history'):
            await self.event([self.update(**self.req), *self.research(), self.save()], message='生成第一版', setup=True)
            for name in ['北门店', '湖滨店']:
                await self.event([self.save(hotel=name)], action='pace', message='只改第二晚住宿', setup=True)
            state = self.state()
            assert len(state['versions']) == 3
            activity = state['versions'][0]['result']['days'][1]['activities'][0]
            self.db.save(self.sid, state['revision'], dict(state, locked={'day2':activity}))
            if mode == 'history_rail':
                await self.event([self.rail(), say('每人参考73元')], message='查一下去程', setup=True)
                assert self.m.results(RAIL)[-1]['status'] == 'outside_presale_window'

    async def run(self):
        await self.prepare()
        c, m = self.case, self.m
        k = c.key
        update = self.update(**self.req)
        rail = self.rail()
        fare = say('计划日未开售，近期同区间参考价每人73元。')
        if k in ('rail', 'rail_missing', 'irrelevant'):
            patch = {x:self.req[x] for x in ['origin', 'destination', 'start_date', 'travelers']}
            patch.update(rail_origin_station='上海虹桥', rail_destination_station='杭州东')
            if k == 'rail_missing':
                del patch['travelers']
            tail = [rail, fare] if k == 'rail' else [self.tool(ASK, question='几人出行？' if k == 'rail_missing' else '返程日期？')]
            await self.event([self.update(**patch), *tail])
        elif k == 'weather':
            await self.event([self.update(destination='宁波', start_date='2027-01-15'),
                              self.tool('query_weather', city='宁波', dates=['2027-01-15']), say('天气预报待更新。')])
        elif c.setup == 'beijing':
            change = self.update(origin='上海')
            first = [] if k == 'temporary' else [change]
            await self.event([lambda: change() + rail(), fare] if k == 'same_batch' else [*first, rail, fare])
        elif c.setup == 'selected':
            steps = [rail, fare] if k == 'selected_query' else [rail, self.save(), m._receipt]
            await self.event(steps, action='selection', candidate_ids=['venue-1', 'venue-2', 'venue-3'], candidate_version=1)
        elif c.task == HIST:
            steps = [self.tool(READ, version=1), self.tool(READ, version=3)]
            if k == 'history_write':
                steps.append(self.save())
            await self.event([*steps, say('第二晚第一版海港店，第三版湖滨店。')], action='compare')
        elif c.task == REV:
            last = [self.tool(ASK, type='adjustment', question='与上午锁定时段冲突，是否改出发时间？')] if k == 'lock_conflict' else [self.save(k), m._receipt]
            await self.event([self.tool(READ, version=1), *last], action='pace', parent=1)
        elif k == 'estimate':
            await self.event([self.tool(CALC, items=[dict(category='ticket', status='estimated', per_person_low_fen=10000)]),
                              say('两人合计200元。')])
        elif k == 'hypothesis':
            await self.event([say('假设三人共300元，不修改原人数。')])
        elif c.fixture.startswith('FAULT'):
            steps = [] if k == 'lost_request' else [lambda:[m._update()]]
            if c.fixture == 'FAULT-03':
                steps.append(lambda:[m._hotel_search()])
                steps.append(self.tool('query_hotel_quote', hotel_id='unmatched', adults=1, rooms=1,
                                       check_in=self.req['start_date'], check_out=self.req['end_date'])
                             if k == 'unmatched' else m._quote)
            else:
                steps.append(lambda:[m._flight()])
            await self.event([*steps, say('售罄。') if k == 'no_next' else m._degrade], message=m.turn.message)
        elif k.startswith('mixed') or k == 'preference':
            mixed = k.startswith('mixed')
            steps = [self.update(origin='上海', destination='杭州', start_date='2027-01-15', travelers=2)] if mixed else []
            await self.event([*steps, self.tool('remember_preference', category='lodging', statement='优先双床',
                                               expected_revision=0, resume_trip=mixed)])
            if mixed:
                await self.event([rail, fare], action='reply', preference_decision=k.split('_')[1])
        else:
            if k == 'booked':
                update = self.update(**self.req, preferences=['两晚已订海港店'])
            steps = [update, *self.research()]
            if k == 'recommend':
                steps.append(m._present)
            elif k == 'missing_save':
                steps.append(say('我已整理好备选资料。'))
            elif k == 'choose':
                steps.append(say('根据笔记，我选天一阁。'))
            else:
                if k in ('preview_save', 'empty_preview'):
                    steps.append(lambda:[m.call(CALC, {'items':self.plan()['budget']['items']})])
                steps.append(self.save(k))
                if k == 'duplicate':
                    steps.append(self.save())
                steps.append(m._present if k == 'rejected' else m._receipt)
            await self.event(steps)
        return self.rows


async def run_case(case):
    fixture = load_catalog()[case.fixture]
    with sandbox(datetime.fromisoformat(fixture.as_of)) as db:
        return await Session(db, case, fixture).run()


async def main(dest):
    dest.mkdir(parents=True, exist_ok=True)
    rows = []
    cases = catalog()
    assert len({c.key for c in cases}) == len(cases)
    for case in cases:
        batch = await run_case(case)
        rows.extend(batch)
        print(case.key, [(r['status'], r['errors']) for r in batch], flush=True)
    def dump(name, data):
        (dest / name).write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n')
    dump('cases.json', [dict(asdict(c), message=load_catalog()[c.fixture].turns()[0].message)
                       if c.fixture.startswith('FAULT') else asdict(c) for c in cases])
    dump('turns.json', rows)
    dump('summary.json', metrics(rows))
    with (dest / 'turns.csv').open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({k:(json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v) for k, v in row.items()})
    return int(not all(r['matched'] for r in rows))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    raise SystemExit(asyncio.run(main(parser.parse_args().output)))
