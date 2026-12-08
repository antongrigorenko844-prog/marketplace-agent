"""Video-only mechatronics update. No price/stock/text/promotion writes.

Usage:
  python -m scripts.publish_mechatronics_video_20261208 --mode plan
  python -m scripts.publish_mechatronics_video_20261208 --mode apply
Release asset must exist and match the owner's exact SHA-256 before any seller write.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import time

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.inspect_mechatronics_video_20261208 import inventory, is_mechatronic

CONFIG = ROOT / "data/mechatronics_main_video_20261208.json"
OUT = ROOT / "data/mechatronics_main_video_20261208_result.json"
VIDEO_URL_ATTR = 21841
VIDEO_TITLE_ATTR = 21837
VIDEO_COMPLEX = 100001


def require(condition, msg):
    if not condition:
        raise RuntimeError(msg)


def read_config():
    d = json.loads(CONFIG.read_text(encoding="utf-8"))
    require(d["version"] == 1 and d["authorized_by_owner"] is True, "Not approved")
    require(d["sha256"] == "f6b0fbb24dfabdf92b6531ac8591636e1e8f3394796fe25f94a9d967f73fef7b",
            "Source clip has changed")
    require(d["video_url"] == "https://github.com/antongrigorenko844-prog/marketplace-agent/releases/download/product-photos/" + d["asset"],
            "Unexpected source video host or location")
    require(d["size_bytes"] < 50_000_000 and d["duration_seconds"] < 180, "Clip cap exceeded")
    return d


def verified_video(d):
    """Check actual public bytes, content and hash, not only URL or metadata."""
    resp = requests.get(d["video_url"], timeout=150, headers={"Cache-Control": "no-cache"})
    resp.raise_for_status()
    payload = resp.content
    require(len(payload) == d["size_bytes"], "Public video size differs")
    require(b"ftyp" in payload[:32], "Video lacks MP4 ftyp signature")
    require(hashlib.sha256(payload).hexdigest() == d["sha256"], "Public video SHA-256 mismatch")
    return d["video_url"]


def nested_values(card, aid):
    values = []
    for a in card.get("complex_attributes") or []:
        for node in (a, *(a.get("attributes") or [])):
            if int(node.get("id") or 0) == aid:
                values += [str(v.get("value") or "") for v in node.get("values") or []]
    return values


def capture_ozon():
    import ozon_client as oz
    wanted = set(inventory())
    cards = oz.get_product_names(sorted(wanted))
    return {c["offer_id"]: c for c in cards if c.get("offer_id") in wanted
            and is_mechatronic(c.get("name") or inventory()[c["offer_id"]])}


def ozon_apply(url, log):
    import ozon_client as oz
    cards = capture_ozon()
    for sku, before in cards.items():
        entry = {"sku": sku, "channel": "ozon"}
        log.append(entry)
        existing = nested_values(before, VIDEO_URL_ATTR)
        if existing == [url]:
            entry["status"] = "already_present"
            continue
        # Patch ONLY ordinary video data. Video cover is a distinct media field.
        attrs = [
            {"complex_id": VIDEO_COMPLEX, "id": VIDEO_TITLE_ATTR,
             "values": [{"value": "LEOPARTS — обзор и проверка мехатроника"}]},
            {"complex_id": VIDEO_COMPLEX, "id": VIDEO_URL_ATTR,
             "values": [{"value": url}]},
        ]
        reply = oz.update_attributes([{"offer_id": sku, "attributes": attrs}])
        require(isinstance(reply, dict), "Ozon returned no content update response")
        entry["status"] = "submitted"
        entry["response"] = str(reply)[:350]
        for attempt in range(10):
            time.sleep(5)
            after = {p["offer_id"]: p for p in oz.get_product_names([sku])}.get(sku)
            if after and nested_values(after, VIDEO_URL_ATTR) == [url]:
                entry["status"] = "confirmed_by_seller_api"
                require(before.get("primary_image") == after.get("primary_image"), "Ozon primary photo changed")
                break
        # A pending update must not be represented as complete.
        if entry["status"] == "submitted":
            entry["status"] = "pending_content_processing"


def wb_apply(url, log):
    import wb_client as wb
    cards = [c for c in wb.list_cards() if is_mechatronic(c.get("title"))]
    for c in cards:
        sku = str(c.get("vendorCode") or "")
        entry = {"sku": sku, "nmID": c.get("nmID"), "channel": "wildberries"}
        log.append(entry)
        require(isinstance(c.get("nmID"), int), "WB nmID missing " + sku)
        photos = [p.get("big") for p in c.get("photos") or []]
        if not photos or len(photos) > 30 or not all(isinstance(p, str) and p.startswith("https://") for p in photos):
            entry["status"] = "skipped_unsafe_photo_snapshot"
            continue
        prior_video = c.get("video")
        if isinstance(prior_video, str) and prior_video.split("?")[0] == url.split("?")[0]:
            entry["status"] = "already_present"
            continue
        # /content/v3/media/save replaces all media: resend the existing ordered photos.
        reply = wb.update_media(c["nmID"], photos + [url], retries=1)
        require(not reply.get("error"), "WB rejected the media request: " + str(reply)[:300])
        entry["status"] = "submitted"
        entry["photo_count_before"] = len(photos)
        for attempt in range(8):
            time.sleep(7)
            after = next((x for x in wb.list_cards() if x.get("nmID") == c["nmID"]), None)
            if not after:
                continue
            if len(after.get("photos") or []) != len(photos):
                entry["status"] = "warning_photo_count_changed"
                break
            if after.get("video") and after.get("video") != prior_video:
                entry["status"] = "confirmed_by_seller_api"
                break
        if entry["status"] == "submitted":
            entry["status"] = "pending_content_processing"


def market_mappings(ym, biz, skus):
    result = {}
    for start in range(0, len(skus), 100):
        portion = skus[start:start + 100]
        status, data = ym._request("POST", f"/v2/businesses/{biz}/offer-mappings",
                                   json_body={"offerIds": portion})
        require(status == 200 and data.get("status") == "OK", "Market read failed")
        for row in data.get("result", {}).get("offerMappings", []):
            offer = row.get("offer") or {}
            if offer.get("offerId"):
                result[offer["offerId"]] = offer
    return result


def market_apply(url, log):
    import yandex_market_client as ym
    biz = ym.get_business_id()
    skus = sorted(inventory())
    old = market_mappings(ym, biz, skus)
    for sku, offer in old.items():
        if not is_mechatronic(offer.get("name") or inventory().get(sku)):
            continue
        entry = {"sku": sku, "channel": "yandex_market"}
        log.append(entry)
        current = offer.get("videos") or []
        if current == [url]:
            entry["status"] = "already_present"
            continue
        # The partial /offer-mappings/update payload contains only offerId and videos.
        payload = {"offerMappings": [{"offer": {"offerId": sku, "videos": [url]}}]}
        status, reply = ym._request("POST", f"/v2/businesses/{biz}/offer-mappings/update",
                                    json_body=payload)
        require(status == 200 and reply.get("status") == "OK",
                "Market rejected video update " + sku + ": " + str(reply)[:300])
        entry["status"] = "submitted"
        for attempt in range(8):
            time.sleep(8)
            after = market_mappings(ym, biz, [sku]).get(sku)
            if after and (after.get("videos") or []) == [url]:
                entry["status"] = "confirmed_by_seller_api"
                break
        if entry["status"] == "submitted":
            entry["status"] = "pending_content_processing"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("plan", "apply"), default="plan")
    args = parser.parse_args()
    config = read_config()
    report = {"mode": args.mode, "utc": datetime.now(timezone.utc).isoformat(),
              "source_url": config["video_url"], "source_sha256": config["sha256"],
              "requested": "replace-main-video-preserve-video-cover-and-photos",
              "channels": {}, "successful_writes": 0}
    if args.mode == "plan":
        from scripts.inspect_mechatronics_video_20261208 import main as inventory_main
        inventory_main()
        report["status"] = "read_only_plan_complete"
    else:
        # Fail closed before touching any marketplace if the exact new clip
        # hasn't been uploaded to GitHub Release or CDN returns different bytes.
        url = verified_video(config)
        report["source_verified"] = True
        for channel, handler in (("ozon", ozon_apply), ("wildberries", wb_apply),
                                 ("yandex_market", market_apply)):
            rows = []
            try:
                handler(url, rows)
                report["channels"][channel] = rows
            except Exception as exc:
                report["channels"][channel] = rows
                report["channels"][channel + "_error"] = type(exc).__name__ + ": " + str(exc)[:500]
            report["successful_writes"] += sum(1 for r in rows if r.get("status")
                in ("confirmed_by_seller_api", "submitted", "pending_content_processing"))
        report["status"] = "seller_updates_submitted" if report["successful_writes"] else "no_seller_writes_confirmed"
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "successful_writes": report["successful_writes"],
         "channels": {k: len(v) if isinstance(v, list) else v for k, v in report["channels"].items()}},
         ensure_ascii=False))
    if any(k.endswith("_error") for k in report["channels"]):
        raise RuntimeError("One or more video channels failed; see report")


if __name__ == "__main__":
    main()
