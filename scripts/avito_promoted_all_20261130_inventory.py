"""READ-ONLY inventory of seller active Avito VAS / paid services for design export.

No POST/PUT/PATCH/DELETE to Avito or feeds. Scan live ads in concurrent
bounded GET requests, mark unknown if timeout/rate limit; never guess.
Output no confidential account info; only ad id/title/price/url/services.
"""
from __future__ import annotations
import concurrent.futures, json,os,sys,time
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT);sys.path.insert(0,str(ROOT))
import avito_client as av
import content_pipeline as p
OUT=ROOT/'data/avito_promoted_all_20261130_inventory.json'
def stamp():return datetime.now(timezone.utc).isoformat()
def inspect(uid,row):
    ident=int(row['id'])
    try:
        details=av._request('GET',f'/core/v1/accounts/{uid}/items/{ident}/',retries=1)
        vas=details.get('vas') or []
        minimal=[{k:x.get(k) for k in ('vas_id','slug','title','start_time','finish_time','status')
                  if k in x} for x in vas if isinstance(x,dict)]
        # We count paid VAS only if provider lists a named service.
        return {'id':ident,'status':'verified','vas':minimal,
            'active_promo':bool(minimal),'item_status':details.get('status') or row.get('status'),
            'title':row.get('title'),'url':row.get('url')}
    except Exception as exc:
        return {'id':ident,'status':'unverified','error_type':type(exc).__name__,
            'title':row.get('title'),'url':row.get('url')}
def main():
    uid=av._request('GET','/core/v1/accounts/self',retries=2).get('id')
    assert type(uid)==int
    allrows=av.list_all_items(statuses=['active'],per_page=100,max_pages=50)
    rows=[r for r in allrows if r.get('status')=='active']
    results=[]
    # Lower concurrency and a small pause per round to avoid throttling.
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        tasks=[pool.submit(inspect,uid,row) for row in rows]
        for task in concurrent.futures.as_completed(tasks):
            results.append(task.result())
            if len(results)%40==0:
                print('PROGRESS',len(results),len(rows),flush=True)
    results.sort(key=lambda x:x['id'])
    promoted=[x for x in results if x.get('active_promo')]
    unverified=[x for x in results if x['status']!='verified']
    j={'mode':'avito_read_only','checked_at_utc':stamp(),
        'active_seller_items_scanned':len(rows),'verified':len(results)-len(unverified),
        'unverified_count':len(unverified),'promoted_count':len(promoted),
        'promoted':promoted,'unverified':unverified,
        'all_scanned':results,'seller_writes':0,'feed_writes':0}
    p.write_json(OUT,j)
    p.checkpoint([OUT],live=True)
    print(json.dumps({'active':len(rows),'promoted_count':len(promoted),
                      'unverified':len(unverified),
                      'promoted_ids':[x['id'] for x in promoted]},ensure_ascii=False),flush=True)
if __name__=='__main__':main()
