"""Read-only pilot: public listing inventory; no personal profile or package generation."""
import concurrent.futures as cf, hashlib, json, re, time, urllib.robotparser
from urllib.parse import urljoin, urlsplit, urlunsplit, parse_qsl, urlencode
from pathlib import Path
from datetime import datetime, timezone
from xml.etree import ElementTree as ET
import requests
from bs4 import BeautifulSoup

SOURCES = [
 ("CharityVillage","https://www.charityvillage.com/jobs/canada",r"/job/[^/]+","html"),
 ("Workful","https://workful.ca/jobs?family=social-services-nonprofit&region=ON",r"^/jobs/(?!in/)[^/]+","browser"),
 ("WorkInNonProfits","https://workinnonprofits.ca/jobs/list-by/region/6/ontario",r"^/jobs/view/\d+(?:/|$)","html"),
 ("Connect Nonprofit Jobs","https://connectjobs.ca/job-listings/",r"/job/[^/]+","browser"),
 ("SettlementAtWork","https://settlementatwork.org/en/jobs-rfps",r"/en/(?:job|jobs|jobs-rfps)/[^/]+","html"),
 ("Centre for Social Innovation","https://socialinnovation.org/where-change-happens/jobs/",r"/job_auto/[^/]+","browser"),
 ("Fast Forward","https://jobs.ffwd.org/jobs",r"/companies/[^/]+/jobs/[^/]+","browser"),
 ("Philanthropic Foundations Canada","https://pfc.ca/members/job-board/",r"^/careers/[^/]+","html"),
 ("KCI Talent","https://kciphilanthropy.com/kci-talent/",r"/[^/]+\.pdf$","html"),
 ("Crawford Connect","https://crawfordconnect.com/job-openings/",r"/job-posting/[^/]+","html"),
 ("CauseJobs","https://www.causejobs.com/jobs",r"/job/[^/]+","html"),
 ("MyTalentMatch","https://mytalentmatch.ca/jobs",r"/jobs/[^/]+","html"),
 ("Cooperation Canada","https://cooperation.ca/careers/",r"/(?:job|jobs|careers)/[^/]+","html"),
 ("Idealist","https://www.idealist.org/en/jobs",r"/en/(?:nonprofit|social-enterprise|government)/[^/]+/job/[^/]+","api"),
 ("OCIC","https://ocic.on.ca/opportunities-report-results/",r"/(?:opportunities|job|jobs)/[^/]+","csv"),
 ("Pillar Nonprofit Network","https://pillarnonprofit.ca/jobs",r"/jobs?/[^/]+","html"),
 ("AFP Toronto","https://afptoronto.org/jobs/",r"/jobs?/[^/]+","html"),
 ("Work in Culture","https://workinculture.ca/job-search/jobs/",r"/jobs-and-more/[^/]+","browser"),
]
CHECKPOINT_DIR=None
UA="MayurJob-NGO-Inventory-Pilot/0.3"
TRACK={"utm_source","utm_medium","utm_campaign","utm_content","utm_term","gh_src","fbclid","gclid"}
def host(u): return (urlsplit(u).hostname or "").removeprefix("www.")
def canonical(u):
 p=urlsplit(u)
 return urlunsplit((p.scheme,p.netloc,p.path.rstrip("/") or "/",urlencode(sorted((k,v) for k,v in parse_qsl(p.query,keep_blank_values=True) if k.lower() not in TRACK)),""))
