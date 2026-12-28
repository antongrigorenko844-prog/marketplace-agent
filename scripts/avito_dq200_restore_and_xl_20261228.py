"""Restore the exact expired DQ200 Avito listing through an isolated one-row feed.

The normal Avito manual-upload endpoint processes every configured feed. This
script temporarily narrows the profile to the verified one-row DQ200 feed,
starts one upload, waits for the exact existing Avito ID to become active,
then restores and verifies the original three-feed profile in a finally block.
Only after this script succeeds does the workflow renew XL on the two approved
super listings.
"""
from __future__ import annotations
import copy, json, os, sys, time, hashlib
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

import requests
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

import avito_client as av
import content_pipeline as p
from scripts import avito_boards_listing_20261127 as board

ITEM_ID = 8477970233
OTHER_XL_ID = 8312205273
EXPECTED_PRICE = 29800
FEED_ID = "leoparts-avito-dq200-cover-20261126-01"
FEED_NAME = "LEOPARTS мехатроник DQ200"
FEED_URL = "https://github.com/antongrigorenko844-prog/marketplace-agent/releases/download/product-photos/avito_dq200_new_20261126.xlsx"
EXPECTED_FEEDS = [
    ("LEOPARTS запчасти", "https://github.com/antongrigorenko844-prog/marketplace-agent/releases/download/product-photos/avito_feed.xlsx"),
    ("LEOPARTS инструменты DSG", "https://github.com/antongrigorenko844-prog/marketplace-agent/releases/download/product-photos/avito_tools_feed.xml"),
    (FEED_NAME, FEED_URL),
]
APPROVAL = ROOT / "data/avito_dq200_restore_approved_20261228.json"
OUT = ROOT / "data/avito_dq200_restore_result_20261228.json"

def now():
    return datetime.now(timezone.utc).isoformat()

def require(condition, message):
    if not condition:
        raise RuntimeError(message)

def save(result):
    result["updated_at_utc"] = now()
    p.write_json(OUT, result)
    p.checkpoint([OUT], live=True)
    print("DQ200_RESTORE", json.dumps({
        "status": result.get("status"),
        "item_id": result.get("item_id"),
        "upload_id": result.get("upload_id"),
        "feed_rows": result.get("feed_rows"),
        "profile_restored": result.get("profile_restored"),
        "target_active": result.get("target_active"),
        "mutations": result.get("mutations"),
    }, ensure_ascii=False), flush=True)

def get_profile():
    value = av._request("GET", "/autoload/v2/profile", retries=1)
    require(isinstance(value, dict), "Avito autoload profile response shape is invalid")
    for key in ("autoload_enabled", "feeds_data", "report_email", "schedule"):
        require(key in value, "Autoload profile is missing required field: " + key)
    require(value.get("autoload_enabled") is True, "Avito autoload is not enabled")
    require(isinstance(value.get("report_email"), str) and value["report_email"],
            "Autoload report email is missing; refusing profile mutation")
    require(isinstance(value.get("schedule"), list) and value["schedule"],
            "Autoload schedule is missing; refusing profile mutation")
    require(isinstance(value.get("feeds_data"), list), "Autoload feeds_data is invalid")
    return value

def profile_payload(profile, feeds):
    return {
        "autoload_enabled": profile["autoload_enabled"],
        "feeds_data": copy.deepcopy(feeds),
        "report_email": profile["report_email"],
        "schedule": copy.deepcopy(profile["schedule"]),
    }

def normalized_feeds(feeds):
    return sorted((str(f.get("feed_name") or ""), str(f.get("feed_url") or "")) for f in feeds)

def normalized_schedule(schedule):
    return sorted((
        int(s.get("rate")),
        tuple(sorted(int(x) for x in (s.get("weekdays") or []))),
        tuple(sorted(int(x) for x in (s.get("time_slots") or []))),
    ) for s in schedule)

def verify_profile(expected):
    actual = get_profile()
    ok = (
        actual.get("autoload_enabled") == expected.get("autoload_enabled")
        and actual.get("report_email") == expected.get("report_email")
        and normalized_feeds(actual.get("feeds_data") or []) == normalized_feeds(expected.get("feeds_data") or [])
        and normalized_schedule(actual.get("schedule") or []) == normalized_schedule(expected.get("schedule") or [])
        and actual.get("allow_pay_over_limit") is False
    )
    return ok, actual

