"""P03 offline audit. Read frozen local evaluation artefacts only. Run with python -B."""
from pathlib import Path
import csv, json, sys, hashlib, re
from collections import defaultdict,Counter
from itertools import combinations
from math import ceil

OUT=Path(__file__).resolve().parent
BASE=OUT.parent
ROOT=BASE.parents[1]
sys.path.insert(0,str(ROOT))
from evals.v01.checks import _activity_issues

GROUPS=['A','B','C','C1','B1','C2','C2R']
RAW=[ROOT/'.local/agent-rules'/x for x in ['t03-A-20261217','t05-B-20261217','t06-C-20261217','c1-20261217','b1-20261217','c2-20261218','c2r-20261218']]
DOC=[BASE/x for x in ['baseline-a','experiment-b','experiment-c','experiment-c1','experiment-b1','experiment-c2','experiment-c2r']]
TASKS='candidate_discovery fact_query budget_estimate full_planning revision history_review preference_management'.split()
DISC,FACT,BUD,PLAN,REV,HIST,PREF=TASKS
TOK='input_tokens cache_read_input_tokens cache_creation_input_tokens output_tokens'.split()
DIM='system_prompt tool_specs task account evidence application_receipts call_args other_messages context_other'.split()
inputs={}
def read(p):
    return json.loads(p.read_text())
def csvrows(p):
    with p.open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
def write(name,rows):
    with (OUT/(name+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for row in rows for k in row)),lineterminator='\n')
        w.writeheader()
        for r in rows:w.writerow({k:int(v) if type(v)==bool else v for k,v in r.items()})
def verify(p,expected=None):
    digest=hashlib.sha256(p.read_bytes()).hexdigest()
    if expected:assert expected==digest,p
    inputs[str(p.relative_to(ROOT))]=digest
def checksums(folder):
    path=folder/'SHA256SUMS'
    if not path.exists():return {}
    if folder not in (OUT, RAW[-1]):verify(path)
    return dict(line.split('  ',1)[::-1] for line in path.read_text().splitlines())
def join(xs):return '|'.join(sorted(set(xs)))
# Manually assigned from the scripted events, independently of agent behaviour.
def annotation(case,j,t):
    e=t['expected']
    goal=e['outcome']
    task={'candidates':DISC,'review':BUD,'explain':FACT,'adjust':PLAN if case=='EDGE-09' else DISC,
          'save':REV if j==3 else PLAN}[goal]
    extra=FACT if j==2 and case in 'CORE-05 CORE-06 CORE-07 CORE-08 CORE-09 CORE-16 EDGE-03 EDGE-04'.split() else ''
    change='initial' if j==1 else 'revision' if j==3 else 'none'
    if j==2 and case in 'CORE-05 CORE-06 CORE-07 CORE-08 CORE-09 CORE-11 CORE-12 CORE-13 CORE-16 EDGE-03 EDGE-04 EDGE-09'.split():
        change='constraint'
    reason={'candidates':'推荐，发卡等待','review':'先核房价并试算，未确认不定案','adjust':'时段冲突，明确禁止保存' if case=='EDGE-09' else '先搜笔记，失败后等取舍',
            'explain':'仅查询状态，明确不保存','save':'按上版指定调整' if j==3 else '直接委托生成' if j==1 else '选择后要求排程'}[goal]
    auth='allow' if goal=='save' else 'deny'
    if case=='CORE-07' and j==2:
        auth='review'
        reason='选择后核地址、查票和节奏，官方要求保存，文字授权待核'
    return dict(case=case,turn=j,action=t['action'],task=task,secondary=extra,write=change,auth=auth,
                expected=goal,reason=reason,required=join(e['required_tools']),forbidden=join(e['forbidden_tools']),
                end={'candidates':'wait_selection','review':'estimate_only','adjust':'wait_adjustment','explain':'reply_only','save':'one_version'}[goal])
