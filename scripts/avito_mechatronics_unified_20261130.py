"""Publish exactly one new combined Avito DQ200 mechatronics assortment.

Owner request 2026-11-30. Never edit, remove or rebind any old listing.
Add a single XML <Ad> to the existing REGISTERED tools feed. Package-only,
no paid over-limit, no forced import, no duplicate-ID retries.
"""
from __future__ import annotations
import argparse
import io
import json
import os
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
from scripts import avito_boards_listing_20261127 as base
from sales_availability import quantity_for_sale

p, gh, rename_asset = base.p, base.gh, base.rename_asset
require, sha, canonical = base.require, base.sha, base.canonical
FILENAME = 'avito_tools_feed.xml'
FEED_ID = 'leoparts-avito-mechatronics-dq200-all-boards-20261130-01'
DRAFT = ROOT / 'drafts/avito_mechatronics_unified_20261130.json'
OUT = ROOT / 'data/avito_mechatronics_unified_20261130_result.json'
STAGE = ROOT / 'data/avito_mechatronics_unified_20261130.xml'
BEFORE = ROOT / 'data/avito_mechatronics_unified_20261130_before.xml'
EXPECTED_BOARD_ID = 'leoparts-avito-electronic-boards-20261127-01'
J = {}


def save(*more):
    J['updated_utc'] = p.stamp()
    p.write_json(OUT, J)
    p.checkpoint([OUT, *more], live=True)
    print('AVITO_UNIFIED_MECHAT', J.get('status'), flush=True)


def draft():
    d = json.loads(DRAFT.read_text(encoding='utf-8'))
    require(d['draft_id'] == FEED_ID and d['owner_requested_create'] is True,
            'Owner/new feed scope differs')
    require(len(d['variants']) == 5 and [v['revision'] for v in d['variants']] == list('DEFGK'),
            'Exact five variants not found')
    require(d['price_rub'] == 64500 and d['price_anchor_sku'] == '0am325025HX',
            'Published anchor price/SKU has changed')
    prices = [int(x['price_rub']) for x in d['variants']]
    require(prices == [64500, 68500, 68500, 68500, 68500], 'Unapproved price change')
    require(0 < len(d['title']) <= 50 and 0 < len(d['description']) < 7500,
            'Text too long')
    require(len(d['gallery']) == 7 and all(
        x['url'].startswith(base.BASE) and x['url'].split('?')[0].lower().endswith(('.png','.jpg','.jpeg'))
        for x in d['gallery']), 'Unapproved image URLs')
    require(d['listing_fee'] == 'Package' and d['ad_status'] == 'Free',
            'Paid over-limit/promotion is disallowed')
    return d


