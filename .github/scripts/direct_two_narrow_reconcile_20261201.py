"""Reconcile already-applied first negative after API reordered group items;
complete ONLY the second DQ200 general group negative, without retrying first.

Separate journal and independent readback, owner-approved 2026-12-01.
"""
from __future__ import annotations
import argparse,collections,json,os,sys,subprocess
from pathlib import Path
from datetime import datetime,timezone
import direct_two_narrow_20261201 as initial
import direct_two_groups_parts_negatives_20261122 as writer
from direct_mass_negatives_apply_20261120 import atomic_save,phrases
ROOT=Path(__file__).resolve().parents[2]
JOURNAL=Path('data/direct_semantics_20261201/two_narrow_reconciliation.json')
PREVIOUS=Path('data/direct_semantics_20261201/two_narrow_negatives.json')
A=initial.ONE
B=initial.TWO
def check(ok,msg):
    if not ok:raise RuntimeError(msg)
def stamp():return datetime.now(timezone.utc).isoformat()
def save(j):
    j['updated_utc']=stamp()
    atomic_save(JOURNAL,j)
    subprocess.run(['bash','.github/scripts/save_data.sh',str(JOURNAL)],check=True,timeout=160)
    print('RECONCILE_TWO_NEGATIVES',j['status'],flush=True)
def match(x,y):
    return collections.Counter(x)==collections.Counter(y) and len(x)==len(y)
def observation(s,old):
    current=initial.scoped(s)
    plan=old['plan']
    frozen=initial.protected(s)==old['baseline_protected_hash']
    camp_hash=initial.h(phrases(s['campaign']))==old['baseline_campaign_negative_hash']
    first=match(current[str(A)],plan[str(A)]['after'])
    second_unchanged=match(current[str(B)],plan[str(B)]['before'])
    second_done=match(current[str(B)],plan[str(B)]['after'])
    return {'protected_fields_unchanged':frozen,'campaign_negatives_unchanged':camp_hash,
            'first_group_contains_exact_requested_negative':first,
            'first_group_current':current[str(A)],'first_group_requested':plan[str(A)]['after'],
            'second_group_unchanged':second_unchanged,
            'second_group_applied':second_done,
            'second_group_current':current[str(B)],
            'second_group_requested':plan[str(B)]['after']}
def check_mode():
    check(not JOURNAL.exists(),'Earlier reconciliation journal exists: no implicit retries')
    old=json.loads(PREVIOUS.read_text(encoding='utf-8'))
    check(old.get('operation')=='LEOPARTS_20261201_TWO_NARROW' and
          old.get('status')=='blocked_or_partial' and
          old.get('phases',{}).get(str(A),{}).get('live_readback',{}).get('addition_present') is True and
          str(B) not in old.get('phases',{}),
          'Prior operation not the expected stopped-after-first attempt')
    before=initial.read()
    d=observation(before,old)
    check(d['protected_fields_unchanged'] and d['campaign_negatives_unchanged'] and
          d['first_group_contains_exact_requested_negative'] and
          d['second_group_unchanged'],
          'Unexpected data change; no second write')
    check(not match(d['first_group_current'],old['plan'][str(A)]['before']),
          'First group may not have been applied')
    check(not d['second_group_applied'],'Second group already applied; no writes')
    report={'operation':'LEOPARTS_20261201_RECONCILE_SECOND','status':'checked_ready',
         'owner_approved':True,'started_utc':stamp(),
         'first_group_readback_exact_set':True,
         'first_group_list_order_differs':d['first_group_current']!=d['first_group_requested'],
         'second_group_before_size':len(d['second_group_current']),
         'second_group_add':old['plan'][str(B)]['addition'],
         'second_group_target':old['plan'][str(B)]['after'],
         'before_protected_hash':initial.protected(before),
         'before_campaign_negative_hash':initial.h(phrases(before['campaign'])),
         'before_first_set':sorted(d['first_group_current']),
         'before_second_set':sorted(d['second_group_current']),
         'readback_evidence':{k:v for k,v in d.items() if k not in ('first_group_current','first_group_requested',
             'second_group_current','second_group_requested')},
         'direct_writes':0}
    save(report)
def apply_mode():
    report=json.loads(JOURNAL.read_text(encoding='utf-8'))
    old=json.loads(PREVIOUS.read_text(encoding='utf-8'))
    check(report['status']=='checked_ready' and report['operation']=='LEOPARTS_20261201_RECONCILE_SECOND',
          'A prior attempt exists or checked state missing')
    snapshot=initial.read()
    d=observation(snapshot,old)
    check(d['protected_fields_unchanged'] and d['campaign_negatives_unchanged'] and
          d['first_group_contains_exact_requested_negative'] and d['second_group_unchanged'] and
          initial.protected(snapshot)==report['before_protected_hash'] and
          initial.h(phrases(snapshot['campaign']))==report['before_campaign_negative_hash'] and
          sorted(d['first_group_current'])==report['before_first_set'] and
          sorted(d['second_group_current'])==report['before_second_set'],
          'Preflight drift, stopped without write')
    report.update(status='second_group_intent_persisted',started_apply_utc=stamp(),
                  second_group_id=B,second_group_expected_count=len(report['second_group_target']),
                  direct_writes=0)
    save(report)
    api_error=None
    try:
        req={'AdGroups':[{'Id':B,'NegativeKeywords':{'Items':report['second_group_target']}}]}
        writer.UPDATE=req
        writer.SENT=False
        response=writer.api('adgroups','update',req)
        rs=response.get('UpdateResults',[])
        check(len(rs)==1 and rs[0].get('Id')==B and not rs[0].get('Errors'),
              'API did not acknowledge exact group update')
        report['api_result']={'id':B,'warning_codes':[x.get('Code') for x in rs[0].get('Warnings',[])]}
    except Exception as ex:
        report['api_error_type']=type(ex).__name__
        api_error='unverified API write'
    after=None
    try:
        after=initial.read()
        evidence=observation(after,old)
        success=(evidence['protected_fields_unchanged'] and evidence['campaign_negatives_unchanged'] and
                 evidence['first_group_contains_exact_requested_negative'] and
                 evidence['second_group_applied'] and
                 not evidence['second_group_unchanged'])
        report['readback']={k:v for k,v in evidence.items() if k not in
              ('first_group_current','first_group_requested','second_group_current','second_group_requested')}
        report['readback']['first_group_negatives']=evidence['first_group_current']
        report['readback']['second_group_negatives']=evidence['second_group_current']
        report['readback']['all_verified']=success
        report['status']='applied_verified' if success else 'unverified_do_not_retry'
        report['direct_writes']=1 if success else 0
    except Exception as ex:
        report['status']='readback_failed_do_not_retry'
        report['readback_error_type']=type(ex).__name__
    report['finished_utc']=stamp()
    save(report)
    if report['status']!='applied_verified':
        raise SystemExit(1)
def main():
    check(os.getenv('GITHUB_REF')=='refs/heads/main','Main only')
    p=argparse.ArgumentParser()
    p.add_argument('--mode',choices=['check','apply'],required=True)
    a=p.parse_args()
    if a.mode=='check':check_mode()
    else:apply_mode()
if __name__=='__main__':main()
