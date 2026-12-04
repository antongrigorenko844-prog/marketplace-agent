"""Publish verified designer galleries to the four already bound Avito ads."""
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

import requests

from scripts import avito_boards_listing_20261127 as boards
from scripts import avito_dq200_watermarks_20261126 as books
from scripts import avito_mechatronics_unified_20261130 as assembled

p = boards.p
require, sha = boards.require, boards.sha
ROOT = boards.ROOT
DATA = ROOT / "data"
REQUEST = DATA / "avito_designer_galleries_20261205.json"
JOURNAL = DATA / "avito_designer_galleries_20261205_result.json"
EVIDENCE = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "avito_designer_readback_20261205.json"
PRIMARY, ISOLATED, XML = books.PRIMARY, books.ISOLATED, boards.ASSET
AD_A, AD_B, AD_C, AD_D = "8312205273", "8477970233", "8580863654", "8608623767"
BINDINGS = {AD_A: books.base.SKU, AD_B: books.base.NEW_ID, AD_C: boards.FEED_ID, AD_D: assembled.FEED_ID}
BOOK_IDS = {PRIMARY: AD_A, ISOLATED: AD_B}
COUNTS = {AD_A: 7, AD_B: 7, AD_C: 10, AD_D: 10}
FILES = (PRIMARY, ISOLATED, XML)
REPO = "antongrigorenko844-prog/marketplace-agent"
IMAGE_BLOCK = re.compile(rb"<Images(?:\s[^>]*)?>.*?</Images>", re.S)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def media_urls(verify_bytes):
    request = read(REQUEST)
    require(set(request) == set(COUNTS), "Expected exactly four approved Avito listings")
    urls = {}
    seen = {}
    for ad_id, rows in request.items():
        require(len(rows) == COUNTS[ad_id], "Invalid gallery size for " + ad_id)
        urls[ad_id] = []
        for row in rows:
            url, digest = row["url"], row["sha256"]
            parsed = urlsplit(url)
            raw = parsed.netloc == "raw.githubusercontent.com" and re.fullmatch(
                "/" + REPO + r"/[a-f0-9]{40}/[^?#]+", parsed.path)
            asset = url.startswith(boards.BASE) and "/" not in url[len(boards.BASE):].split("?")[0]
            require(parsed.scheme == "https" and not parsed.fragment and (raw or asset),
                    "Unrecognized designer image host/path")
            require(re.fullmatch(r"[a-f0-9]{64}", digest), "Invalid designer image digest")
            require(url not in seen or seen[url] == digest, "Conflicting image digests")
            if verify_bytes and url not in seen:
                response = requests.get(url, timeout=45)
                response.raise_for_status()
                body = response.content
                require(body.startswith(b"\x89PNG\r\n\x1a\n") or body.startswith(b"\xff\xd8\xff"),
                        "Image URL did not serve PNG/JPEG")
                require(sha(body) == digest, "Public image bytes differ: " + url)
            seen[url] = digest
            urls[ad_id].append(url)
        require(len(set(urls[ad_id])) == len(rows), "Repeated image URL in " + ad_id)
    return urls


def prior_galleries():
    bare = read(DATA / "avito_dq200_watermarks_20261126_result.json")["desired"]
    return {
        AD_A: bare[PRIMARY], AD_B: bare[ISOLATED],
        AD_C: read(DATA / "avito_boards_listing_20261127_result.json")["gallery_urls"],
        AD_D: read(DATA / "avito_unified_board_numbers_title_20261130_result.json")["new_gallery_urls"],
    }


def check_old(ad_id, current, prior):
    require(current == prior[ad_id] or (ad_id == AD_C and current == prior[ad_id][:10]),
            "Existing gallery differs from the reviewed export: " + ad_id)


def book_row(raw, name):
    # The historical wrapper hardcodes old sales prices. This patch guards the
    # identity and preserves every other cell, whatever its current value.
    ad_id = BOOK_IDS[name]
    books.patcher.SKU, books.patcher.AV = BINDINGS[ad_id], int(ad_id)
    return books.patcher.avito_row(raw)


def book_gallery(raw, name):
    _, row = book_row(raw, name)
    return str(row[books.af.COL_IMAGE_URLS - 1] or "").splitlines()


def xml_galleries(raw):
    _, ads = boards.original_ads(raw)
    data = {}
    for ad_id in (AD_C, AD_D):
        node = ET.fromstring(ads[BINDINGS[ad_id]])
        require(node.findtext("AvitoId") in (None, "", ad_id), "Conflicting XML binding " + ad_id)
        require(len(node.findall("Images")) == 1, "Missing or ambiguous Images element")
        data[ad_id] = [x.get("url") for x in node.findall("Images/Image")]
    return data


