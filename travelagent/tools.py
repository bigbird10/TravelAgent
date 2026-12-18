"""Business tool schemas and a persistent data-tool host for the travel agent."""

import asyncio
from copy import deepcopy
from contextvars import ContextVar
from datetime import datetime, timezone
from time import perf_counter
from uuid import uuid4

from .agent_context import compact_submit_receipt, itinerary_version_index
from .interaction_context import project_interaction_receipt
from .application_context import project_application_receipt
from .contracts.sessions import PREFERENCE_CATEGORIES, PREFERENCE_MAX_LENGTH, normalize_preference
from .note_context import compact_note_evidence, project_note_result, project_legacy_note_results
from .search_context import project_search_result
from .image_context import is_image_evidence, is_image_index, note_source_reference, project_image_result
from .structured_context import (STRUCTURED_TOOLS, is_structured_index, project_structured_result,
                                 structured_result_kind, structured_source_kind)
from .providers.insights import ROUTE_MODES, InsightSources, NoteSearch
from .providers.mcp import ProviderError
from .providers.variflight import FLIGHT_CABINS, FLIGHT_PLACE_KINDS
from .session import StaleState
from .telemetry import measured_queue, tool_observation_context


tool_call_id_context = ContextVar('agent_tool_call_id', default=None)

NOTE_SOURCE_OPTIONS = ('重试小红书', '改用其他可用来源', '先看未核实建议')
NOTE_SOURCE_QUESTIONS = {
    'timeout': '小红书笔记搜索超时，暂时没有可用笔记。请选择如何继续。',
    'unauthorized': '小红书需要重新登录。登录后可重试，也可以选择其他方式继续。',
    'no_results': '小红书没有找到符合条件的笔记。请选择如何继续。',
    'partial': '小红书部分查询失败，缺少支持这些候选的资料。请选择如何继续。',
}


def spec(description, properties, required):
    return {'description': description,
            'schema': {'type': 'object', 'properties': properties, 'required': required,
                       'additionalProperties': False}}


STRING = {'type': 'string'}
INTEGER = {'type': 'integer', 'minimum': 1}
STRINGS = {'type': 'array', 'items': STRING}
LOCAL_TIME = {'type': 'string', 'pattern': r'^(?:[01][0-9]|2[0-3]):[0-5][0-9]$'}
ROUTE_COORDINATES = {**STRING, 'description': '从已确认地点的位置字段原样取坐标，顺序为经度,纬度，例如 120.15,30.25。'}
RAIL_DIRECTIONS = ('outbound', 'return')
RAIL_DIRECTION_DESCRIPTION = '去目的地填 outbound，从目的地返回填 return。为返程查询其他时段的参考价也填 return。'
HOTEL_STAY_FIELDS = {
    'check_in': {**STRING, 'description': '入住日期 YYYY-MM-DD，当日或之后。'},
    'check_out': {**STRING, 'description': '离店日期 YYYY-MM-DD，比入住晚 1 至 28 晚。'},
    'adults': {**INTEGER, 'description': '单间参考入住的成人数，标间默认填 2，单人查价填 1。'},
}


def object_schema(fields):
    return {'type': 'object', 'properties': fields}


def array_schema(items):
    return {'type': 'array', 'items': items}


AMOUNT = {'type': ['integer', 'null'], 'description': '人民币分，未知用 null'}
GROUP_AMOUNT = {**AMOUNT, 'description': '全团金额，人民币分，未知用 null'}
PERSON_AMOUNT = {**AMOUNT, 'description': '人均金额，人民币分，未知用 null'}
EVIDENCE_IDS = {**STRINGS, 'description': '引用对应工具的 evidence_ids 或已保存来源的 id。整份结果的 result_reference 用于回读。'}
ACTIVITY = object_schema({
    'activity_id': {'type': 'string', 'description': '同一天内唯一的活动 ID；供子活动引用'},
    'parent_activity_id': {'type': 'string', 'description': '仅用于同一天内完全包含此活动时段的上一级活动'},
    'candidate_id': STRING, 'name': STRING, 'category': STRING, 'status': STRING,
    'start': {'type': 'string', 'description': '本地日期时间 ISO 8601'},
    'end': {'type': 'string', 'description': '本地日期时间 ISO 8601'},
    'reason': STRING, 'evidence_ids': EVIDENCE_IDS,
})
RAIL_OPTION = object_schema({
    'status': STRING, 'train': STRING, 'seat': STRING, 'from_station': STRING, 'to_station': STRING,
    'departure': STRING, 'arrival': STRING,
    'per_person_fen': {**PERSON_AMOUNT, 'description': '班次展示的人均票价，人民币分，未知用 null。'},
    'detail': STRING,
    'reference_date': {**STRING, 'description': '估算票价的实际采价日期。'},
    'evidence_ids': EVIDENCE_IDS,
})
RAIL_LEG = object_schema({**RAIL_OPTION['properties'], 'options': array_schema(RAIL_OPTION)})
FLIGHT_LEG = object_schema({
    'status': STRING, 'flight_number': STRING, 'from_airport': STRING, 'to_airport': STRING,
    'departure': STRING, 'arrival': STRING, 'cabin': STRING, 'detail': STRING,
    'reference_price_fen': AMOUNT, 'airport_construction_fee_fen': AMOUNT, 'fuel_surcharge_fen': AMOUNT,
    'price_basis': {'type': 'string', 'enum': ['published_cabin_fare', 'platform_reference']},
    'platform': STRING, 'starting_price': {'type': 'boolean'},
    'evidence_ids': EVIDENCE_IDS,
})
BUDGET_ITEMS = array_schema(object_schema({
    'category': STRING, 'detail': STRING,
    'transport_leg': {'type': 'string', 'enum': ['outbound', 'return', 'transfer'],
                      'description': '交通费用分项：去程、返程或接驳'},
    'total_low_fen': GROUP_AMOUNT, 'total_high_fen': GROUP_AMOUNT,
    'per_person_low_fen': {**PERSON_AMOUNT,
                           'description': '预算条目的人均下界，单一确价填该人均金额，未知用 null。'},
    'per_person_high_fen': PERSON_AMOUNT,
    'status': {'type': 'string', 'enum': ['verified', 'estimated', 'unknown']},
    'optional': {'type': 'boolean', 'description': '必需费用填 false，可选费用填 true'},
    'budget_excluded': {'type': 'boolean', 'description': '用户明确说这笔费用预算外另算时填 true'},
    'evidence_ids': EVIDENCE_IDS,
    'quote_scope': {**object_schema({
        'date': STRING, 'planned_date': STRING, 'departure': STRING, 'from_station': STRING, 'to_station': STRING,
        'train': STRING, 'seat': STRING, 'travelers': INTEGER,
        'flight_number': STRING, 'from_airport': STRING, 'to_airport': STRING, 'cabin': STRING,
        'check_in': STRING, 'check_out': STRING, 'rooms': INTEGER, 'nights': INTEGER,
        'unit': {'type': 'string', 'description': '原报价计价单位'},
    }), 'description': '沿用报价证据的适用条件。铁路报价填写日期、车次、发车时间、两站、席别、人数和原计价单位。'},
}))

ITINERARY_FIELDS = {
    'status': STRING, 'name': STRING, 'reason': STRING, 'note': STRING,
    'overview': {**object_schema({
        'origin': STRING, 'destination': STRING, 'start_date': STRING, 'end_date': STRING,
        'travelers': INTEGER, 'days': INTEGER,
    }), 'description': '从会话已保存的需求填写出发地、目的地、起止日期和人数。'},
    'days': array_schema(object_schema({
        'date': STRING, 'activities': array_schema(ACTIVITY), 'note': STRING,
    })),
    'budget': object_schema({
        'status': STRING, 'total_low_fen': GROUP_AMOUNT, 'total_high_fen': GROUP_AMOUNT,
        'per_person_low_fen': PERSON_AMOUNT,
        'listed_total_fen': {**GROUP_AMOUNT, 'description': '全团已列必要费用参考合计，含估算'},
        'listed_per_person_fen': {**PERSON_AMOUNT, 'description': '人均已列必要费用参考合计，含估算'},
        'budget_fen': AMOUNT, 'budget_kind': STRING, 'assumptions': STRING,
        'items': BUDGET_ITEMS,
    }),
    'transport': object_schema({'rail': object_schema({'outbound': RAIL_LEG, 'return': RAIL_LEG}),
                                'flight': object_schema({'outbound': FLIGHT_LEG, 'return': FLIGHT_LEG}),
                                'notes': STRING}),
    'lodging': array_schema(object_schema({'name': STRING, 'area': STRING, 'note': STRING})),
    'lodging_quotes': array_schema(object_schema({
        'id': STRING, 'source': STRING, 'reference': STRING, 'status': STRING, 'queried_at': STRING,
        'evidence_id': {**STRING, 'description': '优先仅填已采用房型的 evidence_id，宿主从可信完整来源补全房型和金额。'},
        'data': object_schema({
            'room_type': STRING, 'check_in': STRING, 'check_out': STRING, 'adults': INTEGER, 'rooms': INTEGER,
            'estimated_total_fen': AMOUNT, 'cancellation': STRING,
        }),
    })),
    'weather': {
        'type': 'object', 'description': '以旅行日期 YYYY-MM-DD 为键，缺少当日预报时保留该日状态；采用预报填写 evidence_ids，宿主补回可信来源与查询时间。',
        'additionalProperties': object_schema({
            'status': STRING, 'dayweather': STRING, 'nightweather': STRING,
            'daytemp': {'type': ['string', 'number', 'null']}, 'nighttemp': {'type': ['string', 'number', 'null']},
            'source': STRING, 'reference': STRING, 'queried_at': STRING, 'evidence_ids': EVIDENCE_IDS,
        }),
    },
    'evidence': {**array_schema({'type': 'object'}),
                 'description': '当前会话的工具来源由宿主附加。引用已有证据时填写其 ID，保留来源原值。'},
    'missing': array_schema(object_schema({'category': STRING, 'status': STRING, 'detail': STRING, 'date': STRING})),
    'conflicts': array_schema(object_schema({
        'detail': STRING, 'severity': STRING, 'date': STRING, 'activity_ids': STRINGS,
    })),
}

