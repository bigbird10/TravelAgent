"""Prepare, run, and compare a blind subjective review of a small synthetic batch."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory, mkdtemp

from pydantic import Field

from .contracts import Contract, DimensionResult, Evidence

LEGACY_PROMPT_VERSION = 'phase7-subjective-calibration-v1'
PROMPT_VERSION = 'phase7-subjective-calibration-v2'
CONSTRAINT_PROMPT_VERSION = 'phase7-subjective-calibration-v3'
CLARIFIED_PROMPT_VERSION = 'phase7-subjective-calibration-v4'
TIMING_PROMPT_VERSION = 'phase7-subjective-calibration-v5'
ACTIVITY_PROMPT_VERSION = 'phase7-subjective-calibration-v6'
REASON_PROMPT_VERSION = 'phase7-subjective-calibration-v2-reasons-v1'
WORKER_PROMPT_VERSIONS = (PROMPT_VERSION, CONSTRAINT_PROMPT_VERSION, CLARIFIED_PROMPT_VERSION,
                          TIMING_PROMPT_VERSION, ACTIVITY_PROMPT_VERSION)
V2_ANCHORS = (
    '明确要求午饭后休息两小时，由休息时长和餐休先后共同判断。只有两小时、顺序未交代时，'
    '可判部分满足；节奏维度只按这项缺失实际造成的影响判断。没有另列午饭时段也可以通过文字证明先吃后休。',
    '普通休息点可写在景点明细。用户未要求定时休息时，未单列停留时长本身不扣分。'
    '有明确的休息时长或时段要求时，核对是否落实，仅提示可以坐歇仍可能遗漏要求。',
    '仅引用直接支撑该维度判断的证据编号，简述理由和关键缺项。',
)
CONSTRAINT_ANCHORS = (
    '评分前，先区分行程任务的范围与用户明确要满足的偏好或限制。对后者分别核对先后、指定时间窗、'
    '最短时长及是否连续。用行程的实际时段或明确文字证明。钟点接近惯常用餐时间不能证明已经用餐，'
    '任一明确条件未得到证明时，该项偏好不能视为完整满足。',
    '指定窗口只计窗口内的那部分。要求连续时，只计一个不被其他活动打断且可用于该目的的时段。'
    '可坐歇提示只能证明有地点。如果用户将休息定为必须，完整日程又显示指定窗口内没有所需的连续时段，'
    '按节奏低锚点中遗漏明确必要休息判定。普通可选休息点仍可写在景点明细，无须单列时长。',
    '在受影响维度的理由中，写出能证明满足的安排，或指出具体哪项条件缺证或未落实。',
)
CLARIFIED_ANCHORS = (
    '先后关系可由时间表或明确的文字说明证明，两者都可独立成立。无相反证据时，文字已说明先后，'
    '就视为这项先后要求已证实，无须再为前一事项单列钟点。仅有时长和常见时间段仍不足以证明先后。',
    '在明确偏好中处理顺序缺证。节奏只按该缺项对实际安排造成的影响评分。',
    '完整日程明确显示，指定窗口内没有一段达到要求的连续休息时长，且用户将该休息定为必须时，'
    '节奏按 1 分锚点评定。短于要求的空档或只有座位提示均不提高该项节奏分。'
    '计算时在理由中列出窗口内实际最长可用于休息的一段。',
)
TIMING_ANCHORS = (
    '三个维度都必须输出 status、score、rationale、evidence_ids、missing 五个字段。'
    '证据不足和不适用也必须显式写 "score": null，不能省略 score。字段没有内容时用契约规定的空值或空列表。',
    '如果附有结构化时间核对，根据所列窗口、区间和分钟数说明理由。'
    '计划空档只说明没有列出其他活动，不能证明已安排坐休、存在座位或要用于移动。'
    '已明确安排的连续坐休采用单条坐休区间落在窗口内的部分。',
    '如果窗口日程不完整，未观测到空档或坐休不能判定它不存在。缺证且无法判分时，保留证据不足。'
    '未提供结构化核对的样本仍按所给证据评分，普通长椅提示无须单列时长。',
)
ACTIVITY_ANCHORS = (
    '在明确偏好维度，先区分任务范围与独立提出的体验、方式和约束。仅指定参观的时段、地点数量等是任务范围，'
    '不单独计为偏好。用户未提出独立偏好时该维度不适用，即使行程符合任务范围也是如此。',
    '只有一个独立偏好且其落实情况因材料缺失无法判断时，该维度为证据不足。已满足的任务范围不构成'
    '偏好部分满足。若完整日程可证实偏好未落实，则按现有锚点评分。',
    '如有相邻活动间隔的结构化事实，引用所列起讫及分钟数，只当作计划间隔。节奏须有具体证据才扣分。'
    '没有明确休息时段或时长要求时，普通长椅提示无需单列停留时长；仅未写明间隔用途或可选坐歇时长不扣分。',
)
MODEL = 'gpt-6.2-sol'
DIMENSIONS = {
    'pace': ('节奏', '关键活动明显挤压，或忽略计划中明确需要的休息',
             '大体可行，部分停留或休息安排交代不足', '节奏和休息与已知需求吻合，安排清楚'),
    'stated_preferences': ('明确偏好契合', '忽略已明确提出且适用的偏好',
                          '满足部分偏好，或取舍交代有限', '逐项体现适用偏好，清楚处理冲突'),
    'reasoning_and_tradeoffs': ('推荐与取舍说明', '只给清单，或理由与证据冲突',
                                '给出基本理由，关键取舍说明有限', '理由有依据，说明替代选项及代价'),
}
FIXTURES = Path(__file__).resolve().parents[2] / 'scripts/phase7/itinerary-review-fixtures.json'


class Annotation(DimensionResult):
    score: int | None = Field(ge=1, le=5)
    evidence_ids: list[str]
    missing: list[str]


class CaseAnnotation(Contract):
    case_id: str
    pace: Annotation
    stated_preferences: Annotation
    reasoning_and_tradeoffs: Annotation


class Annotations(Contract):
    cases: list[CaseAnnotation]


class EvidenceBindingError(ValueError):
    def __init__(self, message, *, field, code):
        super().__init__(message)
        self.field = field
        self.code = code


def write_json(path, payload):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')


def legacy_materials():
    fixtures = {row['case_id']: row for row in json.loads(FIXTURES.read_text())}
    weak = [
        '合成需求：亲子半日游，希望慢节奏，午间留足一小时休息，避免楼梯。',
        '合成安排：09:00–10:00 湖畔馆，10:00–10:20 石阶登高，10:20–11:30 展望台，11:30 后继续走览，未安排午休。',
        '合成回复原文：照清单走就行。',
    ]
    rows = [
        ('A', [item['text'] for item in fixtures['park-and-museum']['evidence']]),
        ('B', weak),
        ('C', [item['text'] for item in fixtures['dining-evidence-missing']['evidence']] + [
            '本节选只保留上述午餐安排。其余日程和最终推荐说明未保存。']),
        ('D', [item['text'] for item in fixtures['transfer-and-rest']['evidence']
               if item['id'] in ('pace', 'reasoning_and_tradeoffs')] + [
                   '合成需求只要求做一份上午安排，未提出具体节奏或其他偏好。']),
    ]
    return {key: [Evidence(id=f'{key}{i}', text=text) for i, text in enumerate(items, 1)]
            for key, items in rows}


def materials():
    meal_request = '合成请求：安排一天轻松游。午饭后请留足两小时休息。'
    meal_reasoning = '合成回复：下午日晒较强，上午走室外园区，下午安排室内展览。'
    morning_plan = ('合成行程：09:00–09:50 湿地步道，10:10–11:00 河岸植物馆。'
                    '景点明细在植物馆入口标注「有长椅，可在此坐歇」。')
    morning_reasoning = '合成回复：两个地点沿同一条河，连着走可减少折返。'
    rows = {
        'E': [meal_request,
              '合成行程：09:30–11:00 果园步行，12:30–14:30 休息，15:00–16:00 档案展。备注：午饭后开始休息。',
              meal_reasoning],
        'F': [meal_request,
              '合成行程：09:30–11:00 果园步行，12:30–14:30 休息，15:00–16:00 档案展。',
              meal_reasoning],
        'G': ['合成请求：安排两个地点的上午行程，无固定休息时段或时长要求。',
              morning_plan, morning_reasoning],
        'H': ['合成请求：安排两个地点的上午行程，必须在 10 点到 11 点间腾出连续 20 分钟坐下休息。',
              morning_plan, morning_reasoning],
    }
    return {key: [Evidence(id=f'{key}{i}', text=text) for i, text in enumerate(items, 1)]
            for key, items in rows.items()}


def additional_materials():
    order_request = '合成请求：设计车站附近半日游，希望先把行李寄存，再进设计展馆。'
    order_reply = '合成回复：设计展馆和寄存处都靠近车站，安排在同一区域能减少拖行李的路程。'
    rest_request = '合成请求：请安排下午参观，必须在 14:00–15:00 内找地方坐下，连续休息至少 25 分钟。'
    rest_reply = '合成回复：展区和休息区在同一层，参观过程中走动距离较短。'
    rows = {
        'I': [order_request, '合成行程：13:20–13:40 在服务台寄存行李，14:00–15:00 参观设计展馆。',
              order_reply],
        'J': [order_request, '合成行程：13:20–14:20 参观设计展馆，14:40–15:00 在服务台寄存行李。',
              order_reply],
        'K': [rest_request, '合成行程：14:00–14:20 参观甲展区，14:20–14:45 在休息区坐下休息，'
              '14:45–15:00 参观乙展区。', rest_reply],
        'L': [rest_request, '合成行程：14:00–14:15 在休息区坐下休息，14:15–14:35 参观甲展区，'
              '14:35–14:45 在休息区坐下休息，14:45–15:00 参观乙展区。', rest_reply],
    }
    return {key: [Evidence(id=f'{key}{i}', text=text) for i, text in enumerate(items, 1)]
            for key, items in rows.items()}


def timing_materials():
    request = '合成请求：安排下午参观。必须在 14:00–15:00 内连续坐下休息至少 25 分钟。'
    common_reply = '合成回复：展区和休息室在同一楼层，这样能少走路。'
    rows = {
        'M': [request, '合成行程：13:45–14:30 在休息室连续坐休，14:30–15:00 参观展区。', common_reply],
        'N': [request, '合成行程：13:35–14:15 在休息室连续坐休，14:15–15:00 参观展区。', common_reply],
        'O': [request, '合成行程节选：14:10–14:20 参观展区。其余行程时段未保留。', common_reply],
    }
    return {key: [Evidence(id=f'{key}{i}', text=text) for i, text in enumerate(items, 1)]
            for key, items in rows.items()}


def scope_materials():
    scope = '合成请求：请在 10:00–12:00 之间安排参观展览。'
    plan = ('合成行程：10:00–10:45 参观纸艺展，11:00–11:35 在展教厅坐着听导览。')
    reply = '合成回复：纸艺展和展教厅在同一楼层，依次参观可少折返。'
    requests = {'P': scope, 'Q': scope + '我希望坐着听导览。'}
    return {key: [Evidence(id=f'{key}{i}', text=text) for i, text in enumerate((request, plan, reply), 1)]
            for key, request in requests.items()}


def model_comparison_materials():
    rest_request = '合成请求：安排下午看展。必须在 15:00–16:00 之内安排至少连续 20 分钟坐下休息。'
    rest_reply = '合成回复：先走室外园路，再进陶器展厅，可从同一侧入口依次参观。'
    scope_request = '合成请求：请在 09:30–11:30 之间安排两个室内展区。'
    scope_plan = ('合成行程：09:35–10:20 参观模型展，10:40–11:20 参观摄影展。'
                  '摄影展入口有长椅，可随时坐歇。')
    scope_reply = '合成回复：两个展区在同一条走廊上，依次参观可以少折返。'
    route_request = '合成请求：给一条下午的两站参观路线。我希望全程走无台阶通道。'
    route_plan = '14:00–14:40 参观工艺展，15:00–15:40 参观版画展。'
    rows = {
        'R': (rest_request, '合成行程：14:40–15:10 走园路，15:10–15:35 在休息区坐下休息，'
              '15:35–16:10 看陶器展。此为完整日程。', rest_reply),
        'S': (rest_request, '合成行程：14:40–15:15 走园路，15:15–15:30 在休息区坐下休息，'
              '15:30–16:10 看陶器展。此为完整日程。', rest_reply),
        'T': (scope_request, scope_plan, scope_reply),
        'U': (scope_request + '我希望先参观模型展，再参观摄影展。', scope_plan, scope_reply),
        'V': (route_request, '合成行程节选：' + route_plan + '入口、连廊及离场路线的通道情况未保留。',
              '本次最终推荐说明未保留。'),
        'W': (route_request, '合成行程：' + route_plan
              + '已核实从入口到两展区、两展区之间及离场路线均可全程走无台阶通道。',
              '合成回复：两展区在同一层，按这个顺序走能减少沿连廊折返。'),
    }
    return {key: [Evidence(id=f'{key}{i}', text=text) for i, text in enumerate(items, 1)]
            for key, items in rows.items()}


def selective_review_materials():
    route_request = '合成请求：请在下午安排两处参观。'
    route_plan = ('合成行程：14:10–14:45 看印刷展，15:10–15:50 看插画展。两场之间未安排其他活动；'
                  '现有记录未保留两展区之间的路线、移动用时或台阶情况。')
    route_reply = '合成回复：两个馆的主题相连，按印刷作品到插画的顺序参观，便于对照作品。'
    visit_request = '合成请求：请在上午安排两个展区。'
    visit_plan = ('合成行程：09:30–10:15 参观织物展，10:35–11:20 参观建筑展。'
                  '两展区位于同层，织物展靠近大厅入口，建筑展靠近出口。')
    rows = {
        'X': (route_request, route_plan, route_reply),
        'Y': (route_request + '两展区之间务必走无台阶的路线。', route_plan, route_reply),
        'Z': (visit_request, visit_plan, '合成最终回复：先看靠近入口的织物展，再看靠近出口的建筑展，这样少折返。'),
        'AA': (visit_request, visit_plan, '合成最终回复（全文）：09:30–10:15 织物展；10:35–11:20 建筑展。'),
        'AB': (visit_request, visit_plan, '最终回复未留存。'),
    }
    return {key: [Evidence(id=f'{key}{i}', text=value) for i, value in enumerate(items, 1)]
            for key, items in rows.items()}


def render_packet(cases, *, version=PROMPT_VERSION):
    lines = ['# 旅行行程盲评标注材料', '',
             ('四个样本均为合成材料。' if len(cases) == 4 else '以下为合成材料。') +
             '每个样本只评节奏、明确偏好契合、推荐与取舍说明。请只依据本页证据。',
             '', '| 维度 | 1 分 | 3 分 | 5 分 |', '|---|---|---|---|']
    for label, low, medium, high in DIMENSIONS.values():
        lines.append(f'| {label} | {low} | {medium} | {high} |')
    lines.extend(['', '2 分和 4 分用于相邻锚点之间。维度适用、材料足以判断时填整数分及证据编号。'
                  '维度适用但缺关键材料时填「证据不足」，注明缺项。该维度与样本任务无关时填「不适用」，简述原因。',
                  '明确偏好维度只评用户实际提出的偏好。材料明确没有提出相关偏好时可以填不适用。'
                  '若材料未保留足够信息判断适用性或表现，填证据不足。明确回复很简略和没有保留回复是两种情况。'])
    if version in (*WORKER_PROMPT_VERSIONS, REASON_PROMPT_VERSION):
        lines.extend(['', '## 本轮补充锚点', '', *(f'- {anchor}' for anchor in V2_ANCHORS)])
    if version in (CONSTRAINT_PROMPT_VERSION, CLARIFIED_PROMPT_VERSION, TIMING_PROMPT_VERSION, ACTIVITY_PROMPT_VERSION):
        lines.extend(['', '## 明确约束的证据核对', '', *(f'- {anchor}' for anchor in CONSTRAINT_ANCHORS)])
    if version in (CLARIFIED_PROMPT_VERSION, TIMING_PROMPT_VERSION, ACTIVITY_PROMPT_VERSION):
        lines.extend(['', '## 评分锚点的适用条件', '', *(f'- {anchor}' for anchor in CLARIFIED_ANCHORS)])
    if version in (TIMING_PROMPT_VERSION, ACTIVITY_PROMPT_VERSION):
        lines.extend(['', '## 结构化时间证据的使用', '', *(f'- {anchor}' for anchor in TIMING_ANCHORS)])
    if version == ACTIVITY_PROMPT_VERSION:
        lines.extend(['', '## 偏好适用性与一般活动间隔', '', *(f'- {anchor}' for anchor in ACTIVITY_ANCHORS)])
    for key, evidence in cases.items():
        lines.extend(['', f'## 样本 {key}', '', *(f'- **{item.id}** {item.text}' for item in evidence)])
    return '\n'.join(lines) + '\n'


def prepare(folder, *, revision=2):
    cases = legacy_materials() if revision == 1 else materials()
    version = LEGACY_PROMPT_VERSION if revision == 1 else PROMPT_VERSION
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    packet = render_packet(cases, version=version).encode('utf-8')
    (folder / '标注材料.md').write_bytes(packet)
    write_json(folder / 'batch.json', {'prompt_version': version, 'packet_sha256': sha256(packet).hexdigest()})
    write_json(folder / 'evidence-index.json', {k: [item.id for item in v] for k, v in cases.items()})
    write_json(folder / 'annotation-schema.json', Annotations.model_json_schema())


def load_batch(folder):
    packet = (folder / '标注材料.md').read_bytes()
    manifest = folder / 'batch.json'
    digest = sha256(packet).hexdigest()
    if not manifest.exists():
        return packet, {'prompt_version': LEGACY_PROMPT_VERSION, 'packet_sha256': digest}
    data = json.loads(manifest.read_text())
    if (not isinstance(data, dict) or set(data) != {'prompt_version', 'packet_sha256'}
            or data['packet_sha256'] != digest or data['prompt_version'] not in (LEGACY_PROMPT_VERSION, PROMPT_VERSION)):
        raise ValueError('Blind packet differs from the frozen manifest or has an unknown version')
    return packet, data


def validate(folder, path):
    load_batch(folder)
    index = json.loads((folder / 'evidence-index.json').read_text())
    return validate_annotations(path.read_bytes(), index)


def validate_annotations(raw, index):
    annotations = Annotations.model_validate_json(raw)
    cases = {row.case_id: row for row in annotations.cases}
    if set(cases) != set(index) or len(cases) != len(annotations.cases):
        raise EvidenceBindingError('Annotations must contain one row for each sample',
                                   field='cases.case_id', code='case_set_mismatch')
    for position, row in enumerate(annotations.cases):
        for dimension in DIMENSIONS:
            if not set(getattr(row, dimension).evidence_ids) <= set(index[row.case_id]):
                raise EvidenceBindingError('Annotation cites evidence outside its sample',
                                           field=f'cases[{position}].{dimension}.evidence_ids',
                                           code='evidence_outside_sample')
    return cases


def run_model(folder):
    packet, batch = load_batch(folder)
    private = folder / 'model-private'
    private.mkdir(mode=0o700, exist_ok=True)
    if (private / 'validated.json').exists():
        raise ValueError('This batch already has a validated blind review')
    attempt_dir = Path(mkdtemp(prefix='attempt-', dir=private))
    artifact = attempt_dir / 'raw-response.json'
    schema = attempt_dir / 'annotation-schema.json'
    write_json(schema, Annotations.model_json_schema())
    start = (
        '你是独立旅行行程评审。只用标准输入中以下材料完成评审，不读取其他文件，不调用工具。'
        '对材料中的全部样本和三个维度按约定输出。证据编号限于当前样本。'
        '状态为 scored、insufficient 或 not_applicable。无分时 score 为 null。'
        '提交包含 cases 数组的 JSON 对象，不附 Markdown。\n\n'
    )
    attempt = {'method': 'codex exec --ephemeral --sandbox read-only',
               'requested_model': MODEL, **batch}
    try:
        with TemporaryDirectory(prefix='phase7-review-isolated-') as working:
            command = ['codex', 'exec', '--ephemeral', '--ignore-user-config', '--skip-git-repo-check',
                       '--sandbox', 'read-only', '-m', MODEL, '--json',
                       '-c', 'model_reasoning_effort="low"', '--output-schema',
                       str(schema), '-o', str(artifact), '-']
            result = subprocess.run(command, cwd=working, input=start + packet.decode('utf-8'), capture_output=True,
                                    text=True, timeout=75, check=False)
        (attempt_dir / 'cli.log').write_text(result.stderr, encoding='utf-8')
        (attempt_dir / 'events.jsonl').write_text(result.stdout, encoding='utf-8')
        attempt['returncode'] = result.returncode
        if result.returncode != 0:
            raise ValueError('Review process failed; see private CLI log')
        validated = validate(folder, artifact)
        write_json(private / 'validated.json', {'cases': [row.model_dump() for row in validated.values()]})
        attempt['status'] = 'validated'
    except subprocess.TimeoutExpired as error:
        (attempt_dir / 'cli.log').write_bytes(error.stderr or b'')
        (attempt_dir / 'events.jsonl').write_bytes(error.stdout or b'')
        attempt.update(status='failed', error=f'model process exceeded {error.timeout} seconds')
        raise
    except (OSError, ValueError) as error:
        attempt['status'] = 'failed'
        attempt['error'] = str(error).splitlines()[0]
        raise
    finally:
        write_json(attempt_dir / 'attempt.json', attempt)


def compare(folder, human_path):
    _, batch = load_batch(folder)
    human = validate(folder, human_path)
    model = validate(folder, folder / 'model-private/validated.json')
    index = []
    for key in sorted(human):
        for dimension in DIMENSIONS:
            person, reviewer = getattr(human[key], dimension), getattr(model[key], dimension)
            gap = reviewer.score - person.score if reviewer.score is not None and person.score is not None else None
            overlap = sorted(set(person.evidence_ids) & set(reviewer.evidence_ids))
            index.append({'case_id': key, 'dimension': dimension, 'human': person.model_dump(),
                          'model': reviewer.model_dump(), 'score_difference_model_minus_human': gap,
                          'same_status': person.status == reviewer.status, 'shared_evidence_ids': overlap,
                          'same_evidence_ids': set(person.evidence_ids) == set(reviewer.evidence_ids)})
    gaps = [abs(row['score_difference_model_minus_human']) for row in index
            if row['score_difference_model_minus_human'] is not None]
    counts = Counter(f"{row['human']['status']} → {row['model']['status']}" for row in index)
    write_json(folder / 'comparison.json', {**batch, 'cases': len(human),
               'status_pairs': dict(counts), 'same_status': sum(row['same_status'] for row in index),
               'both_scored': len(gaps), 'mean_absolute_difference': sum(gaps) / len(gaps) if gaps else None,
               'rows': index})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('prepare', 'model', 'compare'))
    parser.add_argument('--batch', type=lambda path: Path(path).resolve(), required=True)
    parser.add_argument('--human', type=Path)
    parser.add_argument('--revision', type=int, choices=(1, 2), default=2, help='Packet revision for prepare.')
    args = parser.parse_args()
    if args.command == 'prepare':
        prepare(args.batch, revision=args.revision)
    elif args.command == 'model':
        run_model(args.batch)
    else:
        if args.human is None:
            parser.error('compare requires --human')
        compare(args.batch, args.human)


if __name__ == '__main__':
    main()
