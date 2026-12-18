"""Compare seven frozen campaigns on official case and repeat keys."""
from pathlib import Path
import csv
from collections import Counter
y=Path(__file__).resolve().parent
groups=['A','B','C','C1','B1','C2','C2R']
dirs=[y.parent/k for k in ['baseline-a','experiment-b','experiment-c','experiment-c1','experiment-b1','experiment-c2','experiment-c2r']]
def read(p):return list(csv.DictReader(p.open(encoding='utf-8-sig')))
def success(a):return a['outcome']=='pass'
def total(a,k):return sum(int(r[k] or 0) for r in a)
def delta(a,b):return f'{100*(a/b-1):+.2f}%' if b else '—'
lines=['# v0.1.1 七组对照','','每组 38 案 × 3 次。原评分按整次统计，用户轮与授权另见[分任务表](tables.md)。SDK 为累计上下文估算，服务端列为已报告用量，各口径分开，不相加。执行时间累计各次，不代表并行批次墙钟时间。','']
def table(name):
 lines.extend(['## '+name,'','| 指标 | '+' | '.join(groups)+' |','|---|---:|---:|---:|---:|---:|---:|---:|'])
def add(k,v):lines.append('| '+k+' | '+' | '.join(map(str,v))+' |')
for mode in ['fixed','real']:
 sets=[[r for r in read(d/'attempts.csv') if r['mode']==mode] for d in dirs]
 table('真实模型' if mode=='real' else '固定模型')
 for sub in ['all','core_smoke','boundary_adversarial','fault_tolerance']:
  parts=[[r for r in a if sub=='all' or r['subset']==sub] for a in sets]
  add(sub,[f'{sum(map(success,x))}/{len(x)}' for x in parts])
 for n in (3,2,1,0):
  add(str(n)+'/3 案例数',[sum(sum(success(r) for r in a if r['case']==c)==n for c in set(r['case'] for r in a)) for a in sets])
 add('各次通过数', [' / '.join(str(sum(success(r) for r in a if r['repeat']==i)) for i in '123') for a in sets])
 for outcome in sorted(set(r['outcome'] for a in sets for r in a)-{'pass'}):add(outcome,[sum(r['outcome']==outcome for r in a) for a in sets])
 for k in 'model_calls tool_calls invalid asks submit_calls sdk_total system_prompt_bytes tool_specs_bytes task_bytes account_bytes evidence_bytes application_receipts_bytes call_args_bytes other_messages_bytes context_other_bytes'.split()+('complete input_tokens cache_read_input_tokens cache_creation_input_tokens output_tokens'.split() if mode=='real' else []):
  add(k,[f'{total(a,k):,}' if any(r[k] for r in a) else '—' for a in sets])
 add('累计执行秒',[round(sum(float(r['execution_ms'] or 0) for r in a)/1000,1) for a in sets])
 lines.append('')
table('参数错误按字段统计')
cs=[Counter(r['field_group'] for r in read(d/'invalid-arguments.csv')) for d in dirs]
for k in sorted(set().union(*cs)):add(k,[c[k] for c in cs])
lines+=['','## C2R 相对各组的配对变化','','按案例和重复序号配对，重复序号不代表相同随机种子。共同通过仅用于观察完成相同脚本的成本，样本受筛选影响。','','| 对照 | 新通过 | 退步 | 共同通过 | 同败 | 全集 SDK | 全集输入 | 全集输出 | 共同通过 SDK | 共同通过输入 | 共同通过输出 |','|---|'+'---:|'*10]
grids=[{(r['case'],r['repeat']):r for r in a} for a in sets]
rows=[]
b=grids[-1]
for group,a in zip(groups,grids[:-1]):
 assert a.keys()==b.keys() and len(b)==114
 counts=Counter()
 shared=[]
 for i in sorted(b):
  key=success(a[i]),success(b[i])
  counts[key]+=1
  if all(key):shared.append(i)
  rows.append([group,*i,a[i]['outcome'],b[i]['outcome'],a[i]['failed_rules'],b[i]['failed_rules'],int(b[i]['sdk_total'])-int(a[i]['sdk_total'])])
 add(group,[counts[x] for x in [(0,1),(1,0),(1,1),(0,0)]]+[delta(total([b[i] for i in ids],k),total([a[i] for i in ids],k)) for ids in (b,shared) for k in ['sdk_total','input_tokens','output_tokens']])
with (y/'attempt-diff.csv').open('w',encoding='utf-8-sig',newline='') as f:
 w=csv.writer(f);w.writerow('reference case repeat before C2R rules_before rules_C2R delta_sdk'.split());w.writerows(rows)
(y/'comparison.md').write_text('\n'.join(lines)+'\n')
import json
lines.append('')
table('T04 真实模型原始计数')
records=[json.loads((d/'real.json').read_text())['total'] for d in [y.parent/'t04',*dirs[1:]]]
for k in sorted(set().union(*records)):
 add(k,[r.get(k,'—') for r in records])
lines.extend(['','原始计数按 [T04](../t04/README.md) 的目标和回执口径。timeouts 包含固定来源故障，recovered 表示该轮后续成功保存，repaired 以具体目标计。',''])
(y/'comparison.md').write_text('\n'.join(lines))