def canonical_rows(d):
    """Confirm five independently priced live existing listings and source feed."""
    ids = {int(v['protected_avito_id']) for v in d['variants']}
    require(len(ids) == 5, 'Existing listing ID not unique')
    listings = base.listing_snapshot()
    snapshots = {}
    for v in d['variants']:
        old = listings.get(int(v['protected_avito_id']))
        require(old and old.get('status') == 'active' and
                int(old.get('price') or 0) == int(v['price_rub']),
                'Original Avito listing/price is not currently confirmed for ' + v['revision'])
        require('мехатрон' in (old.get('title') or '').lower(),
                'Protected listing is not a mechatronic')
        snapshots[v['revision']] = old
    primary_raw = base.public_bytes(base.PRIMARY)
    book = load_workbook(io.BytesIO(primary_raw), read_only=True, data_only=True)
    from avito_feed import (SHEET_ADS, FIRST_DATA_ROW, COL_ID, COL_ADDRESS,
        COL_PRICE, COL_CONDITION, COL_CATEGORY, COL_GOODS_TYPE, COL_AD_TYPE,
        COL_PART_FOR, COL_PART_KIND, COL_TRANSMISSION_PART_TYPE, COL_BRAND)
    try:
        rows = {}
        for row in book[SHEET_ADS].iter_rows(min_row=FIRST_DATA_ROW, values_only=True):
            key = str(row[COL_ID - 1] or '').lower()
            if key in {v['mechatronic_sku'].lower() for v in d['variants']}:
                require(key not in rows, 'Repeated canonical mechatronic row')
                rows[key] = row
        require(len(rows) == 5, 'Cannot verify all five existing rows in primary Avito feed')
        for v in d['variants']:
            row = rows[v['mechatronic_sku'].lower()]
            require(int(row[COL_PRICE - 1]) == int(v['price_rub']),
                    'Existing primary feed price changed: ' + v['revision'])
        first = rows[d['price_anchor_sku'].lower()]
        attrs = {'Category':first[COL_CATEGORY - 1],
            'GoodsType':first[COL_GOODS_TYPE - 1],
            'AdType':first[COL_AD_TYPE - 1],
            'ProductType':first[COL_PART_FOR - 1],
            'SparePartType':first[COL_PART_KIND - 1],
            'TransmissionSparePartType':first[COL_TRANSMISSION_PART_TYPE - 1],
            'Condition':first[COL_CONDITION - 1],
            'Brand':first[COL_BRAND - 1]}
        require(all(isinstance(val, str) and val.strip() for val in attrs.values()),
                'Canonical primary feed has missing category/condition fields')
        J['verified_original_fields'] = {k:str(v) for k,v in attrs.items()}
        J['requested_fields'] = {'Category':d['category'], 'TransmissionSparePartType':d['transmission_part_type'], 'Condition':'Б/у'}
        require(attrs['Category'] == d['category'] and
                attrs['TransmissionSparePartType'] == d['transmission_part_type'],
                'Original verified category does not match chosen DQ200 transmission part')
        original_condition = attrs['Condition']
        require(all(rows[v['mechatronic_sku'].lower()][COL_CONDITION-1] == original_condition
                    for v in d['variants']), 'Conflicting original conditions')
        require(original_condition in ('Новое', 'Б/у', 'Б/У'),
                'Original condition requires manual reconciliation')
        # These DQ200 assemblies are explicitly described as restored.
        # Match the already-accepted used condition of the existing separately
        # published restored DQ200 listing; do not edit old listings.
        attrs['Condition'] = 'Б/у'
        J['new_ad_condition'] = 'Б/у'
        J['condition_reason'] = 'restored assembly; original rows marked Новое remain unchanged'
        address = first[COL_ADDRESS - 1]
        require(isinstance(address, str) and address.strip(), 'Seller address unavailable')
    finally:
        book.close()
    # Canonical stock should confirm actual available quantities, not older web-feed counts.
    master = load_workbook(ROOT/'data/master_control.xlsx', read_only=True, data_only=True)
    stocks = {}
    try:
        sh = master['Товары']
        it = sh.iter_rows(values_only=True)
        columns = list(next(it))
        c_sku, c_qty = columns.index('Артикул (offer_id)'), columns.index('Остаток, шт.')
        for row in it:
            key = str(row[c_sku] or '').lower()
            if key in rows:
                require(key not in stocks, 'Repeated master SKU')
                n = float(quantity_for_sale(str(row[c_sku]), row[c_qty]))
                require(n.is_integer() and n > 0, 'Out-of-stock mechatronic ' + key)
                stocks[key] = int(n)
    finally:
        master.close()
    require(set(stocks) == set(rows), 'Cannot confirm stock for all five variants')
    return snapshots, attrs, address, stocks, sha(primary_raw)


def check_gallery(d):
    total = 0
    for entry in d['gallery']:
        raw = base.public_bytes(entry['url'])
        require(raw.startswith((b'\x89PNG\r\n\x1a\n', b'\xff\xd8\xff')),
                'Image is missing or not JPEG/PNG')
        require(len(raw) <= 25*1024*1024, 'Image exceeds 25 MiB')
        total += len(raw)
    return total