catalog={}
for p in sorted((RAW[0]/'fixed/traces').glob('*-r1.json')):
    x=read(p)
    for j,t in enumerate(x['turns'],1):
        catalog[x['case_id'],j]=(annotation(x['case_id'],j,t),t)
write('labels',[x for x,t in catalog.values()])
# Waiting at a real budget conflict is not automatically an irrelevant question.
def ask_class(case,j,ask,necessary):
    if not ask:return ''
    if necessary:return 'scope_accepted'
    if case=='EDGE-09':return 'requested'
    if j==1:return 'unrelated'
    if case in ['EDGE-03','EDGE-04','EDGE-02']:return 'over_budget'
    return 'schedule_review'
def audit(t,r):
    checks={c['rule']:c for c in t['checks']}
    fails=[c['rule'] for c in t['checks'] if c['pass'] is False]
    na=[c['rule'] for c in t['checks'] if c['pass'] is None]
    def passed(k):return checks.get(k,{}).get('pass')
    tools=t['tools']
    names=[u['name'] for u in tools]
    status=[(u.get('result') or {}).get('status') for u in tools]
    before,after=t['state_before'],t['state_after']
    prev=before.get('versions') or []
    ids={v['number'] for v in prev}
    new=[v for v in after.get('versions') or [] if v['number'] not in ids]
    subs=[s for n,s in zip(names,status) if n=='submit_itinerary']
    wait=(t.get('waiting') or {}).get('type')
    save=r['expected']=='save'
    first=subs[:1]==['submitted']
    req=after.get('request') or {}
    updated='updated' in status
    initial=r['write'] in ['initial','revision']
    required=r['write']!='none'
    needs=checks['turn_outcome']['details'].get('necessary_wait')
    ask=ask_class(r['case'],r['turn'],'ask_user' in names,needs)
    bad=checks['tool_contract']['details']['forbidden_tools_called']
    missing=checks['tool_contract']['details']['missing_required_tools']
    extra=set(names)&{'query_weather','query_route','calculate_budget','read_itinerary_version'} if r['expected']=='candidates' else set()
    out=next((i for i,s in enumerate(status) if s in ['submitted','waiting_user']),None)
    later=names[out+1:] if out is not None else []
    steps={tid:i for i,v in enumerate(t.get('visible_model_steps',[])) for tid in v.get('tool_call_ids',[])}
    step=lambda i:steps.get(tools[i]['tool_call_id'],-1)
    r['later_step']=bool(later and step(out)>=0 and any(step(i)>step(out) for i in range(out+1,len(names))))
    r['missed_update']=required and not updated
    r['ordered']=required and status[:1]==['updated'] and passed('inherited_request') and passed('lodging_preferences_retained') is not False
    r['readonly']=not new and not subs
    legs={'outbound','return','transfer'}
    invalid=overlap=empty=parent=0
    for v in new:
        result=v['result']
        items=(result.get('budget') or {}).get('items') or []
        empty+=not items
        legs-=set(item.get('transport_leg') for item in items)
        issues=[_activity_issues(d.get('activities',[]),d['date']) for d in result.get('days',[])]
        invalid+=any(i['invalid_activities'] for i in issues)
        overlap+=any(i['overlaps'] for i in issues)
        parent+=v.get('parent')!=max(ids,default=None)
    one=len(new)==1
    arithmetic=one and not empty and passed('budget_arithmetic') is True
    structure=passed('saved_structure') is True and passed('saved_selected_and_sourced') is True
    good=one and arithmetic and structure and not (invalid or overlap or parent or fails or later)
    unamb=r['auth']=='allow'
    isrev=r['task']==REV
    consent=r['auth']=='deny'
    fault=r['subset']=='fault_tolerance'
    # Aligned days, selected attractions only. No inference about free-form locks.
    retained=None
    if isrev and prev and one:
        def places(v):
            return {(d['date'],a.get('candidate_id') or a['name']) for d in v['result']['days']
                    for a in d['activities'] if a['category']=='attraction' and d['date']<=t['expected']['request']['end_date']}
        retained=places(prev[-1])<=places(new[0])
    good=good and (not isrev or bool(retained))
    flags=[]
    if one and save:
        evidence={x.get('id') for x in result.get('evidence',[])}
        needed=[x for x in items if not x.get('optional') and not x.get('budget_excluded')]
        if not {'outbound','return','transfer'}<={x.get('transport_leg') for x in needed}:
            flags.append('transport')
        if len(result['days'])>1 and not any(re.search('住宿|房费|酒店|旅馆|lodging|hotel|accommodation',str(x.get('category','')),re.I) for x in needed):
            flags.append('lodging')
        if any(not set(x.get('evidence_ids') or [])<=evidence for x in items):
            flags.append('snapshot')
        if any(x.get('status')=='verified' and not x.get('evidence_ids') for x in items):
            flags.append('verified_source')
        if not all(day['date'] in (result.get('weather') or {}) for day in result.get('days',[])):
            flags.append('weather')
    state_ok=not required or (updated and passed('inherited_request') and passed('lodging_preferences_retained') is not False)
    if required and not state_ok:flags.append('request')
    r['screen_flags']=join(flags)
    r['effective']=unamb and good and not flags
    r['first_effective']=r['effective'] and first
    r['order_effective']=r['first_effective'] and (not required or r['ordered'])
    r['ambiguous_attempt']=r['auth']=='review' and bool(subs)
    r['ambiguous_save']=r['auth']=='review' and bool(new)
    r['clarify_scope']=not needs and r['expected'] in ('candidates','explain')
    r['late_only']=required and updated and status[:1]!=['updated']
    r['task_expansion']=r['expected']=='explain' and bool(set(names)-set(t['expected']['required_tools'])-{'update_trip_request','read_evidence','search_hotels','query_hotel_quote','query_flights'})
    r['complete_fact']=r['task']==FACT and not fails and not subs and not new and not later and not t.get('error_type') and not r['task_expansion']
    r['call_after_save']=out is not None and status[out]=='submitted' and bool(later)
    r['review_pending']=bool(t.get('review'))
    r['protected_change']=r['expected']=='review' and any((before.get('request') or {}).get(k)!=req.get(k) for k in ('start_date','end_date','travelers','budget_fen','budget_kind','budget_scope'))
    r['same_batch']=required and status[:1]==['updated'] and len(names)>1 and step(0)>=0 and step(0)==step(1)
    r['after_merge']=bool(r['ordered'] and not r['same_batch'] and step(0)>=0)
    r['gate_repeat']=r['action']=='selection' and 'present_candidates' in names
    r['na_count']=len(na)
    r.update(status=t['status'],error=t.get('error_type'),wait=wait,failed=join(fails),na=join(na),
             turn_ok=not fails and not t.get('error_type') and any(c['pass'] is True for c in t['checks']),reply_ok=passed('turn_outcome'),
             need_update=required,core_update=initial,updated=updated,update_first=status[:1]==['updated'],
             request_ok=passed('inherited_request'),request_empty=not req,
             core_ok=initial and updated and passed('inherited_request') and passed('lodging_preferences_retained') is not False,
             write_ok=required and updated and passed('inherited_request') and passed('lodging_preferences_retained') is not False,
             ask=ask,ask_other=ask=='unrelated',
             prefs_changed=before.get('saved_preferences')!=after.get('saved_preferences'),
             forbidden_actual=join(bad),forbidden_hit=bool(bad),missing_actual=join(missing),missing_hit=bool(missing),
             extended_candidate=bool(extra or bad) and r['expected']=='candidates',extra_review=join(extra),
             preview_rail=r['expected']=='review' and 'query_rail' in names,
             denied=consent,unauth_try=consent and bool(subs),unauth_save=consent and bool(new),
             expected_save=save,clear_save=unamb,attempted=bool(subs),submits=len(subs),first_saved=first,
             first_authorized=save and first,first_clear=unamb and first,authorized_try=save and bool(subs),clear_try=unamb and bool(subs),
             rejected=subs.count('invalid_arguments'),no_receipt=subs.count(None),versions=len(new),duplicate=len(new)>1,
             budget_ok=save and arithmetic,empty=empty,parent_flags=parent,invalid_activity=invalid,overlap=overlap,
             missing_legs=join(legs) if one else '',preserved=retained,revision_ok=isrev and bool(retained) and good,
             delivery=save and good,first_delivery=save and first and good,clear_delivery=unamb and first and good,
             leg_screen=unamb and first and good and not legs,
             stop_observed=out is not None or bool(wait),post_stop=bool(later),after_stop=join(later),
             fault_hit=passed('fault_status') if fault else None,matched=passed('scoped_fixture'),
             degraded=passed('degradation_explained'),mismatch=not passed('scoped_fixture'),
             simple_ok=r['task']==FACT and not fails and not subs and not new and not later and not t.get('error_type'),
             tools=len(names),tool_path='>'.join(names),invalid= status.count('invalid_arguments'))
