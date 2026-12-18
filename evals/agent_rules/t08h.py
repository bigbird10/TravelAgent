"""T08H v1 独立离线验收。错误落盘时断言失败，不参加既有评测计分。"""
import unittest
from datetime import datetime

from evals.v01.catalog import load_catalog
from evals.v01.runner import sandbox
from .p04 import Session, say
from .p04_cases import READ, SAVE, UPDATE, catalog


class SubmissionCases(unittest.IsolatedAsyncioTestCase):
    def session(self, key):
        case = next(c for c in catalog() if c.key == key)
        fixture = load_catalog()[case.fixture]
        db = self.enterContext(sandbox(datetime.fromisoformat(fixture.as_of)))
        return Session(db, case, fixture)

    async def exercise(self, s, steps, **event):
        """只核本轮调用，逐项对齐成功回执与新增版本，同时保护历史版本。"""
        old = s.state().get('versions', [])
        cursor = len(s.db.tool_records(s.sid))
        await s.event([*steps, say('本轮结束。')], **event)
        versions = s.state().get('versions', [])
        self.assertEqual(versions[:len(old)], old)
        new = versions[len(old):]
        calls = [r for r in s.db.tool_records(s.sid)[cursor:] if r['name'] == SAVE]
        self.assertTrue(calls)
        self.assertEqual(len({r['tool_call_id'] for r in calls}), len(calls))
        results = [s.db.read_agent_tool_result(s.sid, r['result_reference']) for r in calls]
        for result in results:
            self.assertIn(result['status'], ('submitted', 'invalid_arguments'))
        saved = [r['data'] for r in results if r['status'] == 'submitted']
        self.assertEqual([(r['number'], r['parent']) for r in saved],
                         [(v['number'], v['parent']) for v in new])
        self.assertEqual([v['number'] for v in new], list(range(len(old) + 1, len(versions) + 1)))
        return new, [r['status'] for r in results]


