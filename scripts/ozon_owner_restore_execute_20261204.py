#!/usr/bin/env python3
"""Restore the four historical prices explicitly requested by the owner."""
from __future__ import annotations
import argparse
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import ozon_client
import ozon_control_guard as guard
import ozon_owner_recovery_20261204 as recovery

FIELDS = ('price', 'min_price', 'old_price', 'currency_code', 'auto_action_enabled', 'auto_add_to_ozon_actions_list_enabled')
BASE = ROOT / 'data/ozon_owner_recovery_20261204'

def now():
    return datetime.now(timezone.utc).isoformat()

def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    with temporary.open('w', encoding='utf-8') as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write('\n')
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)

def number(value):
    return Decimal(str(value))

def exact_read(sku):
    rows = ozon_client.get_prices_and_stocks([sku])
    if len(rows) != 1 or rows[0].get('offer_id') != sku or int(rows[0].get('product_id', 0)) != recovery.FIXED_SCOPE[sku]['product_id']:
        raise ValueError('Exact live identity missing or ambiguous')
    values = rows[0].get('price') or {}
    if any(key not in values for key in FIELDS):
        raise ValueError('Missing current commercial field')
    return {'decision_id': recovery.DECISION_ID, 'source': 'live_Ozon_API_readback',
            'verified': True, 'observed_at': now(), 'product_id': rows[0]['product_id'],
            'fields': {key: values[key] for key in FIELDS}}