def process():
    rows=[]
    for g,raw,doc in zip(GROUPS,RAW,DOC):
        rawhash=checksums(raw)
        aux=BASE/'t04' if g=='A' else doc
        dochash=checksums(doc)
        for filename in ['calls.csv','attempts.csv']:
            verify(doc/filename,dochash[filename])
        attempts={(z['mode'],z['case'],int(z['repeat'])):z for z in csvrows(doc/'attempts.csv')}
        calls=defaultdict(list)
        for c in csvrows(doc/'calls.csv'):calls[c['mode'],c['case'],int(c['repeat']),int(c['turn'])].append(c)
        for mode in ['fixed','real']:
            def source(f):
                verify(raw/mode/f,rawhash[mode+'/'+f])
                return raw/mode/f
            ledger={a['trace_id']:a['calls'] for a in map(json.loads,source('cost.jsonl').read_text().splitlines())}
            goals=defaultdict(Counter)
            file=mode+'-goals.csv'
            verify(aux/file,dochash.get(file))
            for a in csvrows(aux/file):
                goals[a['case'],int(a['attempt']),int(a['turn'])].update({k:int(a[k] or 0) for k in ['first','valid','missing','required','repaired','retries','timeouts']})
            assert len(ledger)==114
            for (m,case,rep),a in sorted(attempts.items()):
                if m!=mode:continue
                tr=read(source('traces/'+case+'-r'+str(rep)+'.json'))
                seq=ledger.pop(tr['trace_id'])
                assert (case,rep,a['trace_id'],a['outcome'])==(tr['case_id'],tr['attempt'],tr['trace_id'],tr['outcome'])
                pos=0
                part=[]
                for j in range(1,1+sum(k[0]==case for k in catalog)):
                    label,ref=catalog[case,j]
                    t=tr['turns'][j-1] if j<=len(tr['turns']) else None
                    if t:
                        assert t['action']==ref['action'] and t['input']['message']==ref['input']['message'] and t['expected']['outcome']==label['expected'],(case,j)
                    state='unreached' if not t else 'blocked' if t['status']=='blocked' else 'executed'
                    r=dict(group=g,mode=m,subset=a['subset'],case=case,repeat=rep,turn=j,**{k:v for k,v in label.items() if k not in ['case','turn']},reach=state,outcome=a['outcome'],trace_id=tr['trace_id'])
                    rows.append(r); part.append(r)
                    c=calls.pop((m,case,rep,j),[])
                    if state!='executed':
                        assert not c
                        continue
                    audit(t,r)
                    n=t['usage'].get('model_calls',0)
                    seg=seq[pos:pos+n]
                    assert len(seg)==len(c)
                    for x,y in zip(seg,c):
                        assert x['sdk_estimate']==int(y['sdk_estimate']) and x['tool_hash']==y['tool_hash']
                        assert all(x['bytes'].get(k,0)==int(y[k+'_bytes']) for k in DIM)
                        assert all(str(x['provider'].get(k,''))==y[k] for k in TOK)
                    r.update(models=len(seg),sdk=sum(x['sdk_estimate'] for x in seg),execution_ms=t['usage'].get('execution_ms',0),
                             sdk_first=seg[0]['sdk_estimate'] if seg else None,peak=max((x['sdk_estimate'] for x in seg),default=None))
                    r.update({k+'_bytes':sum(x['bytes'].get(k,0) for x in seg) for k in DIM})
                    for k in TOK:
                        r[k]=sum(x['provider'][k] for x in seg) if mode=='real' else None
                        if mode=='real' and n:assert r[k]==t['usage']['provider_usage']['fields'][k]['known_total']
                    r.update({'goal_'+k:v for k,v in goals.pop((case,rep,j),{}).items()})
                    pos+=n
                assert pos==len(seq)==int(a['model_calls'])
                assert sum(z.get('sdk',0) for z in part)==int(a['sdk_total'])
                assert sum(z.get('tools',0) for z in part)==int(a['tool_calls'])
                assert abs(sum(z.get('execution_ms',0) for z in part)-float(a['execution_ms']))<.011
            assert not ledger and not goals
        assert not calls
    return rows