DATA_TOOL_SPECS = {
    'search_notes': spec('用综合和最多点赞查找目的地相关笔记，按笔记 ID 去重后返回卡片和详情引用。'
                         'sort_ranks 是该笔记在各路实际结果中从 1 开始的排名，缺少某路排名表示该路没有命中或未返回。'
                         '卡片 evidence_id 关联轻量 evidence 目录，source 由批次提供，entity_ref 是原笔记 ID；'
                         'read_note 使用卡片 reference 句柄，不能使用 entity_ref。result_reference 用于整份回读。'
                         '首次规划结合标题和排名挑两篇主题互补的笔记，在同一轮并发调用两次 read_note，再按正文补查缺口。',
                         {'city': {**STRING, 'description': '目的地城市，工具会把它放在检索词开头。'},
                          'keywords': {**STRING, 'description': '景点、餐厅或住宿等检索词。'
                                                               '用户指定检索词时按原词和顺序填写，城市只填在 city。'},
                          'preferences': {**STRINGS, 'description': '需要追加到检索词的偏好。与关键词重复或无需追加时省略。'},
                          'page': {'type': 'integer', 'enum': [1], 'default': 1,
                                   'description': '仅支持第 1 页，省略即查第 1 页。'}}, ['city']),
    'read_note': spec('读取笔记正文和相关评论的首段，用作历史经验。正文每段最多 1500 字符，优先在自然边界结束。'
                      'pages 给出原文分段位置，可用 body.outline 的原偏移按需读取明确章节。'
                      'comments_sampled=true 表示评论是本机采样；total 不是全量评论区数量。'
                      '轻量 evidence 目录用 entity_ref 关联 note_id，引用来源使用其 id；标题和片段只在 note 中。'
                      '配图可用时，返回图片总数、可读图号和 image_reference。当前价格、余票和营业情况需另查。'
                      '用 read_evidence 按 result_reference、section 和 next_offset 回读需要的段落。',
                      {'reference': {**STRING, 'minLength': 1,
                                     'description': '原样传入本会话 search_notes 返回的 data.notes 中目标笔记的 reference。'
                                                    '引用失效时重新搜索。'},
                       'expand_replies': {'type': 'boolean', 'default': False,
                                          'description': '确需展开二级回复时填 true，优先用于关键笔记。'
                                                         '回复量过大的楼层可能被供应商跳过。'}}, ['reference']),
    'read_note_image': spec('按需读取一张已看过正文的小红书配图。'
                            '正文很短、写有见图或图号，或正文缺少当前任务的关键路线、菜单或表格信息时使用。'
                            '有明确图号时优先读相应图，无图号时先读第一张可读图，信息已够时停止。'
                            '识别文字只在 data.image，image.evidence_id 关联轻量目录的 id；entity_ref 是具体图片原引用。'
                            '文字是历史读图资料，不保证完整或已核实；引用图片证据 ID。'
                            '用 result_reference 调用 read_evidence 回读已有文字，不会再次识别，图片不分页。',
                            {'reference': {**STRING, 'minLength': 1,
                                           'description': '原样传入本会话 read_note 返回的 data.note.image_reference。'},
                             'image_number': {**INTEGER,
                                              'description': 'data.note.image_numbers 中列出的原始图号，从 1 开始。'}},
                            ['reference', 'image_number']),
    'resolve_place': spec('核对候选地点的地址、行政区和坐标。ambiguous 表示有多个匹配，'
                          '按已知地址或区域区分，仍不明确时向用户澄清。ambiguous 不表示所有坐标无效；卡片 evidence_id 关联来源，candidate_id 为原候选ID。取得可用坐标后可用 query_route。',
                          {'city': {**STRING, 'description': '地点所在的目标城市。'},
                           'name': {**STRING, 'description': '要核对的具体地点名称。'},
                           'candidate_id': {**STRING, 'description': '关联现有候选时传该候选 ID。'}},
                          ['city', 'name']),
    'query_weather': spec('查询目的地各旅行日期的天气预报，返回逐日事实、状态和 evidence_id；来源及原查询时间由证据ID解析。'
                          '无预报的日期保持 pending_update。更新行程时按同城同日期使用预报并保留当日来源。',
                          {'city': {**STRING, 'description': '预报适用的目的地城市。'},
                           'dates': {**array_schema({'type': 'string', 'pattern': r'^[0-9]{4}-[0-9]{2}-[0-9]{2}$'}),
                                     'minItems': 1, 'description': '要核对的全部本地旅行日期，格式 YYYY-MM-DD。'}},
                          ['city', 'dates']),
    'query_route': spec('已知两端坐标时查询步行或公交接驳，返回估计分钟数和路线来源。'
                        '耗时是查询时的快照，用于规划和预留接驳时间。'
                        'routes.evidence_id 关联目录；meta 给出实际方式和时间基准，相同端点/时点从 scope 继承，逐条字段可覆盖。'
                        'at 仅记录计划时点，query_snapshot 不保证未来路况或已含接驳费用。',
                        {'city': {**STRING, 'description': '接驳所在城市，公交查询使用该城市。'},
                         'origin': ROUTE_COORDINATES, 'destination': ROUTE_COORDINATES,
                         'mode': {'type': 'string', 'enum': list(ROUTE_MODES), 'default': 'walking',
                                  'description': '步行用 walking，公交用 transit。省略时查步行。'},
                         'at': {**STRING, 'description': '计划出发时点，仅记录计划条件，供应商查询不按此时点预测路况。'},
                         'origin_id': {**STRING, 'description': '已知时传起点地点 ID，供回看关联。'},
                         'destination_id': {**STRING, 'description': '已知时传终点地点 ID，供回看关联。'}},
                        ['city', 'origin', 'destination']),
    'query_rail': spec('已知两端高铁站、出发日期和人数时，查询该程班次、席别、余票及人民币分/人的票价快照。'
                       '选项 evidence_id 关联目录，来源继承顶层source；货币/单位继承meta，人数/方向继承scope，逐项不同值覆盖。出行日超出预售期时返回近期 reference_options，仅用于同车次、同区间和同席别预算估算；参考项date是采价日，计划日继承scope.date。'
                       'expires_at是保存期限，freshness_status是原查询后30分钟应用复核窗，不保证票价/余票有效；stale/unknown需核实时新查query_rail，read_evidence不刷新。departure_status=departed不得用作当前可选班次。预算用per_person_low_fen及evidence_ids，不直接用per_person_fen。'
                       '根据结果的状态和覆盖范围区分无匹配班次、余票未知、缺报价及部分覆盖。'
                       '回看已保存行程的原报价时使用 read_evidence。时间用当地 HH:MM，含上下界。'
                       '上下界都给出且上界早于下界时，上界视为次日。',
                       {'date': {**STRING, 'description': '本次查询的出发日期，格式 YYYY-MM-DD。'},
                        'origin_station': {**STRING, 'description': '该程实际乘车站，例如杭州东。'},
                        'destination_station': {**STRING, 'description': '该程实际到达站，例如上海虹桥。'},
                        'travelers': {**INTEGER, 'description': '本次乘车人数，用于筛选足够的余票。'},
                        'direction': {'type': 'string', 'enum': list(RAIL_DIRECTIONS),
                                      'description': RAIL_DIRECTION_DESCRIPTION},
                        'departure_from': {**LOCAL_TIME, 'description': '最早出发时刻。已知下限时填写，省略按当日 00:00。'},
                        'departure_until': {**LOCAL_TIME, 'description': '最晚出发时刻。已知上限时填写，省略按当日 23:59。'},
                        'train': {**STRING, 'description': '已选车次时传入完整车次号，例如 G123。'},
                        'seat': {'type': 'string', 'enum': ['二等座', '一等座', '商务座'],
                                 'description': '已选席别时传入，用于匹配同席别报价。'}},
                       ['date', 'origin_station', 'destination_station', 'travelers', 'direction']),
    'query_flights': spec('经用户选择或委托后，用已确认的 IATA 三字码查询中国大陆机票参考价。'
                          '两端独立确定范围。用户只给城市时按全市查询，该端填 city 和城市代码。'
                          '用户明确指定机场的一端填 airport，同时填写机场及其所属城市代码。代码无法确认时请用户澄清。'
                          '传返程日期时分别查两段单程。舱位票价、基建费、燃油费和座位数是分列的查询快照。'
                          '经济舱查询缺少飞常准报价或指定起飞时段时，若已启用 FlightPriceCompare 则补查单程直飞。'
                          'platform_reference 只作为平台参考价，原样保留平台和起步价标记。'
                          'options.evidence_id 关联轻量目录，目录逐条保留来源；每项 quote_scope 是实际报价条件，不由原请求 scope 覆盖。'
                          'option_count 是截取前计数，可能大于返回条数。'
                          '默认查询并展示成人参考价。全团价格、可订座位和含税总价需另核实。保存所采用的航班时引用对应证据。',
                          {'origin': {**STRING, 'minLength': 1, 'description': '出发城市或机场的 IATA 三字码。'},
                           'destination': {**STRING, 'minLength': 1, 'description': '到达城市或机场的 IATA 三字码。'},
                           'departure_date': {**STRING, 'format': 'date', 'description': '出发地本地日期 YYYY-MM-DD。'},
                           'return_date': {**STRING, 'format': 'date', 'description': '往返查询时填返程日期，须晚于出发日。'},
                           'time_pref': {**STRING, 'description': '去程起飞时段，例如上午、下午、早班、晚上或10点（前后45分钟）。'},
                           'return_time_pref': {**STRING, 'description': '返程起飞时段，口径与 time_pref 一致。'},
                           'adults': {**INTEGER, 'description': '成人数，使用已确认的实际人数。'},
                           'children': {'type': 'integer', 'minimum': 0, 'description': '记录实际儿童人数，无儿童时填 0。此字段不改变成人参考价口径。'},
                           'cabin': {'type': 'string', 'enum': list(FLIGHT_CABINS), 'default': 'ECONOMY'},
                           'origin_kind': {'type': 'string', 'enum': list(FLIGHT_PLACE_KINDS), 'default': 'city',
                                           'description': '默认 city，覆盖出发城市所有机场。用户明确指定出发机场才填 airport。'},
                           'destination_kind': {'type': 'string', 'enum': list(FLIGHT_PLACE_KINDS), 'default': 'city',
                                                'description': '默认 city，覆盖到达城市所有机场。用户明确指定到达机场才填 airport。'},
                           'origin_city_code': {**STRING, 'description': '指定出发机场时必填，所属城市 IATA 三字码。'},
                           'destination_city_code': {**STRING, 'description': '指定到达机场时必填，所属城市 IATA 三字码。'}},
                          ['origin', 'destination', 'departure_date', 'adults', 'children']),
    'search_hotels': spec('按完整店名查找门店，或省略 name 按城市、品牌、连锁及每房每晚预算寻找候选。'
                          'hotels 返回供应商候选、原地址、hotelId 和列表参考价，unpriced_hotels 的价格待核实。'
                          '用户选定候选后直接按已有 hotelId 查价。'
                          '同名门店尚未确定时，用 ask_user（type=clarification）列出各门店地址，收到选择后再查价。'
                          '卡片 evidence_id 关联逐条来源目录，两个分组及排序保持原样；无上限时 hotels 也可能含未知价。'
                           'reference_nightly_price_fen 是列表每房每晚整数分，不是房型或整住期报价。',
                          {'city': {**STRING, 'description': '要搜索住宿的城市。'},
                           'name': {**STRING, 'description': '具体店名；按城市找候选时省略。'},
                           'brands': {**STRINGS, 'description': '候选品牌，例如全季酒店。严格指定品牌时仍须核对返回品牌。'},
                           'chain_only': {'type': 'boolean', 'description': '用户要求连锁且不限品牌时填 true。'},
                           'max_nightly_price_fen': {**INTEGER, 'description': '每房每晚搜索上限，人民币分。'},
                           **HOTEL_STAY_FIELDS}, ['city', 'check_in', 'check_out', 'adults']),
    'query_hotel_quote': spec('用户选定或授权采用门店后，按供应商 hotelId 查询指定日期下一间标间的参考价。'
                              'lodging_quotes 为展平房型报价，evidence_id 关联目录；costs.evidence_ids 仅关联原最低报价。'
                              '按返回房型识别标间或双床房；采用其他房型时，用所选报价金额和证据重新形成预算。'
                              'average_nightly_price 是元/房/晚字符串，estimated_total_fen 是单房整住期整数分。'
                              '报价总额是一间房按均夜价和住宿晚数推算的人民币分估算。回看已保存的原报价使用 read_evidence。',
                              {'hotel_id': {'type': ['string', 'integer'],
                                            'description': '使用 search_hotels 中所选门店的 hotelId，保留原类型。'},
                               **HOTEL_STAY_FIELDS,
                               'adults': {**HOTEL_STAY_FIELDS['adults'], 'maximum': 2},
                               'rooms': {'type': 'integer', 'enum': [1], 'default': 1,
                                         'description': '省略时为 1，仅支持一间房。保留用户的多间房需求并说明查价限制。'},
                               'candidate_id': {**STRING, 'description': '关联已有行程候选时填候选 ID。'},
                               'hotel_name': {**STRING, 'description': '可填已确认的门店名称，用于展示。'}},
                              ['hotel_id', 'check_in', 'check_out', 'adults']),
}