def add_one(original, d, attrs, address):
    _, existing = base.original_ads(original)
    require(FEED_ID not in existing, 'Already published: read back, do not duplicate')
    require(EXPECTED_BOARD_ID in existing, 'Existing verified board assortment missing')
    ad = ET.Element('Ad')
    fields = {'Id':FEED_ID,'Address':address,'Title':d['title'],
              'Description':d['description'],'Price':str(d['price_rub']),
              **attrs,'OEM':d['oem_field'],
              'ListingFee':'Package','AdStatus':'Free'}
    for tag, val in fields.items():
        ET.SubElement(ad, tag).text = str(val)
    imgs = ET.SubElement(ad, 'Images')
    for img in d['gallery']:
        ET.SubElement(imgs, 'Image', {'url':img['url']})
    binary = ET.tostring(ad, encoding='utf-8')
    require(original.count(b'</Ads>') == 1, 'Unexpected XML footer')
    i = original.index(b'</Ads>')
    new = original[:i] + b'\n' + binary + b'\n' + original[i:]
    _, after = base.original_ads(new)
    require(set(after) == set(existing)|{FEED_ID}, 'Unexpected new XML ids')
    require(all(after[k] == v for k, v in existing.items()),
            'Existing XML Ad bytes changed')
    require(after[FEED_ID] == binary, 'New XML content differs')
    require(ET.fromstring(binary).find('AvitoId') is None,
            'New listing must not attach to existing AvitoId')
    return new


def binding():
    """Read only. No report assumption when scheduled Autoload has not processed yet."""
    try:
        data = base.autoload_read('/autoload/v2/items/avito_ids',
                                  params={'query':FEED_ID})
        matches = [x for x in data.get('items', [])
                   if str(x.get('ad_id')) == FEED_ID]
        ids = {int(x['avito_id']) for x in matches
               if str(x.get('avito_id') or '').isdigit()}
        require(len(ids) <= 1, 'One feed ID mapped to multiple live items')
        return {'matches':matches, 'avito_id':next(iter(ids)) if ids else None}
    except Exception as exc:
        return {'readback_error_type':type(exc).__name__}


def check_published(d, raw):
    _, ids = base.original_ads(raw)
    require(FEED_ID in ids, 'New ad not published in stable XML')
    ad = ET.fromstring(ids[FEED_ID])
    require(ad.findtext('Title') == d['title'] and
            ad.findtext('Description') == d['description'] and
            ad.findtext('Price') == str(d['price_rub']) and
            ad.findtext('OEM') == d['oem_field'],
            'Published content differs from draft')
    require([im.get('url') for im in ad.findall('Images/Image')] ==
            [im['url'] for im in d['gallery']],
            'Published photo ordering differs from draft')
    return binding()


