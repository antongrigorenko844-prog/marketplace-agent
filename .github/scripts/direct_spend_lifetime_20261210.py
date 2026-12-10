"""Read-only Yandex Direct spend since campaign/account beginnings.
No updates to Yandex Direct. ALL_TIME report for every campaign in connected cabinet.
Capture amount including VAT, by day and campaign. Reconcile main campaign.
"""
from __future__ import annotations
import csv,io,json,sys,time,subprocess
from datetime import datetime,timezone
from decimal import Decimal,InvalidOperation
from collections import defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/".github/scripts"))
import direct_preflight_20261120 as api
OUT=ROOT/"data/direct_spend_lifetime_20261210.json"
CID="716316525"
FIELDS=["Date","CampaignId","CampaignName","Impressions","Clicks","Cost"]
api.ALLOWED=("reports",)

def now():return datetime.now(timezone.utc).isoformat()
def dec(v):
    if v in (None,"","--","-"):return Decimal(0)
    try:return Decimal(str(v).replace(",","."))
    except InvalidOperation:raise RuntimeError("Invalid financial amount in report")
def require(b,m):
    if not b:raise RuntimeError(m)
def report(label,selection):
    params={
      "SelectionCriteria":selection,
      "FieldNames":FIELDS,
      "ReportName":"leoparts-lifetime-"+label+"-"+datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f"),
      "ReportType":"CAMPAIGN_PERFORMANCE_REPORT",
      "DateRangeType":"ALL_TIME",
      "Format":"TSV",
      "IncludeVAT":"YES",
    }
    for attempt in range(12):
        status,raw,_=api.request("reports","read",params,reports=True)
        if status==200:
            rd=csv.DictReader(io.StringIO(raw),delimiter="\t")
            require(rd.fieldnames is not None and set(FIELDS)<=set(rd.fieldnames),
                    "Unexpected columns "+str(rd.fieldnames))
            rows=list(rd)
            require(all(None not in x for x in rows),"Malformed report rows")
            for x in rows:
                require(len(x["Date"])==10 and x["Date"][4]=="-" and x["Date"][7]=="-",
                    "Bad date in reports")
                require(x["CampaignId"].isdigit(),"Campaign ID must be number")
                require(dec(x["Cost"])>=0 and dec(x["Clicks"])>=0,"Negative report metric")
            return rows
        if status not in (201,202):raise RuntimeError("Unexpected report status "+str(status))
        time.sleep(min(8,2+attempt))
    raise RuntimeError("Report not prepared after multiple attempts")
def aggregate(rows):
    sm=lambda k:sum((dec(r[k]) for r in rows),Decimal(0))
    paid=[r for r in rows if dec(r["Cost"])>0]
    return {
       "rub_inc_vat":str(sm("Cost").quantize(Decimal("0.01"))),
       "clicks":str(sm("Clicks")),
       "impressions":str(sm("Impressions")),
       "rows":len(rows),
       "first_paid_date":min((r["Date"] for r in paid),default=None),
       "last_paid_date":max((r["Date"] for r in paid),default=None),
    }
def save(d):
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(d,ensure_ascii=False,indent=2,default=str)+"\n",encoding="utf-8")
def main():
    doc={"operation":"READ_ONLY_LEOPARTS_DIRECT_LIFETIME_SPEND",
         "mode":"read_only","mutations":0,
         "checked_utc":now(),"timezone":"Europe/Moscow",
         "include_vat":"YES","status":"started","errors":{}}
    save(doc)
    try:
        # All campaigns in connected Yandex Direct cabinet, including paused ones.
        rows=report("whole-account",{})
        require(rows,"No historical campaign records in Yandex Direct cabinet")
        by_campaign=defaultdict(list)
        by_day=defaultdict(list)
        for row in rows:
            by_campaign[row["CampaignId"]].append(row)
            by_day[row["Date"]].append(row)
        camps=[]
        for campaign_id,items in by_campaign.items():
            names=sorted({x["CampaignName"] for x in items})
            camps.append({"id":campaign_id,"names":names,**aggregate(items)})
        camps.sort(key=lambda x:Decimal(x["rub_inc_vat"]),reverse=True)
        account=aggregate(rows)
        # Separate active campaign report, independent reconciliation.
        main_rows=report("main-dq200",{"Filter":[{"Field":"CampaignId","Operator":"IN","Values":[CID]}]})
        require(all(x["CampaignId"]==CID for x in main_rows),
            "Filtered report returned another campaign")
        campaign_from_account=aggregate(by_campaign.get(CID,[]))
        campaign_direct=aggregate(main_rows)
        need=campaign_from_account["rub_inc_vat"]==campaign_direct["rub_inc_vat"]
        need_clicks=campaign_from_account["clicks"]==campaign_direct["clicks"]
        require(need and need_clicks,"All campaign totals do not match filtered campaign")
        summed=sum((Decimal(x["rub_inc_vat"]) for x in camps),Decimal(0))
        require(summed==Decimal(account["rub_inc_vat"]),"Account/campaign sums disagree")
        days=[{"day":day,**aggregate(dayrows)} for day,dayrows in sorted(by_day.items())]
        doc.update(status="complete",
            account_all_time=account,main_campaign_id=CID,main_campaign=campaign_direct,
            campaigns=camps,by_day=days,
            reconciliation={"all_campaigns_equal_sum":True,
               "main_campaign_independent_report_matches":True},
            caveats=[
                "Cost is actual recorded ad delivery spend with VAT, not amount of account top-ups.",
                "All-time query includes every campaign visible to the connected account, including paused campaigns.",
                "Data for current Moscow day is incomplete and can be recalculated."
            ],finished_utc=now())
        save(doc)
    except Exception as e:
        doc.update(status="error",errors={"report":api.scrub(e)},finished_utc=now())
        save(doc)
        raise
    finally:
        if OUT.is_file():
            subprocess.run(["bash",".github/scripts/save_data.sh",str(OUT)],check=True,timeout=165)
    print("DIRECT_LIFETIME_SPEND",json.dumps({
       "status":doc["status"],
       "all_campaigns":doc.get("account_all_time"),
       "main_campaign":doc.get("main_campaign"),
       "campaigns":doc.get("campaigns")
    },ensure_ascii=False)[:10000],flush=True)
if __name__=="__main__":main()
