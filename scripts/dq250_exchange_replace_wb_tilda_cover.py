"""Replace the known DQ250 cover and verify the two public photos pixel by pixel."""
import hashlib
import json
import sys
import time
from pathlib import Path

import requests

from dq250_exchange_media_wb_tilda import (
    SKU, WB_ID, SITE_UID, download, image, lookup, note, similarity,
    site_gallery, site_row,
)


def source_images():
    manifest = json.loads(Path("data/dq250_exchange_cover_replacement.json").read_text())
    if manifest["sku"] != SKU:
        raise ValueError("Unexpected SKU")
    for name in ("old", "new", "clean"):
        asset = manifest[name]
        raw = download(asset["url"])
        if hashlib.sha256(raw).hexdigest() != asset["sha256"]:
            raise ValueError("Incorrect source checksum")
        asset["pixels"] = image(raw)
    if similarity(manifest["old"]["pixels"], manifest["new"]["pixels"]) < 1:
        raise ValueError("Expected old and new covers to differ visibly")
    return manifest


def gallery_state(urls, sources):
    if len(urls) != 2:
        return {"state": "unexpected_gallery_size", "count": len(urls)}
    photos = []
    for url in urls:
        response = requests.get(url, timeout=25, params={"verification": time.time_ns()},
                                headers={"Cache-Control": "no-cache"})
        response.raise_for_status()
        photos.append(image(response.content))
    distances = [{k: round(similarity(photo, sources[k]["pixels"]), 3)
                  for k in ("old", "new", "clean")} for photo in photos]
    choices = [sorted(d, key=d.get) for d in distances]
    def reliable(pos, name):
        first, second = choices[pos][:2]
        d = distances[pos]
        return name == first and d[first] < 14 and d[second] - d[first] >= 0.4
    state = "unrecognized"
    if reliable(1, "clean"):
        if reliable(0, "new"):
            state = "new"
        elif reliable(0, "old"):
            state = "old"
    return {"state": state, "distances": distances, "urls": urls}


def wildberries(sources, apply):
    import wb_client as wb

    def read():
        row = lookup(wb.list_cards(), "vendorCode", "title")
        if not row or row["nmID"] != WB_ID or row.get("video"):
            raise ValueError("Card identity or gallery changed")
        return row, [g["big"] for g in row.get("photos") or []]

    row, urls = read()
    before = gallery_state(urls, sources)
    note("wb_cover_before", **before)
    if before["state"] == "new":
        return
    if before["state"] != "old":
        raise ValueError("Unexpected WB gallery; leave media intact")
    if apply:
        result = wb.update_media(WB_ID, [sources["new"]["url"], sources["clean"]["url"]], retries=1)
        if result.get("error"):
            raise ValueError("Wildberries rejected the submitted cover")
        note("wb_cover_submitted", nmID=WB_ID, response=result)
    protected = {k: row.get(k) for k in ("nmID", "vendorCode", "title", "description", "dimensions")}
    for pause in (2, 5, 10, 15, 20, 30, 45, 45, 60, 60):
        time.sleep(pause)
        now, urls = read()
        if any(now.get(k) != v for k, v in protected.items()):
            raise ValueError("Other product data changed concurrently")
        try:
            audit = gallery_state(urls, sources)
        except (requests.RequestException, OSError):
            continue
        if audit["state"] == "new":
            note("wb_cover_verified", nmID=WB_ID, **audit)
            return
    note("wb_cover_last_state", **gallery_state(urls, sources))
    raise ValueError("New Wildberries cover has not yet been seen")


def tilda(sources):
    row = site_row()
    audit = gallery_state(site_gallery(row), sources)
    note("site_cover_readback", uid=SITE_UID, **audit)
    if audit["state"] == "old":
        note("site_editor_required", uid=SITE_UID,
             reason="CommerceML appends changed images to a non-empty gallery. Exact replacement requires a Tilda product editor session.")
    elif audit["state"] != "new":
        raise ValueError("Unexpected Tilda photos; preserve merchant media")


if __name__ == "__main__":
    channel, mode = sys.argv[1:]
    sources = source_images()
    if mode not in {"apply", "verify"}:
        raise ValueError("Unknown mode")
    if channel == "wb":
        wildberries(sources, mode == "apply")
    elif channel == "tilda":
        tilda(sources)
    else:
        raise ValueError("Unknown channel")
