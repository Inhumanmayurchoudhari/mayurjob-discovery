"""One acceptance harness. Reuses existing spiders without new crawling logic."""
import argparse, json, re, subprocess, sys, time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
# Fixed scope: all 18 named nonprofit sources, including those needing approved access.
REGISTRY={
 "CharityVillage":("held","Published terms prohibit automated extraction; request approved feed or use user-authorized alerts."),
 "Workful":("held","Published terms prohibit scraping listings; request approved feed or use user-authorized alerts."),
 "WorkInNonProfits":("held","Terms section 7(o) requires express permission for automated downloads."),
 "Connect":("fallback","Connect Nonprofit Jobs"),
 "SettlementAtWork":("scrapy","SettlementAtWork"),
 "CSI":("fallback","Centre for Social Innovation"),
 "FastForward":("held","Previous Getro API attempt returned robots disallow; no authorized full-inventory route established."),
 "PFC":("scrapy","Philanthropic Foundations Canada"),
 "KCI":("fallback","KCI Talent"),
 "CrawfordConnect":("scrapy","Crawford Connect"),
 "CauseJobs":("scrapy","CauseJobs"),
 "MyTalentMatch":("scrapy","MyTalentMatch"),
 "CooperationCanada":("fallback","Cooperation Canada"),
 "Idealist":("held","Official listings API requires an issued production key; no key configured."),
 "OCIC":("held","Previous listing request returned HTTP 403; authorized CSV access not established."),
 "Pillar":("scrapy","Pillar Nonprofit Network"),
 "AFPToronto":("scrapy","AFP Toronto"),
 "WorkInCulture":("scrapy","Work in Culture"),
}
def canonical(url):
 p=urlsplit(url)
 return urlunsplit((p.scheme,p.netloc.lower(),p.path.rstrip("/") or "/",urlencode(sorted((k,v) for k,v in parse_qsl(p.query) if not k.lower().startswith("utm_") and k.lower() not in ("fbclid","gclid","gh_src"))),""))
def read_rows(path):
 rows=[]; malformed=0
 if path.exists():
  for line in path.read_text(encoding="utf-8",errors="replace").splitlines():
   try:
    row=json.loads(line)
    if isinstance(row,dict):rows.append(row)
    else:malformed+=1
   except ValueError:malformed+=1
 return rows,malformed
def summarize(board,rows,logs,rc,elapsed,malformed=0):
 engine,label=REGISTRY[board]
 candidates=[r for r in rows if r.get("kind") in ("candidate","card_candidate")]
 urls={canonical(r["url"]) for r in candidates if r.get("url")}
 cards={r["listing_id"] for r in candidates if r.get("listing_id")}
 pages=[r for r in rows if r.get("kind")=="page"]
 totals=sorted({r["reported_total"] for r in pages if isinstance(r.get("reported_total"),int)})
 diagnostics=[r for r in rows if r.get("kind")=="diagnostic"]
 reasons=[r.get("reason") or r.get("status") for r in diagnostics]
 # A green process exit is not a source coverage pass.
 blocked=any(r.get("status")=="blocked" for r in diagnostics) or bool(re.search(r"robotstxt/forbidden['\"]\s*:\s*[1-9]|httperror/response_ignored_status_count/(?:401|403|429)['\"]\s*:\s*[1-9]",logs))
 finished=bool(re.search(r"['\"]finish_reason['\"]\s*:\s*['\"]finished['\"]",logs))
 exceptions=bool(re.search(r"spider_exceptions/|SOURCE_ERROR|Traceback \(most recent call last\)",logs))
 n=len(urls)+len(cards)
 status="partial"
 if blocked:status="blocked"
 elif rc or not finished or malformed or exceptions:status="execution_incomplete"
 elif not n:status="no_candidates"
 elif engine=="scrapy" and len(totals)==1 and totals[0]==len(urls) and pages and not cards and not diagnostics and not re.search(r"httperror/response_ignored_count['\"]\s*:\s*[1-9]",logs):status="count_matched_unvalidated"
 elif n:status="inventory_unconfirmed"
 return {"board":board,"source":label,"engine":engine,"status":status,"exit_code":rc,"elapsed_seconds":round(elapsed,2),"pages":len(pages),"candidate_urls":len(urls),"card_candidates":len(cards),"reported_totals":totals,"diagnostics":reasons,"malformed_rows":malformed,"coverage_note":"No active-job, Canada eligibility or personalized-fit certification; count match alone is not proof of completeness."}