def build_toolkit(host, specs=None, *, loop_detector=None, tool_model_calls=None):
    """Register explicitly read-only capabilities, with no phase permission gate.

    Later rounds add application tools through the same registry. Waiting metadata
    is a runtime pause signal; it is not a tool-result business validator.
    """
    from agentscope.message import TextBlock, ToolResultState
    from agentscope.permission import PermissionBehavior, PermissionDecision
    from agentscope.tool import FunctionTool, ToolChunk, Toolkit
    from .telemetry import logger, observation, tool_observation_context
    import json

    tools = []
    for name, definition in (DATA_TOOL_SPECS if specs is None else specs).items():
        if name == 'read_note_image' and not getattr(host, 'can_read_note_images', False):
            continue

        def bind(tool_name, schema):
            defaults = {key: prop['default'] for key, prop in schema.get('properties', {}).items()
                        if 'default' in prop}

            async def call(**arguments):
                metric = observation('tool', tool_name)
                if tool_model_calls is not None and metric.tool_id in tool_model_calls:
                    metric.fields['model_call'] = tool_model_calls[metric.tool_id]
                project_io = metric.trace.project_tool_io if metric.trace is not None else None
                token = tool_observation_context.set(metric)
                try:
                    result = await host.invoke(tool_name, arguments)
                except asyncio.CancelledError:
                    metric.finish(status='cancelled')
                    raise
                except Exception:
                    metric.finish(status='failed')
                    raise
                else:
                    if project_io is not None:
                        try:
                            metric.tool_io = project_io(metric.trace.run_id, tool_name, schema, arguments, result)
                        except (ValueError, TypeError, AttributeError):
                            logger.warning('scope=trace_export status=projection_failed')
                    if (loop_detector is not None and tool_name in DATA_TOOL_SPECS
                            and metric.fields.get('reuse') == 'fresh'):
                        if loop_detector.observe(tool_name, {**defaults, **arguments}, result):
                            metric.fields['loop_detected'] = True
                    metric.finish(status=metric.fields.get('status', 'completed'),
                                  result_status=result.get('status'))
                finally:
                    tool_observation_context.reset(token)
                waiting = result.get('waiting')
                metadata = {'waiting': waiting} if waiting is not None else {}
                state = ToolResultState.ERROR if result.get('status') == 'invalid_arguments' else ToolResultState.SUCCESS
                model_result = project_structured_result(project_application_receipt(tool_name, project_interaction_receipt(tool_name, result)),
                                                         tool_name=tool_name, now=host.context_clock())
                return ToolChunk(content=[TextBlock(text=json.dumps(model_result, ensure_ascii=False, allow_nan=False))],
                                 state=state, metadata=metadata)
            return call

        tools.append(FunctionTool(
            bind(name, definition['schema']), name=name, description=definition['description'], input_schema=definition['schema'],
            is_read_only=definition.get('read_only', True),
            is_concurrency_safe=definition.get('concurrent', True),
            permission=PermissionDecision(behavior=PermissionBehavior.ALLOW, message='Registered travel tool'),
        ))
    return Toolkit(tools=tools)


