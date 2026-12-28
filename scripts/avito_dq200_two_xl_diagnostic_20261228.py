import os,sys,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT);sys.path.insert(0,str(ROOT))
import avito_client as av
import content_pipeline as p
from scripts import avito_boards_listing_20261127 as board
IDS=(8477970233,8312205273)
uid=av._request("GET","/core/v1/accounts/self",retries=1).get("id")
assert type(uid) is int
out={"account_id_present":True,"direct_items":{},"list_snapshot":{}}
for ident in IDS:
    x=av._request("GET",f"/core/v1/accounts/{uid}/items/{ident}/",retries=1)
    out["direct_items"][str(ident)]={k:x.get(k) for k in ("id","status","title","price","vas","autoload_item_id","url","start_time","finish_time")}
    out["direct_items"][str(ident)]["keys"]=sorted(x.keys())
try:
    s=board.listing_snapshot()
    out["list_snapshot"]={"count":len(s),"targets":{str(i):s.get(i) for i in IDS},"target_ids_present":[i for i in IDS if i in s]}
except Exception as e:
    out["list_snapshot"]={"error_type":type(e).__name__,"error":str(e)[:300]}
try:
    q=av._request("POST",f"/core/v1/accounts/{uid}/vas/prices",json={"itemIds":list(IDS)},retries=1)
    out["xl_price_quotes"]=q
except Exception as e:
    out["xl_price_quotes_error"]={"type":type(e).__name__,"message":str(e)[:300]}
p.write_json(ROOT/"data/avito_dq200_two_xl_diagnostic_20261228.json",out)
p.checkpoint([ROOT/"data/avito_dq200_two_xl_diagnostic_20261228.json"],live=True)
print(json.dumps(out,ensure_ascii=False),flush=True)
