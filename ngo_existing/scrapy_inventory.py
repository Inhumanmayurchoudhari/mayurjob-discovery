"""Configuration-only inventory test using Scrapy's existing crawler, queues,
LinkExtractor, robots middleware, AutoThrottle, retry middleware and JSONL feed.
Only public, permitted listing routes; never circumvent an access denial.
This is an independent comparison, not a new production crawling engine.
"""
import re
from urllib.parse import urlsplit, parse_qs
import scrapy
from scrapy.linkextractors import LinkExtractor

BOARDS = {
 "SettlementAtWork": ("https://settlementatwork.org/en/jobs-rfps", r"/en/jobs-rfps/[^/?#]+"),
 "Pillar": ("https://pillarnonprofit.ca/jobs", r"/job/[^/?#]+"),
 "PFC": ("https://pfc.ca/members/job-board/", r"/careers/[^/?#]+"),
 "CauseJobs": ("https://www.causejobs.com/jobs", r"/job/[^/?#]+"),
 "CooperationCanada": ("https://cooperation.ca/careers/", r"/(?:job|jobs|careers)/[^/?#]+"),
 "CrawfordConnect": ("https://crawfordconnect.com/job-openings/", r"/job-posting/[^/?#]+"),
 "MyTalentMatch": ("https://mytalentmatch.ca/jobs", r"/jobs/[^/?#]+"),
 "AFPToronto": ("https://afptoronto.org/jobs/", r"/jobs?/[^/?#]+"),
 "WorkInCulture": ("https://workinculture.ca/job-search/jobs/", r"/jobs-and-more/[^/?#]+"),
}
class NgoInventory(scrapy.Spider):
 name = "ngo_inventory"
 custom_settings = {
  "ROBOTSTXT_OBEY":True, "AUTOTHROTTLE_ENABLED":True,
  "AUTOTHROTTLE_START_DELAY":2, "AUTOTHROTTLE_MAX_DELAY":20,
  "DOWNLOAD_DELAY":2, "CONCURRENT_REQUESTS_PER_DOMAIN":1,
  "CONCURRENT_REQUESTS":4, "DOWNLOAD_TIMEOUT":20,
  "RETRY_TIMES":1, "RETRY_HTTP_CODES":[500,502,503,504,408],
  "CLOSESPIDER_TIMEOUT":240, "CLOSESPIDER_PAGECOUNT":150,
  "TELNETCONSOLE_ENABLED":False, "LOG_LEVEL":"INFO",
  "USER_AGENT":"MayurJob-NGO-Inventory-Pilot/0.4",
 }
 def __init__(self, board="SettlementAtWork", *args, **kwargs):
  super().__init__(*args,**kwargs)
  self.board=board
  self.entry,self.pattern=BOARDS[board]
  self.start_urls=[self.entry]
  self.allowed_domains=[urlsplit(self.entry).hostname.removeprefix("www.")]
  self.jobs=LinkExtractor(allow=self.pattern,allow_domains=self.allowed_domains,unique=True)
  self.nav=LinkExtractor(allow_domains=self.allowed_domains,restrict_css=("a[rel=next]",".pagination",".pager",".page-numbers","nav[aria-label*=agination]"),unique=True)
  self.seen=set()
 def closed(self,reason):
  stats=self.crawler.stats.get_stats()
  fields={k:v for k,v in stats.items() if k.startswith(("downloader/response_status_count/","httperror/","robotstxt/","retry/","spider_exceptions/"))}
  import json
  self.logger.info("SOURCE_FINISH %s",json.dumps({"source":self.board,"reason":reason,"unique_candidates":len(self.seen),"stats":fields},default=str))
 def parse(self,response):
  entry=urlsplit(self.entry); actual=urlsplit(response.url)
  if actual.hostname.removeprefix("www.")!=entry.hostname.removeprefix("www."):return
  title=response.css("title::text").get("") or ""
  if re.search(r"access denied|verify you are human|just a moment|captcha",title,re.I):
   self.logger.warning("Access challenge; stopping %s",self.board)
   yield {"source":self.board,"kind":"diagnostic","status":"blocked","reason":"access challenge"};return
  links=self.jobs.extract_links(response)
  new=0
  for link in links:
   if link.url in self.seen or not link.text.strip():continue
   self.seen.add(link.url);new+=1
   yield {"source":self.board,"url":link.url,"title_hint":link.text.strip(),"kind":"candidate"}
  self.logger.info("INVENTORY source=%s page=%s links=%d new=%d total=%d",self.board,response.url,len(links),new,len(self.seen))
  body=" ".join(response.xpath("//main//text() | //div[@id='content']//text()").getall())
  if not body.strip():body=" ".join(response.xpath("//body//text()").getall())
  m=re.search(r"showing\s+\d+\s*[-–]\s*\d+\s+of\s+([\d,]+)|([\d,]+)\s+(?:matching jobs|jobs found|results found|jobs and rfps|results)\b",body,re.I)
  expected=int(next(x for x in m.groups() if x).replace(",","")) if m else None
  yield {"source":self.board,"kind":"page","page_url":response.url,"http":response.status,"new":new,"total_unique":len(self.seen),"reported_total":expected}
  for link in self.nav.extract_links(response):
   target=urlsplit(link.url)
   if target.path.rstrip("/")!=entry.path.rstrip("/") and not re.fullmatch(re.escape(entry.path.rstrip("/"))+r"/page/\d+/?",target.path):continue
   query=parse_qs(target.query)
   if any(k not in {"page","p","paged","offset","start","field_position_type_tid"} for k in query):continue
   if not query and target.path.rstrip("/")==entry.path.rstrip("/"):continue
   yield scrapy.Request(link.url,callback=self.parse)