def mark_tool_observation(**fields):
    from .telemetry import tool_observation_context

    metric = tool_observation_context.get()
    if metric is not None:
        metric.fields.update(fields)


class DataToolHost:
    """Per-run source host; business state is changed by later application tools."""

    def __init__(self, store, session_id, run_id, *, notes=None, insights=None, timeout=25,
                 read_note_timeout=None, session_scope=None):
        if session_scope is not None and session_scope.session_id != session_id:
            raise ValueError("Tool scope must match the running session")
        self.store, self.session_id, self.run_id = store, session_id, run_id
        self.session_scope = session_scope
        self.notes = notes if notes is not None else NoteSearch(store)
        self.can_read_note_images = getattr(self.notes, 'image_reader', None) is not None
        self.insights = insights if insights is not None else InsightSources()
        self.timeout = timeout
        self.read_note_timeout = timeout if read_note_timeout is None else read_note_timeout
        self.context_clock = store.context_time

    async def _search_notes(self, arguments):
        return await self.notes.search_notes(self.session_id, **arguments, timeout=self.timeout)

    async def _read_note(self, arguments):
        return await self.notes.read_note(self.session_id, **arguments)

    async def _read_note_image(self, arguments):
        return await self.notes.read_note_image(self.session_id, **arguments)

    async def invoke(self, name, arguments):
        if name not in DATA_TOOL_SPECS:
            raise ValueError('Unknown data tool')
        record = self.store.begin_tool(self.session_id, self.run_id, name, arguments,
                                       tool_call_id=tool_call_id_context.get())
        if record['status'] != 'running':
            saved = self.store.read_agent_tool_result(self.session_id, record['result_reference'])
            if saved is not None:
                mark_tool_observation(reuse='saved')
                return self._data_result(name, saved, record)
            mark_tool_observation(reuse='expired')
            return {'status': 'unavailable', 'data': {}, 'evidence_ids': [],
                    'missing': [{'category': name, 'status': 'expired'}],
                    'queried_at': datetime.now(timezone.utc).isoformat(), 'scope': deepcopy(arguments)}
        mark_tool_observation(reuse='fresh')
        error_type = None
        try:
            if name == 'search_notes':
                raw = await self._search_notes(arguments)
            else:
                timeout = self.read_note_timeout if name == 'read_note' else self.timeout
                async with asyncio.timeout(timeout):
                    if name == 'query_rail' and arguments.get('direction') not in RAIL_DIRECTIONS:
                        error_type = 'InvalidToolArguments'
                        mark_tool_observation(status='failed')
                        raw = {'status': 'invalid_arguments', 'missing': [
                            {'field': 'direction', 'status': 'invalid_arguments',
                             'detail': '请补传有效的 direction。' + RAIL_DIRECTION_DESCRIPTION},
                        ]}
                    elif name == 'read_note':
                        raw = await self._read_note(arguments)
                    elif name == 'read_note_image':
                        raw = await self._read_note_image(arguments)
                    else:
                        raw = await getattr(self.insights, name)(**arguments)
        except asyncio.CancelledError:
            try:
                self.store.finish_tool(self.session_id, self.run_id, record['tool_call_id'], status='cancelled',
                                       error_type='CancelledError')
            except StaleState:
                pass
            raise
        except Exception as error:
            # Never put raw supplier/model exceptions in SDK tool results or logs.
            error_type = type(error).__name__
            mark_tool_observation(status='failed')
            if isinstance(error, TimeoutError):
                mark_tool_observation(deadline='tool')
            status = getattr(error, 'status', 'timeout' if isinstance(error, TimeoutError) else 'unavailable')
            raw = {'status': status, 'missing': [{'category': name, 'status': status}]}
        data = deepcopy(raw)
        status = data.pop('status', 'unknown')
        missing = data.pop('missing', [])
        if status not in {'verified', 'historical', 'available'} and not missing:
            missing = [{'category': name, 'status': status}]
        ids = []
        for ref in data.get('evidence', []):
            ref['id'] = uuid4().hex
            ids.append(ref['id'])
        result = {
            'status': status, 'data': data, 'evidence_ids': ids, 'missing': missing,
            'queried_at': datetime.now(timezone.utc).isoformat(), 'scope': deepcopy(arguments),
        }
        done = self.store.finish_tool(self.session_id, self.run_id, record['tool_call_id'], result=result,
                                      status='failed' if error_type else 'completed', error_type=error_type)
        return self._data_result(name, result, done)

    def _data_result(self, name, result, record):
        reference = record['result_reference']
        if name in STRUCTURED_TOOLS:
            return project_structured_result(result, name, reference, record['expires_at'], now=self.context_clock())
        if name == 'read_note_image':
            return project_image_result(result, reference, record['expires_at'])
        if name == 'search_notes':
            return project_search_result(result, reference, record['expires_at'])
        if name == 'read_note' and result['data'].get('note'):
            return project_note_result(result, reference, record['expires_at'])
        return {**result, 'result_reference': reference}


