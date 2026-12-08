"""Replace ONLY VideoFileURL in existing registered Avito autoload feeds.
Stages new release assets with immutable backup names. Does not change titles,
prices, photos, promo, stock, autoload schedules or create advertisements.
Verification of PUBLIC feed bytes is not proof Avito has completed ingestion.
"""
from __future__ import annotations

from io import BytesIO
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from xml.etree import ElementTree as ET

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.inspect_mechatronics_video_20261208 import is_mechatronic
from scripts.publish_mechatronics_video_20261208 import read_config, verified_video
from scripts import avito_boards_listing_20261127 as boards
from scripts import avito_dq200_watermarks_20261126 as books
from scripts.apply_dq200_prices_20261120 import rename_asset
import avito_feed as af

OUT = ROOT / "data/mechatronics_video_avito_20261208_result.json"
AD_RE = re.compile(rb"<Ad(?:\s[^>]*)?>.*?</Ad>", re.S)
VIDEO_RE = re.compile(rb"<VideoFileURL(?:\s[^>]*)?>.*?</VideoFileURL>", re.S)
BASE = boards.BASE


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def require(value, message):
    if not value:
        raise RuntimeError(message)


def title_for_xlsx(row):
    title = row[af.COL_TITLE - 1] if len(row) >= af.COL_TITLE else ""
    return str(title or "")


def patch_xlsx(raw, url):
    wb = load_workbook(BytesIO(raw))
    require(af.SHEET_ADS in wb.sheetnames, "Avito workbook missing official Ads sheet")
    sheet = wb[af.SHEET_ADS]
    changed = []
    before = [tuple(row) for row in sheet.iter_rows(min_row=af.FIRST_DATA_ROW, values_only=True)]
    for number, values in enumerate(before, start=af.FIRST_DATA_ROW):
        if not is_mechatronic(title_for_xlsx(values)):
            continue
        sku = str(values[af.COL_ID - 1] or "")
        if sheet.cell(number, af.COL_VIDEO_FILE_URL).value != url:
            sheet.cell(number, af.COL_VIDEO_FILE_URL).value = url
            changed.append(sku)
    if not changed:
        return raw, []
    data = BytesIO()
    wb.save(data)
    wb.close()
    updated = data.getvalue()
    reread = load_workbook(BytesIO(updated), read_only=True, data_only=True)
    after = [tuple(r) for r in reread[af.SHEET_ADS].iter_rows(
        min_row=af.FIRST_DATA_ROW, values_only=True)]
    reread.close()
    require(len(before) == len(after), "Avito row count changed")
    for a, b in zip(before, after):
        require(len(a) == len(b), "Avito row width changed")
        a, b = list(a), list(b)
        if is_mechatronic(title_for_xlsx(a)):
            a[af.COL_VIDEO_FILE_URL - 1] = b[af.COL_VIDEO_FILE_URL - 1]
        require(a == b, "Avito workbook modified non-video value")
    return updated, changed


def patch_ad(raw, url):
    ad = ET.fromstring(raw)
    title = ad.findtext("Title") or ""
    if not is_mechatronic(title):
        return raw, None
    identifier = ad.findtext("AvitoId") or ad.findtext("Id") or title
    value = ("<VideoFileURL>" + url + "</VideoFileURL>").encode("utf-8")
    if VIDEO_RE.search(raw):
        amended, count = VIDEO_RE.subn(lambda _: value, raw, count=1)
        require(count == 1, "Ambiguous Avito video element")
    else:
        require(raw.count(b"</Ad>") == 1, "Ambiguous Avito Ad ending")
        amended = raw.replace(b"</Ad>", value + b"</Ad>")
    old_copy = ET.fromstring(raw)
    new_copy = ET.fromstring(amended)
    for node in (old_copy, new_copy):
        for existing in list(node):
            if existing.tag == "VideoFileURL":
                node.remove(existing)
    require(ET.tostring(old_copy) == ET.tostring(new_copy),
            "Non-video Avito XML field changed")
    return amended, str(identifier)


def patch_xml(raw, url):
    changed = []
    def replace(match):
        original = match.group()
        amended, identifier = patch_ad(original, url)
        if original != amended:
            changed.append(identifier)
        return amended
    result, count = AD_RE.subn(replace, raw)
    require(count > 0, "No Ad elements in registered XML")
    return result, changed


def stable_name(feed_url):
    require(feed_url.startswith(BASE), "Unexpected feed host")
    name = feed_url[len(BASE):].split("?", 1)[0]
    require(name and "/" not in name and name.endswith((".xlsx", ".xml")),
            "Unsupported existing Avito feed type")
    return name


def apply(url):
    require(os.environ.get("GITHUB_REF") == "refs/heads/main", "Main branch only")
    profile = boards.profile()
    signature = boards.account_config_fingerprint(profile)
    names = sorted({stable_name(f["feed_url"]) for f in profile["feeds_data"]
                    if f.get("feed_url", "").startswith(BASE)
                    and f.get("feed_url", "").split("?", 1)[0].endswith((".xlsx", ".xml"))})
    require(names, "No supported registered Avito feeds")
    report = {"public_feeds_changed": {}, "public_feeds_unchanged": [],
              "source_verified": True, "status": "started", "changed_feed_rows": 0}
    for name in names:
        old_asset, raw = books.stable(books.release(), name)
        if name.endswith(".xlsx"):
            amended, ids = patch_xlsx(raw, url)
            mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        else:
            amended, ids = patch_xml(raw, url)
            mime = "application/xml"
        if not ids:
            report["public_feeds_unchanged"].append(name)
            continue
        if amended == raw:
            raise RuntimeError("Internal Avito media patch returned no change")
        stem, extension = name.rsplit(".", 1)
        stage = stem + ".mechvideo20261208." + sha(amended)[:16] + "." + extension
        backup = stem + ".before-mechvideo20261208-" + str(old_asset["id"]) + "." + extension
        state = books.release()
        require(books.asset(state, name).get("id") == old_asset["id"],
                "Existing Avito feed was changed concurrently")
        # Upload and read back immutable candidate BEFORE renaming live asset.
        replacement = books.upload(state, stage, amended, mime)
        require(replacement.get("id") != old_asset["id"], "Stage points to old feed")
        require(not books.asset(books.release(), backup), "Backup name already exists")
        try:
            rename_asset(old_asset["id"], backup)
            rename_asset(replacement["id"], name)
            current_asset, current_bytes = books.stable(books.release(), name)
            require(current_asset["id"] == replacement["id"] and current_bytes == amended,
                    "Changed public Avito feed did not pass byte readback")
        except Exception:
            # Restore the exact original stable release asset on an uncertain promotion.
            present = books.release()
            current = books.asset(present, name)
            saved = books.asset(present, backup)
            if current and current["id"] == replacement["id"]:
                rename_asset(replacement["id"], stage)
            if saved and saved["id"] == old_asset["id"]:
                rename_asset(old_asset["id"], name)
            raise
        report["public_feeds_changed"][name] = {
            "rows": ids, "old_asset_id": old_asset["id"],
            "new_asset_id": replacement["id"], "backup_asset": backup,
            "video_cell_only": True,
        }
        report["changed_feed_rows"] += len(ids)
        require(boards.account_config_fingerprint(boards.profile()) == signature,
                "Avito autoload profile changed")
    report["status"] = "public_feeds_published_awaiting_avito_polling"
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main():
    url = verified_video(read_config())
    report = apply(url)
    print(json.dumps({"status": report["status"],
                      "changed_feed_rows": report["changed_feed_rows"],
                      "changed_feeds": list(report["public_feeds_changed"])},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