def patch_file(raw, name, desired, prior):
    if name in BOOK_IDS:
        ad_id = BOOK_IDS[name]
        old = book_gallery(raw, name)
        if old == desired[ad_id]:
            return raw
        check_old(ad_id, old, prior)
        row, _ = book_row(raw, name)
        return books.patcher.patch_avito(raw, row, "\n".join(desired[ad_id]))
    galleries = xml_galleries(raw)
    _, ads = boards.original_ads(raw)
    result = raw
    for ad_id, old in galleries.items():
        if old == desired[ad_id]:
            continue
        check_old(ad_id, old, prior)
        blob = ads[BINDINGS[ad_id]]
        images = ET.Element("Images")
        for url in desired[ad_id]:
            ET.SubElement(images, "Image", {"url": url})
        replacement, count = IMAGE_BLOCK.subn(lambda _: ET.tostring(images, encoding="utf-8"), blob)
        require(count == 1 and result.count(blob) == 1, "Ambiguous target XML element")
        result = result.replace(blob, replacement, 1)
    require(xml_galleries(result) == {ad_id: desired[ad_id] for ad_id in (AD_C, AD_D)},
            "XML images roundtrip failed")
    return result


def staging_names(name, old_id, digest):
    stem, ext = name.rsplit(".", 1)
    return (f"{stem}.designer_20261205_{old_id}_{digest[:16]}.{ext}",
            f"{stem}.before_designer_20261205_{old_id}.{ext}")


def public_snapshot(name):
    asset, raw = books.stable(books.release(), name)
    return asset["id"], raw