def restored(sku, observation):
    fields = observation['fields']
    expected = recovery.expected_before_fields(sku)
    expected['price'] = expected['min_price'] = recovery.FIXED_SCOPE[sku]['target_price']
    for key, wanted in expected.items():
        actual = fields.get(key)
        if key in ('price', 'min_price', 'old_price'):
            if number(actual) != number(wanted):
                return False
        elif actual != wanted:
            return False
    return True

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()
    current = datetime.now(timezone.utc)
    if not datetime(2026, 12, 4, tzinfo=timezone.utc) <= current < datetime(2026, 12, 5, tzinfo=timezone.utc):
        raise SystemExit('Owner recovery execution window expired')
    plan = recovery.load_approved_plan()
    if plan.get('enabled') is not True:
        raise SystemExit('Owner recovery is not enabled')
    history = json.loads((BASE / 'history_comparison.json').read_text())
    baseline = {row['sku']: row for row in history['baseline']['items']}
    live = ozon_client.get_prices_and_stocks(list(baseline))
    live_by_sku = {row['offer_id']: row for row in live}
    if len(live) != len(baseline) or len(live_by_sku) != len(baseline) or set(live_by_sku) != set(baseline):
        raise SystemExit('Incomplete all-catalogue preflight')
    mismatches = []
    for sku, old in baseline.items():
        row = live_by_sku[sku]
        if int(row['product_id']) != old['product_id']:
            raise SystemExit('Historical catalogue identity changed')
        if number(row['price']['price']) != number(old['price']):
            mismatches.append({'sku': sku, 'baseline': old['price'], 'current': row['price']['price']})
    if any(row['sku'] not in recovery.FIXED_SCOPE for row in mismatches):
        save(BASE / 'unexpected_preflight_changes.json', mismatches)
        raise SystemExit('New changes outside the reviewed recovery scope; no writes made')
    report = {'decision_id': recovery.DECISION_ID, 'started_at': now(),
              'mode': 'EXECUTE' if args.execute else 'PREPARE', 'catalogue_count': len(live),
              'baseline_commit': recovery.BASELINE_COMMIT, 'before_live': live,
              'preflight_price_differences': mismatches, 'marketplace_write_attempts': 0, 'items': []}
    report_path = BASE / 'execution_report.json'
    save(report_path, report)
    for sku in recovery.FIXED_SCOPE:
        before = exact_read(sku)
        row = {'sku': sku, 'product_id': recovery.FIXED_SCOPE[sku]['product_id'],
               'target_price': recovery.FIXED_SCOPE[sku]['target_price'], 'before': before,
               'status': 'PREPARED', 'write_attempts': 0}
        report['items'].append(row)
        if restored(sku, before):
            row.update(status='ALREADY_RESTORED', after=before)
            next(item for item in plan['items'] if item['sku'] == sku)['last_verified'] = before
            save(recovery.DEFAULT_PLAN, plan)
            save(report_path, report)
            continue
        runtime, request = recovery.recorded_runtime(plan, sku, before)
        row['request'] = request
        if not args.execute:
            save(report_path, report)
            continue
        # Persist intent before the one permitted transport attempt. No automatic write retry.
        row['status'] = 'INTENT'
        row['write_attempts'] = 1
        report['marketplace_write_attempts'] += 1
        save(report_path, report)
        try:
            with guard.approved_request(recovery.DECISION_ID, sku, request['request_id'], plan=runtime):
                response = ozon_client._post(request['path'], request['payload'], retries=1)
            row['response'] = response
        except Exception as exc:
            row['transport_error_type'] = type(exc).__name__
        save(report_path, report)
        observed = None
        for delay in (0, 2, 5, 10):
            if delay:
                time.sleep(delay)
            try:
                observed = exact_read(sku)
                row['after'] = observed
                if restored(sku, observed):
                    break
            except Exception as exc:
                row['readback_error_type'] = type(exc).__name__
        if observed is not None and restored(sku, observed):
            row['status'] = 'VERIFIED'
            next(item for item in plan['items'] if item['sku'] == sku)['last_verified'] = observed
            save(recovery.DEFAULT_PLAN, plan)
        else:
            row['status'] = 'HOLD_READBACK_NOT_CONFIRMED'
            save(report_path, report)
            break
        row['completed_at'] = now()
        save(report_path, report)
    final = ozon_client.get_prices_and_stocks(list(baseline))
    final_by_sku = {row['offer_id']: row for row in final}
    report['after_live'] = final
    report['final_catalogue_count'] = len(final)
    report['final_identity_verified'] = (len(final) == len(baseline)
        and set(final_by_sku) == set(baseline)
        and all(int(final_by_sku[sku].get('product_id', 0)) == old['product_id'] for sku, old in baseline.items()))
    unexpected_fields = []
    for sku, before_row in live_by_sku.items():
        after_row = final_by_sku.get(sku)
        if after_row is None:
            continue
        for field in FIELDS:
            if sku in recovery.FIXED_SCOPE and field in ('price', 'min_price'):
                continue
            earlier = before_row['price'].get(field)
            later = after_row['price'].get(field)
            equal = number(earlier) == number(later) if field in ('price', 'min_price', 'old_price') and earlier is not None and later is not None else earlier == later
            if not equal:
                unexpected_fields.append({'sku': sku, 'field': field, 'before': earlier, 'after': later})
    report['unexpected_commercial_changes'] = unexpected_fields
    report['final_price_differences'] = [{'sku': sku, 'baseline': old['price'],
        'current': final_by_sku.get(sku, {}).get('price', {}).get('price')}
        for sku, old in baseline.items()
        if sku not in final_by_sku or number(final_by_sku[sku]['price']['price']) != number(old['price'])]
    report['completed_at'] = now()
    report['all_prices_match_baseline'] = report['final_identity_verified'] and not report['final_price_differences']
    report['verified_count'] = sum(row['status'] in ('VERIFIED', 'ALREADY_RESTORED') for row in report['items'])
    save(report_path, report)
    print('OZON_OWNER_RECOVERY=' + json.dumps({key: report[key] for key in
          ('decision_id', 'catalogue_count', 'marketplace_write_attempts', 'verified_count',
           'all_prices_match_baseline', 'final_price_differences', 'final_identity_verified', 'unexpected_commercial_changes')}, ensure_ascii=False))
    print('OZON_OWNER_RECOVERY_ITEMS=' + json.dumps([{'sku': row['sku'], 'status': row['status'],
          'before': row['before']['fields'], 'after': row.get('after', {}).get('fields')}
          for row in report['items']], ensure_ascii=False))
    return 0 if not args.execute or report['verified_count'] == 4 and report['all_prices_match_baseline'] and not unexpected_fields else 2

if __name__ == '__main__':
    raise SystemExit(main())
