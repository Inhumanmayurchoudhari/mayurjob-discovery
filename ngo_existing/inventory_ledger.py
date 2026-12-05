"""Incremental inventory ledger; source snapshots are evidence, not closure signals."""
import argparse, datetime, json, sqlite3
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
ALIASES={"ConnectFeed":"Connect","MyTalentMatchFeed":"MyTalentMatch"}
def canonical(url):
 p=urlsplit(url)
 return urlunsplit((p.scheme,p.netloc.lower(),p.path.rstrip("/") or "/",urlencode(sorted((k,v) for k,v in parse_qsl(p.query) if not k.lower().startswith("utm_") and k.lower() not in ("fbclid","gclid","gh_src"))),""))
def create_db(path):
 db=sqlite3.connect(path)
 db.execute("CREATE TABLE IF NOT EXISTS observations(source TEXT NOT NULL, key TEXT NOT NULL, url TEXT, title TEXT, company TEXT, location TEXT, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, PRIMARY KEY(source,key))")
 return db
def upsert(db,source,row,stamp):
 url=row.get("url");key=canonical(url) if url else "card:"+row.get("listing_id","")
 if not url and key=="card:":return False
 old=db.execute("SELECT 1 FROM observations WHERE source=? AND key=?",(source,key)).fetchone()
 db.execute("""INSERT INTO observations VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(source,key) DO UPDATE SET title=COALESCE(excluded.title,observations.title),company=COALESCE(excluded.company,observations.company),location=COALESCE(excluded.location,observations.location),last_seen=MAX(observations.last_seen,excluded.last_seen)""",(source,key,url,row.get("title_hint"),row.get("company"),str(row["location"]) if row.get("location") else None,stamp,stamp))
 return old is None
def seed(db,base,stamp):
 for row in base.get("candidate_urls",[]):
  for source in row.get("sources",[]):
   upsert(db,source,{"url":row["url"],"title_hint":next(iter(row.get("title_hints",[])),None)},stamp)
 for row in base.get("card_rows",[]):
  upsert(db,row["source"],row,stamp)
 db.commit()
def main(a):
 out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
 db=create_db(out/"inventory.sqlite")
 baseline=json.loads(Path(a.baseline).read_text())
 seed(db,baseline,a.baseline_stamp)
 reports=[];stamp=datetime.datetime.now(datetime.timezone.utc).isoformat()
 for folder in sorted(Path(a.probes).glob("route-*")):
  source=folder.name.removeprefix("route-")
  board=ALIASES.get(source,source)
  path=folder/"inventory.jsonl";rows=[];bad=0
  if path.exists():
   for line in path.read_text(encoding="utf-8",errors="replace").splitlines():
    try:rows.append(json.loads(line))
    except ValueError:bad+=1
  candidates=[r for r in rows if r.get("kind")=="candidate" and r.get("url")]
  pages=[r for r in rows if r.get("kind")=="page"]
  diagnostics=[r for r in rows if r.get("kind")=="diagnostic"]
  statuses=[r.get("status") for r in diagnostics]
  exit_path=folder/"exit-code.txt"
  rc=int(exit_path.read_text().strip()) if exit_path.exists() else -1
  additions=0;seen=set()
  for row in candidates:
   key=canonical(row["url"])
   if key in seen:continue
   seen.add(key);additions+=upsert(db,board,row,stamp)
  report={"route":source,"source":board,"candidate_urls":len(seen),"new_vs_baseline":additions,"pages":len(pages),"raw_rows":sum(p.get("raw_rows",0) for p in pages),"diagnostics":diagnostics,"exit_code":rc,"malformed":bad,"status":"blocked" if "blocked" in statuses else "incomplete" if rc or bad or not diagnostics or "failed" in statuses or "partial" in statuses else statuses[-1],"full_board_coverage_certified":False}
  reports.append(report)
 db.commit()
 total=db.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
 unique=db.execute("SELECT COUNT(DISTINCT key) FROM observations WHERE url IS NOT NULL").fetchone()[0]
 result={"routes":reports,"baseline_unique_urls":baseline.get("unique_url_candidates"),"baseline_cards":baseline.get("card_candidates"),"ledger_observations":total,"ledger_unique_urls":unique,"note":"Historical observations retained; no closure inference from missing records; feed scope not complete board coverage; public candidate metadata only.","full_coverage_certified":False}
 (out/"delta.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
 print(json.dumps(result,indent=2),flush=True)
 db.close()
def selftest():
 db=create_db(":memory:")
 assert upsert(db,"X",{"url":"https://example.org/job/1/?utm_source=a","title_hint":"old"},"2026-12-01")
 assert not upsert(db,"X",{"url":"https://example.org/job/1","title_hint":"new"},"2026-12-05")
 assert db.execute("SELECT first_seen,last_seen,title FROM observations").fetchone()==("2026-12-01","2026-12-05","new")
 assert upsert(db,"Y",{"url":"https://example.org/job/1"},"2026-12-05")
 assert db.execute("SELECT COUNT(DISTINCT key) FROM observations").fetchone()[0]==1
 print("Ledger tests passed")
if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("--baseline");p.add_argument("--baseline-stamp",default="2026-12-05T18:50:34Z");p.add_argument("--probes");p.add_argument("--out",default="combined");p.add_argument("--self-test",action="store_true");a=p.parse_args()
 if a.self_test:selftest()
 else:main(a)
