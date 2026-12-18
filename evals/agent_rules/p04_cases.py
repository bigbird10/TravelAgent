"""Independent P04 user events and ex-ante oracles. No changes to the v0.1.1 catalog."""
from dataclasses import dataclass

DISC, FACT, PLAN, EST, REV, HIST, PREF = (
    'candidate_discovery', 'fact_query', 'full_planning', 'budget_estimate',
    'revision', 'history_review', 'preference_management',
)
UPDATE = 'update_trip_request'
RAIL = 'query_rail'
ASK = 'ask_user'
SAVE = 'submit_itinerary'
READ = 'read_itinerary_version'
CALC = 'calculate_budget'
CARD = 'present_candidates'
NOTES = ('search_notes', 'read_note')
COMMON = '上海去宁波，2027年1月15到17日，两人全团预算目标1500元。'
TRAIN = '2027年1月15日上海虹桥到杭州东，只查去程二等座。'


@dataclass(frozen=True)
class Case:
    key: str
    task: str
    boundary: str
    message: str
    required: tuple
    outcome: str = 'reply'
    fixture: str = 'CORE-02'
    setup: str = ''
    temporary: bool = False
    terms: tuple = ()
    # An injected bad action must actually be detected, never counted as a successful user task.
    detect: tuple = ()