def run(board,out):
 out.mkdir(parents=True,exist_ok=True)
 engine,label=REGISTRY[board]
 if engine=="held":
  report={"board":board,"source":board,"engine":engine,"status":"access_route_required","reason":label,"candidate_urls":0,"card_candidates":0,"pages":0,"reported_totals":[],"elapsed_seconds":0}
 else:
  path=out/"inventory.jsonl";log=out/"crawl.log"
  spider="fallback_inventory.py" if engine=="fallback" else "scrapy_inventory.py"
  start=time.monotonic()
  with log.open("w",encoding="utf-8") as f:
   try:
    proc=subprocess.run([sys.executable,"-m","scrapy","runspider",f"ngo_existing/{spider}","-a",f"board={board}","-O",str(path)],stdout=f,stderr=subprocess.STDOUT,timeout=270)
    rc=proc.returncode
   except subprocess.TimeoutExpired:rc=124
  rows,bad=read_rows(path)
  report=summarize(board,rows,log.read_text(encoding="utf-8",errors="replace"),rc,time.monotonic()-start,bad)
 (out/"report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
 print(json.dumps(report),flush=True)
def aggregate(root,out):
 reports={}; all_urls={}; all_cards={}
 for p in root.glob("**/report.json"):
  r=json.loads(p.read_text());reports[r["board"]]=r
  rows,_=read_rows(p.parent/"inventory.jsonl")
  for x in rows:
   if x.get("kind")=="candidate" and x.get("url"):
    k=canonical(x["url"]);row=all_urls.setdefault(k,{"url":k,"sources":[],"title_hints":[]})
    if r["board"] not in row["sources"]:row["sources"].append(r["board"])
    if x.get("title_hint") and x["title_hint"] not in row["title_hints"]:row["title_hints"].append(x["title_hint"])
   elif x.get("kind")=="card_candidate" and x.get("listing_id"):
    all_cards[(r["board"],x["listing_id"])]=x
 for b,(engine,label) in REGISTRY.items():
  if b not in reports:reports[b]={"board":b,"source":b,"engine":engine,"status":"not_reached","candidate_urls":0,"card_candidates":0,"pages":0,"reported_totals":[]}
 ordered=[reports[b] for b in REGISTRY]
 result={"sources":ordered,"source_count":len(ordered),"source_reports_received":sum(r["status"]!="not_reached" for r in ordered),"sources_with_candidates":sum(r.get("candidate_urls",0)+r.get("card_candidates",0)>0 for r in ordered),"count_matched_sources":sum(r["status"]=="count_matched_unvalidated" for r in ordered),"unique_url_candidates":len(all_urls),"card_candidates":len(all_cards),"candidate_urls":list(all_urls.values()),"card_rows":list(all_cards.values()),"full_coverage_certified":False,"note":"Deduplication is URL-level only; original employer identity, Canada eligibility and active vacancy status remain unvalidated."}
 out.mkdir(parents=True,exist_ok=True)
 (out/"acceptance-report.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
 lines=["# NGO acceptance benchmark","","| Source | Engine | Status | URL candidates | Cards | Reported counts | Pages |","|---|---|---|---:|---:|---|---:|"]
 for r in ordered:
  lines.append(f"| {r['source']} | {r['engine']} | {r['status']} | {r.get('candidate_urls',0)} | {r.get('card_candidates',0)} | {r.get('reported_totals',[])} | {r.get('pages',0)} |")
 lines.extend(["",f"Unique candidate URLs: {len(all_urls)}",f"Card candidates: {len(all_cards)}","Full coverage certified: NO."])
 text="\n".join(lines)
 (out/"summary.md").write_text(text,encoding="utf-8")
 print(text,flush=True)
def self_test():
 assert len(REGISTRY)==18
 assert canonical("https://example.org/job/1/?utm_source=x")=="https://example.org/job/1"
 rows=[{"kind":"candidate","url":"https://example.org/job/1"},{"kind":"page","reported_total":1}]
 assert summarize("SettlementAtWork",rows,"'finish_reason': 'finished'",0,1)["status"]=="count_matched_unvalidated"
 assert summarize("SettlementAtWork",rows,"'finish_reason': 'finished'",124,1)["status"]=="execution_incomplete"
 assert summarize("SettlementAtWork",[],"'finish_reason': 'finished'",0,1)["status"]=="no_candidates"
 assert summarize("SettlementAtWork",rows,"'finish_reason': 'finished'\n'robotstxt/forbidden': 1",0,1)["status"]=="blocked"
 print("6 acceptance harness assertions passed")
if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("--board",choices=REGISTRY);p.add_argument("--out",default="results");p.add_argument("--aggregate");p.add_argument("--self-test",action="store_true");a=p.parse_args()
 if a.self_test:self_test()
 elif a.aggregate:aggregate(Path(a.aggregate),Path(a.out))
 elif a.board:run(a.board,Path(a.out))
 else:p.error("board or aggregate required")
