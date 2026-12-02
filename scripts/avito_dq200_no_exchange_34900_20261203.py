"""Publish one new Avito DQ200 mechatronic listing at 34,900 RUB without exchange.
Owner request 2026-12-03. Reuse only owner-approved photos from active
Avito item 8477970233; leave all existing listings and feeds unchanged.
Avito's ordinary duplicate moderation applies. No forced imports or paid boosts.
"""
from __future__ import annotations
import argparse
import io
import json
import os
import re
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
from scripts import avito_boards_listing_20261127 as base
from sales_availability import quantity_for_sale
import avito_feed as af

require = base.require
sha = base.sha
gh = base.gh
p = base.p
FEED_ID = 'leoparts-avito-dq200-no-exchange-34900-20261203-01'
PRICE = 34900
SKU = '0am325025H'
DRAFT = ROOT / 'drafts/avito_dq200_no_exchange_34900_20261203.json'
OUT = ROOT / 'data/avito_dq200_no_exchange_34900_20261203_result.json'
J = {}


def save():
    J['updated_utc'] = p.stamp()
    p.write_json(OUT, J)
    p.checkpoint([OUT], live=True)
    print('AVITO_34900', J.get('status'), flush=True)


def draft():
    d = json.loads(DRAFT.read_text(encoding='utf-8'))
    require(d['draft_id'] == FEED_ID and d.get('owner_requested_create') is True,
            'Owner approval/draft ID differs')
    require(d['price_rub'] == PRICE and d['sku'] == SKU and d['oem'] == '0AM325025H',
            'SKU/price/OEM changed')
    require(0 < len(d['title']) <= 50 and 0 < len(d['description']) < 7500,
            'Title or description exceeds limit')
    require('34 900 ₽ БЕЗ ОБМЕНА' in d['description']
            and 'Нажимайте «Купить с Авито Доставкой» — отправляем в тот же день!'
            in d['description'], 'Requested selling terms missing')
    require(d['listing_fee'] == 'Package' and d['ad_status'] == 'Free',
            'Paid placement disallowed')
    require(d['condition'] == 'Б/у' and d['category'] == 'Запчасти и аксессуары',
            'Expected restored gearbox part category/condition absent')
    approved = json.loads((ROOT / 'drafts/avito_0am325025H_new_listing_20261126.json')
                          .read_text(encoding='utf-8'))
    source = [approved['gallery']['cover_candidate'],
              *approved['gallery']['additional_photos']]
    require(len(d['gallery']) == len(source) == 7, 'Seven existing approved photos expected')
    for saved, original in zip(d['gallery'], source):
        require(saved['url'] == original['hosted_url'] and
                saved['sha256'] == original['sha256'],
                'Photo source differs from existing Avito 8477970233')
        raw = base.public_bytes(saved['url'])
        require(sha(raw) == saved['sha256'] and len(raw) <= 25 * 1024 * 1024,
                'Existing photo missing, oversized, or checksum differs')
    return d


def inventory_and_address(d):
    primary = base.public_bytes(base.PRIMARY)
    book = load_workbook(io.BytesIO(primary), read_only=True, data_only=True)
    try:
        all_rows = list(book[af.SHEET_ADS].iter_rows(
            min_row=af.FIRST_DATA_ROW, values_only=True))
        rows = [r for r in all_rows
                if str(r[af.COL_ID-1] or '').lower() in (SKU, SKU + '-av')]
        # The active 8477970233 listing is published from its own isolated feed
        # and may not have a row in the primary feed. Preserve current seller
        # address and category via the primary feed without assuming SKU mapping.
        pool = rows if rows else all_rows
        require(bool(pool), 'Canonical Avito feed is empty')
        matched = [r for r in pool
                   if str(r[af.COL_ADDRESS-1] or '').strip() == d['address']
                   and str(r[af.COL_CATEGORY-1] or '').strip() == d['category']]
        if not matched:
            relevant = [r for r in all_rows
                        if 'мехатрон' in str(r[af.COL_TITLE-1] or '').lower()]
            selected = relevant[:8] if relevant else all_rows[:8]
            J['canonical_source_diagnostic'] = {
                'source_rows': len(all_rows),
                'dq200_or_mechatronic_rows': len(relevant),
                'address_examples': list(dict.fromkeys(
                    str(r[af.COL_ADDRESS-1] or '').strip()
                    for r in selected))[:8],
                'category_examples': list(dict.fromkeys(
                    str(r[af.COL_CATEGORY-1] or '').strip()
                    for r in selected))[:8],
                'sku_examples': list(dict.fromkeys(
                    str(r[af.COL_ID-1] or '').strip()
                    for r in selected))[:8],
                'draft_address': d['address'],
                'draft_category': d['category'],
            }
        require(bool(matched), 'Seller address/category not confirmed by current feed')
    finally:
        book.close()
    wb = load_workbook(ROOT / 'data/ozon_catalog.xlsx', read_only=True, data_only=True)
    try:
        found = [r for r in wb.active.iter_rows(min_row=2, values_only=True)
                 if str(r[0] or '') == SKU]
        require(len(found) == 1, 'Canonical DQ200 stock row not unique')
        qty = float(quantity_for_sale(SKU, found[0][7]))
        require(qty.is_integer() and qty > 0, 'No verified stock for requested new listing')
    finally:
        wb.close()
    return primary, int(qty)