APPLICATION_TOOL_SPECS = {
    'calculate_budget': spec('按需试算候选行程的预算。传入费用明细，以人民币分计。工具读取本会话已确认的人数和预算口径，'
                             '返回预算内小计区间、完整总额、可选费用、预算外费用及预算状态。不保存行程。',
                             {'items': BUDGET_ITEMS}, ['items']),
    'read_evidence': spec('回读本会话先前的工具结果或行程来源快照。'
                          '包装状态在顶层。available 表示可读取已有资料，snapshot 表示历史行程快照，unavailable 表示当前不可读取。'
                          '笔记默认返回首段，沿用 read_note 的轻量目录和评论采样语义，正文每段最多 1500 字符。'
                          'pages.body.outline 仅列原文明确章节，可将其 offset 用作正文读取起点。'
                          'data.result.data.pages 中，offset 是本段从 0 起算的起点，'
                          'total 是对应正文或评论分区的总长度，next_offset 是下一段起点，为 null 表示已到末尾。'
                          '正文按字符计，父评论和每条子回复各占一个评论条目。续页附带的父评论不再消耗条目。'
                          '需要继续时将 next_offset 作为下一次的 offset。'
                          '整份地点、天气、路线、航班、酒店搜索和房型报价使用原轻量投影；这些结果不支持 section/offset。'
                          '整份图片识别结果沿用轻量目录，不支持 section/offset；按单证据 ID 回读仍返回一份完整来源。'
                          '核对原报价使用该工具。需要当前报价或查询条件已变化时，调用相应供应商工具。',
                          {'reference': {**STRING, 'description': '使用历史工具结果或恢复上下文中的原 result_reference，'
                                                                 '或用证据 id 回读单条来源。'},
                           'section': {'type': 'string', 'enum': ['body', 'comments'],
                                       'description': '仅小红书笔记结果支持分段。'},
                           'offset': {'type': 'integer', 'minimum': 0,
                                      'description': '配合 section 使用，默认 0。正文按字符偏移，评论按条目偏移。'}},
                          ['reference']),
    'read_itinerary_version': spec('回读本会话已保存的行程。读取本轮基准时，将 base_itinerary.version 传给 version。'
                                   '按需读取整份行程或指定部分。上下文中已有同一版本所需的正文时直接复用。'
                                   '不知道有哪些版本时，可不传参数读取版本索引。来源目录通过证据ID关联，内容仍为历史快照。',
                                   {'version': {**INTEGER, 'description': '版本索引中的 number。省略则列出本会话版本。'},
                                    'section': {'type': 'string', 'enum': ['overview', 'transport', 'lodging',
                                                                          'days', 'budget', 'weather', 'missing'],
                                                'description': '与 version 一起传入，只回读指定部分。需要该版完整行程时省略。'}},
                                   []),
    'submit_itinerary': spec('生成或修订行程时，保存一个完整版本，返回版本号、父版本和实际保存的预算结论。'
                             '查看保存后的行程正文时，用版本号调用 read_itinerary_version。'
                             '预算汇总由后端根据最终 budget.items 复算。只需填写费用明细和估算说明。'
                             '概览或预算字段有误时，按返回提示核对行程后重试。修订时保留未改动字段和锁定安排。'
                             '仅查看或比较历史时直接回复。',
                             {'result': {**object_schema({
                                 **ITINERARY_FIELDS, 'alternatives': array_schema(object_schema(ITINERARY_FIELDS)),
                             }), 'description': '完整主行程。备选可提交完整行程或名称和说明。'},
                              'parent': {'type': ['integer', 'null'], 'minimum': 1,
                                         'description': '以指定历史行程修订时填其版本号。首版省略。'
                                                        '省略时使用 base_itinerary.version，或会话最新版本。'}}, ['result']),
    'update_trip_request': spec('首轮、澄清回复或需求变更时，保存用户本轮明确提供的条件。'
                                '账号长期偏好只作为规划默认值，不作为本轮条件写入 patch。'
                                '回执返回实际合并后的完整 request 和待澄清的 issues，不回显 patch。'
                                'issues 含 travelers 等继续所需字段时，下一步必须调用 ask_user 创建澄清等待点。',
                                {'patch': {**object_schema({
                                    'origin': STRING, 'destination': STRING,
                                    'origin_ambiguous': {'type': 'boolean'},
                                    'destination_ambiguous': {'type': 'boolean'},
                                    'start_date': {'type': 'string', 'description': '出发日期 YYYY-MM-DD'},
                                    'end_date': {'type': 'string', 'description': '返程日期 YYYY-MM-DD'},
                                    'travelers': {**INTEGER, 'description': '用户明确给出的出行总人数。'},
                                    'rail_origin_station': STRING, 'rail_destination_station': STRING,
                                    'budget_fen': {'type': 'integer', 'minimum': 0,
                                                   'description': '按原全团或人均口径换算为人民币分，2000 元填 200000。'},
                                    'budget_kind': {'type': 'string', 'enum': ['target', 'hard'],
                                                    'description': '目标预算填 target，明确不可超的上限填 hard'},
                                    'budget_scope': {'type': 'string', 'enum': ['group', 'per_person', 'unclear'],
                                                     'description': '全团填 group，人均填 per_person，口径待确认填 unclear。'},
                                    'budget_currency': {'type': 'string', 'enum': ['CNY', 'other', 'unclear']},
                                    'preferences': STRINGS,
                                }), 'description': '只填新增或修改的已知字段。省略未改或未知值，保留已存条件。'}}, ['patch']),
    'ask_user': spec('需要补充必要条件、确认同名门店或决定怎样调整安排时，必须用本工具提问并创建等待点。'
                     '优先询问继续所需的条件，例如出行人数。候选清单用 present_candidates。'
                     '回执保留实际发布的问题和选项一份，等待控制对象由系统完整保存；发布后结束本轮。',
                     {'question': {**STRING, 'pattern': r'\S', 'description': '写清需要用户补充或决定的具体事项。'},
                      'options': {**STRINGS, 'description': '有明确选项时列出，开放问题可省略。'
                                                             '确认同名门店时，每个选项保留搜索返回的完整地址。'},
                      'type': {'type': 'string', 'enum': ['clarification', 'adjustment'], 'default': 'clarification',
                               'description': '补齐条件或确认门店用 clarification，待决定怎样调整安排用 adjustment。'}}, ['question']),
    'present_candidates': spec('有可供用户选择的景点、餐厅或住宿时，发布待选清单。'
                               '每张景点卡对应一个可独立选择和游览的地点。读到串联多个独立地点的一日游或多日路线时，'
                               '将笔记中有来源的独立地点分别提炼为候选，路线顺序和搭配可写入说明。'
                               '通常随同一景区一起游览的内部子点写在该景区的说明里。'
                               '用户明确要比较或选择整条线路时，单独说明线路组合并请用户确认。'
                               '笔记来源失败后，候选需有可追溯来源；用户选择先看未核实建议时，才可发布无来源候选。'
                               '成功回执给出最终候选ID/版本、数量/类别摘要及已有证据ID，完整卡片已由系统保存展示。'
                               'waiting.type=adjustment 表示实际发布了来源问题，不能视为候选已发布。'
                               '保存候选版本和等待点并结束本轮。用户已明确委托选择时直接继续规划。',
                               {'candidates': {'type': 'array', 'minItems': 1, 'items': {
                                   'type': 'object', 'properties': {
                                       'id': {**STRING, 'description': '可省略，由工具生成候选 ID。'},
                                       'name': STRING,
                                       'category': {'type': 'string', 'enum': ['attraction', 'restaurant', 'hotel']},
                                       'reason': STRING, 'summary': STRING, 'tags': STRINGS,
                                       'evidence': {'type': 'array', 'items': object_schema({
                                           'id': {**STRING, 'description': '来源目录的 id；将卡片 evidence_id 的值填在此 id 字段。'},
                                           'source': STRING, 'reference': STRING, 'entity_ref': STRING,
                                       }), 'description': '引用本会话已读取且支持该地点的来源，例如 [{"id": "实际来源ID"}]；兼容 source+reference/entity_ref。不要使用 evidence_id。'},
                                   }, 'required': ['name', 'category', 'evidence'],
                               }}}, ['candidates']),
}
for _definition in APPLICATION_TOOL_SPECS.values():
    _definition.update(read_only=False, concurrent=False)
for _name in ('read_itinerary_version', 'calculate_budget'):
    APPLICATION_TOOL_SPECS[_name]['read_only'] = True
TRAVEL_TOOL_SPECS = {**DATA_TOOL_SPECS, **APPLICATION_TOOL_SPECS}
PREFERENCE_CATEGORY = {'type': 'string', 'enum': list(PREFERENCE_CATEGORIES)}
PREFERENCE_STATEMENT = {**STRING, 'minLength': 1, 'maxLength': PREFERENCE_MAX_LENGTH}
PREFERENCE_REVISION = {
    **INTEGER, 'minimum': 0, 'description': '取当前 preference_revisions 对应类别的修订号，未出现的类别用 0。',
}
PREFERENCE_TRIP_CONTINUATION = {
    'type': 'boolean',
    'description': '本轮还明确要求旅行规划、修订或比较时填 true。纯长期偏好请求省略。',
}
PREFERENCE_TOOL_SPECS = {
    'remember_preference': spec('用户明确要求长期记住偏好时，提议保存到空类别，等待本人确认。'
                                '保留适用范围和语气。已有偏好需要明确替换时用 update_preference。',
                                {'category': PREFERENCE_CATEGORY, 'statement': PREFERENCE_STATEMENT,
                                 'expected_revision': PREFERENCE_REVISION, 'resume_trip': PREFERENCE_TRIP_CONTINUATION},
                                ['category', 'statement', 'expected_revision']),
    'update_preference': spec('用户明确要求变更一条长期偏好时，提议修改并等待本人确认。'
                              'previous_statement 必须是当前 saved_preferences 中对应类别的原文。',
                              {'category': PREFERENCE_CATEGORY, 'previous_statement': PREFERENCE_STATEMENT,
                               'statement': PREFERENCE_STATEMENT, 'expected_revision': PREFERENCE_REVISION,
                               'resume_trip': PREFERENCE_TRIP_CONTINUATION},
                              ['category', 'previous_statement', 'statement', 'expected_revision']),
    'forget_preference': spec('用户明确要求撤回一条长期偏好时，提议删除并等待本人确认。'
                              'statement 必须是当前 saved_preferences 中对应类别的原文。',
                              {'category': PREFERENCE_CATEGORY, 'statement': PREFERENCE_STATEMENT,
                               'expected_revision': PREFERENCE_REVISION, 'resume_trip': PREFERENCE_TRIP_CONTINUATION},
                              ['category', 'statement', 'expected_revision']),
}
for _definition in PREFERENCE_TOOL_SPECS.values():
    _definition.update(read_only=False, concurrent=False)