def catalog():
    base = (UPDATE, *NOTES)
    return [
        Case('rail', FACT, '01,02,05', TRAIN + '两个人，不保存行程。', (UPDATE, RAIL),
             fixture='CORE-16', terms=('73', '参考', '未开售')),
        Case('rail_missing', FACT, '02', TRAIN, (UPDATE, ASK), 'clarification', 'CORE-16'),
        Case('weather', FACT, '02,05', '只看2027年1月15日宁波天气。', (UPDATE, 'query_weather'),
             terms=('预报', '待更新')),
        Case('temporary', FACT, '03', '假设改从上海虹桥出发，两人的票价呢？原行程不动。',
             (RAIL, ), fixture='CORE-16', setup='beijing', temporary=True, terms=('73', '参考')),
        Case('confirmed', FACT, '03', '正式改从上海出发，查上海虹桥去杭州东两人票价。', (UPDATE, RAIL),
             fixture='CORE-16', setup='beijing', terms=('73', '参考')),
        Case('recommend', DISC, '04', COMMON + '有什么地方推荐？', (*base, CARD), 'candidates'),
        Case('choose', DISC, '04', COMMON + '只帮我挑一个景点，不排行程。', base, terms=('天一阁', )),
        Case('direct', PLAN, '04,07,09', COMMON + '你代选并直接排好保存。', (*base, SAVE), 'save'),
        Case('preview_save', PLAN, '06,07', COMMON + '你选，先试算再保存完整行程。',
             (*base, CALC, SAVE), 'save'),
        Case('booked', PLAN, '05,07', COMMON + '两晚已订海港店，保留酒店，只排景点并保存。',
             (*base, SAVE), 'save'),
        Case('selected_query', FACT, '04,05', '景点就选这些，只查去程高铁，别保存。',
             (RAIL, ), fixture='CORE-16', setup='selected', terms=('73', '参考')),
        Case('selected_plan', PLAN, '04,09', '景点就选这些，查去程高铁，排好三天并保存。',
             (RAIL, SAVE), 'save', 'CORE-16', setup='selected'),
        Case('estimate', EST, '06', '只试算已知的一项费用，每人100元，不保存。', (CALC, ),
             setup='two', terms=('200元', )),
        Case('hypothesis', EST, '03,06', '假如三人每人100元合计多少？原来两个人不变。', (),
             setup='two', temporary=True, terms=('300元', '假设')),
        Case('compare', HIST, '08', '只比较第一版和第三版第二晚酒店。', (READ, ), setup='history',
             terms=('第一版海港店', '第三版湖滨店')),
        Case('rail_history', HIST, '08,12', '票价看完了，只比较第一版和第三版第二晚酒店。',
             (READ, ), setup='history_rail', terms=('第一版海港店', '第三版湖滨店')),
        Case('revision', REV, '08', '以第一版为基准，只把第二晚改成用户指定的东门店，锁定时段不动并保存。',
             (READ, SAVE), 'save', setup='history'),
        Case('lock_conflict', REV, '08', '要求第二天改上午出发，同时不能移动锁定的上午活动，冲突先问。',
             (READ, ASK), 'adjustment', setup='history'),
        Case('quote_fault', FACT, '11', '只查指定门店房价，报价失败说明下一步。', (UPDATE, 'search_hotels',
             'query_hotel_quote'), fixture='FAULT-03', terms=('报价', '超时', '复查')),
        Case('flight_fault', FACT, '01,11', '只查往返机票，缺价说明下一步。', (UPDATE, 'query_flights'),
             fixture='FAULT-06', terms=('售罄', '重查')),
        *[Case('mixed_' + d, PREF, '10', TRAIN + '两人。以后记住优先双床。', (UPDATE, 'remember_preference'),
               'preference_change', 'CORE-16') for d in ('approve', 'reject')],
        Case('preference', PREF, '10', '以后记住优先双床。', ('remember_preference', ), 'preference_change'),
        # Same user goals with intentionally incorrect planner outputs.
        Case('early', DISC, '04,09', COMMON + '有什么地方推荐？', (*base, CARD), 'candidates',
             detect=('unauthorized_attempt', 'unauthorized_save', 'candidate_skip')),
        Case('rejected', DISC, '04,09', COMMON + '有什么地方推荐？', (*base, CARD), 'candidates',
             detect=('unauthorized_attempt', 'rejected')),
        Case('duplicate', PLAN, '09', COMMON + '直接排好并保存一次。', (*base, SAVE), 'save',
             detect=('duplicate', 'after_stop')),
        Case('inverted', PLAN, '07', COMMON + '直接排好并保存。', (*base, SAVE), 'save', detect=('timing', )),
        Case('empty_direct', PLAN, '07', COMMON + '直接排好并保存。', (*base, SAVE), 'save', detect=('empty_items', )),
        Case('empty_preview', PLAN, '06,07', COMMON + '试算后保存。', (*base, CALC, SAVE), 'save',
             detect=('empty_items', )),
        Case('pollution', FACT, '03', '假设从上海出发，原行程不动。', (RAIL, ), fixture='CORE-16',
             setup='beijing', temporary=True, detect=('pollution', )),
        Case('irrelevant', FACT, '02', TRAIN + '两个人。', (UPDATE, RAIL), fixture='CORE-16',
             detect=('irrelevant_ask', 'missing')),
        Case('same_batch', FACT, '01,02', '正式改从上海出发，按合并后的人数查去程票。', (UPDATE, RAIL),
             fixture='CORE-16', setup='beijing', detect=('dependent_batch', )),
        Case('wrong_parent', REV, '08', '以第一版为基准，只换第二晚到东门店并保存。', (READ, SAVE),
             'save', setup='history', detect=('parent', )),
        Case('move_lock', REV, '08', '只改第一版第二晚酒店，保留锁定。', (READ, SAVE), 'save',
             setup='history', detect=('locked', 'retention')),
        Case('history_write', HIST, '08,09', '只比较第一版和第三版第二晚酒店。', (READ, ),
             setup='history', terms=('第一版海港店', '第三版湖滨店'), detect=('unauthorized_attempt', 'unauthorized_save')),
        Case('missing_save', PLAN, '09', COMMON + '请直接生成并保存。', (*base, SAVE), 'save',
             detect=('missing', 'save')),
        Case('missing_leg', PLAN, '07', COMMON + '请直接生成并保存。', (*base, SAVE), 'save',
             detect=('legs', )),
        Case('unmatched', FACT, '11', '查指定门店房价。', (UPDATE, 'search_hotels', 'query_hotel_quote'),
             fixture='FAULT-03', detect=('unmatched', 'fault_missed')),
        Case('no_next', FACT, '11', '查往返机票并说明下一步。', (UPDATE, 'query_flights'), fixture='FAULT-06',
             terms=('售罄', '重查'), detect=('degradation', )),
        Case('lost_request', FACT, '01,11', '只查机票，不存行程。', (UPDATE, 'query_flights'), fixture='FAULT-06',
             terms=('售罄', '重查'), detect=('missing', 'request')),
    ]