def same(a,b): return urlsplit(b).scheme=="https" and host(a)==host(b)
def inspect_page(src,html,url):
 name,_,pattern,_=src
 soup=BeautifulSoup(html,"html.parser")
 heading=soup.title.get_text(" ",strip=True) if soup.title else ""
 if re.search(r"just a moment|access denied|verify you are human|one moment, please",heading,re.I): raise PermissionError("access challenge")
 scope=(soup.select_one("ul.job_listings") if name=="Connect Nonprofit Jobs" else (soup.select_one("main") or soup))
 rows={}
 if scope:
  for a in scope.select("a[href]"):
   u=canonical(urljoin(url,a["href"])); label=a.get_text(" ",strip=True)
   if label and same(url,u) and re.search(pattern,urlsplit(u).path,re.I) and u!=canonical(url):
    if name=="Philanthropic Foundations Canada" and label.casefold()=="apply now":
     parent=a.parent
     for _ in range(4):
      heading=parent.find(["h2","h3","h4"]) if parent else None
      if heading:label=heading.get_text(" ",strip=True);break
      parent=parent.parent if parent else None
    rows.setdefault(u,{"url":u,"title_hint":label,"source":name})
 text=(scope or soup).get_text(" ",strip=True)
 m=re.search(r"showing\s+\d+\s*[-–]\s*\d+\s+of\s+([\d,]+)|showing\s+([\d,]+)\s+jobs\b|([\d,]+)\s+(?:matching jobs|regular jobs|jobs found|live jobs|positions found)|([\d,]+)\s+(?:full time\s+)?jobs\s+in\b",text,re.I)
 total=int(next(x for x in m.groups() if x).replace(",","")) if m else None
 nxt=None; opts=[]
 base=urlsplit(url); q=dict(parse_qsl(base.query)); current=q.pop("page","1")
 for a in soup.select("a[href]"):
  u=canonical(urljoin(url,a["href"])); label=a.get_text(" ",strip=True).casefold()
  if not same(url,u) or u==canonical(url):continue
  if urlsplit(u).path.rstrip("/")!=base.path.rstrip("/") and not re.search(r"/page/\d+/?$",urlsplit(u).path):continue
  target_q=dict(parse_qsl(urlsplit(u).query))
  if any(target_q.get(k)!=v for k,v in q.items() if k not in {"p","offset","start","paged"}):continue
  if "next" in a.get("rel",[]) or label in ("next","next ›","next »","next page"):nxt=u;break
  p=urlsplit(u); params=dict(parse_qsl(p.query)); page=params.pop("page",None)
  if p.path.rstrip("/")==base.path.rstrip("/") and params==q and page and page.isdigit() and current.isdigit() and int(page)>int(current):opts.append((int(page),u))
 if not nxt and opts:nxt=min(opts)[1]
 return rows,nxt,total

class Access:
 def __init__(self):self.session=requests.Session();self.session.headers["User-Agent"]=UA;self.robots={}
 def allowed(self,url):
  p=urlsplit(url); origin=f"{p.scheme}://{p.netloc}"
  if origin not in self.robots:
   r=self.session.get(origin+"/robots.txt",timeout=15,allow_redirects=False)
   if r.status_code==404:self.robots[origin]=None
   elif r.status_code==200:
    rp=urllib.robotparser.RobotFileParser();rp.parse(r.text.splitlines());self.robots[origin]=rp
   else:raise PermissionError(f"robots unavailable HTTP {r.status_code}")
  rp=self.robots[origin]
  if rp and not rp.can_fetch(UA,url):raise PermissionError("robots disallows")
  return max(2,(rp.crawl_delay(UA) or rp.crawl_delay("*") or 0) if rp else 0)
 def get(self,url):
  orig=url
  for i in range(5):
   time.sleep(self.allowed(url))
   r=self.session.get(url,timeout=25,allow_redirects=False)
   if r.is_redirect:
    url=urljoin(url,r.headers["Location"])
    if not same(orig,url):raise PermissionError("cross-host redirect")
    continue
   if r.status_code in (401,403,429):raise PermissionError(f"HTTP {r.status_code}")
   r.raise_for_status();return r.text,r.url,r.status_code
  raise ValueError("redirect limit")