def inspect_feed():
    response = requests.get(FEED_URL, timeout=60)
    response.raise_for_status()
    raw = response.content
    require(raw[:2] == b"PK" and len(raw) > 5000, "Published DQ200 feed is not a valid XLSX")
    wb = load_workbook(BytesIO(raw), read_only=True, data_only=True)
    try:
        require("Объявления" in wb.sheetnames, "Expected Avito feed sheet is missing")
        ws = wb["Объявления"]
        rows = []
        for row in ws.iter_rows(min_row=5, values_only=True):
            if len(row) > 33 and row[3] not in (None, ""):
                rows.append(row)
        targets = [r for r in rows if str(r[3]).strip() == FEED_ID]
        require(len(rows) == 1, f"Refusing upload: DQ200 feed contains {len(rows)} listings, not exactly one")
        require(len(targets) == 1, "Exact existing autoload ID is not unique in feed")
        row = targets[0]
        require(str(row[33]).strip() in ("29800", "29800.0"), "Feed price is not exactly 29,800 RUB")
        title = str(row[23] or "")
        require("DQ200" in title.upper() and "гарантией" in title.lower(),
                "Feed title does not match the warranty DQ200 super listing")
        require(row[8] in (None, ""), "Feed unexpectedly contains a different Avito ID binding")
        require(bool(str(row[18] or "").strip()), "Target feed row has no photos")
        return {
            "rows": len(rows),
            "target_row": {
                "feed_id": FEED_ID,
                "title": title,
                "price": int(float(row[33])),
                "photo_field_present": True,
            },
            "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw),
        }
    finally:
        wb.close()

def current_upload():
    return av._request("GET", "/autoload/v4/uploads/current", retries=1)

def upload_items(path):
    rows = []
    for page in range(1, 11):
        part = av._request("GET", path,
                           params={"page": page, "perPage": 100}, retries=5)
        batch = part.get("items") or []
        require(isinstance(batch, list), "Upload items response is invalid")
        rows.extend(batch)
        if len(batch) < 100:
            break
    return rows

def current_items():
    return upload_items("/autoload/v4/uploads/current/items")

def last_successful_items():
    return upload_items("/autoload/v4/uploads/last_successful/items")

def target_item(uid):
    return av._request("GET", f"/core/v1/accounts/{uid}/items/{ITEM_ID}/", retries=1)

