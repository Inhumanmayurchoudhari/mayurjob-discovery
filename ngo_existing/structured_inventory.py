"""Targeted public inventory routes. Uses Scrapy and feedparser.
WP Job Manager paging contract: career-ops-hq/career-ops/providers/wp-job-manager.mjs.
No access-denial bypass, no job description storage, no account credentials.
"""
import re
from urllib.parse import urlsplit, urlencode, urljoin
import scrapy
import feedparser

BOARDS={
 "ConnectFeed":("https://connectjobs.ca/","wp_feed"),
 "MyTalentMatchFeed":("https://mytalentmatch.ca/rss/jobs","rss"),
 "OCIC":("https://ocic.on.ca/opportunities/","table"),
}
def host(url):return (urlsplit(url).hostname or "").lower().removeprefix("www.")
def valid_link(entry,url):
 p=urlsplit(url)
 return p.scheme=="https" and not p.username and not p.password and host(entry)==host(url)
def wp_url(origin,page):
 return origin+"?"+urlencode({"feed":"job_feed","posts_per_page":100,"paged":page})
def parse_feed(body,entry):
 parsed=feedparser.parse(body)
 if not parsed.version or parsed.bozo:
  raise ValueError("Not a valid feed or feed parse error")
 rows=[]
 for x in parsed.entries:
  url=x.get("link","").strip();title=x.get("title","").strip()
  if not valid_link(entry,url) or not title:continue
  path=urlsplit(url).path
  if not re.match(r"^/job(?:s)?/[^/]+",path):continue
  rows.append({"url":url,"title_hint":title,"company":x.get("job_listing_company"),"location":x.get("job_listing_location"),"published":x.get("published"),"external_id":x.get("id")})
 return rows,len(parsed.entries)
def parse_table(response):
 rows=[];table_count=0
 for tr in response.css("tr"):
  cells=tr.css("td")
  if not cells:continue
  anchor=cells[0].css("a[href]")
  if not anchor:continue
  url=response.urljoin(anchor[0].attrib["href"])
  if not valid_link(response.url,url) or not urlsplit(url).path.startswith("/opportunity/"):continue
  table_count+=1
  values=[" ".join(td.xpath(".//text()").getall()).strip() for td in cells]
  title=values[0]
  employer=values[1] or cells[1].css("img::attr(alt)").get() if len(cells)>1 else None
  if title:
   rows.append({"url":url,"title_hint":title,"company":employer,"location":values[2] if len(values)>2 else None,"level":values[3] if len(values)>3 else None,"employment_type":values[4] if len(values)>4 else None,"deadline":values[5] if len(values)>5 else None})
 return rows,table_count

class StructuredInventory(scrapy.Spider):
 name="ngo_structured"
 custom_settings={"ROBOTSTXT_OBEY":True,"DOWNLOAD_DELAY":2,"CONCURRENT_REQUESTS_PER_DOMAIN":1,"AUTOTHROTTLE_ENABLED":True,"AUTOTHROTTLE_START_DELAY":2,"AUTOTHROTTLE_MAX_DELAY":20,"RETRY_TIMES":1,"RETRY_HTTP_CODES":[500,502,503,504,408],"DOWNLOAD_TIMEOUT":20,"CLOSESPIDER_TIMEOUT":180,"TELNETCONSOLE_ENABLED":False,"LOG_LEVEL":"INFO","USER_AGENT":"MayurJob-NGO-Inventory-Pilot/0.6"}
 def __init__(self,board="OCIC",*args,**kwargs):
  super().__init__(*args,**kwargs)
  self.board=board;self.entry,self.mode=BOARDS[board];self.allowed_domains=[host(self.entry)];self.seen=set();self.raw=0
 async def start(self):
  url=wp_url(self.entry,1) if self.mode=="wp_feed" else self.entry
  yield scrapy.Request(url,callback=self.parse,errback=self.failed,cb_kwargs={"index":1})
 def failed(self,failure):
  resp=getattr(failure.value,"response",None)
  status=getattr(resp,"status",None)
  reason=str(failure.value)
  blocked=status in (401,403,429) or "robots.txt" in reason.lower()
  yield {"source":self.board,"kind":"diagnostic","status":"blocked" if blocked else "failed","reason":reason[:300],"http":status}
 def parse(self,response,index=1):
  if not valid_link(self.entry,response.url):
   yield {"source":self.board,"kind":"diagnostic","status":"failed","reason":"Unexpected host"};return
  if re.search(r"just a moment|one moment, please|access denied|verify you are human|captcha",response.css("title::text").get("") or "",re.I):
   yield {"source":self.board,"kind":"diagnostic","status":"blocked","reason":"access_challenge"};return
  try:
   rows,raw=parse_table(response) if self.mode=="table" else parse_feed(response.body,self.entry)
  except ValueError as e:
   yield {"source":self.board,"kind":"diagnostic","status":"failed","reason":str(e)};return
  self.raw+=raw;new=0
  for row in rows:
   key=row["url"].rstrip("/")
   if key in self.seen:continue
   self.seen.add(key);new+=1
   yield {"source":self.board,"kind":"candidate",**row}
  yield {"source":self.board,"kind":"page","page":index,"page_url":response.url,"raw_rows":raw,"valid_rows":len(rows),"new":new,"total_unique":len(self.seen),"reported_total":raw if self.mode=="table" else None}
  self.logger.info("STRUCTURED source=%s page=%d raw=%d new=%d total=%d",self.board,index,raw,new,len(self.seen))
  if self.mode=="table":
   yield {"source":self.board,"kind":"diagnostic","status":"visible_table_matched" if raw==len(self.seen) and raw>0 else "table_unconfirmed","reason":"Visible table only; not active-job verification"};return
  if self.mode=="rss":
   yield {"source":self.board,"kind":"diagnostic","status":"feed_scope_only","reason":"Feed may contain a rolling window"};return
  if not raw:
   yield {"source":self.board,"kind":"diagnostic","status":"feed_terminal","reason":"Valid empty page; board-wide completeness unconfirmed"};return
  if not new or index>=20:
   yield {"source":self.board,"kind":"diagnostic","status":"partial","reason":"Repeated page or page limit"};return
  # Follow one more page even if the first has fewer than 100 entries: some hosts ignore page-size.
  yield scrapy.Request(wp_url(self.entry,index+1),callback=self.parse,errback=self.failed,cb_kwargs={"index":index+1})