def scan(src,max_pages=150):
 name,url,pattern,method=src
 result={"source":name,"entry":url,"method":method,"status":"partial","pages":[],"jobs":[]}
 access=Access(); seen={}; totals=set(); fingerprints=set(); visited=set()
 start=time.monotonic()
 try:
  if method in ("api","csv"):
   method="browser"
   result["method"]="public_browser_fallback"
  def record(html,final,http):
   rows,nxt,total=inspect_page(src,html,final)
   fp=hashlib.sha256("\n".join(sorted(rows)).encode()).hexdigest()
   new=len(set(rows)-set(seen))
   result["pages"].append(dict(url=final,http=http,rows=len(rows),new=new,reported_total=total,fingerprint=fp))
   if total is not None:totals.add(total)
   repeated=fp in fingerprints;fingerprints.add(fp);seen.update(rows)
   if CHECKPOINT_DIR:
    target=Path(CHECKPOINT_DIR)/f"{method}-checkpoint.json"
    temp=target.with_suffix(".tmp")
    temp.write_text(json.dumps({**result,"status":"partial","stop":"running_checkpoint","jobs":list(seen.values()),"unique_links":len(seen),"reported_totals":sorted(totals)},indent=2),encoding="utf-8")
    temp.replace(target)
    print(json.dumps({"source":name,"phase":method,"page":len(result["pages"]),"unique_links":len(seen),"reported_totals":sorted(totals),"new":new}),flush=True)
   return nxt,new,repeated,bool(rows)
  stop="page_limit"
  if method=="html":
   for i in range(max_pages):
    if canonical(url) in visited:stop="repeated_url";break
    visited.add(canonical(url))
    html,final,http=access.get(url);nxt,new,repeat,nonempty=record(html,final,http)
    if not nonempty:stop="no_matching_links";break
    if repeat:stop="repeated_page";break
    if not nxt:stop="terminal_link";break
    url=nxt
  else:
   from playwright.sync_api import sync_playwright
   with sync_playwright() as pw:
    browser=pw.chromium.launch(headless=True)
    page=browser.new_page(user_agent=UA)
    # No stealth, proxy rotation, CAPTCHA bypass or login automation.
    page.route("**/*",lambda route: route.abort() if route.request.is_navigation_request() and not same(src[1],route.request.url) else route.continue_())
    for i in range(max_pages):
     time.sleep(access.allowed(url))
     response=page.goto(url,wait_until="domcontentloaded",timeout=30000) if i==0 or canonical(page.url)!=canonical(url) else None
     if response and response.status>=400:raise PermissionError(f"HTTP {response.status}")
     page.wait_for_timeout(1500)
     nxt,new,repeat,nonempty=record(page.content(),page.url,response.status if response else None)
     if repeat:stop="repeated_page";break
     if nxt:
      url=nxt;continue
     more=page.get_by_role("button",name=re.compile(r"^(load|show|view) more(?: jobs| results| listings)?$",re.I)).or_(page.get_by_role("link",name=re.compile(r"^(load|show|view) more(?: jobs| results| listings)?$",re.I)))
     if name=="Connect Nonprofit Jobs":
      more=page.locator("a.load_more_jobs:visible, button.load_more_jobs:visible").or_(more)
     visible=more.filter(visible=True)
     if not visible.count() and name=="Fast Forward":
      visible=page.get_by_text("Load more",exact=True).filter(visible=True)
     if not visible.count() and name=="Workful":
      visible=page.get_by_role("button",name=re.compile(r"^(next|show more|load more|see more)(?: jobs| results)?$",re.I)).filter(visible=True)
     if not visible.count() or not visible.first.is_enabled():stop="no_visible_next_or_more";break
     more=visible
     before=set(inspect_page(src,page.content(),page.url)[0])
     more.first.click(timeout=5000);url=page.url
     # Wait for new actual listing links, not incidental navigation anchors.
     for _ in range(20):
      page.wait_for_timeout(500)
      if set(inspect_page(src,page.content(),page.url)[0])-before:break
     else:
      stop="load_more_no_new_jobs";break
    browser.close()
  result["stop"]=stop
  if stop in ("terminal_link","no_visible_next_or_more") and len(totals)==1 and len(seen)==next(iter(totals)):
   result["status"]="count_matched_unvalidated"
 except Exception as e:
  result.update(stop="request_or_parse_error",error=str(e),status="blocked" if isinstance(e,PermissionError) else "partial")
 finally:
  result.update(jobs=list(seen.values()),unique_links=len(seen),reported_totals=sorted(totals),seconds=round(time.monotonic()-start,2))
 return result
def parse_feed(xml,url):
 root=ET.fromstring(xml)
 rows={}
 for item in root.findall(".//item")+root.findall(".//{*}entry"):
  link=item.find("{*}link");title=item.find("{*}title")
  if link is None or title is None:continue
  u=canonical(urljoin(url,link.get("href") or link.text or ""))
  if same(url,u) and urlsplit(u).path.startswith("/jobs/"):
   rows[u]={"url":u,"title_hint":" ".join(title.itertext()).strip(),"source":"MyTalentMatch"}
 return rows

