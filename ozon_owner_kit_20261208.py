"""Owner-approved single Ozon plate repair kit price recovery, exact SKU only.
Price 12_990 RUB; FBS stock target 65 belongs to a separate stock writer.
"""
from __future__ import annotations
import copy,json
from datetime import datetime,timezone
from pathlib import Path
from decimal import Decimal
from ozon_promo_batch import scope_digest

SKU="0am325025"
PRODUCT_ID=1502064768
DECISION_ID="ozon-owner-kit-20261208"
TARGET=12990
CURRENT=13850
OLD_PRICE=19500
STOCK_FBS=65
DEFAULT_PLAN=Path(__file__).resolve().parent/"data/ozon_owner_kit_20261208/approved_plan.json"
FIELDS=("price","min_price","old_price","currency_code","auto_action_enabled","auto_add_to_ozon_actions_list_enabled")

def expected_before_fields():
    return {"price":CURRENT,"min_price":CURRENT,"old_price":OLD_PRICE,
            "currency_code":"RUB","auto_action_enabled":False,
            "auto_add_to_ozon_actions_list_enabled":False}

def validate_approved_plan(plan):
    if not isinstance(plan,dict) or plan.get("schema_version")!=1 or plan.get("decision_id")!=DECISION_ID:
        raise ValueError("Wrong kit approval")
    if plan.get("approved") is not True or plan.get("enabled") is not True:
        raise ValueError("Owner kit approval not enabled")
    if plan.get("source")!={"report":"data/leoparts_ozon_avito_comparison_20261208.json",
                             "last_price_snapshot":"2026-12-08","owner_confirmed_stock":65}:
        raise ValueError("Unexpected source or quantity")
    if plan.get("approvalReference")!="Owner instruction 2026-12-08: ремкомплект с гидроплитой 0am325025, делаем цену 12990 ₽ и остаток 65 FBS":
        raise ValueError("Unknown owner authorization")
    if len(plan.get("items") or [])!=1:
        raise ValueError("Kit approval must have one exact item")
    item=plan["items"][0]
    for field,expected in {"sku":SKU,"product_id":PRODUCT_ID,"expected_current_price":CURRENT,
                           "target_price":TARGET,"experiment_floor_rub":TARGET,
                           "expected_before_fields":expected_before_fields(),
                           "allowed_action_ids":[]}.items():
        if item.get(field)!=expected:
            raise ValueError("Unapproved kit field "+field)
    if plan.get("scope_sha256") != scope_digest(plan):
        raise ValueError("Ozon kit owner scope digest changed")
    return True

def exact_payload():
    return {"prices":[{"offer_id":SKU,"product_id":PRODUCT_ID,
        "price":str(TARGET),"min_price":str(TARGET),
        "old_price":str(OLD_PRICE),"currency_code":"RUB"}]}

def validate_kit_request(item,operation,path,payload,*,now=None):
    if item.get("sku")!=SKU or operation!="price" or path!="/v1/product/import/prices":
        raise ValueError("Only exact SKU price change allowed")
    if payload!=exact_payload():raise ValueError("Price request not exactly owner-approved")
    observation=item.get("last_verified") or item.get("initial_verified")
    if not isinstance(observation,dict) or observation.get("decision_id")!=DECISION_ID or observation.get("verified") is not True:
        raise ValueError("Missing verified observation")
    if observation.get("source")!="live_Ozon_API_readback" or observation.get("product_id")!=PRODUCT_ID:
        raise ValueError("Current Ozon product identity not verified")
    try:when=datetime.fromisoformat(str(observation.get("observed_at","")).replace("Z","+00:00"))
    except ValueError:raise ValueError("Missing observed time") from None
    now=now or datetime.now(timezone.utc)
    if when.tzinfo is None or not 0<=(now-when).total_seconds()<=300:
        raise ValueError("Stale Ozon observation")
    fields=observation.get("fields") or {}
    for key,expected in expected_before_fields().items():
        value=fields.get(key)
        if key in ("price","min_price","old_price"):
            if Decimal(str(value))!=Decimal(str(expected)):
                raise ValueError("Current Ozon price drifted")
        elif value!=expected:raise ValueError("Ozon owner commercial field drifted "+key)
    return True

def recorded_runtime(plan,observation):
    validate_approved_plan(plan)
    runtime=copy.deepcopy(plan)
    item=runtime["items"][0]
    item["last_verified"]=copy.deepcopy(observation)
    payload=exact_payload()
    validate_kit_request(item,"price","/v1/product/import/prices",payload)
    from ozon_control_guard import payload_digest
    record={"request_id":"owner-plate-kit-20261208","sku":SKU,"operation":"price",
            "action_id":None,"path":"/v1/product/import/prices","payload":payload,
            "payload_sha256":payload_digest(payload)}
    item["requests"]=[record]
    return runtime,record