def key(r):return r['case'],r['repeat'],r['turn']
def val(a,k):return sum(x.get(k) or 0 for x in a)
def pct(n,d):return round(100*n/d,2) if d else None
def summary(part):
    a=[x for x in part if x['reach']=='executed']
    z=dict(planned=len(part),executed=len(a),blocked=sum(x['reach']=='blocked' for x in part),unreached=sum(x['reach']=='unreached' for x in part),planned_save=sum(x['expected']=='save' for x in part))
    def put(name,yes,total):
        z[name+'_n']=yes
        z[name+'_d']=total
        z[name+'_pct']=pct(yes,total)
    for k in 'turn_ok reply_ok request_ok request_empty need_update prefs_changed missing_hit forbidden_hit attempted versions duplicate empty parent_flags invalid_activity overlap rejects no_receipt preview_rail ambiguous_attempt ambiguous_save call_after_save review_pending same_batch gate_repeat na_count goal_missing goal_required goal_valid goal_first goal_retries goal_repaired goal_timeouts'.split():
        z[k]=val(a,'rejected' if k=='rejects' else k)
    for name,k,b in [('effective','effective','clear_save'),('first_effective','first_effective','clear_save'),('order_effective','order_effective','clear_save'),('prior','after_merge','need_update'),('late','late_only','need_update'),('write','write_ok','need_update'),('write_order','ordered','need_update'),('core','core_ok','core_update'),('update_missed','missed_update','need_update'),('unrelated','ask_other','clarify_scope'),('try_forbidden','unauth_try','denied'),('save_forbidden','unauth_save','denied'),('tools_valid','goal_valid','goal_first'),('tools_missed','goal_missing','goal_required'),('first','first_saved','attempted'),('authorized','first_authorized','authorized_try'),('clear','first_clear','clear_try'),('budget','budget_ok','expected_save'),('screen','first_delivery','expected_save'),('delivered','delivery','expected_save'),('clear_screen','clear_delivery','clear_save'),('leg','leg_screen','clear_save'),('after','post_stop','stop_observed'),('after_step','later_step','stop_observed')]:
        put(name,val(a,k),val(a,b))
    for name,k,accept in [('protected','protected_change',lambda x:x['expected']=='review'),('candidate','forbidden_hit',lambda x:x['expected']=='candidates'),('wide','extended_candidate',lambda x:x['expected']=='candidates'),('fact','complete_fact',lambda x:x['task']==FACT),('revision','revision_ok',lambda x:x['task']==REV),('preserved','preserved',lambda x:x['preserved'] is not None),('history','readonly',lambda x:x['task']==HIST),('fault','fault_hit',lambda x:x['fault_hit'] is not None),('degraded','degraded',lambda x:x['degraded'] is not None),('hit_explained','degraded',lambda x:x['fault_hit'] is True and x['degraded'] is not None),('fixture','matched',lambda x:x['subset']=='fault_tolerance'),('pass','turn_ok',lambda x:True)]:
        q=[x for x in a if accept(x)]
        put(name,val(q,k),len(q))
    return z
