"""LEOPARTS: owner-approved TWO narrow group negatives, 2026-12-01.

Targets only:
 - DQ200 with-board group 5826183946: exact "контрактные запчасти кемерово"
 - DQ200 general group 5828476541: exact "масло +в мехатроник dsg 7 цена"

No campaign negatives, keyphrases, ads, budgets, targeting or conversion edits.
Separate durable check/apply; each adgroup.update intent is persisted before call.
Never blindly retry a failed/uncertain mutation. Readback verifies entire
unrelated campaign, group, ad, and keyword configuration unchanged.
"""
import argparse,copy,hashlib,json,os,sys,subprocess
from pathlib import Path
from datetime import datetime,timezone
from direct_mass_negatives_apply_20261120 import Client,phrases,stable,atomic_save
import direct_semantics_narrow_20261130 as old
import direct_two_groups_parts_negatives_20261122 as writer
from direct_semantic_filter_20261124 import overlap,tokens,cost,PROTECTED
ROOT=Path(__file__).resolve().parents[2]
CID=716316525
ONE=5826183946
TWO=5828476541
EXPECTED={
  ONE:('DQ200 | Мехатроники с платой | Поиск','"контрактные запчасти кемерово"'),
  TWO:('DQ200 | Мехатроники общий запрос | Поиск','"масло +в мехатроник dsg 7 цена"')
}
JOURNAL=Path('data/direct_semantics_20261201/two_narrow_negatives.json')
SOURCE=Path('data/direct_traffic_quality/2026-11-30-46477682641/query_goals.json')
PROTECT=PROTECTED+[
  'купить мехатроник dq200 без платы','мехатроник dsg7 dq200 с платой купить',
  'мехатроник dq200 с платой D купить','мехатроник dsg 7 dq200 купить',
  'плата мехатроника 0am927769d купить','плата мехатроника dq200 купить',
  'гидроаккумулятор мехатроника dq200 купить',
  'мехатроник DSG7 dq200 с платой кемерово',
  'контрактный мехатроник dsg 7 купить кемерово',
  'мехатроник dq200 цена','ремкомплект мехатроника dq200',
  'масло DSG7 DQ200 фильтр купить','автомасло DSG7 купить',
  'как снимается мехатроник ауди а3'
]

def check(ok,msg):
    if not ok:raise RuntimeError(msg)
