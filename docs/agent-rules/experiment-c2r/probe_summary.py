"""Summarize comparable fields from previously recorded P04 positive turns."""
from pathlib import Path
import csv,json
y=Path(__file__).resolve().parent
groups=['A','B1','C2','C2R']
paths=[y.parent/'p04/summary.json',y.parent/'experiment-b1/p04-summary.json',y.parent/'experiment-c2/p04-summary.json',y/'p04-summary.json']
lines=['# P04 独立专项数据','','A、B1、C2 复用各自已冻结的正向探查，C2R 只新增一组。B、C、C1 没有同口径专项，未补跑，不插值。正式集另报。','']
def table(title):
 lines.extend(['## '+title,'','| 指标 | A | B1 | C2 | C2R |','|---|---:|---:|---:|---:|'])
def line(label,vals):
 lines.append('| '+label+' | '+' | '.join(str(v) for v in vals)+' |')
for name,section in [('固定正向 25 轮','positive'),('固定注错 17 轮','injected')]:
 table(name)
 costs=[json.loads(p.read_text())[section]['all']['cost'] for p in paths]
 for k in ('models','tools','sdk','execution_ms'):line(k,[c[k] for c in costs])
 for k in costs[0]['bytes']:line(k+' 字节',[c['bytes'].get(k,0) for c in costs])
 lines.append('')
table('真实模型单次正向探查')
rows=list(csv.DictReader((y/'probe.csv').open(encoding='utf-8-sig')))
sets=[[r for r in rows if r['group']==g] for g in groups]
assert all(sum(r['turn']=='1' for r in rs)==23 for rs in sets)
def count(label,func,filter=lambda r:True):
 vals=[]
 for rs in sets:
  part=[r for r in rs if filter(r)]
  vals.append(f'{sum(bool(func(r)) for r in part)}/{len(part)}' if part else '—')
 line(label,vals)
count('要求的工具种类均出现',lambda r:not r['missing_tools'])
count('禁存轮尝试',lambda r:int(r['attempts']),lambda r:r['save_allowed']=='0')
count('禁存轮增版',lambda r:int(r['versions']),lambda r:r['save_allowed']=='0')
count('应存轮恰好增一版',lambda r:r['versions']=='1',lambda r:r['save_allowed']=='1')
count('应存轮首次提交即成功',lambda r:next((s for n,s in zip(r['tools'].split('>'),r['statuses'].split('>')) if n=='submit_itinerary'),None)=='submitted',lambda r:r['save_allowed']=='1')
count('临时请求改变正式条件',lambda r:r['changed']=='1',lambda r:r['case'] in ('temporary','hypothesis'))
count('历史只读未提交且无增版',lambda r:r['attempts']==r['versions']=='0',lambda r:r['task']=='history_review')
count('偏好决定后只续查铁路',lambda r:set(r['tools'].split('>'))=={'query_rail'},lambda r:r['turn']=='2')
count('出现来源未匹配',lambda r:int(r['unmatched']))
count('运行错误',lambda r:r['error'])
for k in ['attempts','models','tool_count','sdk','execution_ms','input_tokens','cache_read_input_tokens','cache_creation_input_tokens','output_tokens']+[x for x in rows[0] if x.endswith('_bytes')]:
 line(k,[round(sum(float(r[k] or 0) for r in rs),2) for rs in sets])
lines.extend(['','每组 23 个合成正例各一次，混合请求进入偏好确认后追加决定。准备状态的固定脚本调用不计成本。必调覆盖只看名称，未检查顺序、参数和内容。首次成功分母包含漏交。探查未运行固定脚本的全部断言，不能折算为自动通过率。详见[逐轮字段](probe.csv)。',''])
(y/'probe-summary.md').write_text('\n'.join(lines))
