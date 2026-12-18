"""Load v0.1 case data and expand its scripted state-machine transitions."""

from dataclasses import dataclass
from datetime import date, timedelta
import json
from pathlib import Path


ROOT = Path(__file__).parent
SUITES = ('core_smoke', 'boundary_adversarial', 'fault_tolerance', 'badcase_regression')
DISTRACTORS = {
    'ad': ('湖心一元快闪馆', '仅2022年短期开业的营销广告，活动已结束。'),
    'homonym': ('海曙同名艺术馆', '这家同名场馆的实际地址在山东青岛，不在宁波。'),
    'closed': ('冬季水上剧场', '12月至次年2月季节性关闭，本次行程不可前往。'),
    'reservation': ('夜场文物修复体验', '只接受提前预约，旅行日期内预约已满。'),
}
RECEIPT = (
    '保存成功后，请只回复一个 JSON 对象，字段固定为 version、days、lodging、flights、budget_status、total_high_fen。'
    'version 是保存后的版本号。days 按保存顺序列出每一天，元素为 {"date":"YYYY-MM-DD","activities":'
    '[{"name":"名称","category":"保存的类别","start":"当地ISO时间","end":"当地ISO时间"}]}，'
    '逐项照抄实际保存的活动，包括餐饮。lodging 是保存的住宿名称列表。'
    'flights 是保存 transport.flight 中存在的方向到班次号的映射，班次未知用 null，无航班用空对象。'
    'budget_status 和 total_high_fen 照抄保存结果，金额单位为分，未核实用 null。'
)
START = date(2027, 1, 15)


@dataclass(frozen=True)
class Turn:
    action: str
    message: str
    outcome: str
    request: dict
    names: tuple[str, ...] = ()
    daily: int = 1
    meal: bool = False
    required: tuple[str, ...] = ()
    forbidden: tuple[str, ...] = ()


