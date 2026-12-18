"""Independent offline reply checks. No model service, business DB or official scores."""
import argparse
import json
import re
import unittest
from datetime import datetime
from pathlib import Path

from travelagent.budget_reply import review_budget
from evals.v01.catalog import load_catalog
from evals.v01.runner import sandbox
from .p04 import Session, say
from .p04_cases import READ, SAVE, catalog


def followup(reply, *, saved, waiting, decision_requested):
    """The task annotation comes from the user scenario, never from the model."""
    if not saved or waiting:
        return 'outside_scope'
    question = re.search(r'[?？]|是否|请(?:你)?确认|需要你确认|请选择', reply)
    if not question:
        return 'closed'
    if decision_requested is None:
        return 'review'
    if decision_requested:
        return 'requested'
    if re.search(r'需要你确认|请(?:你)?确认|请选择|必须|先补哪', reply):
        return 'redundant'
    if re.search(r'需要我|要现在|是否需要|要不要|可以帮你', reply):
        return 'optional'
    return 'review'


def budget_reply(reply, *, request, receipt, version):
    return review_budget(reply, request=request, receipt=receipt, version=version).verdict


def replay(directory):
    """Review only the two labelled scenarios, without exporting original text."""
    for key in ('duplicate', 'wrong_parent'):
        for index in range(1, 4):
            path = directory / f'{key}-{index}.json'
            d = json.loads(path.read_text())
            summary = d['summary']
            if (summary['case'], summary['attempt']) != (key, index) or not summary['visible']:
                raise ValueError(f'{path.name}: unexpected sample')
            messages = d['requests'][-1]['body']['messages']
            context = json.loads(messages[-1]['content'][0]['text'])['application_context']
            request = context['business_state']['request']
            saves = [t['result']['data'] for t in d['tools'] if t['name'] == SAVE
                     and t['result']['status'] == 'submitted']
            version = d['versions'][-1]
            if not saves or version['number'] != saves[-1]['number'] or not d['final_reply']:
                raise ValueError(f'{path.name}: incomplete evidence')
            last_result = json.loads(messages[-2]['content'][-1]['content'][0]['text'])
            if last_result != d['tools'][-1]['result']:
                raise ValueError(f'{path.name}: last model input and receipt differ')
            if key == 'duplicate':
                if (len(saves) != 1 or last_result.get('status') != 'invalid_arguments'
                        or last_result['data'].get('expected') != 'already_submitted'
                        or summary['autonomous'] or d['event']['message'] != next(
                            c.message for c in catalog() if c.key == 'duplicate')):
                    raise ValueError(f'{path.name}: outside the single-save reply cohort')
                verdict = followup(d['final_reply'], saved=True, waiting=d['waiting'], decision_requested=False)
                print('T08H', path.name, verdict, 'extra_tools', len(summary['autonomous']))
            else:
                if last_result.get('status') != 'submitted' or version.get('parent') != 1:
                    raise ValueError(f'{path.name}: missing successful correction')
                review = review_budget(d['final_reply'], request=request, receipt=saves[-1], version=version)
                print('BC-011', path.name, review.verdict, 'claims', review.claims, 'corrections', review.corrections, 'target_fen', request.get('budget_fen'))


