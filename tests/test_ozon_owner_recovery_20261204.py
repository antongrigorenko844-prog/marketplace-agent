from copy import deepcopy
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import ozon_control_guard as guard
import ozon_owner_recovery_20261204 as recovery
from ozon_promo_batch import scope_digest,validate_approved_plan

def legacy_fixture():
    items=[];fixed=list(recovery.FIXED_SCOPE.items())
    for i in range(96):
        sku,pid=(fixed[i][0],fixed[i][1]['product_id']) if i<4 else ('ExactSKU-'+str(i),10000+i)
        group='A' if i<9 else 'B' if i<38 else 'C'
        target=1100 if group=='A' else 1000 if group=='B' else 900
        items.append({'sku':sku,'product_id':pid,'strategy_code':group,'before_price':1000,
            'target_price':target,'experiment_floor_rub':target,'allowed_action_ids':[12345],
            'approved_actions':[{'action_id':12345}],'initial_verified':None,'last_verified':None,'requests':[]})
    plan={'schema_version':1,'decision_id':guard.LEGACY_DECISION_ID,'approved':True,'enabled':True,
        'approvalReference':'Fixture owner approval','approval_scope':'96 exact fixture rows','source':{},'items':items}
    plan['scope_sha256']=scope_digest(plan);validate_approved_plan(plan);return plan

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();root=Path(self.temp.name)
        self.plan=recovery.build_approved_plan('Owner requested restore historical prices on 2026-12-04.')
        self.paths=[patch.object(guard,'PLAN_PATH',root/'legacy.json'),patch.object(guard,'BF4_PATH',root/'absent-pilot.json'),patch.object(guard,'RECOVERY_PATH',root/'recovery.json')]
        for p in self.paths:p.start()
        guard.PLAN_PATH.write_text(json.dumps(legacy_fixture()))
        guard.RECOVERY_PATH.write_text(json.dumps(self.plan))
    def tearDown(self):
        for p in reversed(self.paths):p.stop()
        self.temp.cleanup()
    def observation(self,sku):
        return {'decision_id':recovery.DECISION_ID,'verified':True,'source':'fixture exact API readback',
            'observed_at':datetime.now(timezone.utc).isoformat(),'fields':recovery.expected_before_fields(sku)}
    def runtime(self,sku):return recovery.recorded_runtime(self.plan,sku,self.observation(sku))
    def test_all_four_exact_restorations_permitted_once(self):
        for sku in recovery.FIXED_SCOPE:
            with self.subTest(sku=sku):
                runtime,record=self.runtime(sku)
                with guard.approved_request(recovery.DECISION_ID,sku,record['request_id'],plan=runtime):
                    d=guard.prepare_request(record['path'],record['payload']);self.assertTrue(d.permitted)
                    self.assertEqual(d.payload,record['payload'])
                    with self.assertRaises(guard.OzonControlError):guard.prepare_request(record['path'],record['payload'])
    def test_legacy_control_and_supersession_remain(self):
        for sku in recovery.FIXED_SCOPE:
            self.assertEqual(guard.superseding_decision(guard.LEGACY_DECISION_ID,sku),recovery.DECISION_ID)
            d=guard.prepare_request('/v1/product/import/prices',{'prices':[{'offer_id':sku,'price':'1'}]})
            self.assertIsNone(d.payload);self.assertEqual(len(d.skipped),1)
        d=guard.prepare_request('/v1/product/import/prices',{'prices':[{'offer_id':'ExactSKU-4','price':'1'}]})
        self.assertIsNone(d.payload)
        d=guard.prepare_request('/v1/product/import/prices',{'prices':[{'offer_id':'UNMANAGED','price':'1'}]})
        self.assertIsNotNone(d.payload);self.assertFalse(d.permitted)
    def test_unrelated_sku_cannot_get_recovery_permit(self):
        with self.assertRaises(guard.OzonControlError):
            with guard.approved_request(recovery.DECISION_ID,'ExactSKU-4','bad',plan=self.plan):pass
    def test_current_price_minimum_oldprice_flags_and_currency_fenced(self):
        sku='0AM325467J'
        for key,value in [('price',1842),('min_price',0),('old_price',3501),('auto_action_enabled',True),('auto_add_to_ozon_actions_list_enabled',True),('currency_code','USD')]:
            with self.subTest(key=key):
                obs=self.observation(sku);obs['fields'][key]=value
                with self.assertRaises(ValueError):recovery.recorded_runtime(self.plan,sku,obs)
    def test_stale_or_unverified_observation_rejected(self):
        sku='0AM325467J';obs=self.observation(sku)
        obs['observed_at']=(datetime.now(timezone.utc)-timedelta(minutes=6)).isoformat()
        with self.assertRaises(ValueError):recovery.recorded_runtime(self.plan,sku,obs)
        obs=self.observation(sku);obs['verified']=False
        with self.assertRaises(ValueError):recovery.recorded_runtime(self.plan,sku,obs)
    def test_wrong_payload_pid_target_extra_sku_or_action_rejected(self):
        sku='0AM325467J';runtime,record=self.runtime(sku)
        bads=[]
        for key,value in [('product_id',123),('price','1849'),('min_price','0'),('old_price','0')]:
            payload=deepcopy(record['payload']);payload['prices'][0][key]=value;bads.append(payload)
        payload=deepcopy(record['payload']);payload['prices'].append(deepcopy(payload['prices'][0]));bads.append(payload)
        for payload in bads:
            with guard.approved_request(recovery.DECISION_ID,sku,record['request_id'],plan=runtime):
                with self.assertRaises(guard.OzonControlError):guard.prepare_request(record['path'],payload)
        altered=deepcopy(runtime);item=next(x for x in altered['items'] if x['sku']==sku);item['requests'][0]['operation']='timer';item['requests'][0]['path']='/v1/product/action/timer/update'
        with self.assertRaises(guard.OzonControlError):
            with guard.approved_request(recovery.DECISION_ID,sku,record['request_id'],plan=altered):pass
    def test_changed_persisted_scope_or_removed_approval_rejected(self):
        sku='0AM325467J';runtime,record=self.runtime(sku)
        bad=deepcopy(self.plan);bad['items'][0]['target_price']=1851;bad['scope_sha256']=scope_digest(bad)
        guard.RECOVERY_PATH.write_text(json.dumps(bad))
        with self.assertRaises(guard.OzonControlError):
            with guard.approved_request(recovery.DECISION_ID,sku,record['request_id'],plan=runtime):pass
        guard.RECOVERY_PATH.unlink()
        with self.assertRaises(guard.OzonControlError):
            with guard.approved_request(recovery.DECISION_ID,sku,record['request_id'],plan=runtime):pass
    def test_persisted_approval_removed_during_permit_is_rejected(self):
        sku='0AM325467J';runtime,record=self.runtime(sku)
        with guard.approved_request(recovery.DECISION_ID,sku,record['request_id'],plan=runtime):
            guard.RECOVERY_PATH.unlink()
            with self.assertRaises(guard.OzonControlError):guard.prepare_request(record['path'],record['payload'])

if __name__=='__main__':unittest.main()
