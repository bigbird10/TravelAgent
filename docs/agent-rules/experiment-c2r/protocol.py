"""Additional audit of submissions and subsequent actions by model step."""
from pathlib import Path
from collections import Counter
import csv,json
y=Path(__file__).resolve().parent
base=y.parents[2]/'.local/agent-rules'
groups=['A','B','C','C1','B1','C2','C2R']
dirs=['t03-A-20261217','t05-B-20261217','t06-C-20261217','c1-20261217','b1-20261217','c2-20261218','c2r-20261218']
rows=[]
for g,folder in zip(groups,dirs):
 files=sorted((base/folder/'real/traces').glob('*.json'))
 assert len(files)==114
 for p in files:
  x=json.loads(p.read_text())
  for j,t in enumerate(x['turns'],1):
   if t['status']=='blocked':continue
   steps={key:n for n,step in enumerate(t.get('visible_model_steps',[]),1) for key in step.get('tool_call_ids',[])}
   tools=t.get('tools',[])
   subs=[a for a in tools if a['name']=='submit_itinerary']
   if not subs and t['expected']['outcome']!='save':continue
   statuses=[(a.get('result') or {}).get('status') or 'missing' for a in subs]
   index=next((i for i,a in enumerate(tools) if (a.get('result') or {}).get('status')=='submitted'),None)
   later=tools[index+1:] if index is not None else []
   step=lambda a:steps.get(a['tool_call_id'],0)
   after='none'
   if later:
    after='unlocated' if not step(tools[index]) or any(not step(a) for a in later) else ('later_step' if any(step(a)>step(tools[index]) for a in later) else 'same_step')
   ids={a['number'] for a in t['state_before']['versions'] or []}
   new=[a for a in t['state_after']['versions'] or [] if a['number'] not in ids]
   assert len(new)==statuses.count('submitted')
   flags=t['expected']['outcome']=='save'
   rows.append(dict(group=g,case=x['case_id'],attempt=x['attempt'],turn=j,expected_save=int(flags),calls=len(subs),steps='|'.join(str(step(a)) for a in subs),sequence='>'.join(statuses),first=statuses[0] if statuses else 'no_call',new=len(new),empty=sum(not (a['result'].get('budget') or {}).get('items') for a in new),missing=statuses.count('missing'),after=after,tools_after='>'.join(a['name'] for a in later),missing_before_retry=int('missing' in statuses[:-1])))
with (y/'protocol.csv').open('w',encoding='utf-8-sig',newline='') as f:
 w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
turn=list(csv.DictReader((y/'turns.csv').open(encoding='utf-8-sig')))
lines=['# 提交与费用核对','','首表只统计已执行且正式脚本期望保存的用户轮，按轮分桶。未调用、调用后未保存、一版空表、一版非空、多版互斥。每行五类合计等于应存轮。','','| 组 | 应存轮 | 未调用 | 调用未存 | 一版空表 | 一版非空 | 多版 | 非空中交通缺项 | 非空中住宿待核 |','|---|---:|---:|---:|---:|---:|---:|---:|---:|']
for g in groups:
 a=[r for r in rows if r['group']==g and r['expected_save']]
 b=[r for r in turn if r['group']==g and r['mode']=='real' and r['expected_save']=='1' and r['versions']=='1' and r['empty']=='0']
 c=[sum(not r['calls'] for r in a),sum(bool(r['calls']) and not r['new'] for r in a),sum(r['new']==1 and r['empty'] for r in a),len(b),sum(r['new']>1 for r in a)]
 assert sum(c)==len(a)
 lines.append('| '+' | '.join(map(str,[g,len(a),*c,*[sum(k in t['screen_flags'] for t in b) for k in ('transport','lodging')]]))+' |')
lines+=['','末两列沿用 P03 筛查。必要且计入预算的交通项缺去程、返程或接驳任一标签即标记。多日行程在必要费用类别中未找到住宿相关词则待核。两类可重叠，需结合自理、已付、另算和用户范围复核。没有自动判断所有门票、餐饮或逐段接驳。','','| 组 | 提交调用 | 无状态回执 | 缺回执后仍提交的轮 | 保存后同批仍有动作 | 保存后后续批次有动作 | 批次待核 |','|---|---:|---:|---:|---:|---:|---:|']
for g in groups:
 a=[r for r in rows if r['group']==g]
 lines.append('| '+' | '.join(map(str,[g,*[sum(r[k] for r in a) for k in ('calls','missing','missing_before_retry')],*[sum(r['after']==k for r in a) for k in ('same_step','later_step','unlocated')]]))+' |')
lines+=['','第二表覆盖所有提交。按可见模型步骤与调用 ID 定位，后续批次优先分类。同批动作不能推断模型读过成功回执。missing 只表明记录中无状态，缺回执后的再次提交可能同批发出。详见[逐轮序列](protocol.csv)。','']
(y/'protocol.md').write_text('\n'.join(lines))