def prepare(desired, prior):
    snap = {}
    for name in FILES:
        old_id, old = public_snapshot(name)
        new = patch_file(old, name, desired, prior)
        stage_name, backup_name = staging_names(name, old_id, sha(new))
        if new == old:
            snap[name] = {"old_id": old_id, "old_sha": sha(old), "new_sha": sha(new), "noop": True}
            continue
        mime = "application/xml" if name == XML else (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        new_asset = books.upload(books.release(), stage_name, new, mime)
        snap[name] = {"old_id": old_id, "new_id": new_asset["id"], "old_sha": sha(old),
                      "new_sha": sha(new), "stage": stage_name, "backup": backup_name}
    return snap


def promote(name, step):
    release = books.release()
    active = books.asset(release, name)
    if step.get("noop"):
        require(active and active["id"] == step["old_id"], "Source asset changed: " + name)
        return
    previous = books.asset(release, step["backup"])
    replacement = books.asset(release, step["stage"])
    if active and active["id"] == step["new_id"]:
        require(previous and previous["id"] == step["old_id"], "Previous asset is missing: " + name)
        return
    require(replacement and replacement["id"] == step["new_id"]
            and replacement.get("digest") == "sha256:" + step["new_sha"], "Stage changed: " + name)
    if active:
        require(active["id"] == step["old_id"] and active.get("digest") == "sha256:" + step["old_sha"]
                and not previous, "Concurrent change to source or backup: " + name)
        books.rename_asset(active["id"], step["backup"])
    else:
        require(previous and previous["id"] == step["old_id"], "Unexpected missing primary asset: " + name)
    books.rename_asset(step["new_id"], name)


def rollback(name, step):
    if step.get("noop"):
        return
    release = books.release()
    current, old = books.asset(release, name), books.asset(release, step["backup"])
    if current and current["id"] == step["old_id"]:
        return
    require(old and old["id"] == step["old_id"], "Refusing to roll back unknown source: " + name)
    if current:
        require(current["id"] == step["new_id"], "Concurrent edit during rollback: " + name)
        books.rename_asset(step["new_id"], step["stage"])
    books.rename_asset(step["old_id"], name)
    require(public_snapshot(name)[0] == step["old_id"], "Rollback verification failed: " + name)


def profile_and_bindings():
    configuration = boards.profile()
    registered = {f["feed_url"] for f in configuration["feeds_data"]}
    require({boards.BASE + name for name in FILES} <= registered, "Feeds not registered on Avito")
    for ad_id, fid in BINDINGS.items():
        books.exact_binding(fid, int(ad_id))
    return boards.account_config_fingerprint(configuration)


def check_source_file(name, step):
    asset_id, raw = public_snapshot(name)
    require(asset_id == step.get("new_id", step["old_id"]) and sha(raw) == step["new_sha"],
            "Public feed verification failed: " + name)


def publish(desired):
    require(os.environ.get("GITHUB_REF") == "refs/heads/main", "Main branch required")
    p.current_main()
    profile = profile_and_bindings()
    prior = prior_galleries()
    manifest = books.preflight_manifest(prior[AD_A], desired[AD_A])
    local_before = books.LOCAL.read_bytes()
    local_after = patch_file(local_before, PRIMARY, desired, prior)
    request_sha = sha(REQUEST.read_bytes())
    if JOURNAL.exists():
        job = read(JOURNAL)
        require(job["request_sha256"] == request_sha, "Request differs from staged publication")
    else:
        job = {"request_sha256": request_sha, "files": prepare(desired, prior), "status": "staged",
               "prepared_utc": p.stamp(), "listing_photo_counts": COUNTS}
        p.write_json(JOURNAL, job)
        p.checkpoint([JOURNAL], live=True)
    if job["status"] == "published_feeds_verified":
        # Other products may have changed after publication. A replay validates
        # the four current galleries without replacing a newer feed.
        for name in FILES:
            _, raw = public_snapshot(name)
            require(patch_file(raw, name, desired, prior) == raw, "Published gallery changed: " + name)
        return
    try:
        for name, step in job["files"].items():
            p.current_main()
            promote(name, step)
        for name, step in job["files"].items():
            check_source_file(name, step)
        require(boards.account_config_fingerprint(boards.profile()) == profile, "Autoload profile changed")
        p.current_main()
        books.LOCAL.write_bytes(local_after)
        p.write_json(books.MAN, manifest)
        job.update(status="published_feeds_verified", published_utc=p.stamp())
        p.write_json(JOURNAL, job)
        p.checkpoint([JOURNAL, books.LOCAL, books.MAN], live=True)
    except Exception:
        errors = []
        for name in reversed(FILES):
            try:
                rollback(name, job["files"][name])
            except Exception as exc:
                errors.append(f"{name}: {exc}")
        if errors:
            raise RuntimeError("Rollback requires readback: " + " | ".join(errors))
        raise


def readback(desired):
    report = {"checked_utc": p.stamp(), "public_feed": {}, "live_gallery": {}, "imports": []}
    for name in FILES:
        _, raw = public_snapshot(name)
        current = ({BOOK_IDS[name]: book_gallery(raw, name)} if name in BOOK_IDS else xml_galleries(raw))
        report["public_feed"].update({ad_id: urls == desired[ad_id] for ad_id, urls in current.items()})
    try:
        account = int(boards.api("GET", "/core/v1/accounts/self")["id"])
        for ad_id, urls in desired.items():
            item = boards.api("GET", f"/core/v1/accounts/{account}/items/{ad_id}/")
            photos = item.get("images") or item.get("photos") or []
            values = [x if isinstance(x, str) else x.get("url") or x.get("large") or x.get("big")
                      for x in photos]
            report["live_gallery"][ad_id] = {
                "item_status": item.get("status"),
                "exact_urls_verified": bool(values) and values == urls,
                "urls_returned": len(values),
            }
    except Exception as exc:
        report["live_read_error"] = type(exc).__name__
    for kind in ("current", "last_successful"):
        try:
            head, rows = boards.report_items(kind)
            last = {"kind": kind, "upload_id": head.get("upload_id"), "status": head.get("status"),
                    "matches": {}, "received_galleries": {}}
            report["imports"].append(last)
            for row in rows:
                ad_id = str(row.get("avito_id"))
                if ad_id in BINDINGS and row.get("ad_id") == BINDINGS[ad_id]:
                    last["matches"][ad_id] = {"section": row.get("section"), "status": row.get("avito_status"),
                                              "messages": [m.get("code") for m in row.get("messages") or []]}
            for source in head.get("feed_urls") or []:
                url = source.get("url", "")
                parsed = urlsplit(url)
                if parsed.scheme != "https" or parsed.netloc != "api.avito.ru" or not parsed.path.startswith("/autoload/v2/feed/content/"):
                    continue
                response = requests.get(url, headers={"Authorization": boards.av._headers()["Authorization"]},
                                        allow_redirects=False, timeout=35)
                if response.status_code != 200:
                    continue
                for name in FILES:
                    try:
                        galleries = ({BOOK_IDS[name]: book_gallery(response.content, name)}
                                     if name in BOOK_IDS else xml_galleries(response.content))
                    except Exception:
                        continue
                    for ad_id, actual in galleries.items():
                        last["received_galleries"][ad_id] = actual == desired[ad_id]
        except Exception as exc:
            report["imports"].append({"kind": kind, "error": type(exc).__name__})
    p.write_json(EVIDENCE, report)
    print(json.dumps(report, ensure_ascii=False))
    require(all(report["public_feed"].values()), "At least one registered feed has different gallery URLs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--readback", action="store_true")
    options = parser.parse_args()
    galleries = media_urls(verify_bytes=not options.readback)
    if not options.readback:
        publish(galleries)
    readback(galleries)