def resume_existing_upload(prior):
    """Read back an already accepted upload; never changes profile or resubmits it."""
    p.current_main()
    require(prior.get("upload_request", {}).get("accepted") is True,
            "Existing receipt does not prove the upload request was accepted")
    require(prior.get("mutations", {}).get("autoload_upload_requests") == 1,
            "Existing receipt does not prove exactly one upload request")
    require(prior.get("profile_restored") is True,
            "Original Avito profile was not verified restored after upload")
    expected_upload_id = prior.get("upload_id")
    require(expected_upload_id, "Accepted upload receipt is missing its upload ID")

    profile = get_profile()
    require(normalized_feeds(profile.get("feeds_data") or []) == sorted(EXPECTED_FEEDS),
            "The original three-feed Avito profile is not currently restored")
    require(normalized_schedule(profile.get("schedule") or []) ==
            [(-1, tuple(range(7)), tuple(range(24)))],
            "Avito schedule differs from the original all-hours schedule")

    uid_data = av._request("GET", "/core/v1/accounts/self", retries=1)
    uid = uid_data.get("id")
    require(type(uid) is int, "Avito account ID is unavailable during readback")

    deadline = time.time() + 720
    report = None
    while time.time() < deadline:
        report = current_upload()
        report_id = report.get("upload_id") or report.get("id")
        if report_id != expected_upload_id:
            raise RuntimeError(
                f"Current Avito upload changed from expected {expected_upload_id} to {report_id}; "
                "refusing to infer the result"
            )
        if report.get("status") != "processing":
            break
        time.sleep(20)

    require(report is not None and report.get("status") != "processing",
            "The accepted Avito upload is still processing after the readback window")

    matches = []
    read_errors = []
    for endpoint in ("/autoload/v4/uploads/current/items",
                     "/autoload/v4/uploads/last_successful/items"):
        try:
            rows = upload_items(endpoint)
            matches = [x for x in rows
                       if x.get("ad_id") == FEED_ID or x.get("avito_id") == ITEM_ID]
            if matches:
                break
        except Exception as exc:
            read_errors.append(type(exc).__name__)
            time.sleep(20)
    require(matches, "Final Avito report did not return the exact DQ200 item")

    item_report = matches[-1]
    native = target_item(uid)
    result = prior
    result["upload_status"] = report.get("status")
    result["upload_finished_at"] = report.get("finished_at")
    result["upload_item"] = item_report
    result["readback_errors"] = read_errors
    result["native_status_after_upload"] = native.get("status")
    result["profile_restored"] = True
    result["profile_after_restore"] = {
        "autoload_enabled": profile.get("autoload_enabled"),
        "feed_count": len(profile.get("feeds_data") or []),
        "feed_names": [x.get("feed_name") for x in profile.get("feeds_data") or []],
        "schedule_restored": True,
    }

    success_sections = {
        "success_published", "success_activated",
        "success_activated_updated", "success_updated",
    }
    if item_report.get("section", {}).get("slug") in success_sections and native.get("status") == "active":
        snapshot = board.listing_snapshot()
        candidate = snapshot.get(ITEM_ID)
        if candidate and candidate.get("status") == "active" and int(candidate.get("price") or 0) == EXPECTED_PRICE:
            title = str(candidate.get("title") or "").lower()
            require("dq200" in title and "мехатроник" in title and "с гарантией" in title,
                    "Reactivated listing title differs from the approved DQ200 listing")
            result["active_item"] = {
                "id": ITEM_ID, "status": candidate.get("status"),
                "price": int(candidate.get("price")), "title": candidate.get("title"),
                "url": candidate.get("url"),
            }
            result["target_active"] = True
            result["status"] = "restored_and_verified"
            result["completed_at_utc"] = now()
            save(result)
            print("DQ200_RESTORE_FINAL", result["status"], flush=True)
            return

    result["target_active"] = False
    result["status"] = "upload_completed_target_not_active"
    result["completed_at_utc"] = now()
    save(result)
    raise RuntimeError(
        "Avito completed the upload but did not reactivate the exact old listing; "
        "no duplicate listing or XL purchase was attempted"
    )