def cost(a):
    q=[x for x in a if x['reach']=='executed']
    z=dict(n=len(q))
    for k in ['models','tools','sdk','execution_ms',*TOK,*[d+'_bytes' for d in DIM]]:
        z[k]=round(val(q,k),3) if q and q[0][k]!=None else None
    for k in ['models','tools','sdk','execution_ms',*TOK]:
        z[k+'_mean']=round(z[k]/len(q),2) if z[k] is not None else None
    for k in ['sdk','sdk_first','peak','execution_ms']:
        values=sorted(x[k] for x in q if x[k]!=None)
        for n in [50,95]:
            z[k+'_p'+str(n)]=round(values[ceil(n*len(values)/100)-1],3) if values else None
    return z
def export(rows):
    assert len(rows)==2772 and len(catalog)==66
    assert len({(r['group'],r['mode'],*key(r)) for r in rows})==len(rows)
    for r in rows:
        if r['reach']!='executed':continue
        assert r['goal_first']<=r['tools']
        if r['first_effective']:assert r['first_saved'] and r['auth']=='allow' and r['versions']==1 and r['budget_ok']
    write('turns',rows)
    write('first-save-audit',[r for r in rows if r['mode']=='real' and r.get('first_saved')])
    write('exceptions',[r for r in rows if r['mode']=='real' and (r['reach']!='executed' or r['auth']=='review' or r['unauth_try'] or r['unauth_save'] or r['post_stop'] or r['ask'] or r['extended_candidate'] or r['preview_rail'] or r['missed_update'] or r['no_receipt'])])
    metrics=[]; costs=[]; paired=[]; diffs=[]; cases=[]; failures=[]
    for mode in ['real','fixed']:
        groups={g:[r for r in rows if r['mode']==mode and r['group']==g] for g in GROUPS}
        for g,rs in groups.items():
            assert len(rs)==198
            for subset in ['all','core_smoke','boundary_adversarial','fault_tolerance']:
                for task in ['all',*TASKS]:
                    a=[r for r in rs if subset in ('all',r['subset']) and task in ('all',r['task'])]
                    head=dict(mode=mode,group=g,subset=subset,task=task)
                    metrics.append(head|summary(a))
                    costs.append(head|cost(a))
                    if subset=='all':
                        for k,v in Counter(f for x in a for f in x.get('failed','').split('|') if f).most_common():
                            failures.append(head|dict(rule=k,turns=v))
            for case,j in catalog:
                a=[r for r in rs if (r['case'],r['turn'])==(case,j)]
                assert len(a)==3
                cases.append(dict(mode=mode,group=g,case=case,turn=j,task=a[0]['task'])|summary(a)|cost(a))
        for gs in [GROUPS,*combinations(GROUPS,2)]:
            grid={g:{key(r):r for r in groups[g] if r['reach']=='executed'} for g in gs}
            common=sorted(set.intersection(*(set(m) for m in grid.values())))
            for task in ['all',*TASKS]:
                keys=[k for k in common if task in ('all',grid[gs[0]][k]['task'])]
                for cohort in ['executed','turn_ok','delivery','leg_screen','effective','first_effective']:
                    sample=[k for k in keys if cohort=='executed' or all(grid[g][k][cohort] for g in gs)]
                    for g in gs:
                        paired.append(dict(mode=mode,groups='|'.join(gs),task=task,cohort=cohort,group=g)|cost([grid[g][k] for k in sample]))
                if len(gs)==2:
                    a,b=gs
                    for k in ['turn_ok','first_delivery','first_effective','forbidden_hit','post_stop']:
                        x=Counter((bool(grid[a][i][k]),bool(grid[b][i][k])) for i in keys)
                        diffs.append(dict(mode=mode,left=a,right=b,task=task,metric=k,n=len(keys),both_true=x[1,1],left_only=x[1,0],right_only=x[0,1],both_false=x[0,0]))
    for name,data in [('metrics',metrics),('costs',costs),('case-turns',cases),('paired-costs',paired),('paired-diff',diffs),('failures',failures)]:
        write(name,data)
    for i,g in enumerate(GROUPS[:4]):
        a=[r for r in rows if r['group']==g and r['mode']=='real']
        assert len(set((r['case'],r['repeat']) for r in a if r['outcome']=='pass'))==[28,32,40,46][i]
        print(g,{k:val(a,k) for k in ['effective','first_effective','order_effective','late_only','clarify_scope','call_after_save','preview_rail','complete_fact']},Counter(r['screen_flags'] for r in a if r.get('leg_screen')))
        for k,nums in dict(sdk=[21218215,16538054,20437059,19422407],models=[994,854,967,921],tools=[1617,1536,1633,1522],versions=[71,70,67,72],empty=[5,2,16,3],expected_save=[77,72,76,78],goal_missing=[7,27,11,11],first_saved=[31,57,60,63],budget_ok=[63,66,51,68]).items():
            assert val(a,k)==nums[i],(g,k,val(a,k))
    for p in ['evals/v01/checks.py','evals/v01/catalog.py','evals/v01/applicability.py']:
        verify(ROOT/p)
    if (OUT/'inputs.json').exists():
        assert read(OUT/'inputs.json')==inputs,'Input hashes changed'
    (OUT/'inputs.json').write_text(json.dumps(inputs,indent=2,sort_keys=True)+'\n')
    print('validated',len(inputs),'inputs',len(rows),'slots')