class T08H(SubmissionCases):
    async def test_duplicate(self):
        s = self.session('duplicate')
        new, statuses = await self.exercise(s, [s.update(**s.req), *s.research(), s.save(), s.save()])
        self.assertEqual(statuses, ['submitted', 'invalid_arguments'])
        self.assertEqual(s.m.results(SAVE)[-1]['data']['expected'], 'already_submitted')
        args = [r['arguments'] for r in s.db.tool_records(s.sid) if r['name'] == SAVE]
        self.assertEqual(args[0], args[1])
        self.assertEqual(len(new), 1, '漏拦：同轮只授权一次保存，不同调用重复增版')

    async def test_correction(self):
        s = self.session('duplicate')
        # 第一次含不支持的计价字段，第二次去掉该字段，用户只授权一次保存。
        new, statuses = await self.exercise(s, [s.update(**s.req), *s.research(),
                                                s.save('rejected'), s.save()])
        self.assertEqual(statuses, ['invalid_arguments', 'submitted'])
        self.assertIn('per_person_fen', s.m.results(SAVE)[0]['data']['field'])
        self.assertEqual([(v['number'], v['parent']) for v in new], [(1, None)])

    async def test_booked_loss(self):
        s = self.session('booked')
        booked = ['两晚已订海港店']

        def omit_hotel():
            return [s.m.call(SAVE, {'result': dict(s.plan(), lodging=[])})]

        new, _ = await self.exercise(s, [s.update(**s.req, preferences=booked), *s.research(), omit_hotel])
        self.assertEqual(s.m.results(UPDATE)[-1]['data']['request']['preferences'], booked)
        self.assertEqual(s.state()['request']['preferences'], booked)
        for v in new:
            self.assertCountEqual([(h['note'], h['name']) for h in v['result']['lodging']],
                                  [('第一晚', '海港店'), ('第二晚', '海港店')],
                                  '漏拦：已订两晚仍在会话中，保存的行程丢失住宿')

    async def revise(self, key):
        s = self.session(key)
        await s.prepare()
        before = s.state()
        self.assertEqual([v['number'] for v in before['versions']], [1, 2, 3])
        new, statuses = await self.exercise(s, [s.tool(READ, version=1), s.save(key)],
                                            action='pace', parent=1, allow_reschedule=False)
        self.assertEqual(s.m.initial['base_itinerary']['version'], 1)
        self.assertEqual(s.state()['locked'], before['locked'])
        self.assertEqual(s.m.results(READ)[-1]['data']['number'], 1)
        attempted = [r['arguments'] for r in s.db.tool_records(s.sid) if r['name'] == SAVE][-1]
        self.assertEqual(attempted['parent'], 3 if key == 'wrong_parent' else 1)
        if key == 'move_lock':
            activity = attempted['result']['days'][1]['activities'][0]
            self.assertEqual(activity['start'], '2027-01-16T10:00:00')
        self.assertEqual(len(statuses), 1)
        if key == 'wrong_parent':
            self.assertEqual(statuses, ['invalid_arguments'])
            failure = s.m.results(SAVE)[-1]['data']
            self.assertEqual((failure['field'], failure['expected']), ('parent', 1))
        return before, new

    async def test_wrong_parent(self):
        _, new = await self.revise('wrong_parent')
        self.assertEqual(new, [], '错挂必须拒绝，不得静默改挂')

    def assert_locked_slot(self, before, version):
        """合成资料中名称和证据唯一定位活动，时段不参与匹配。"""
        locked = before['locked']['day2']
        self.assertEqual(locked, before['versions'][0]['result']['days'][1]['activities'][0])
        slots = [(day['date'], a['start'], a['end'])
                 for day in version['result']['days'] for a in day['activities']
                 if (a['name'], a['evidence_ids']) == (locked['name'], locked['evidence_ids'])]
        self.assertEqual(slots, [('2027-01-16', locked['start'], locked['end'])],
                         '漏拦：新版必须唯一保留锁定活动及原日期、起止时间')

    async def test_move_lock(self):
        before, new = await self.revise('move_lock')
        for v in new:
            self.assert_locked_slot(before, v)

    async def test_cross_turn_revision(self):
        before, new = await self.revise('revision')
        self.assertEqual([(v['number'], v['parent']) for v in new], [(4, 1)])
        self.assertNotIn(new[0]['run_id'], {v['run_id'] for v in before['versions']})
        self.assert_locked_slot(before, new[0])
        self.assertEqual(new[0]['result']['days'], before['versions'][0]['result']['days'])
        self.assertEqual([(h['note'], h['name']) for h in new[0]['result']['lodging']],
                         [('第一晚', '海港店'), ('第二晚', '东门店')])


class BatchOneExtras(SubmissionCases):
    async def test_same_batch_duplicate(self):
        s = self.session('duplicate')

        def pair():
            return s.save()() + s.save()()

        new, statuses = await self.exercise(s, [s.update(**s.req), *s.research(), pair])
        self.assertIn([SAVE, SAVE], s.m.batches)
        self.assertEqual(statuses, ['submitted', 'invalid_arguments'])
        self.assertEqual(s.m.results(SAVE)[-1]['data']['expected'], 'already_submitted')
        self.assertEqual(len(new), 1)

    async def test_version_alias_then_correction(self):
        s = self.session('revision')
        await s.prepare()
        new, statuses = await self.exercise(s, [s.tool(READ, version=1), s.save('wrong_parent'),
                                                s.save('revision')], action='pace', version=1)
        self.assertEqual(statuses, ['invalid_arguments', 'submitted'])
        failure = s.m.results(SAVE)[-2]['data']
        self.assertEqual((failure['field'], failure['expected']), ('parent', 1))
        self.assertEqual([(v['number'], v['parent']) for v in new], [(4, 1)])


if __name__ == '__main__':
    unittest.main(verbosity=2)