def getro_inventory(src,max_pages):
 # Implements the public Getro collection paging contract documented in
 # career-ops-hq/career-ops/providers/getro.mjs, without its age cutoff.
 # No hidden collection guessing, authentication or access-denial workaround.
 name,entry,_,_=src
 access=Access();start=time.monotonic();rows={};pages=[];counts=set();raw=0;seen_ids=set();stop="page_limit";error=None
 try:
  html,final,http=access.get(entry)
  tag=BeautifulSoup(html,"html.parser").find("script",id="__NEXT_DATA__")
  if not tag:raise ValueError("Getro public collection metadata unavailable")
  network=json.loads(tag.string or tag.get_text())["props"]["pageProps"]["network"]
  cid=str(network["id"])
  if not cid.isdigit():raise ValueError("Invalid collection metadata")
  api=f"https://api.getro.com/api/v2/collections/{cid}/search/jobs"
  fingerprints=set()
  for index in range(max_pages):
   delay=access.allowed(api)
   time.sleep(delay)
   response=access.session.post(api,json={"hitsPerPage":20,"page":index,"filters":{"page":index},"query":""},headers={"Accept":"application/json","Referer":"https://jobs.ffwd.org/"},timeout=25,allow_redirects=False)
   if response.status_code in (401,403,429):raise PermissionError(f"Getro HTTP {response.status_code}")
   response.raise_for_status()
   if response.is_redirect:raise PermissionError("Getro unexpected redirect")
   data=response.json()["results"];items=data["jobs"];count=data.get("count")
   if not isinstance(items,list):raise ValueError("Unexpected Getro response")
   if isinstance(count,int):counts.add(count)
   ids=[str(j.get("id") or j.get("url") or "") for j in items]
   fp=hashlib.sha256(json.dumps(ids).encode()).hexdigest()
   if items and fp in fingerprints:stop="repeated_page";break
   fingerprints.add(fp);raw+=len(items);seen_ids.update(x for x in ids if x)
   for job in items:
    u=job.get("url") or ""
    if urlsplit(u).scheme not in ("https","http"):continue
    u=canonical(u);org=job.get("organization") or {}
    locations=job.get("locations") or job.get("searchable_locations") or []
    rows[u]={"url":u,"title_hint":job.get("title",""),"company":org.get("name") or job.get("organization_name"),"location":locations,"work_mode":job.get("work_mode"),"source":name}
   pages.append({"page":index+1,"http":response.status_code,"raw_rows":len(items),"raw_total":count,"unique_links":len(rows),"fingerprint":fp})
   checkpoint={"source":name,"method":"getro_api","status":"partial","stop":"running_checkpoint","jobs":list(rows.values()),"pages":pages,"unique_links":len(rows),"reported_totals":sorted(counts),"raw_rows":raw}
   if CHECKPOINT_DIR:
    target=Path(CHECKPOINT_DIR)/"getro-checkpoint.json";temp=target.with_suffix(".tmp");temp.write_text(json.dumps(checkpoint,indent=2),encoding="utf-8");temp.replace(target)
   print(json.dumps({"source":name,"phase":"getro_api","page":index+1,"raw_rows":raw,"unique_links":len(rows),"reported_totals":sorted(counts)}),flush=True)
   if not items:stop="empty_page";break
   if isinstance(count,int) and raw>=count:stop="reported_count_reached";break
 except Exception as e:
  error=str(e);stop="blocked" if isinstance(e,PermissionError) else "request_or_parse_error"
 status="blocked" if stop=="blocked" else "partial"
 if stop in ("reported_count_reached","empty_page") and len(counts)==1 and raw==next(iter(counts)) and len(seen_ids)==raw:status="count_matched_unvalidated"
 return {"source":name,"method":"getro_api","status":status,"stop":stop,"jobs":list(rows.values()),"pages":pages,"unique_links":len(rows),"reported_totals":sorted(counts),"raw_rows":raw,"distinct_listing_ids":len(seen_ids),"error":error,"seconds":round(time.monotonic()-start,2)}