def fields(d):
    return {
        'Id': FEED_ID, 'Address': d['address'], 'Title': d['title'],
        'Description': d['description'], 'Price': str(PRICE),
        'Category': d['category'], 'GoodsType': d['goods_type'],
        'AdType': d['ad_type'], 'ProductType': d['part_for'],
        'SparePartType': d['part_kind'],
        'TransmissionSparePartType': d['transmission_part_type'],
        'Condition': d['condition'], 'Brand': d['brand'],
        'OEM': d['oem'], 'ListingFee': 'Package', 'AdStatus': 'Free',
    }


def new_ad_bytes(d):
    ad = ET.Element('Ad')
    for key, value in fields(d).items():
        ET.SubElement(ad, key).text = str(value)
    images = ET.SubElement(ad, 'Images')
    for row in d['gallery']:
        ET.SubElement(images, 'Image', {'url': row['url']})
    require(ad.find('AvitoId') is None and ad.find('Delivery') is None,
            'No existing binding or unsupported Delivery override allowed')
    return ET.tostring(ad, encoding='utf-8')


def verify_ad(ad_raw, d):
    ad = ET.fromstring(ad_raw)
    require(ad.find('AvitoId') is None, 'New advertisement bound to existing ID')
    for tag, value in fields(d).items():
        require(ad.findtext(tag) == str(value), 'Incorrect field: ' + tag)
    require([r.get('url') for r in ad.findall('Images/Image')] ==
            [r['url'] for r in d['gallery']], 'Image order changed')


def append_one(original, d):
    _, old = base.original_ads(original)
    require(FEED_ID not in old, 'Already present in XML, do not duplicate')
    ad = new_ad_bytes(d)
    require(original.count(b'</Ads>') == 1, 'Ambiguous XML closing tag')
    i = original.index(b'</Ads>')
    amended = original[:i] + b'\n' + ad + b'\n' + original[i:]
    _, after = base.original_ads(amended)
    require(set(after) == set(old) | {FEED_ID}, 'Other feed Ad IDs changed')
    require(all(after[key] == val for key, val in old.items()),
            'Existing feed Ad bytes changed')
    verify_ad(after[FEED_ID], d)
    return amended


def readback():
    try:
        response = base.autoload_read('/autoload/v2/items/avito_ids',
                                     params={'query': FEED_ID})
        hits = [row for row in response.get('items', [])
                if str(row.get('ad_id')) == FEED_ID]
        ids = {int(row['avito_id']) for row in hits
               if str(row.get('avito_id') or '').isdigit()}
        require(len(ids) <= 1, 'New feed ID maps to more than one Avito ad')
        require(not ids or (ids.pop() not in (8312205273, 8477970233)),
                'New feed wrongly maps to existing protected listing')
        ids = {int(row['avito_id']) for row in hits
               if str(row.get('avito_id') or '').isdigit()}
        J['avito_mapping'] = {'hits': hits, 'avito_id': next(iter(ids)) if ids else None}
        if ids:
            ident = next(iter(ids))
            snapshots = base.listing_snapshot()
            ad = snapshots.get(ident)
            J['live_listing'] = ad
            if ad and ad.get('status') == 'active' and int(ad.get('price') or 0) == PRICE:
                J['status'] = 'avito_active_price_verified'
            else:
                J['status'] = 'avito_id_assigned_moderation_or_readback_pending'
    except Exception as exc:
        J['readback_error_type'] = type(exc).__name__