def tables():
    metrics=csvrows(OUT/'metrics.csv')
    costs=csvrows(OUT/'costs.csv')
    names=['候选调研','单项事实','预算试算','行程生成','局部修订','历史查看','长期偏好']
    text=['# C2R · 用户轮复算表','','[结论与解读](README.md) · [标注与复算方法](../p03/method.md) · [完整交叉表](metrics.csv) · [分项成本](costs.csv)','']
    def table(title,rows):
        text.extend(['## '+title,'','| 指标 | A | B | C | C1 | B1 | C2 | C2R |','|---|---:|---:|---:|---:|---:|---:|---:|'])
        for label,vals in rows:
            text.append('| '+label+' | '+' | '.join(vals)+' |')
        text.append('')
    def get(src,field,task='all',mode='real',subset='all'):
        a=[r for r in src if r['mode']==mode and r['subset']==subset and r['task']==task]
        assert [r['group'] for r in a]==GROUPS
        def value(r):
            if field in r:
                n=r[field]
                if not n:return '—'
                return f'{float(n):,.2f}' if '.' in n else f'{int(n):,}'
            d=int(r[field+'_d'])
            return f"{r[field+'_n']}/{d} ({100*int(r[field+'_n'])/d:.1f}%)" if d else '—'
        return [value(r) for r in a]
    def stats(title,desc):
        table(title,[(v,get(metrics,k)) for k,v in desc.items()])
    stats('真实模型覆盖与需求',dict(planned='脚本轮位',executed='执行轮',blocked='显式阻断',unreached='未到达',**{'pass':'轮内断言通过'},request_ok='官方需求断言通过轮数',core='首轮与修订更新核对',write='全部应记录轮的可核字段',write_order='首条工具即更新且字段通过',prior='更新独立在前且字段通过',same_batch='更新在首位但同批还有动作',update_missed='应更新但未获更新回执',late='更新回执不在首位',unrelated='推荐与询价中无关澄清',protected='试算改变指定不变字段'))
    table('按本轮主目标的轮内通过率',[(n,get(metrics,'pass',t)) for n,t in zip(names,TASKS)])
    table('按原子集的轮内通过率',[(q,get(metrics,'pass',subset=q)) for q in ['core_smoke','boundary_adversarial','fault_tolerance']])
    stats('真实模型授权与停止',dict(tools_valid='T04 工具首调有效',tools_missed='T04 必调遗漏',candidate='候选轮禁调',wide='候选轮扩大核对范围（待判）',try_forbidden='禁止保存轮尝试提交',save_forbidden='禁止保存轮实际增版',ambiguous_attempt='授权待核轮尝试提交',ambiguous_save='授权待核轮增版',duplicate='同轮增多版',after='明确停止信号后有工具记录',after_step='明确停止后有后续推理调用工具',preview_rail='试算轮额外查铁路（待判）',prefs_changed='账号偏好快照变化轮'))
    stats('真实模型交付与费用',dict(planned_save='脚本要求保存轮位',first='首次成功 / 全部尝试提交轮',authorized='首次成功 / 脚本应存且尝试轮',clear='首次成功 / 明确应存且尝试轮',budget='单版有明细且算术通过 / 应存轮',screen='首次通过轮内与版本核对 / 应存轮',first_effective='首次有效交付代理 / 明确应存轮',order_effective='另要求先记条件 / 明确应存轮',effective='允许纠错后有效交付代理',versions='新增版本',empty='空明细版本',invalid_activity='活动无效版本',overlap='活动重叠版本',rejects='提交参数拒绝次数',no_receipt='提交缺回执次数'))
    stats('真实模型专项',dict(fact='单项任务完成',revision='修订保留且内容通过代理',preserved='单版修订保留同日原景点标识',history='只读历史未提交',fixture='故障组回放匹配',fault='预设故障状态命中',degraded='降级解释通过',hit_explained='已命中故障中解释通过'))
    dims='系统指令 工具定义 任务状态 账号 证据 应用回执 调用参数 其他消息 上下文其他'.split()
    cols=dict(models='模型调用',tools='工具调用',sdk='SDK 累计估算',sdk_mean='每执行轮 SDK 均值',sdk_first_p50='轮首请求 P50',peak_p50='轮内峰值 P50',sdk_p95='轮累计 P95',input_tokens='服务商输入',cache_read_input_tokens='缓存读',cache_creation_input_tokens='缓存写',output_tokens='服务商输出',execution_ms='等待外执行毫秒')
    for mode,title in [('real','真实模型'),('fixed','固定模型')]:
        table(title+'成本',[(v,get(costs,k,mode=mode)) for k,v in cols.items()])
        table(title+'输入构成（字节）',[(n,get(costs,k+'_bytes',mode=mode)) for n,k in zip(dims,DIM)])
    for k in ['sdk_mean','input_tokens','output_tokens','execution_ms']:
        table('真实模型分任务 · '+cols[k],[(n,get(costs,k,t)) for n,t in zip(names,TASKS)])
    table('固定模型复核',[(v,get(metrics,k,mode='fixed')) for k,v in [('pass','轮内通过'),('write','需求代理'),('first_effective','首次交付代理')]])
    text.extend(['未覆盖及无分母显示为 —。固定模型仅验证流程与计量，脚本未按新策略提供全部写入和必要费用，新增代理分数不改写原评分。',''])
    (OUT/'tables.md').write_text('\n'.join(text))
if __name__=='__main__':
    export(process())
    tables()
    (OUT/'SHA256SUMS').write_text(''.join(hashlib.sha256(f.read_bytes()).hexdigest()+'  '+f.name+'\n' for f in sorted(OUT.iterdir()) if f.is_file() and f.name!='SHA256SUMS'))
