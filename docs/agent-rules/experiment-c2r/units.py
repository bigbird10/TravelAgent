"""Audit explicit units against original query evidence and compare with stored costs."""
from pathlib import Path
import csv,json
from collections import Counter
y=Path(__file__).resolve().parent
base=y.parents[2]/'.local/agent-rules'
sets=dict(zip(['A','B','C','C1','B1','C2','C2R'],['t03-A-20261217','t05-B-20261217','t06-C-20261217','c1-20261217','b1-20261217','c2-20261218','c2r-20261218']))
rows=[]
for g,folder in sets.items():
 paths=sorted((base/folder/'real/traces').glob('*.json'))
 for p in paths:
  trace=json.loads(p.read_text())
  evidence={}
  for j,t in enumerate(trace['turns'],1):
   if t['status']=='blocked':continue
   versions={v['number']:v['result'] for v in t['state_after']['versions'] or []}
   for u in t.get('tools',[]):
    r=u.get('result') or {}; d=r.get('data') or {}
    if u['name'] in ('query_rail','query_hotel_quote','query_flights'):
     for e in d.get('evidence',[]):
      if not isinstance(e,dict) or not e.get('id'):continue
      data=e.get('data') or {}
      evidence[e['id']]=(u['name'],data.get('unit') or (data.get('quote_scope') or {}).get('unit') or (d.get('meta') or {}).get('unit'))
    if u['name']!='submit_itinerary':continue
    plan=u['arguments'].get('result') or {}
    status=r.get('status','missing')
    saved=versions.get(d.get('number')) if status=='submitted' else None
    if status=='submitted':assert saved
    stored=((saved or {}).get('budget') or {}).get('items') or []
    lodging={a.get(k) for a in plan.get('lodging_quotes') or [] for k in ['id','evidence_id']}
    for i,item in enumerate((plan.get('budget') or {}).get('items') or []):
     ids=set(item.get('evidence_ids') or [])
     if not ids:continue
     matches={k:evidence[k] for k in ids if k in evidence}
     units={a for n,a in matches.values() if a}
     needed=next(iter(units)) if len(units)==1 else None
     actual=(item.get('quote_scope') or {}).get('unit')
     hotels={k for k,a in matches.items() if a[0]=='query_hotel_quote'}
     kind='|'.join(sorted({k for k,a in matches.values()}))
     match=[q for q in stored if set(q.get('evidence_ids') or [])==ids]
     found=(match[0].get('quote_scope') or {}).get('unit') if len(match)==1 else None
     rows.append(dict(group=g,case=trace['case_id'],repeat=trace['attempt'],turn=j,position=i+1,status=status,kind=kind,unit_source=needed,argument=actual,
       explicit=('correct' if actual==needed else 'wrong' if actual else 'missing') if needed else 'ambiguous' if units else 'no_unit' if matches else 'unmatched',
       lodging_pair=int(hotels<=lodging) if hotels else '',stored=found,stored_unique=int(len(match)==1)))
 c=Counter(q['explicit'] for q in rows if q['group']==g and q['status']=='submitted')
 print(g,len(paths),c)
if not all(len(list((base/v/'real/traces').glob('*.json')))==114 for v in sets.values()):raise SystemExit
with (y/'units.csv').open('w',encoding='utf-8-sig',newline='') as f:
 w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
lines=['# 原报价单位和住宿引用核对','','按模型提交的主行程费用项逐项计数。一条费用多条证据只计一次。先按本案截至提交时的铁路、酒店房型及航班查询原证据 ID 匹配，再取报价数据、报价条件或批次 meta 的明确单位。仅匹配到一个不同单位值时纳入应填分母。无可核单位、找不到这三类报价或单位冲突均单列。未引用证据的条目不在本表内。','','保存版按同一版本号、同一组证据 ID 唯一匹配费用项。补齐指原参省略而保存版有正确单位，不能记作模型填写。住宿配对要求费用引用的每个房型 ID 均出现于原参 lodging_quotes 的 id 或 evidence_id。这里只验引用一致性，不验证房型满足需求。','']
def ratio(x,n):return f'{x}/{n}' if n else '—'
for label,only in [('成功保存的提交',True),('全部提交尝试，含重试和缺回执',False)]:
 lines+=['## '+label,'','| 组别 | 有证据项 | 应填且正确 | 省略 | 错填 | 铁路正确 | 酒店正确 | 无单位 | 未匹配报价 | 冲突 | 住宿配对 |','|---|'+'---:|'*10]
 for g in sets:
  a=[v for v in rows if v['group']==g and (not only or v['status']=='submitted')]
  c=Counter(x['explicit'] for x in a)
  unit=[x for x in a if x['unit_source']]
  def correct(data):return ratio(sum(x['explicit']=='correct' for x in data),len(data))
  hotel=[x for x in a if x['lodging_pair']!='']
  lines.append('| '+' | '.join(map(str,[g,len(a),correct(unit),c['missing'],c['wrong'],*[correct([x for x in unit if x['kind']==k]) for k in ['query_rail','query_hotel_quote']],c['no_unit'],c['unmatched'],c['ambiguous'],ratio(sum(x['lodging_pair'] for x in hotel),len(hotel))]))+' |')
 lines.append('')
lines+=['## 保存版复核','','| 组别 | 可唯一匹配 / 应填 | 保存正确 / 可匹配 | 省略后补齐 / 省略且可匹配 |','|---|---:|---:|---:|']
for g in sets:
 a=[v for v in rows if v['group']==g and v['unit_source'] and v['status']=='submitted']
 u=[v for v in a if v['stored_unique']]
 m=[v for v in u if v['explicit']=='missing']
 def ok(items):return ratio(sum(x['unit_source']==x['stored'] for x in items),len(items))
 lines.append(f'| {g} | {ratio(len(u),len(a))} | {ok(u)} | {ok(m)} |')
(y/'units.md').write_text('\n'.join(lines)+'\n')