def main():
    require(os.environ.get("GITHUB_REF") == "refs/heads/main",
            "Restore is permitted only from main")
    require(APPROVAL.exists(), "Owner approval file is missing")
    approval = json.loads(APPROVAL.read_text(encoding="utf-8"))
    require(approval.get("owner_approved") is True
            and approval.get("existing_avito_listing_id") == ITEM_ID
            and approval.get("feed_id") == FEED_ID
            and approval.get("price_rub") == EXPECTED_PRICE,
            "Approval file does not authorize this exact restoration")
    previous_attempt = None
    if OUT.exists():
        previous_attempt = json.loads(OUT.read_text(encoding="utf-8"))
        if previous_attempt.get("upload_request", {}).get("accepted") is True:
            resume_existing_upload(previous_attempt)
            return
        require(previous_attempt.get("mutations", {}).get("autoload_upload_requests") == 0,
                "A prior upload request may have been accepted; do not replay")
        require(previous_attempt.get("target_active") is not True,
                "A prior attempt already activated the target; do not replay")

    p.current_main()
    result = {
        "operation": "LEOPARTS_DQ200_EXACT_RESTORE_20261228",
        "item_id": ITEM_ID,
        "other_xl_item_id": OTHER_XL_ID,
        "feed_id": FEED_ID,
        "status": "preflight",
        "mutations": {
            "profile_updates": 0,
            "autoload_upload_requests": 0,
            "other_feed_rows_processed": 0,
            "other_listing_content_changes": 0,
            "vas_purchases": 0,
        },
        "started_at_utc": now(),
        "previous_attempt": ({
            "status": previous_attempt.get("status"),
            "upload_requests": previous_attempt.get("mutations", {}).get("autoload_upload_requests"),
            "profile_feed_count_after_restore": previous_attempt.get("profile_after_restore", {}).get("feed_count"),
        } if previous_attempt else None),
        "profile_restored": False,
        "target_active": False,
    }
    profile_changed = False
    original = None
    try:
        uid_data = av._request("GET", "/core/v1/accounts/self", retries=1)
        uid = uid_data.get("id")
        require(type(uid) is int, "Avito account ID is unavailable")
        result["account_id_present"] = True

        feed_check = inspect_feed()
        result["feed_check"] = feed_check
        result["feed_rows"] = feed_check["rows"]

        original = get_profile()
        require(original.get("allow_pay_over_limit") is False,
                "Avito allow_pay_over_limit is not false; refusing a potentially over-limit publication")
        feeds = original["feeds_data"]
        require(normalized_feeds(feeds) == sorted(EXPECTED_FEEDS),
                "Current three-feed profile differs from the known LEOPARTS configuration")
        expected_schedule = [(-1, tuple(range(7)), tuple(range(24)))]
        require(normalized_schedule(original["schedule"]) == expected_schedule,
                "Current Avito schedule differs from the known all-days/all-hours profile")
        matching = [f for f in feeds if f.get("feed_name") == FEED_NAME and f.get("feed_url") == FEED_URL]
        require(len(matching) == 1, "Exact DQ200 feed is not registered exactly once")
        require(len(feeds) == 3, f"Expected the known three-feed profile, found {len(feeds)}")

        before = current_upload()
        before_id = before.get("upload_id") or before.get("id")
        require(before.get("status") != "processing",
                "Another Avito autoload upload is already processing; no profile changes made")
        result["previous_upload_id"] = before_id
        result["previous_upload_status"] = before.get("status")
        if previous_attempt:
            require(before_id == previous_attempt.get("previous_upload_id"),
                    "Avito upload history changed since the no-upload attempt; refusing to replay")

        native = target_item(uid)
        require(native.get("autoload_item_id") == FEED_ID,
                "Existing Avito listing is no longer bound to the exact DQ200 feed ID")
        require(native.get("status") in ("old", "active"),
                f"Unexpected target listing status: {native.get('status')}")
        result["native_status_before"] = native.get("status")
        result["native_url"] = native.get("url")

        # Keep the original profile in memory and temporarily expose only the
        # one-row DQ200 feed. This prevents the manual upload endpoint from
        # processing the other two registered feeds.
        temporary = profile_payload(original, matching)
        profile_changed = True
        temp_post_response = av._request("POST", "/autoload/v2/profile", json=temporary, retries=1)
        result["mutations"]["profile_updates"] += 1
        result["temporary_profile_post_response"] = temp_post_response
        temp_actual = get_profile()
        result["temporary_profile_observed"] = {
            "autoload_enabled": temp_actual.get("autoload_enabled"),
            "allow_pay_over_limit": temp_actual.get("allow_pay_over_limit"),
            "feeds": [{"feed_name": x.get("feed_name"), "feed_url": x.get("feed_url")}
                      for x in temp_actual.get("feeds_data") or []],
            "schedule": temp_actual.get("schedule"),
        }
        save(result)
        temp_feeds = temp_actual.get("feeds_data") or []
        require(len(temp_feeds) == 1 and temp_feeds[0].get("feed_url") == FEED_URL,
                "Temporary profile did not isolate the exact DQ200 feed URL")
        require(temp_actual.get("autoload_enabled") is True,
                "Autoload unexpectedly disabled during isolated run")
        require(temp_actual.get("allow_pay_over_limit") is False,
                "Temporary profile changed the over-limit spending protection")
        result["status"] = "isolated_profile_verified"
        save(result)

        # Official upload endpoint processes all rows in the configured feed.
        # This configured feed was verified above to contain exactly one row.
        try:
            upload_response = av._request("POST", "/autoload/v1/upload", retries=1)
            result["upload_request"] = {"accepted": True, "response_type": type(upload_response).__name__}
            result["mutations"]["autoload_upload_requests"] += 1
            result["status"] = "upload_accepted_waiting_for_exact_item"
            save(result)
        except Exception as exc:
            # Never repeat a possibly accepted manual upload.
            result["upload_request"] = {
                "accepted": False,
                "ambiguous_no_retry": True,
                "error_type": type(exc).__name__,
                "error": str(exc)[:350],
            }
            result["status"] = "upload_request_ambiguous_no_retry"
            save(result)

        deadline = time.time() + 720
        new_report = None
        matched = None
        while time.time() < deadline:
            report = current_upload()
            report_id = report.get("upload_id") or report.get("id")
            if report_id and report_id != before_id:
                new_report = report
                items = current_items()
                hits = [x for x in items if x.get("ad_id") == FEED_ID or x.get("avito_id") == ITEM_ID]
                if hits:
                    matched = hits[-1]
                    result["upload_item"] = matched
                result["upload_id"] = report_id
                result["upload_status"] = report.get("status")
                if report.get("status") != "processing":
                    break
            time.sleep(10)

        require(new_report is not None, "No new Avito upload report appeared within 12 minutes")
        result["upload_report"] = {
            "upload_id": result.get("upload_id"),
            "status": result.get("upload_status"),
            "started_at": new_report.get("started_at"),
            "finished_at": new_report.get("finished_at"),
        }
        require(result.get("upload_status") in ("success", "success_warning"),
                "Avito autoload did not finish successfully: " + str(result.get("upload_status")))
        require(matched is not None, "The exact DQ200 item is absent from the new upload report")
        require(matched.get("section", {}).get("slug") == "success_published",
                "Avito did not confirm successful publication of the exact DQ200 item")
        result["status"] = "autoload_report_confirms_target_published"
        save(result)

        # Verify the exact old Avito ID became active and kept the approved price.
        active = False
        for _ in range(12):
            native_after = target_item(uid)
            snapshot = board.listing_snapshot()
            candidate = snapshot.get(ITEM_ID)
            if (native_after.get("status") == "active" and candidate
                    and candidate.get("status") == "active"
                    and int(candidate.get("price") or 0) == EXPECTED_PRICE):
                title = str(candidate.get("title") or "").lower()
                require("dq200" in title and "мехатроник" in title and "с гарантией" in title,
                        "Reactivated Avito title differs from the approved listing")
                active = True
                result["active_item"] = {
                    "id": ITEM_ID,
                    "status": candidate.get("status"),
                    "price": int(candidate.get("price")),
                    "title": candidate.get("title"),
                    "url": candidate.get("url"),
                }
                break
            time.sleep(10)
        require(active, "Avito report succeeded but exact existing listing is not yet verified active")
        result["target_active"] = True
        result["status"] = "target_active_verified"
        save(result)
    finally:
        if profile_changed and original is not None:
            original_payload = profile_payload(original, original["feeds_data"])
            restore_error = None
            try:
                av._request("POST", "/autoload/v2/profile", json=original_payload, retries=1)
                result["mutations"]["profile_updates"] += 1
            except Exception as exc:
                restore_error = exc
            restored, actual = verify_profile(original_payload)
            if not restored and restore_error is not None:
                # One read-checked recovery attempt; never blindly repeat.
                av._request("POST", "/autoload/v2/profile", json=original_payload, retries=1)
                result["mutations"]["profile_updates"] += 1
                restored, actual = verify_profile(original_payload)
            result["profile_restored"] = restored
            result["profile_after_restore"] = {
                "autoload_enabled": actual.get("autoload_enabled"),
                "feed_count": len(actual.get("feeds_data") or []),
                "feed_names": [f.get("feed_name") for f in actual.get("feeds_data") or []],
                "schedule_restored": normalized_schedule(actual.get("schedule") or []) == normalized_schedule(original_payload["schedule"]),
            }
            save(result)
            require(restored, "CRITICAL: original three-feed Avito profile could not be verified restored")
        else:
            result["profile_restored"] = True

    require(result.get("target_active") is True, "Target DQ200 listing was not verified active")
    require(result.get("profile_restored") is True, "Original Avito profile was not restored")
    result["status"] = "restored_and_verified"
    result["completed_at_utc"] = now()
    save(result)
    print("DQ200_RESTORE_FINAL", result["status"], flush=True)

if __name__ == "__main__":
    main()
