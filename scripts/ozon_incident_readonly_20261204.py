#!/usr/bin/env python3
"""One-shot Ozon incident evidence. Read-only API; no buyer PII retained."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.ozon_profit_snapshot import (
    ReadOnlyOzonClient, SnapshotError, catalogue_identity, read_pages,
    safe_error, scoped_rows, stamp, write_json,
)

TARGETS = {
    "0107756406-0461-1", "0103215771-0147-1", "38004482-0380-1",
    "47553715-0985-1", "0206237438-0092-1",
    "0267161392-0022-1", "0121299813-0138-1", "48502965-0107-3",
    "68006429-0039-2", "38004482-0380-2",
}
PREFIX = "0207293146-"
DATES = ("2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04")
SINCE = "2026-11-27T21:00:00Z"
SERVICE_KEYS = {
    "marketplace_service_item_fulfillment", "marketplace_service_item_pickup",
    "marketplace_service_item_dropoff_pvz", "marketplace_service_item_dropoff_sc",
    "marketplace_service_item_dropoff_ff", "marketplace_service_item_direct_flow_trans",
    "marketplace_service_item_return_flow_trans", "marketplace_service_item_deliv_to_customer",
    "marketplace_service_item_return_not_deliv_to_customer", "marketplace_service_item_return_part_goods_customer",
    "marketplace_service_item_return_after_deliv_to_customer",
}
MONEY_KEYS = {
    "price", "old_price", "payout", "commission_amount", "commission_percent",
    "total_discount_value", "total_discount_percent", "client_price", "customer_price",
    "seller_price", "sale_amount", "sale_commission", "commission", "total_accrued",
    "accrued", "amount", "total_amount", "quantity", "delivery_price",
}
ID_KEYS = {"sku", "product_id", "type_id", "id", "accrual_id", "posting_number", "posting_id", "number"}
TEXT_KEYS = {"offer_id", "status", "substatus", "created_at", "in_process_at", "accrued_category", "currency_code", "customer_currency_code", "date", "accrual_date"}
NESTED_KEYS = {"products", "financial_data", "item_services", "posting_services", "posting", "commission", "delivery", "services", "fees", "item_fees", "non_item_fee"}


def numeric(value):
    if value is None:
        return None
    if isinstance(value, dict):
        out = {}
        for key in ("amount", "value"):
            if key in value:
                out[key] = numeric(value[key])
        for key in ("currency", "currency_code"):
            if isinstance(value.get(key), str) and re.fullmatch(r"[A-Z]{3}", value[key]):
                out[key] = value[key]
        return out
    try:
        number = Decimal(str(value))
        return str(number) if number.is_finite() else None
    except InvalidOperation:
        return None


def financial_only(value):
    """Explicit field allowlist; customer/address/name/barcode objects are dropped."""
    if isinstance(value, list):
        return [financial_only(row) for row in value if isinstance(row, dict)]
    if not isinstance(value, dict):
        return None
    out = {}
    for key, child in value.items():
        if key in NESTED_KEYS and isinstance(child, (dict, list)):
            out[key] = financial_only(child)
        elif key in MONEY_KEYS or key in SERVICE_KEYS:
            out[key] = numeric(child)
        elif key in ID_KEYS and re.fullmatch(r"[0-9-]+", str(child)):
            out[key] = str(child)
        elif key in TEXT_KEYS and isinstance(child, str):
            out[key] = child
    return out


def target(row):
    ident = str(row.get("posting_number") or row.get("number") or "")
    return (ident in TARGETS or ident.startswith(PREFIX)
            or any(p.get("offer_id") == "0AM325025B" for p in row.get("products", []) if isinstance(p, dict)))


def posting_request(body, calls, scheme="FBS"):
    """Only two existing, verified read-only listing endpoints are reachable."""
    paths = {"FBS": "/v4/posting/fbs/list", "FBO": "/v3/posting/fbo/list"}
    if scheme not in paths:
        raise SnapshotError("posting_scheme_not_allowlisted")
    path = paths[scheme]
    for attempt in range(3):
        event = {"endpoint": path, "started_at": stamp()}
        calls.append(event)
        try:
            response = requests.post(
                "https://api-seller.ozon.ru" + path, json=body,
                headers={"Client-Id": os.environ["OZON_CLIENT_ID"], "Api-Key": os.environ["OZON_API_KEY"]},
                timeout=(10, 30), allow_redirects=False,
            )
        except requests.RequestException:
            event["error"] = "transport_error"
            if attempt < 2:
                time.sleep(attempt + 1)
                continue
            raise SnapshotError("posting_transport_error") from None
        event["http_status"] = response.status_code
        if response.status_code == 429 or response.status_code >= 500:
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
        if not 200 <= response.status_code < 300:
            raise SnapshotError("posting_http_error", path=path, http_status=response.status_code)
        try:
            return response.json()
        except ValueError:
            raise SnapshotError("posting_invalid_json") from None
    raise SnapshotError("posting_retry_limit")


def collect_postings(to, calls, scheme="FBS"):
    rows, seen, cursors = [], set(), set()
    cursor, offset, complete = "", 0, False
    for page in range(10):  # bounded at 1,000 returned postings
        body = {"filter": {"since": SINCE, "to": to}, "limit": 100,
                "with": {"analytics_data": False, "financial_data": True}}
        if scheme == "FBO":
            body["with"]["legal_info"] = False
        if cursor:
            body["cursor"] = cursor
        elif offset:
            body["offset"] = offset
        raw = posting_request(body, calls, scheme=scheme)
        env = raw.get("result", raw) if isinstance(raw, dict) else raw
        part = env if isinstance(env, list) else env.get("postings", [])
        if not isinstance(part, list):
            raise SnapshotError("posting_rows_schema_unknown")
        for item in part:
            ident = item.get("posting_number")
            if not ident or ident in seen:
                raise SnapshotError("posting_identity_missing_or_repeated")
            seen.add(ident)
            rows.append(financial_only(item))
        more = len(part) >= 100 if isinstance(env, list) else env.get("has_next") is True
        if not more:
            complete = True
            break
        nxt = "" if isinstance(env, list) else env.get("cursor", "")
        if not part or (nxt and nxt in cursors):
            raise SnapshotError("posting_pagination_stalled")
        if nxt:
            cursors.add(nxt)
            cursor = nxt
        else:
            offset += len(part)
    return rows, {"complete": complete, "pages": page + 1, "count": len(rows),
                  "since": SINCE, "to": to, "financial_data_requested": True,
                  "with_financial_data": sum(bool(r.get("financial_data")) for r in rows)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fbo-only", action="store_true")
    args = parser.parse_args()
    out = args.output.resolve()
    if out.exists():
        raise SystemExit("Output directory must be new")
    out.mkdir(parents=True)
    now = datetime.now(timezone.utc)
    if not datetime(2026, 12, 4, tzinfo=timezone.utc) <= now < datetime(2026, 12, 5, tzinfo=timezone.utc):
        raise SystemExit("One-shot Dec 4 diagnostic window expired")
    doc = {"mode": "READ_ONLY", "marketplace_mutations": 0, "started_at": stamp(), "sections": {}, "errors": []}
    write_json(out / "manifest.json", doc)
    if args.fbo_only:
        calls, postings = [], []
        try:
            postings, meta = collect_postings(now.isoformat().replace("+00:00", "Z"), calls, scheme="FBO")
            doc["sections"]["fbo_postings"] = meta
        except Exception as exc:
            doc["errors"].append({"section": "fbo_postings", **safe_error(exc)})
        doc["requests"] = calls
        doc["completed_at"] = stamp()
        doc["complete"] = not doc["errors"] and doc["sections"].get("fbo_postings", {}).get("complete") is True
        write_json(out / "fbo_postings_financial_sanitized.json", postings)
        write_json(out / "manifest.json", doc)
        summary = {"manifest": doc, "target_postings": [p for p in postings if target(p)]}
        write_json(out / "summary.json", summary)
        print("OZON_INCIDENT_FBO_SUMMARY=" + json.dumps(summary, ensure_ascii=False))
        return 0 if doc["complete"] else 2
    client = ReadOnlyOzonClient(os.environ.get("OZON_CLIENT_ID", ""), os.environ.get("OZON_API_KEY", ""))
    products, meta = read_pages(client, "/v3/product/list", {"filter": {"visibility": "ALL"}, "last_id": "", "limit": 100}, max_pages=20)
    doc["sections"]["products"] = meta
    write_json(out / "products.json", products)
    catalogue, identity = catalogue_identity(products)
    doc["sections"]["identity"] = identity
    prices = []
    for kind, path, filename in (
        ("prices", "/v5/product/info/prices", "prices.json"),
        ("stocks", "/v4/product/info/stocks", "stocks.json"),
        ("info", "/v3/product/info/list", "product_identity.json"),
    ):
        rows, meta = scoped_rows(client, path, catalogue, kind=kind)
        doc["sections"][kind] = meta
        if kind == "prices":
            prices = rows
        if kind == "info":
            rows = [{"offer_id": r.get("offer_id"), "product_id": r.get("id", r.get("product_id")),
                     "sku": r.get("sku"), "sources": [{"sku": s.get("sku")} for s in r.get("sources", []) if isinstance(s, dict)]} for r in rows]
        write_json(out / filename, rows)
    posting_calls, postings = [], []
    try:
        postings, meta = collect_postings(now.isoformat().replace("+00:00", "Z"), posting_calls)
        doc["sections"]["postings"] = meta
    except Exception as exc:
        doc["errors"].append({"section": "postings", **safe_error(exc)})
    write_json(out / "fbs_postings_financial_sanitized.json", postings)
    accruals = []
    for day in DATES:
        fingerprint = lambda row: hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()
        rows, meta = read_pages(client, "/v1/finance/accrual/by-day", {"date": day}, keys=("accruals",),
                                limit=None, identity=fingerprint, max_pages=30)
        clean_rows = [{"collection_date": day, **financial_only(row)} for row in rows]
        accruals.extend(clean_rows)
        doc["sections"]["finance_" + day] = meta
        write_json(out / ("accruals_" + day + ".json"), clean_rows)
    doc["completed_at"] = stamp()
    doc["requests"] = client.calls + posting_calls
    doc["current_day_is_partial"] = True
    doc["complete"] = not doc["errors"] and all(s.get("status", "ok") == "ok" and s.get("complete", True) for s in doc["sections"].values())
    write_json(out / "manifest.json", doc)
    summary = {"manifest": doc, "target_postings": [p for p in postings if target(p)],
               "target_accruals": [a for a in accruals if target(a) or target(a.get("posting") or {})],
               "prices_compact": [{"offer_id": r.get("offer_id"), "product_id": r.get("product_id"), "price": r.get("price"), "commissions": r.get("commissions")} for r in prices]}
    write_json(out / "summary.json", summary)
    print("OZON_INCIDENT_SUMMARY=" + json.dumps({"complete": doc["complete"], "price_count": len(prices),
          "postings": doc["sections"].get("postings"), "errors": doc["errors"], "target_postings": summary["target_postings"],
          "target_accruals": summary["target_accruals"]}, ensure_ascii=False))
    return 0 if doc["complete"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
