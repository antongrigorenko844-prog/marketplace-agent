"""Owner-approved bid-only completion after budget update was verified at 2000 RUB.

Previous stage changed only the weekly budget and stopped before the bid call;
no budget write here. Applies 260 exact manual SearchBid changes once and
read-backs all 272 keyword bids. No retries on ambiguous results.
"""
from __future__ import annotations
import json, os, sys, subprocess
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
os.chdir(ROOT)
sys.path.insert(0,str(ROOT/".github/scripts"))
import direct_spend_control_20261215 as s
from direct_mass_negatives_apply_20261120 import atomic_save,stable

OUT=ROOT/"data/direct_spend_control_bids_only_20261215_result.json"
FAILED=ROOT/"data/direct_spend_control_20261215_result.json"
DIAG=ROOT/"data/direct_spend_control_diag_20261215.json"

def need(x,m):
    if not x:raise RuntimeError(m)
def now():return datetime.now(timezone.utc).isoformat()
def save(j):
    j["updated_utc"]=now()
    atomic_save(OUT,j)
    subprocess.run(["bash",".github/scripts/save_data.sh",str(OUT)],check=True,timeout=165)
    print("DIRECT_BIDS_ONLY",json.dumps({k:j.get(k) for k in
        ("status","bid_api_ack","bids_verified","bid_scope_verified","error")},
        ensure_ascii=False),flush=True)

def validate_docs():
    need(FAILED.exists() and DIAG.exists(),"Missing prior proof documents")
    prior=json.loads(FAILED.read_text(encoding="utf-8"))
    diag=json.loads(DIAG.read_text(encoding="utf-8"))
    need(prior.get("campaign_id")==s.CID and
         prior.get("budget_verified")==False and
         prior.get("budget_api_ack")==True and
         prior.get("budget_after_rub")==2000 and
         prior.get("bid_write_attempted")==False and
         prior.get("status")=="blocked_or_partial_review_needed",
         "Previous stage changed budget but did not attempt bids")
    need(diag.get("status")=="read_only" and
         diag.get("budget_rub")==2000 and
         diag.get("strategy_other_than_budget_same")==True and
         diag.get("keyword_inventory_same")==True and
         diag.get("bid_inventory_same")==True and
         diag.get("group_identity_same")==True and
         diag.get("campaign_neg_count")==700,
         "Fresh diagnosis does not confirm safe bid-only scope")
    return prior,diag

def check_live_against_diag(before,diag):
    need(s.current_week(before)==s.WEEK,
         "Campaign weekly budget is no longer 2,000 RUB")
    need(before["campaign"]["UnifiedCampaign"]["BiddingStrategy"]==diag["strategy_current"],
         "Campaign strategy drift after diagnosis")
    id_group={str(g["Id"]):g["Name"] for g in before["groups"]}
    original=json.loads(s.AUDIT.read_text(encoding="utf-8"))
    need(id_group==original["groups"],"Group names/IDs changed")
    keys={k["Id"]:k for k in before["keywords"]}
    current={b["KeywordId"]:s.norm_row(b) for b in before["bids"]}
    audited={k["id"]:k for k in original["keywords"]}
    need(set(keys)==set(current)==set(audited),"Keyword/bid list incomplete")
    for kid,k in keys.items():
        a=audited[kid];now_bid=current[kid]
        need((k["Keyword"],k["AdGroupId"],k["State"])==
                (a["keyword"],a["group_id"],a["state"]) and
             (now_bid["bid_micro"],now_bid["autobid"])==
                (a["bid_micro"],a["autobid"]),
             "Unexpected bid/keyword drift before bid-only write")
    need(all(k["State"]=="ON" for k in keys.values() if k["AdGroupId"] in s.GROUPS),
         "Active group keyword state changed")

def run():
    need(os.getenv("GITHUB_REF")=="refs/heads/main" and
         os.getenv("GITHUB_RUN_ATTEMPT")=="1",
         "Only first run of main workflow allowed")
    need(not OUT.exists(),"Prior bid-write attempt receipt; never retry")
    prior,diag=validate_docs()
    b=s.read()
    check_live_against_diag(b,diag)
    changes,wanted,counts=s.plan(b)
    need(len(changes)==260 and counts=={"auto":4,"premium":26,"regular":230},
         "Bid-only owner-approved scope mismatch")
    j={"operation":"LEOPARTS_DIRECT_BIDS_ONLY_20261215",
       "owner_approval":"бюджет 2000, 25/35/40 руб, согласен делай",
       "campaign_id":s.CID,"status":"preflight_ready",
       "budget_week_rub":2000,"budget_update_attempted":False,
       "bids_update_attempted":False,
       "auto_count":4,"premium_count":26,"regular_count":230,
       "selected_count":len(changes),"started_utc":now(),
       "before_fingerprint":s.normalized(b)}
    # Full snapshot hash may be too large for report; record its SHA instead.
    import hashlib
    j["before_sha256"]=hashlib.sha256(j.pop("before_fingerprint").encode()).hexdigest()
    save(j)
    latest=s.read()
    need(s.normalized(latest)==s.normalized(b),
         "Concurrent campaign changes before bid-only write")
    j.update(status="bid_write_intent",bids_update_attempted=True,bid_intent_utc=now())
    save(j)
    try:
        result=s.api("keywordbids","set",{"KeywordBids":changes})
        rows=result.get("SetResults") or []
        j["bid_api_ack"]=(len(rows)==260 and
            {r.get("KeywordId") for r in rows}==set(wanted) and
            all(not r.get("Errors") for r in rows))
        j["warnings"]={str(r.get("KeywordId")):r.get("Warnings")
            for r in rows if r.get("Warnings")}
        j["error_count"]=sum(bool(r.get("Errors")) for r in rows)
    except Exception as exc:
        j["bid_api_ack"]=False
        j["bid_api_error"]=str(exc)[:240]
    a=s.read()
    verification=s.verify_all(b,a,wanted)
    j["verification"]=verification
    j["bids_verified"]=(verification["all_bids_and_flags_correct"] and
        verification["changed"]==260 and
        verification["outside_untouched"]==12 and
        s.current_week(a)==s.WEEK)
    j["bid_scope_verified"]=verification["all_verified"]
    j["status"]=("applied_verified" if j["bids_verified"] and
        j["bid_scope_verified"] and j["bid_api_ack"] else
        "bid_result_partially_verified_do_not_retry")
    j["finished_utc"]=now()
    save(j)
    need(j["status"]=="applied_verified",
         "Bid write/readback not fully validated; no automatic retry")

if __name__=="__main__":
    try:run()
    except Exception as exc:
        if OUT.exists():
            try:
                j=json.loads(OUT.read_text(encoding="utf-8"))
                if j.get("status")!="applied_verified":
                    j.update({"status":"blocked_or_review_required",
                        "error_type":type(exc).__name__,
                        "error":str(exc)[:320],"finished_utc":now()})
                    save(j)
            except Exception:pass
        print("DIRECT_BIDS_ONLY_ERROR",type(exc).__name__,str(exc)[:320],file=sys.stderr)
        sys.exit(1)