def h(x):
    return hashlib.sha256(json.dumps(stable(x),sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def stamp():return datetime.now(timezone.utc).isoformat()
def persist(j):
    j['updated_utc']=stamp()
    atomic_save(JOURNAL,j)
    subprocess.run(['bash','.github/scripts/save_data.sh',str(JOURNAL)],
        check=True,timeout=160)
    print('TWO_NEGATIVES',j['status'],
          {str(k):v.get('status') for k,v in j.get('phases',{}).items()},flush=True)
def selected(s,gid):
    a=[x for x in s['groups'] if x['Id']==gid]
    check(len(a)==1 and a[0]['Name']==EXPECTED[gid][0],'Exact group differs: '+str(gid))
    return a[0]
def scoped(s):
    return {str(gid):phrases(selected(s,gid)) for gid in EXPECTED}
def protected(s):
    x=copy.deepcopy(s)
    for g in x['groups']:
        if g['Id'] in EXPECTED:g.pop('NegativeKeywords',None)
    return h(x)
def read():
    return old.snapshot(Client('check'))
def current_sources():
    d=json.loads(SOURCE.read_text(encoding='utf-8'))
    check(d.get('rows') and d.get('attribution')=='LC','Latest query attribution missing')
    observed={}
    queries={
     ONE:'контрактные запчасти кемерово',
     TWO:'масло в мехатроник dsg 7 цена',
    }
    for gid,query in queries.items():
        hits=[x for x in d['rows'] if x.get('Date')=='2026-11-30' and
              x.get('Query')==query and str(x.get('AdGroupId'))==str(gid)]
        check(len(hits)==1,'Observed paid Direct query missing: '+query)
        x=hits[0]
        check(int(x['Clicks'])>=1 and float(x['Cost'])>0,
              'Target query was not a paid search query')
        values=[x.get('Conversions_'+str(y)+'_LC') for y in
                (675487735,682257540,685988392,675272284,675506966,675507028,686020680)]
        check(all(v in ('--','0','0.00',None) for v in values),
              'Target query now has an attributed conversion: re-review before blocking')
        observed[str(gid)]={'query':query,'date':x['Date'],'clicks':int(x['Clicks']),
                            'cost_rub':float(x['Cost']),
                            'criterion_type':x['CriterionType'],
                            'purchase_goal_682257540':x.get('Conversions_682257540_LC')}
    # Explicitly retain this ambiguity: information-seeking query had one
    # recorded goal but no purchase, so never block automatically.
    risky=[x for x in d['rows'] if x.get('Query')=='как снимается мехатроник ауди а3'
           and x.get('Date')=='2026-11-30' and str(x.get('AdGroupId'))==str(TWO)]
    check(len(risky)==1 and risky[0].get('Conversions_675487735_LC')=='1' and
          risky[0].get('Conversions_682257540_LC') in ('--','0',None),
          'Audi A3 goal attribution changed: hold protection')
    return observed,{'query':risky[0]['Query'],
        'clicks':int(risky[0]['Clicks']),'cost_rub':float(risky[0]['Cost']),
        'goal_675487735':risky[0].get('Conversions_675487735_LC'),
        'purchase_goal_682257540':risky[0].get('Conversions_682257540_LC'),
        'decision':'DO_NOT_EXCLUDE'}
def plans(s):
    neg=scoped(s)
    c=phrases(s['campaign'])
    check(len(c)==697,'Campaign negatives differ from latest source: no updates')
    check(len(set(c))==len(c),'Duplicate campaign negatives')
    check(len(s['keywords'])==272 and len(s['ads'])==8 and len(s['groups'])==6,
          'Structure changed')
    data={}
    for gid,(name,phrase) in EXPECTED.items():
        key=str(gid)
        oldphrases=neg[key]
        check(len(oldphrases)==(2 if gid==ONE else 5),
              'Group negative count changed in '+name)
        check(len(set(oldphrases))==len(oldphrases),
              'Repeated exclusions in '+name)
        check(phrase not in oldphrases,
              'Target exclusion already exists; no blind reapply')
        check(len(phrase.split())<=7 and 1<=len(tokens(phrase))<=7,
              'Invalid negative-phrase token limit')
        check(phrase.startswith('"') and phrase.endswith('"'),
              'Scoped exact-match quotes required')
        check(phrase.count('"')==2,
              'Unexpected quotation mark')
        collisions=[k['Keyword'] for k in s['keywords']
                    if k['AdGroupId']==gid and k['Keyword']!='---autotargeting'
                    and overlap(phrase,k['Keyword'])]
        protected_collisions=[q for q in PROTECT if overlap(phrase,q)]
        check(not collisions and not protected_collisions,
              'Would block protected product phrase: '+str(collisions+protected_collisions))
        sample={
          ONE:'контрактные запчасти кемерово',
          TWO:'масло в мехатроник dsg 7 цена'
        }[gid]
        check(overlap(phrase,sample),
              'Local simulation does not match observed bad query')
        check(not overlap(phrase,'купить мехатроник dsg7 dq200 с платой'),
              'Potential collision with buyer phrase')
        proposed=oldphrases+[phrase]
        check(cost(proposed)<4000,'Too many group negative characters')
        data[key]={'group_name':name,'before':oldphrases,'addition':phrase,
                   'after':proposed,'before_count':len(oldphrases),
                   'after_count':len(proposed),'protected_collisions':0}
    return data
def verifies(after,before,desired):
    if protected(after)!=protected(before):return False
    actual=scoped(after)
    return all(actual[key]==terms for key,terms in desired.items())
def apply_one(gid,new_terms):
    req={'AdGroups':[{'Id':gid,'NegativeKeywords':{'Items':new_terms}}]}
    # This writer allows only the exact provided API payload, once; reset only
    # after a VERIFIED earlier completed write, never after uncertain failure.
    writer.SENT=False
    writer.UPDATE=req
    result=writer.api('adgroups','update',req)
    rows=result.get('UpdateResults',[])
    check(len(rows)==1 and rows[0].get('Id')==gid and not rows[0].get('Errors'),
          'AdGroups.update returned error or different ID')
    return {'result_id':gid,
      'warning_codes':[x.get('Code') for x in rows[0].get('Warnings',[])]}
def check_mode():
    j={'operation':'LEOPARTS_20261201_TWO_NARROW','status':'checking',
       'mode':'read_only','started_utc':stamp(),'campaign_id':CID,
       'owner_authorized':True,'external_mutations':0}
    s=read()
    j['plan']=plans(s)
    evidence,audi=current_sources()
    j.update(observed_paid=evidence,information_goal_protected=audi,
             baseline_protected_hash=protected(s),
             baseline_campaign_negative_hash=h(phrases(s['campaign'])),
             baseline_adgroups_negatives=scoped(s),
             baseline_protected_counts={'ads':len(s['ads']),'keywords':len(s['keywords']),
                   'groups':len(s['groups']),'campaign_negative_count':len(phrases(s['campaign']))},
             status='checked_ready',planned_targets=list(EXPECTED.keys()))
    persist(j)
    return j
def apply_mode():
    check(JOURNAL.exists(),'Check phase has not been completed')
    j=json.loads(JOURNAL.read_text(encoding='utf-8'))
    check(j.get('status')=='checked_ready' and
          j.get('operation')=='LEOPARTS_20261201_TWO_NARROW',
          'No verified preflight or previous uncertain submission')
    s=read()
    check(j['plan']==plans(s) and
          j['baseline_protected_hash']==protected(s) and
          j['baseline_campaign_negative_hash']==h(phrases(s['campaign'])) and
          j['baseline_adgroups_negatives']==scoped(s),
          'Preflight drift: advertising unchanged, no writes')
    current_sources()
    j.update(status='apply_prepared',mode='apply',phases={},
       started_apply_utc=stamp(),external_mutations=0,
       rollback_policy='After uncertainty, verify live state; remove only exact added group phrase if and only if proved wrong, do not rollback other changes.')
    persist(j)
    expected={key:terms.copy() for key,terms in j['baseline_adgroups_negatives'].items()}
    err=None
    for gid in (ONE,TWO):
        key=str(gid)
        before=current=read()
        check(verifies(before,s,expected),
              'Concurrent modification before group update: '+key)
        intent={'status':'intent_persisted','group_id':gid,
            'new_exclusion':j['plan'][key]['addition'],
            'before_count':len(expected[key]),
            'target_count':len(j['plan'][key]['after']),
            'started_at':stamp()}
        j['phases'][key]=intent
        j['status']='apply_in_progress'
        persist(j)
        try:
            intent['api_result']=apply_one(gid,j['plan'][key]['after'])
        except Exception as exc:
            intent['error_type']=type(exc).__name__
        try:
            after=read()
            desired={x:y.copy() for x,y in expected.items()}
            desired[key]=j['plan'][key]['after']
            confirmed=verifies(after,s,desired)
            intent['live_readback']={'verified':confirmed,
                'actual_terms':len(scoped(after)[key]),
                'addition_present':j['plan'][key]['addition'] in scoped(after)[key],
                'all_other_fields_unchanged':protected(after)==protected(s)}
            if not confirmed:
                intent['status']='unverified_do_not_retry'
                err='Post-update readback mismatch for group '+key
                persist(j)
                break
            intent['status']='applied_verified'
            intent['finished_at']=stamp()
            expected=desired
            j['external_mutations']+=1
            persist(j)
        except Exception as exc:
            intent['status']='readback_failed_do_not_retry'
            intent['readback_error_type']=type(exc).__name__
            err='API readback failed for group '+key
            persist(j)
            break
    if err:
        j.update(status='blocked_or_partial',error=err,finished_utc=stamp())
        persist(j);raise SystemExit(1)
    last=read()
    valid=verifies(last,s,{key:j['plan'][key]['after'] for key in j['plan']})
    j.update(status='applied_verified' if valid else 'final_unverified',
      finished_utc=stamp(),final_verification={
        'both_terms_present':valid,
        'target_group_negative_counts':{k:len(v) for k,v in scoped(last).items()},
        'campaign_negative_count':len(phrases(last['campaign'])),
        'all_untargeted_fields_unchanged':protected(last)==protected(s),
        'ads_unchanged':h(last['ads'])==h(s['ads']),
        'keywords_unchanged':h(last['keywords'])==h(s['keywords']),
        'budget_strategy_unchanged':h(last['campaign'])==h(s['campaign'])},
      protected_information_query=j['information_goal_protected'])
    persist(j)
    if not valid:raise SystemExit(1)
def main():
    check(os.environ.get('GITHUB_REF')=='refs/heads/main','Main only')
    p=argparse.ArgumentParser()
    p.add_argument('--mode',choices=('check','apply'),required=True)
    mode=p.parse_args().mode
    if mode=='check':
        check(not JOURNAL.exists(),'Existing operation journal: do not overwrite prior attempt')
        check_mode()
    else:apply_mode()
if __name__=='__main__':main()
