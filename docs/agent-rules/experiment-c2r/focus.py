"""Compute C2R-specific checks from local seven-group aggregate files. No model requests."""
import csv,json
from pathlib import Path
from collections import Counter
y=Path(__file__).resolve().parent
groups=['A','B','C','C1','B1','C2','C2R']
folders=['baseline-a','experiment-b','experiment-c','experiment-c1','experiment-b1','experiment-c2','experiment-c2r']
def read(p):return list(csv.DictReader(p.open(encoding='utf-8-sig')))
def ratio(a,b):return f'{a}/{b}' if b else '—'
turns=read(y/'turns.csv')
assert [r for r in turns if r['group']!='C2R']==read(y.parent/'experiment-c2/turns.csv')
audit=read(y/'saved-audit.csv')
data={}
for g,d in zip(groups,folders):
 rows=[x for x in turns if x['mode']=='real' and x['group']==g and x['reach']=='executed']
 items=[x for x in audit if x['group']==g]
 errors=read(y.parent/d/'invalid-arguments.csv')
 count=lambda k:sum(int(r[k] or 0) for r in rows)
 totals=lambda k:sum(int(r[k]) for r in items)
 z={}
 z['应记录但未获回执']=ratio(count('missed_update'),count('need_update'))
 z['推荐与询价无关澄清']=ratio(sum(int(x['ask_other']) for x in rows if x['clarify_scope']=='1'),count('clarify_scope'))
 z['候选轮提前使用禁调工具']=ratio(sum(int(x['forbidden_hit']) for x in rows if x['expected']=='candidates'),sum(x['expected']=='candidates' for x in rows))
 z['提交参数拒绝 / 全部提交调用']=ratio(count('rejected'),count('submits'))
 for k in ['quote_scope','quote_scope.unit','quote_scope.date','quote_scope.rooms','lodging_quotes','evidence']:
  z['参数错误含 '+k]=sum(k in x['field_group'] for x in errors)
 z['有证据的费用项中带 quote_scope']=ratio(totals('with_scope'),totals('sourced_items'))
 z['有证据的费用项中带 unit']=ratio(totals('with_unit'),totals('sourced_items'))
 z['应存轮首次成功且非空']=ratio(totals('expected_first_with_items'),count('expected_save'))
 z['试算后保存的空明细版本']=ratio(totals('preview_empty'),totals('preview'))
 z['未先试算的空明细版本']=ratio(totals('empty_budget')-totals('preview_empty'),len(items)-totals('preview'))
 z['修订空明细版本']=ratio(totals('revision_empty'),totals('revision'))
 z['重试后空明细版本']=ratio(totals('retry_empty'),totals('retry'))
 z['列入必要且计入预算的接驳版本']=ratio(totals('transfer'),len(items))
 z['unknown 仍有金额的版本']=totals('unknown_amount')
 z['同轮多版轮数']=count('duplicate')
 z['成功保存后仍有工具动作的轮数']=count('call_after_save')
 data[g]=z
lines=['# C2R 专项指标 · 正式集真实模型','','| 检查项 | '+' | '.join(groups)+' |','|---|'+'---:|'*7]
for k in data['A']:
 lines.append('| '+k+' | '+' | '.join(str(data[g][k]) for g in groups)+' |')
lines+=['','参数错误按回执字段路径子串匹配，子项有重叠。错误计数不能代表所有潜在违规。带证据的费用项按提交原参中非空 evidence_ids 统计，字段存在不保证值正确。','',
'按提交回执中的版本号匹配同轮新增版本。试算指同轮提交前有 calculated，重试按本轮第二次及后续提交计，修订按轮前有版本计。分组可重叠。费用明细非空、接驳是否列入均为观察值，完整交付另见[分任务表](tables.md)。','']
(y/'focus.md').write_text('\n'.join(lines))