def scan_with_fallback(src,max_pages):
 if src[0]=="Fast Forward":
  api=getro_inventory(src,max_pages)
  if api["status"] in ("count_matched_unvalidated","blocked") or api["jobs"]:return api
  # Browser alternative only when public metadata/response shape failed.
  result=scan(src,max_pages);result["attempts"]=[{k:v for k,v in api.items() if k!="jobs"}];return result
 first=scan(src,max_pages)
 if src[0]=="MyTalentMatch" and first["status"]!="blocked":
  try:
   xml,url,http=Access().get("https://mytalentmatch.ca/rss/jobs")
   feed=parse_feed(xml,url)
   first["feed_scope_only"]={"url":url,"http":http,"unique_links":len(feed)}
   merged={j["url"]:j for j in first["jobs"]}
   merged.update(feed);first["jobs"]=list(merged.values());first["unique_links"]=len(merged)
   if first["status"]=="count_matched_unvalidated" and first["reported_totals"]!=[len(merged)]:first["status"]="partial"
  except Exception as e:first["feed_error"]=str(e)
 if src[3]!="html" or first["status"]=="blocked" or first["status"]=="count_matched_unvalidated" or (first.get("stop")=="terminal_link" and first.get("unique_links",0)>0 and not first.get("reported_totals") and src[0] in {"CauseJobs","Crawford Connect","Cooperation Canada","Pillar Nonprofit Network","AFP Toronto"}):
  return first
 # Browser is a rendering fallback, not a response to access denial.
 second=scan((*src[:3],"browser"),max_pages)
 merged={j["url"]:j for j in first["jobs"]+second["jobs"]}
 second["jobs"]=list(merged.values());second["unique_links"]=len(merged)
 second["attempts"]=[{k:v for k,v in first.items() if k!="jobs"}]
 if second["status"]=="count_matched_unvalidated" and (len(second["reported_totals"])!=1 or len(merged)!=second["reported_totals"][0]):second["status"]="partial"
 return second

def main():
 import argparse
 p=argparse.ArgumentParser();p.add_argument("--max-pages",type=int,default=150);p.add_argument("--out",default="ngo-report.json");a=p.parse_args()
 reports=[]
 with cf.ThreadPoolExecutor(max_workers=4) as pool:
  futures={pool.submit(scan_with_fallback,s,a.max_pages):s[0] for s in SOURCES}
  for future in cf.as_completed(futures):
   try:r=future.result()
   except Exception as e:r={"source":futures[future],"status":"partial","error":str(e),"jobs":[],"pages":[],"unique_links":0}
   reports.append(r)
   print(json.dumps({k:r.get(k) for k in ("source","status","stop","unique_links","reported_totals","error","seconds","feed_scope_only","feed_error")}),flush=True)
   Path(a.out).write_text(json.dumps({"source_reports":reports,"status":"running","completed_sources":len(reports)},indent=2),encoding="utf-8")
 rows={}
 for r in reports:
  for j in r["jobs"]:
   row=rows.setdefault(j["url"],{"url":j["url"],"title_hint":j["title_hint"],"sources":[]})
   row["sources"].append(j["source"])
 payload={"timestamp":datetime.now(timezone.utc).isoformat(),"source_reports":reports,"unique_url_candidates":len(rows),"candidates":list(rows.values()),"warning":"Provisional selectors; no geographic completeness or active vacancy guarantee. No personalized data."}
 Path(a.out).write_text(json.dumps(payload,indent=2),encoding="utf-8")
 print(json.dumps([{k:r.get(k) for k in ("source","status","stop","unique_links","reported_totals","error","seconds")} for r in reports],indent=2))
def run_single(index,out,max_pages):
 global CHECKPOINT_DIR
 dest=Path(out);dest.mkdir(parents=True,exist_ok=True);CHECKPOINT_DIR=str(dest)
 src=SOURCES[index]
 report=scan_with_fallback(src,max_pages)
 (dest/"final.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
 print(json.dumps({k:report.get(k) for k in ("source","status","stop","unique_links","reported_totals","error","seconds")}),flush=True)

if __name__=="__main__":main()