class ApplicationToolHost(DataToolHost):
    """Application operations persist together with their tool result."""

    tool_specs = TRAVEL_TOOL_SPECS

    def context_state(self):
        return self.store.load(self.session_id)

    def context_preferences(self):
        return self.store.saved_preferences_for_session(self.session_id, self.session_scope)

    def context_preference_snapshot(self):
        return self.store.preference_snapshot_for_session(self.session_id, self.session_scope)

    def context_dependencies(self):
        return self.store.load(self.session_id), self.store.tool_records(self.session_id, self.run_id)

    @staticmethod
    def _result(status, data, arguments):
        return {'status': status, 'data': data, 'evidence_ids': [], 'missing': [],
                'scope': deepcopy(arguments), 'queried_at': datetime.now(timezone.utc).isoformat()}

    def _submission_error(self, record, error):
        mark_tool_observation(status='failed')
        result = self._result('invalid_arguments', {'field': error.field, 'expected': error.expected,
                                                     'detail': str(error)}, {})
        self.store.finish_tool(self.session_id, self.run_id, record['tool_call_id'], result=result,
                               status='failed', error_type=type(error).__name__)
        return result

    def __init__(self, *args, today=None, run_deadline=None, on_progress=None, allow_preference_changes=True, **kwargs):
        super().__init__(*args, **kwargs)
        if self.session_scope is not None and allow_preference_changes:
            self.tool_specs = {**TRAVEL_TOOL_SPECS, **PREFERENCE_TOOL_SPECS}
        from zoneinfo import ZoneInfo
        self.today = today or datetime.now(ZoneInfo('Asia/Shanghai')).date()
        self.waiting = None
        self.run_deadline = run_deadline
        self.on_progress = on_progress
        self.note_search_progress = None
        self.note_search_lock = asyncio.Lock()
        self.note_retry_used = False
        self.note_search_blocked = False
        self.notes_available = False
        self.note_details_available = False
        self.first_note_batch = None
        self.first_note_slots = None
        self.note_details_blocked = False
        self.empty_note_searches = 0
        self.note_source_issue = None
        self.note_source_choice = None

    def resume_note_discovery(self, waiting, message):
        issue = (waiting.get('payload') or {}).get('note_source_issue')
        if not issue or message == NOTE_SOURCE_OPTIONS[0]:
            return
        self.note_source_issue = issue
        if message in NOTE_SOURCE_OPTIONS[1:]:
            self.note_source_choice = message
            self.note_search_blocked = True

    async def _search_notes(self, arguments):
        with measured_queue('xiaohongshu', 'note_search') as acquired:
            await self.note_search_lock.acquire()
            acquired()
        try:
            if self.note_search_blocked:
                mark_tool_observation(blocked=True)
                raise ProviderError(self.note_source_issue)
            try:
                try:
                    return await super()._search_notes(arguments)
                except (TimeoutError, ProviderError) as error:
                    remaining = self.timeout if self.run_deadline is None else self.run_deadline - perf_counter()
                    if (getattr(error, 'status', 'timeout') != 'timeout' or self.note_retry_used or remaining <= 0):
                        raise
                    self.note_retry_used = True
                    self.note_search_progress = 'retrying'
                    mark_tool_observation(retry_count=1, retry_reason='timeout')
                    if self.on_progress is not None:
                        self.on_progress('tool_retrying', tool='search_notes', status='timeout')
                    return await self.notes.search_notes(self.session_id, **arguments, timeout=min(self.timeout, remaining))
            except TimeoutError:
                self.note_source_issue = 'timeout'
                self.note_search_blocked = True
                raise
            except ProviderError as error:
                self.note_source_issue = error.status
                self.note_search_blocked = True
                raise
            finally:
                self.note_search_progress = None
        finally:
            self.note_search_lock.release()

    async def _read_note(self, arguments):
        if self.note_source_choice is not None:
            raise ProviderError(self.note_source_issue)
        if self.note_details_blocked or (self.note_search_blocked and self.note_source_issue == 'unauthorized'
                                         and not self.notes_available):
            raise ProviderError('unauthorized')
        metric = tool_observation_context.get()
        model_call = metric.fields.get('model_call') if metric is not None else None
        if self.notes_available and model_call is not None and self.first_note_batch is None:
            self.first_note_batch = model_call
            if not self.context_state().get('candidate_version'):
                self.first_note_slots = 2
        if model_call is not None and model_call == self.first_note_batch and self.first_note_slots is not None:
            if self.first_note_slots == 0:
                mark_tool_observation(blocked=True)
                return {'status': 'partial', 'missing': [{
                    'category': 'note', 'status': 'deferred',
                    'detail': '首批已安排两篇，读完结果后如仍有信息缺口，再调用 read_note。',
                }]}
            self.first_note_slots -= 1
        return await super()._read_note(arguments)

    async def _read_note_image(self, arguments):
        if self.note_source_choice is not None:
            raise ProviderError(self.note_source_issue)
        return await super()._read_note_image(arguments)

    def _note_source_waiting(self):
        if self.waiting and self.waiting.get('payload', {}).get('note_source_issue'):
            return self.waiting
        question = NOTE_SOURCE_QUESTIONS.get(self.note_source_issue, '小红书笔记暂不可用。请选择如何继续。')
        self.waiting = {'waiting_id': uuid4().hex, 'type': 'adjustment', 'payload': {
            'question': question, 'options': list(NOTE_SOURCE_OPTIONS), 'note_source_issue': self.note_source_issue,
        }}
        return self.waiting

    def _unsourced_candidates(self, candidates):
        sources = self.source_snapshots()
        ids = {source['id'] for source in sources if isinstance(source.get('id'), str) and source['id']}
        references = {(source['source'], source['reference']) for source in sources
                      if isinstance(source.get('source'), str) and source['source']
                      and isinstance(source.get('reference'), str) and source['reference']}
        return [candidate for candidate in candidates if not any(
            (isinstance(ref.get('id'), str) and ref['id'] in ids)
            or ((ref.get('source') or ('xiaohongshu' if ref.get('entity_ref') else None),
                 note_source_reference(ref)) in references)
            for ref in candidate.get('evidence', []) if isinstance(ref, dict))]

    def _validate_candidate_references(self, candidates):
        from .suggestion import ItinerarySubmissionError
        sources = list(self.source_snapshots())
        # Full note bodies remain local; compact context locators cannot establish entity support.
        for record in self.store.tool_records(self.session_id):
            if record['name'] == 'read_note' and record.get('result_reference'):
                saved = self.store.read_agent_tool_result(self.session_id, record['result_reference'])
                if saved:
                    sources.extend(saved.get('data', {}).get('evidence', []))
        ids = {ref['id']: ref for ref in sources if ref.get('id')}
        for index, candidate in enumerate(candidates):
            for offset, ref in enumerate(candidate.get('evidence', [])):
                path = f'candidates[{index}].evidence[{offset}]'
                if 'evidence_id' in ref:
                    raise ItinerarySubmissionError(path + '.evidence_id', {'id': '实际来源ID'},
                        '来源引用字段应为 id，不是 evidence_id。请用 {"id": "实际来源ID"} 修正后重试。')
                source = ids.get(ref.get('id'))
                if source is None:
                    source = next((item for item in reversed(sources)
                        if item.get('source') == ref.get('source', 'xiaohongshu' if ref.get('entity_ref') else None)
                        and note_source_reference(item) == note_source_reference(ref)
                        and note_source_reference(ref)), None)
                if source is None:
                    raise ItinerarySubmissionError(path, {'id': '本会话已读取来源的ID'},
                        '来源不存在或未在本会话读取，请读取支持该地点的资料后重试。')
                if ref.get('id') and ref.get('id') not in ids and source.get('id'):
                    ref.clear()
                    ref.update(compact_note_evidence(source))
                data = source.get('data', {})
                text = data.get('text') if isinstance(data, dict) else None
                entity = data.get('name') if isinstance(data, dict) else None
                name = candidate.get('name', '').strip()
                base = name.split('（')[0].split('(')[0]
                city = self.store.load(self.session_id).get('request', {}).get('destination', '').removesuffix('市')
                if city and base.startswith(city):
                    base = base[len(city):].removeprefix('市') or base
                other_named = text and any(other.get('name') != name and other.get('name') in text
                                           for other in candidates if other.get('name'))
                if ((other_named and base not in text and base not in data.get('title', ''))
                        or (entity and base != entity and base not in entity)):
                    raise ItinerarySubmissionError(path, '支持当前候选地点的来源',
                        '已引用来源不支持此候选名称，请核对实体及来源后重试。')

    async def invoke(self, name, arguments):
        if self.waiting and self.waiting['type'] == 'preference_change':
            return self._result('invalid_arguments', {'reason': 'preference_confirmation_pending'}, {})
        progress = self.on_progress if name in self.tool_specs else None
        if progress is not None:
            progress('tool_started', tool=name)
        result = await self._invoke(name, arguments)
        if progress is not None:
            status = result.get('status')
            if status in {'timeout', 'unavailable', 'unauthorized', 'rate_limited', 'partial', 'invalid_arguments', 'no_results'}:
                progress('tool_issue', tool=name, status=status)
            elif name == 'submit_itinerary' and status == 'submitted':
                progress('itinerary_saved', version=result['data']['number'])
            else:
                progress('tool_finished', tool=name)
        return result

    async def _invoke(self, name, arguments):
        if name in PREFERENCE_TOOL_SPECS:
            return self._propose_preference(name, arguments)
        if name not in APPLICATION_TOOL_SPECS:
            result = await super().invoke(name, arguments)
            if name == 'search_notes':
                status = result['status']
                self.notes_available = self.notes_available or bool(result['data'].get('notes'))
                if status == 'no_results' and not self.note_search_blocked:
                    self.empty_note_searches += 1
                    self.note_source_issue = status
                    self.note_search_blocked = self.empty_note_searches >= 2
                elif status == 'partial':
                    issues = {item.get('status') for item in result.get('missing', [])}
                    self.note_source_issue = 'unauthorized' if 'unauthorized' in issues else status
                    self.note_search_blocked = self.note_source_issue == 'unauthorized' or not self.notes_available
                elif status in {'timeout', 'unauthorized', 'unavailable', 'rate_limited'}:
                    self.note_source_issue = status
                    self.note_search_blocked = True
                elif self.notes_available and not self.note_search_blocked:
                    self.note_source_issue = None
                if self.note_search_blocked and not self.notes_available and self.note_source_choice is None:
                    result = {**result, 'waiting': self._note_source_waiting()}
            elif name == 'read_note':
                self.note_details_available = self.note_details_available or bool(result['data'].get('note'))
                if result['status'] in {'unauthorized', 'timeout', 'unavailable'}:
                    self.note_source_issue = result['status']
                    if result['status'] == 'unauthorized':
                        self.note_search_blocked = True
                        self.note_details_blocked = True
                        if not self.note_details_available and self.note_source_choice is None:
                            result = {**result, 'waiting': self._note_source_waiting()}
            return result
        record = self.store.begin_tool(self.session_id, self.run_id, name, arguments,
                                       tool_call_id=tool_call_id_context.get())
        if record['status'] != 'running':
            saved = self.store.read_agent_tool_result(self.session_id, record['result_reference'])
            if saved is None:
                mark_tool_observation(reuse='expired')
                if name == 'read_evidence':
                    return self._result('unavailable', {'status': 'unavailable', 'reference': arguments['reference']},
                                        arguments)
                raise StaleState('Application tool result expired')
            mark_tool_observation(reuse='saved')
            self.waiting = saved.get('waiting') or self.waiting
            if name == 'read_evidence':
                index = {row['result_reference']: row for row in self.store.tool_records(self.session_id)
                         if row.get('result_reference')}
                target, seen = arguments.get('reference'), set()
                source_name = None
                while target in index and target not in seen:
                    seen.add(target)
                    source_name = index[target]['name']
                    if source_name != 'read_evidence':
                        break
                    target = index[target].get('arguments', {}).get('reference')
                if source_name in STRUCTURED_TOOLS or structured_source_kind(saved.get('data', {}).get('evidence')):
                    canonical = self.read_evidence(**arguments)
                    return {**saved, 'status': canonical['status'], 'data': canonical}
            return compact_submit_receipt(saved) if name == 'submit_itinerary' else project_structured_result(project_image_result(project_legacy_note_results(project_search_result(saved))), now=self.context_clock())
        mark_tool_observation(reuse='fresh')
        state = self.store.load(self.session_id)
        if name == 'calculate_budget':
            from .suggestion import ItinerarySubmissionError, calculate_budget

            try:
                budget = calculate_budget(arguments['items'], state.get('request', {}))
            except ItinerarySubmissionError as error:
                return self._submission_error(record, error)
            result = self._result('calculated', {key: value for key, value in budget.items() if key != 'items'}, {})
            self.store.finish_tool(self.session_id, self.run_id, record['tool_call_id'], result=result)
            return result
        waiting = None
        itinerary = None
        parent = None
        if name in {'present_candidates', 'submit_itinerary', 'ask_user'} and (
            self.waiting and self.waiting.get('payload', {}).get('note_source_issue')
        ):
            waiting = self.waiting
            data = waiting['payload']
            patch = {'phase': 'clarification', 'question': data}
        elif name == 'read_evidence':
            mark_tool_observation(reuse='reference')
            patch = {}
            data = self.read_evidence(**arguments)
        elif name == 'read_itinerary_version':
            mark_tool_observation(reuse='reference')
            patch = {}
            number = arguments.get('version')
            versions = state.get('versions', [])
            version = next((item for item in versions if item['number'] == number), None)
            section = arguments.get('section')
            data = {'status': 'unavailable', 'number': number}
            if number is None:
                data = ({'status': 'snapshot', 'versions': itinerary_version_index(versions)} if section is None
                        else {'status': 'invalid_arguments', 'missing': ['version']})
            elif version is not None:
                saved = version['result']
                data = {'status': 'snapshot', 'number': number, 'parent': version.get('parent')}
                if section is None:
                    data['result'] = saved
                elif section in saved:
                    data.update(section=section, result=saved[section])
                else:
                    data.update(section=section, status='unavailable')
        elif name == 'submit_itinerary':
            from .suggestion import ItinerarySubmissionError, adapt_agent_itinerary
            versions = state.get('versions', [])
            parent = arguments.get('parent', state.get('revision_context', {}).get('parent'))
            if parent is None and versions:
                parent = versions[-1]['number']
            try:
                itinerary = adapt_agent_itinerary(arguments['result'], state.get('request', {}),
                                                    state.get('selected', []), self.source_snapshots(),
                                                    trusted_sources=self._trusted_submission_sources())
            except ItinerarySubmissionError as error:
                return self._submission_error(record, error)
            patch = {'phase': 'plan'}
            data = {'number': max((v['number'] for v in versions), default=0) + 1, 'parent': parent}
            if itinerary['budget']:
                data['budget'] = {key: value for key, value in itinerary['budget'].items()
                                  if key not in {'items', 'assumptions'}}
        elif name == 'update_trip_request':
            from .intake import merge_request
            request, issues = merge_request(state.get('request', {}), arguments['patch'], self.today)
            patch = {'request': request, 'issues': issues}
            data = {'request': request, 'issues': issues}
        elif name == 'present_candidates':
            from .contracts import candidate_for_display
            from .suggestion import ItinerarySubmissionError
            try:
                self._validate_candidate_references(arguments['candidates'])
            except ItinerarySubmissionError as error:
                return self._submission_error(record, error)
            candidates = [candidate_for_display(item) for item in deepcopy(arguments['candidates'])]
            unsourced = self._unsourced_candidates(candidates) if self.note_source_issue else []
            if ((self.note_source_issue and not self.notes_available and self.note_source_choice is None)
                    or (unsourced and self.note_source_choice != NOTE_SOURCE_OPTIONS[2])):
                waiting = self._note_source_waiting()
                data = waiting['payload']
                patch = {'phase': 'clarification', 'question': data}
            else:
                for item in unsourced:
                    item.update(source_unverified=True, evidence=[])
                for item in candidates:
                    item.setdefault('id', uuid4().hex)
                version = state.get('candidate_version', 0) + 1
                patch = {'candidates': candidates, 'candidate_version': version, 'selected': [], 'phase': 'selection'}
                data = {'candidates': candidates, 'candidate_version': version}
                waiting = {'waiting_id': uuid4().hex, 'type': 'candidates', 'payload': data}
        else:
            data = {'question': arguments['question'], 'options': arguments.get('options', [])}
            patch = {'phase': 'clarification', 'question': data}
            waiting = {'waiting_id': uuid4().hex, 'type': arguments.get('type', 'clarification'), 'payload': data}
        status = 'updated'
        if waiting:
            status = 'waiting_user'
        elif name in {'read_evidence', 'read_itinerary_version'}:
            status = data['status']
        elif itinerary is not None:
            status = 'submitted'
        scope = {key: value for key, value in arguments.items() if key != 'result'} if status == 'submitted' else arguments
        result = self._result(status, data, scope)
        if waiting is not None:
            result['waiting'] = waiting
        self.store.commit_run(self.session_id, self.run_id, state['revision'], state=patch,
                              waiting=waiting, result=itinerary, parent=parent,
                              tool_completion=(record['tool_call_id'], result),
                              tool_result_expires_at=data.get('expires_at') if name == 'read_evidence' else None)
        if itinerary is not None and 'budget' in data:
            from .telemetry import logger

            submitted = arguments['result'].get('budget', {})
            for field, computed in data['budget'].items():
                prior = submitted.get(field)
                if field.endswith('_fen') and type(prior) is int and prior != computed:
                    logger.info('scope=budget_recalculation run_id=%s tool_call_id=%s field=%s submitted_fen=%s computed_fen=%s',
                                self.run_id, record['tool_call_id'], field, prior, computed)
        self.waiting = waiting or self.waiting
        return result

    def _propose_preference(self, name, arguments):
        if name not in self.tool_specs or self.waiting is not None:
            return self._result('invalid_arguments', {'reason': 'preference_action_unavailable'}, {})
        operation = name.removesuffix('_preference')
        category = arguments.get('category')
        revision = arguments.get('expected_revision')
        try:
            statement = normalize_preference(arguments.get('statement'))
            if category not in PREFERENCE_CATEGORIES or type(revision) is not int or revision < 0:
                raise ValueError
        except ValueError:
            return self._result('invalid_arguments', {'reason': 'invalid_preference'}, {})
        snapshot = self.context_preference_snapshot()
        previous = snapshot['preferences'].get(category)
        current_revision = snapshot['revisions'].get(category, 0)
        if (revision != current_revision
                or (operation == 'remember' and previous is not None)
                or (operation == 'update' and (previous is None or arguments.get('previous_statement') != previous))
                or (operation == 'forget' and arguments['statement'] != previous)):
            return self._result('invalid_arguments', {
                'reason': 'target_changed_or_missing', 'category': category, 'current_value': previous,
                'current_revision': current_revision,
            }, {})
        if operation == 'update' and previous == statement:
            return self._result('ok', {'reason': 'already_current'}, {})
        proposal = {'operation': operation, 'category': category, 'expected_revision': revision,
                    'old_value': previous, 'new_value': None if operation == 'forget' else statement}
        if arguments.get('resume_trip') is True:
            proposal['resume_trip'] = True
        waiting = {'waiting_id': uuid4().hex, 'type': 'preference_change', 'payload': proposal}
        record = self.store.begin_tool(self.session_id, self.run_id, name, arguments,
                                       tool_call_id=tool_call_id_context.get())
        if record['status'] != 'running':
            return self._result('invalid_arguments', {'reason': 'proposal_already_processed'}, {})
        result = self._result('waiting_user', {'operation': operation, 'category': category}, {})
        result['waiting'] = waiting
        state = self.store.load(self.session_id)
        self.store.commit_run(self.session_id, self.run_id, state['revision'], waiting=waiting,
                              tool_completion=(record['tool_call_id'], result))
        self.waiting = waiting
        return result

    async def publish_waiting(self, interaction):
        state = self.store.load(self.session_id)
        self.store.commit_run(self.session_id, self.run_id, state['revision'], waiting=interaction)
        self.waiting = deepcopy(interaction)


    def _trusted_submission_sources(self):
        refs = []
        for version in self.store.load(self.session_id).get('versions', []):
            pending = [version['result']]
            while pending:
                plan = pending.pop()
                refs.extend(ref for ref in plan.get('evidence', [])
                            if structured_source_kind(ref) or is_image_evidence(ref))
                pending.extend(plan.get('alternatives', []))
        # Active tool records take precedence over immutable historical snapshots.
        for record in self.store.tool_records(self.session_id):
            if record['name'] not in STRUCTURED_TOOLS | {'read_note_image'} or not record.get('result_reference'):
                continue
            saved = self.store.read_agent_tool_result(self.session_id, record['result_reference'])
            if saved:
                refs.extend(saved.get('data', {}).get('evidence', []))
        return refs

    def source_snapshots(self):
        refs = []
        auxiliary = self.store.context(self.session_id)
        legacy = self.store.tool_result(self.session_id, auxiliary.get('tool_reference'))
        if legacy:
            refs.extend(legacy.get('evidence', []))
        state = self.store.load(self.session_id)
        for item in state.get('selected', []):
            refs.extend(item.get('evidence', []))
        for record in self.store.tool_records(self.session_id):
            if record['name'] not in DATA_TOOL_SPECS:
                continue
            saved = self.store.read_agent_tool_result(self.session_id, record['result_reference'])
            if saved:
                refs.extend(saved.get('data', {}).get('evidence', []))
        return [compact_note_evidence(ref) for ref in refs]

    def read_evidence(self, reference, section=None, offset=None):
        invalid = {'status': 'invalid_arguments', 'reference': reference}
        if section not in (None, 'body', 'comments') or (
                offset is not None and (section is None or type(offset) is not int or offset < 0)):
            return invalid
        entry = self.store.read_agent_tool_result_with_expiry(self.session_id, reference)
        if entry is not None:
            saved, expires_at = entry
            data = saved.get('data', {})
            record_index = {row['result_reference']: row for row in self.store.tool_records(self.session_id)
                            if row.get('result_reference')}
            original_tool = record_index.get(reference, {}).get('name')
            prior_page = data.get('result')
            prior_reference = (prior_page.get('result_reference') if isinstance(prior_page, dict) else None)
            if isinstance(prior_page, dict) and isinstance(prior_page.get('data', {}).get('result'), dict):
                prior_reference = prior_reference or prior_page.get('scope', {}).get('reference')
            prior_reference = prior_reference or data.get('reference') or saved.get('scope', {}).get('reference')
            if isinstance(prior_page, dict) and (prior_page.get('data', {}).get('note')
                    or prior_page.get('data', {}).get('image')
                    or is_image_evidence(prior_page.get('data', {}).get('evidence'))
                    or structured_result_kind(prior_page)
                    or record_index.get(prior_reference, {}).get('name') in STRUCTURED_TOOLS
                    or structured_source_kind(prior_page.get('data', {}).get('evidence'))
                    or isinstance(prior_page.get('data', {}).get('notes'), list)):
                # Re-reading an alias uses its original record and expiry.
                original = prior_reference
                if original and original != reference:
                    return self.read_evidence(original, section, offset)
            if is_image_evidence(data.get('evidence')) or structured_source_kind(data.get('evidence')):
                original = saved.get('scope', {}).get('reference') or data.get('reference')
                if original and original != reference:
                    return self.read_evidence(original, section, offset)
            if original_tool in STRUCTURED_TOOLS or structured_result_kind(saved):
                if section is not None:
                    return invalid
                return {'status': 'available',
                        'result': project_structured_result(saved, original_tool, reference, expires_at, now=self.context_clock()),
                        'reference': reference, 'expires_at': expires_at}
            if isinstance(data.get('notes'), list):
                if section is not None:
                    return invalid
                return {'status': 'available', 'result': project_search_result(saved, reference, expires_at),
                        'reference': reference, 'expires_at': expires_at}
            if isinstance(data.get('image'), dict):
                if section is not None:
                    return invalid
                return {'status': 'available', 'result': project_image_result(saved, reference, expires_at),
                        'reference': reference, 'expires_at': expires_at}
            if data.get('note'):
                page = project_note_result(saved, reference, expires_at, section=section, offset=offset or 0)
                if section and (offset or 0) > page['data']['pages'][section]['total']:
                    return invalid
                return {'status': 'available', 'result': page, 'reference': reference, 'expires_at': expires_at}
            if section is not None:
                return invalid
        else:
            if section is not None:
                return {'status': 'unavailable', 'reference': reference}
            saved = self.store.tool_result(self.session_id, reference)
        if saved is not None:
            evidence = saved.get('data', {}).get('evidence')
            if isinstance(evidence, dict):
                saved['data']['evidence'] = compact_note_evidence(evidence)
            return {'status': 'available', 'result': project_structured_result(project_image_result(project_legacy_note_results(project_search_result(saved))), now=self.context_clock()), 'reference': reference}
        # Prefer complete local sources over selected model-side indexes with the same ID.
        for record in self.store.tool_records(self.session_id):
            if record['name'] not in STRUCTURED_TOOLS | {'read_note_image'} or not record.get('result_reference'):
                continue
            source_entry = self.store.read_agent_tool_result_with_expiry(self.session_id, record['result_reference'])
            if source_entry is not None:
                for ref in source_entry[0].get('data', {}).get('evidence', []):
                    if ref.get('id') == reference and (is_image_evidence(ref) or structured_source_kind(ref)):
                        return {'status': 'available', 'evidence': ref, 'reference': reference,
                                'expires_at': source_entry[1]}
        versions = self.store.load(self.session_id).get('versions', [])
        for version in reversed(versions):
            for ref in version['result'].get('evidence', []):
                if ref.get('id') == reference and (is_image_evidence(ref) or structured_source_kind(ref)):
                    return {'status': 'snapshot', 'evidence': ref, 'version': version['number'], 'reference': reference}
        for ref in self.source_snapshots():
            if ref.get('id', ref.get('reference')) == reference and not is_image_index(ref) and not is_structured_index(ref):
                return {'status': 'available', 'evidence': ref, 'reference': reference}
        for version in reversed(versions):
            for ref in version['result'].get('evidence', []):
                if ref.get('id', ref.get('reference')) == reference and not is_image_index(ref) and not is_structured_index(ref):
                    return {'status': 'snapshot', 'evidence': compact_note_evidence(ref), 'version': version['number'],
                            'reference': reference}
        return {'status': 'unavailable', 'reference': reference}

    async def submit_itinerary(self, result, parent=None):
        saved = await self.invoke('submit_itinerary', {'result': result, 'parent': parent})
        if saved['status'] == 'invalid_arguments':
            raise ValueError(saved['data']['detail'])
        return saved['data']['number']