def main():
    global J
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--readback', action='store_true')
    opt = parser.parse_args()
    require(opt.apply != opt.readback, 'Choose exactly one mode')
    require(os.getenv('GITHUB_REF') == 'refs/heads/main', 'Main branch only')
    p.current_main()
    d = draft()
    J = (json.loads(OUT.read_text(encoding='utf-8')) if OUT.exists() else {
        'feed_id':FEED_ID, 'owner_requested_create':True,
        'seller_writes':0, 'forced_imports':0, 'paid_promotion':False,
        'status':'prepared', 'created_utc':p.stamp()})
    require(J.get('feed_id') == FEED_ID, 'Journal ID changed')
    try:
        account = base.profile()
        require(sum(f.get('feed_url') == base.URL for f in account['feeds_data']) == 1,
                'Registered tools feed absent or repeated')
        protected_profile = base.account_config_fingerprint(account)
        release = gh('GET', '/releases/tags/product-photos').json()
        old_asset = base.release_asset(release, FILENAME)
        original = base.exact_asset_bytes(old_asset)
        _, ads = base.original_ads(original)
        if FEED_ID in ads:
            found = check_published(d, original)
            protected_ids = {int(x['protected_avito_id']) for x in d['variants']}
            require(not found['avito_id'] or found['avito_id'] not in protected_ids,
                    'New listing maps to protected existing listing')
            J.pop('error', None)
            J.pop('error_type', None)
            J.update(status='published_waiting_scheduled_avito_readback' if not found['avito_id']
                     else 'avito_id_assigned_verify_moderation', feed_url=base.URL,
                     public_feed_verified=True, avito_readback=found)
            save()
            return 0
        require(opt.apply, 'New Ad not in existing feed; no writes in readback mode')
        require(not J.get('publication_intent'), 'Previous attempted publication must be reconciled manually')
        snapshots, attrs, address, stocks, primary_hash = canonical_rows(d)
        bytes_checked = check_gallery(d)
        others = {f['feed_url']:sha(base.public_bytes(f['feed_url']))
                  for f in account['feeds_data'] if f['feed_url'] != base.URL}
        raw = add_one(original, d, attrs, address)
        STAGE.write_bytes(raw)
        BEFORE.write_bytes(original)
        J.update(status='validated_new_assortment_not_published',
                 variants={x['revision']:{'price':x['price_rub'],
                           'stock':stocks[x['mechatronic_sku'].lower()],
                           'protected_avito_id':x['protected_avito_id']} for x in d['variants']},
                 gallery_count=len(d['gallery']), photo_bytes_verified=bytes_checked,
                 current_tools_sha256=sha(original), target_tools_sha256=sha(raw),
                 primary_feed_sha256=primary_hash, other_feeds_sha256=others,
                 protected_listing_snapshots=snapshots,
                 existing_ad_bytes_unchanged=True, profile_sha256=protected_profile,
                 old_release_asset_id=old_asset['id'])
        save(STAGE, BEFORE)
        stage_name = 'avito_tools_feed.unified_mecha_20261130_' + sha(raw)[:16] + '.xml'
        backup_name = 'avito_tools_feed.before_unified_mecha_20261130_' + str(old_asset['id']) + '.xml'
        base.upload_asset(release, stage_name, raw, 'application/xml')
        staged = base.release_asset(release, stage_name)
        require(base.account_config_fingerprint(base.profile()) == protected_profile,
                'Autoload profile changed during staging')
        newest = gh('GET', '/releases/tags/product-photos').json()
        live_asset = base.release_asset(newest, FILENAME)
        require(live_asset['id'] == old_asset['id'] and
                base.exact_asset_bytes(live_asset) == original,
                'Stable XML changed concurrently')
        require(all(sha(base.public_bytes(url)) == digest for url,digest in others.items()),
                'Another existing feed changed')
        require(not any(x.get('name') == backup_name for x in newest['assets']),
                'Backup naming collision')
        latest_listings = base.listing_snapshot()
        require(all(latest_listings.get(int(x['protected_avito_id'])) ==
                    snapshots[x['revision']] for x in d['variants']),
                'One of the original five mechatronic ads changed')
        J.update(status='publication_intent', publication_intent=True,
                 stage_asset_id=staged['id'], stage_name=stage_name,
                 backup_name=backup_name)
        save()
        p.current_main()
        rename_asset(old_asset['id'], backup_name)
        try:
            rename_asset(staged['id'], FILENAME)
        except Exception:
            current_release = gh('GET', '/releases/tags/product-photos').json()
            if not any(x.get('name') == FILENAME for x in current_release['assets']):
                rename_asset(old_asset['id'], FILENAME)
            raise
        current_release = gh('GET', '/releases/tags/product-photos').json()
        published = base.release_asset(current_release, FILENAME)
        require(published['id'] == staged['id'] and
                base.exact_asset_bytes(published) == raw,
                'Public XML content verification failed')
        require(base.account_config_fingerprint(base.profile()) == protected_profile,
                'Autoload profile changed')
        require(all(sha(base.public_bytes(url)) == digest for url,digest in others.items()),
                'Other published feeds changed')
        found = check_published(d, raw)
        protected_ids = {int(x['protected_avito_id']) for x in d['variants']}
        require(not found['avito_id'] or found['avito_id'] not in protected_ids,
                'New feed maps to existing protected listing')
        J.pop('error', None)
        J.pop('error_type', None)
        J.update(status='published_pending_scheduled_avito_processing' if not found['avito_id']
                 else 'avito_id_assigned_verify_moderation',
                 feed_url=base.URL, published_asset_id=staged['id'],
                 avito_readback=found, public_feed_verified=True,
                 other_feeds_unchanged=True, seller_writes=0,
                 forced_imports=0, profile_unchanged=True)
        save()
        return 0
    except Exception as exc:
        J.update(status='blocked_or_unverified', error_type=type(exc).__name__)
        if isinstance(exc, ValueError):
            J['error'] = str(exc)[:500]
        save()
        return 1


if __name__ == '__main__':
    sys.exit(main())
