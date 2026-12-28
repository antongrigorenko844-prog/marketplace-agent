"""Read-only historical listing-fee check for one expired Avito DQ200 listing."""
import os,sys,json
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT);sys.path.insert(0,str(ROOT))
import avito_client as av
import content_pipeline as p
OUT=ROOT/"data/avito_dq200_restore_fee_check_20261228.json"
REPORT_ID=657373065
ITEM_ID=8477970233
FEED_ID="leoparts-avito-dq200-cover-20261126-01"
def main():
    out={"checked_at_utc":datetime.now(timezone.utc).isoformat(),"report_id":REPORT_ID,"item_id":ITEM_ID,"feed_id":FEED_ID,"mutations":0}
    try:
        out["historical_fees"]=av._request("GET",f"/autoload/v2/reports/{REPORT_ID}/items/fees",retries=1)
    except Exception as e:
        out["historical_fees_error"]={"type":type(e).__name__,"message":str(e)[:500]}
    try:
        out["report_items"]=av._request("GET",f"/autoload/v2/reports/{REPORT_ID}/items",params={"page":1,"per_page":200},retries=1)
        rows=out["report_items"].get("items") or out["report_items"].get("resources") or []
        out["target_report_rows"]=[x for x in rows if str(x.get("ad_id"))==FEED_ID or x.get("avito_id")==ITEM_ID]
    except Exception as e:
        out["report_items_error"]={"type":type(e).__name__,"message":str(e)[:500]}
    p.write_json(OUT,out);p.checkpoint([OUT],live=True)
    print("DQ200_HISTORICAL_FEES",json.dumps({
      "historical_fees":out.get("historical_fees"),
      "historical_fees_error":out.get("historical_fees_error"),
      "target_report_rows":out.get("target_report_rows"),
      "mutations":0
    },ensure_ascii=False)[:10000],flush=True)
if __name__=="__main__":main()