def main():
    global J
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--readback', action='store_true')
    opt = parser.parse_args()
    require(opt.apply != opt.readback, 'Select exactly one mode')
    require(os.environ.get('GITHUB_REF') == 'refs/heads/main', 'Only main may apply')
    p.current_main()
    J = (json.loads(OUT.read_text(encoding='utf-8')) if OUT.exists() else {
        'feed_id': FEED_ID, 'price_rub': PRICE, 'seller_writes': 0,
        'paid_promotion': False, 'forced_imports': 0,
        'status': 'prepared', 'created_utc': p.stamp()})
    require(J.get('feed_id') == FEED_ID, 'Journal identity differs')
    try:
        d = draft()
        prof = base.profile()
        require(sum(x.get('feed_url') == base.URL for x in prof['feeds_data']) == 1,
                'Registered autoload XML feed unavailable')
        prof_sha = base.account_config_fingerprint(prof)
        release = gh('GET', '/releases/tags/product-photos').json()
        old_asset = base.release_asset(release, base.ASSET)
        original = base.exact_asset_bytes(old_asset)
        _, ads = base.original_ads(original)
        if FEED_ID in ads:
            verify_ad(ads[FEED_ID], d)
            J.update(status='already_in_feed_waiting_avito_processing',
                     public_feed_verified=True, feed_url=base.URL)
            readback()
            save()
            return 0
        require(opt.apply, 'Not published, readback mode cannot apply')
        require(not J.get('publication_intent'),
                'Publication attempt already recorded: no blind repeat')
        primary, qty = inventory_and_address(d)
        all_live = base.listing_snapshot()
        protected = {}
        for ident in (8312205273, 8477970233):
            item = all_live.get(ident)
            require(item and item.get('status') == 'active' and
                    'мехатрон' in (item.get('title') or '').lower(),
                    'Existing source DQ200 listing not active: ' + str(ident))
            protected[ident] = item
        others = {x['feed_url']: sha(base.public_bytes(x['feed_url']))
                  for x in prof['feeds_data'] if x['feed_url'] != base.URL}
        new = append_one(original, d)
        stage_name = ('avito_tools_feed.dq200_no_exchange_34900_20261203_'
                      + sha(new)[:16] + '.xml')
        backup_name = ('avito_tools_feed.before_dq200_34900_20261203_'
                       + str(old_asset['id']) + '.xml')
        J.update(status='validated_not_submitted', stock_snapshot=qty,
                 photo_count=len(d['gallery']),
                 old_asset_id=old_asset['id'],
                 existing_feed_unchanged=True,
                 existing_source_listings=protected,
                 before_sha256=sha(original), after_sha256=sha(new),
                 primary_feed_sha256=sha(primary),
                 profile_sha256=prof_sha)
        save()
        base.upload_asset(release, stage_name, new, 'application/xml')
        staged_release = gh('GET', '/releases/tags/product-photos').json()
        staged_asset = base.release_asset(staged_release, stage_name)
        require(base.exact_asset_bytes(staged_asset) == new,
                'Staged complete XML not verified')
        require(base.account_config_fingerprint(base.profile()) == prof_sha,
                'Autoload profile changed since preflight')
        current_release = gh('GET', '/releases/tags/product-photos').json()
        latest_asset = base.release_asset(current_release, base.ASSET)
        require(latest_asset['id'] == old_asset['id']
                and base.exact_asset_bytes(latest_asset) == original,
                'Stable XML changed during staging')
        require(not any(a.get('name') == backup_name
                        for a in current_release['assets']),
                'Backup name already exists')
        require(all(sha(base.public_bytes(url)) == digest
                    for url, digest in others.items()),
                'Other registered feeds changed')
        latest_live = base.listing_snapshot()
        require(all(latest_live.get(ident) == value
                    for ident, value in protected.items()),
                'Existing mechatronic listing changed during preflight')
        J.update(status='publication_intent', publication_intent=True,
                 stage_asset_id=staged_asset['id'],
                 stage_name=stage_name, backup_name=backup_name)
        save()
        p.current_main()
        base.rename_asset(old_asset['id'], backup_name)
        try:
            base.rename_asset(staged_asset['id'], base.ASSET)
        except Exception:
            current = gh('GET', '/releases/tags/product-photos').json()
            if not any(a.get('name') == base.ASSET
                       for a in current['assets']):
                base.rename_asset(old_asset['id'], base.ASSET)
            raise
        final_release = gh('GET', '/releases/tags/product-photos').json()
        final_asset = base.release_asset(final_release, base.ASSET)
        require(final_asset['id'] == staged_asset['id']
                and base.exact_asset_bytes(final_asset) == new,
                'Stable public feed readback failed')
        require(base.account_config_fingerprint(base.profile()) == prof_sha,
                'Autoload account settings changed')
        _, final_ads = base.original_ads(new)
        verify_ad(final_ads[FEED_ID], d)
        J.update(status='feed_published_waiting_avito_autoload',
                 public_feed_verified=True, published_asset_id=final_asset['id'],
                 feed_url=base.URL, profile_unchanged=True, seller_writes=0,
                 paid_promotion=False, forced_imports=0)
        readback()
        save()
        return 0
    except Exception as exc:
        J['status'] = 'blocked_or_unverified'
        J['error_type'] = type(exc).__name__
        if isinstance(exc, ValueError):
            J['error'] = str(exc)[:500]
        save()
        return 1


if __name__ == '__main__':
    sys.exit(main())