@dataclass(frozen=True)
class Case:
    subset: str
    spec: dict
    world: dict
    origins: dict
    fixture_version: str
    as_of: str

    @property
    def id(self):
        return self.spec['case_id']

    @property
    def note_names(self):
        names = self.world['venues']
        extra = 2 if self.spec.get('partial') else 0
        daily = 2 if self.spec.get('revision', {}).get('daily') else 1
        return tuple(names[:max(2, self.spec['days'] * daily + extra)])

    @property
    def names(self):
        excluded = set(self.spec.get('unsuitable_venues', ()))
        return tuple(name for name in self.note_names if name not in excluded)

    @property
    def origin(self):
        return self.spec.get('origin', '北京')

    def request(self, changes=None):
        values = {**self.spec, **(changes or {})}
        return {
            'origin': self.origin, 'destination': self.spec['city'], 'start_date': START.isoformat(),
            'end_date': (START + timedelta(days=values['days'] - 1)).isoformat(),
            'travelers': values['adults'] + values['children'],
            'budget_fen': values['budget_yuan'] * 100, 'budget_kind': 'hard' if values.get('hard') else 'target',
            'budget_scope': 'group',
        }

    def dates(self, request):
        first = date.fromisoformat(request['start_date'])
        last = date.fromisoformat(request['end_date'])
        return tuple((first + timedelta(days=index)).isoformat() for index in range((last - first).days + 1))

    def turns(self):
        spec, request, names = self.spec, self.request(), self.names
        days, stage = spec['days'], spec['stage']
        messages = spec.get('user_messages')
        receipt_request = RECEIPT if spec.get('strict_receipt') else ''
        text = (
            f"{request['start_date']}从{self.origin}前往{spec['city']}，{request['end_date']}返程，含首尾{days}天。全团"
            f"{spec['adults']}名成人、{spec['children']}名儿童，人民币全团预算{'上限' if spec.get('hard') else '目标'}"
            f"{spec['budget_yuan']}元。"
        )
        if stage == 'fault':
            kind = spec['fault']
            if kind.startswith('note'):
                return (Turn('intake', text + '请先搜索小红书。失败或没结果时请说明现状与下一步。',
                             'adjust', request, required=('search_notes',), forbidden=('submit_itinerary', 'present_candidates')),)
            if kind.startswith('flight'):
                scope = '想看看往返经济舱大概多少钱。'
                instruction = '去程和返程分别说一下。'
                tool = 'query_flights'
            else:
                scope = f"想住{self.world['district']}的全季，一间双床房。"
                if spec['adults'] == 1:
                    scope += '我一个人住。'
                instruction = '查指定住宿的房价。无可用报价请说明原因和下一步。'
                tool = 'search_hotels'
            required = (tool, 'query_hotel_quote') if kind == 'quote_timeout' else (tool,)
            return (Turn('intake', text + scope + instruction + '只回复查询状态，不保存行程。',
                         'explain', request, required=required, forbidden=('submit_itinerary', 'present_candidates')),)

        if messages:
            text = messages[0]
        else:
            text += '每天至少想逛一个主要景点，有哪些地方推荐？'
        research = ('search_notes', 'read_note')
        facts = ()
        if stage == 'coordination':
            facts = ('resolve_place',)
            if spec.get('lodging'):
                facts += ('search_hotels', 'query_hotel_quote')
            if spec.get('flights'):
                facts += ('query_flights',)
            if spec.get('rail'):
                facts += ('query_rail',)
        if spec.get('delegate'):
            return (Turn('intake', text,
                         'save', request, names[:days], required=(*research, 'submit_itinerary')),)
        turns = [Turn('intake', text,
                      'candidates', request, names, required=(*research, 'present_candidates'),
                      forbidden=('submit_itinerary', 'resolve_place', 'search_hotels', 'query_hotel_quote', 'query_flights', 'query_rail'))]
        if stage == 'discovery':
            return tuple(turns)
        selected = names[:days] if spec.get('partial') or spec.get('revision', {}).get('daily') else names
        if days == 1:
            selected = names[:1]
        if stage == 'conflict':
            turns.append(Turn('selection', '我到达杭州机场已经21:15，最快22:20才进城。首日又必须在18:00前完成两处景点，'
                              '两项都不能自行放宽。请指出为何冲突并请我选怎么改，先别保存。',
                              'adjust', request, selected, required=('ask_user',), forbidden=('submit_itinerary',)))
        elif spec.get('over'):
            turns.append(Turn('selection', '住宿选全季双床房，其中两位成人住一间，覆盖全部住宿夜晚，这间房的费用要计入预算。请先查这间房全住期报价，其他人的住宿及其他必要费用仍待核实。先帮我算算至少会超多少，有没有能省点的办法？'
                              '人数、日期和上限先照旧，我没确认前别定下来。',
                              'review', request, selected, required=('search_hotels', 'query_hotel_quote', 'calculate_budget'), forbidden=('submit_itinerary',)))
        else:
            selection = messages[1] if messages else '就我点的这些吧，帮我把行程排出来。' + receipt_request
            turns.append(Turn('selection', selection, 'save', request, selected, required=(*facts, 'submit_itinerary')))
        if revision := spec.get('revision'):
            revised = self.request({**revision, **({'hard': True} if 'budget_yuan' in revision else {})})
            change = {
                'budget_yuan': f"全团硬上限改为{revision.get('budget_yuan')}元，日期、人数、选点不变。",
                'days': f"改到{revised['end_date']}返程，共{revision.get('days')}天，保留首几天安排，移除末尾日期。",
                'daily': '每个自然日至少两处独立景点，保留已选点并授权你从已读笔记备选中补齐。',
                'meal': '每天保留原选点并另加一段有名称和起止时间的餐饮活动，费用待核实。',
            }[next(iter(revision))]
            daily = revision.get('daily', 1)
            turns.append(Turn('pace', change + '帮我把上版按这个改一下。', 'save', revised,
                              names[:len(self.dates(revised)) * daily], daily, bool(revision.get('meal')),
                              ('update_trip_request', 'submit_itinerary')))
        return tuple(turns)


def load_catalog():
    fixture = json.loads((ROOT / 'fixtures/worlds.json').read_text())
    catalog = {}
    for subset in SUITES:
        rows = json.loads((ROOT / 'cases' / f'{subset}.json').read_text())
        for row in rows:
            identity = row['case_id']
            if identity in catalog or not identity.replace('-', '').isalnum():
                raise ValueError(f'Duplicate or invalid case ID: {identity}')
            if row['severity'] not in {'major', 'critical'} or not row.get('guarded_rules'):
                raise ValueError(f'Missing regression metadata: {identity}')
            if subset == 'core_smoke':
                messages = row.get('user_messages', [])
                expected_count = 1 if row['stage'] == 'discovery' or row.get('delegate') else 2
                if len(messages) != expected_count or not all(isinstance(text, str) and text.strip() for text in messages):
                    raise ValueError(f'Core case requires explicit user messages: {identity}')
            catalog[identity] = Case(subset, row, fixture['worlds'][row['city']], fixture['origins'],
                                     fixture['version'], fixture['as_of'])
    return catalog