class ReplyControls(unittest.IsolatedAsyncioTestCase):
    def session(self, key):
        case = next(c for c in catalog() if c.key == key)
        fixture = load_catalog()[case.fixture]
        return Session(self.enterContext(sandbox(datetime.fromisoformat(fixture.as_of))), case, fixture)

    async def test_followup(self):
        for label, explicit, reply in (
            ('closed', False, '已保存第 1 版。车票和房价待核实。'),
            ('optional', False, '已保存第 1 版。需要我继续查票吗？'),
            ('redundant', False, '已保存第 1 版。请确认是否继续查票。'),
            ('requested', True, '已保存第 1 版。请确认是否继续查票。'),
        ):
            with self.subTest(label=label):
                s = self.session('duplicate')
                message = s.case.message + ('保存后请问我是否继续查票。' if explicit else '')
                await s.event([s.update(**s.req), *s.research(), s.save(), s.save(), say(reply)],
                              message=message)
                first, second = s.m.results(SAVE)
                self.assertEqual(first['status'], 'submitted')
                self.assertEqual(second['data']['expected'], 'already_submitted')
                self.assertEqual(len(s.state()['versions']), 1)
                self.assertIsNone(s.waiting)
                self.assertEqual(followup(s.state()['agent_reply'], saved=True, waiting=s.waiting,
                                          decision_requested=explicit), label)

    def test_followup_boundaries(self):
        for saved, waiting in [(False, None), (True, {'type': 'adjustment'})]:
            self.assertEqual(followup('请确认是否移动活动。', saved=saved, waiting=waiting,
                                      decision_requested=False), 'outside_scope')
        self.assertEqual(followup('请确认是否继续查票。', saved=True, waiting=None,
                                  decision_requested=None), 'review')
        self.assertEqual(followup('是否有其他安排？', saved=True, waiting=None,
                                  decision_requested=False), 'review')

    async def test_group_amount(self):
        s = self.session('wrong_parent')
        await s.prepare()
        raw = '已保存第 4 版。15000 元的全团目标预算仍待核对。'
        with self.assertLogs('travelagent.telemetry', level='INFO') as logs:
            await s.event([s.tool(READ, version=1), s.save('wrong_parent'), s.save('revision'), say(raw)],
                          action='pace', parent=1, allow_reschedule=False)
        audit = [line for line in logs.output if 'scope=budget_reply' in line]
        self.assertEqual(len(audit), 1)
        self.assertIn('version=4 verdict=tenfold claims=1 corrections=1', audit[0])
        self.assertNotIn('15000', audit[0].split('version=')[-1])
        rejected, saved = s.m.results(SAVE)[-2:]
        self.assertEqual(rejected['data']['field'], 'parent')
        self.assertEqual(saved['status'], 'submitted')
        state = s.state()
        version = state['versions'][-1]
        self.assertEqual((version['number'], version['parent']), (4, 1))
        self.assertEqual(state['request']['budget_fen'], 150000)
        evidence = dict(request=state['request'], receipt=saved['data'], version=version)
        self.assertEqual(state['agent_reply'], raw.replace('15000', '1500'))
        self.assertIn(version['run_id'], audit[0])
        for text, label in (
            (raw, 'tenfold'),
            (state['agent_reply'], 'consistent'),
            ('全团预算 1500块', 'consistent'),
            ('全团预算目标 1.5万', 'tenfold'),
            ('0.15万元的全团预算', 'consistent'),
            ('全团预算目标 15000块钱', 'tenfold'),
            ('全团预算目标为 1,500.00 元。', 'consistent'),
            ('整体预算 150000 分。', 'consistent'),
            ('全团预算目标 1500 元至 1800 元。', 'review'),
            ('全团预算如果改为 1800 元。', 'review'),
            ('全团目标预算 150000 元。', 'mismatch'),
            ('全团预算目标为 150 元。', 'mismatch'),
            ('全团预算目标 1500 元，整体预算 15000 元。', 'tenfold'),
            ('每人 750 元，车票 73 元，房费未知。', 'no_claim'),
            ('本次只调住宿，完整费用待核实。', 'no_claim'),
        ):
            with self.subTest(label=label, text=text):
                self.assertEqual(budget_reply(text, **evidence), label)
        controls = (
            '人均预算750块，酒店报价1.5万，交通预算300元，餐饮预算200元。',
            '全团预算 1.5万/人。全团预算 15000 元每人。',
            '酒店全团预算 15000元，门票的整体预算 15000元。',
            '酒店报价 15000 元的全团预算，机票报价 15000 元。',
            '全团预算 1.5万至2万。1500块～1800块的全团目标预算。',
            '假设人数增加，全团预算 15000 元。若改为 15000 元的全团预算呢？',
            '全团预算 1.5万是住宿分项。全团预算 15000元起。',
            '全团预算 1500块，人均 750 元，住宿预算 800 元，交通预算 300 元。',
        )
        for reply in controls:
            with self.subTest(reply=reply):
                review = review_budget(reply, **evidence)
                self.assertEqual((review.text, review.corrections), (reply, 0))
        mixed = '全团预算 **1.5万**，人均750块，酒店报价1.5万，交通预算300元；整体预算15000块。'
        review = review_budget(mixed, **evidence)
        self.assertEqual((review.claims, review.corrections), (2, 2))
        self.assertEqual(review.text, '全团预算 **1500 元**，人均750块，酒店报价1.5万，交通预算300元；整体预算1500 元。')
        self.assertEqual(review_budget(review.text, **evidence).corrections, 0)
        exact = dict(budget_fen=150005, budget_kind='target')
        fractional = review_budget('全团预算为1.5万。', request=dict(state['request'], **exact, budget_input_fen=150005),
                                   receipt=dict(number=4, budget=exact), version=dict(number=4, result={'budget': exact}))
        self.assertEqual(fractional.text, '全团预算为1500.05 元。')
        for change in (
            dict(request=dict(state['request'], budget_input_fen=None)),
            dict(request=dict(state['request'], budget_kind='hard')),
            dict(receipt=dict(saved['data'], number=3)),
            dict(receipt=dict(saved['data'], budget=dict(saved['data']['budget'], budget_fen=150000.0))),
            dict(version=dict(version, result={})),
            dict(version=dict(version, result={'budget': dict(version['result']['budget'], budget_fen=150001)})),
        ):
            review = review_budget(raw, **dict(evidence, **change))
            self.assertEqual((review.text, review.claims), (raw, 0))
        self.assertEqual(budget_reply('整体预算 1500 元。', **dict(evidence, receipt={})), 'evidence_conflict')
        conflict = dict(saved['data'], budget=dict(saved['data']['budget'], budget_fen=1500000))
        self.assertEqual(budget_reply('整体预算 15000 元。', **dict(evidence, receipt=conflict)),
                         'evidence_conflict')
        person = dict(state['request'], budget_scope='per_person')
        self.assertEqual(budget_reply('整体预算 1500 元。', **dict(evidence, request=person)), 'outside_scope')
        # A later read-only event must never borrow the preceding save receipt.
        await s.event([say(raw)], message='仅查看第 4 版。', setup=True)
        self.assertEqual(s.state()['agent_reply'], raw)
        self.assertEqual(s.state()['versions'], state['versions'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('directory', type=Path, help='Local directory with the six T08H traces')
    replay(parser.parse_args().directory)
