"""Targeted comparison using stock Scrapy + official scrapy-playwright handler.
No stealth settings, access-denial fallbacks or credentials. Public listing only.
"""
import hashlib
import re
from urllib.parse import urlsplit, urljoin
import scrapy
from scrapy.http import HtmlResponse
from scrapy.linkextractors import LinkExtractor

BOARDS={
 "CooperationCanada":("https://cooperation.ca/careers/",r"/careers/[^/?#]+",False),
 "KCI":("https://kciphilanthropy.com/kci-talent/",None,False),
 "CSI":("https://socialinnovation.org/where-change-happens/jobs/",r"/job_auto/[^/?#]+",True),
 "Connect":("https://connectjobs.ca/job-listings/",r"/job/[^/?#]+",True),
}
class FallbackInventory(scrapy.Spider):
 name="ngo_fallback"
 custom_settings={
  "ROBOTSTXT_OBEY":True,"AUTOTHROTTLE_ENABLED":True,
  "AUTOTHROTTLE_START_DELAY":2,"AUTOTHROTTLE_MAX_DELAY":20,
  "DOWNLOAD_DELAY":2,"CONCURRENT_REQUESTS_PER_DOMAIN":1,
  "DOWNLOAD_TIMEOUT":35,"RETRY_TIMES":1,"RETRY_HTTP_CODES":[500,502,503,504,408],
  "CLOSESPIDER_TIMEOUT":240,"TELNETCONSOLE_ENABLED":False,"LOG_LEVEL":"INFO",
  "TWISTED_REACTOR":"twisted.internet.asyncioreactor.AsyncioSelectorReactor",
  "DOWNLOAD_HANDLERS":{"http":"scrapy_playwright.handler.ScrapyPlaywrightDownloadHandler","https":"scrapy_playwright.handler.ScrapyPlaywrightDownloadHandler"},
  "PLAYWRIGHT_BROWSER_TYPE":"chromium","PLAYWRIGHT_DEFAULT_NAVIGATION_TIMEOUT":25000,
  "USER_AGENT":"MayurJob-NGO-Inventory-Pilot/0.5",
 }
 def __init__(self,board="KCI",*args,**kwargs):
  super().__init__(*args,**kwargs)
  self.board=board
  self.entry,self.pattern,self.browser=BOARDS[board]
  self.allowed_domains=[urlsplit(self.entry).hostname.removeprefix("www.")]
  self.links=LinkExtractor(allow=self.pattern,allow_domains=self.allowed_domains,unique=True) if self.pattern else None
  self.seen=set()
 async def start(self):
  yield scrapy.Request(self.entry,callback=self.parse,errback=self.failed,meta={"playwright":self.browser,"playwright_include_page":self.browser})
 async def failed(self,failure):
  self.logger.error("SOURCE_ERROR %s: %s",self.board,failure.value)
  page=failure.request.meta.get("playwright_page")
  if page:await page.close()
 def challenge(self,response):
  return bool(re.search(r"just a moment|access denied|verify you are human|captcha|one moment, please",response.css("title::text").get("") or "",re.I))
 def rows(self,response):
  if self.board=="KCI":
   for h in response.xpath("//h4[contains(preceding::h2[1], 'Latest Opportunities')]"):
    title=" ".join(h.xpath(".//text()").getall()).strip()
    if not title:continue
    card=h
    for _ in range(6):
     parent=card.xpath("..")
     if not parent:break
     card=parent[0]
     text=" ".join(x.strip() for x in card.xpath(".//text()").getall() if x.strip())
     if re.search(r"Deadline:|Accepting Resumes|Search Complete",text,re.I):break
    else:continue
    if not re.search(r"Deadline:|Accepting Resumes|Search Complete",text,re.I):continue
    if len(text)>1200:continue
    key=hashlib.sha256((title+"|"+text).encode()).hexdigest()[:20]
    yield {"source":self.board,"kind":"card_candidate","source_url":response.url,"listing_id":key,"title_hint":title,"card_text":text,"direct_posting_url":None}
  else:
   for link in self.links.extract_links(response):
    if link.url.rstrip("/")==self.entry.rstrip("/"):continue
    label=link.text.strip()
    if not label and self.board!="CooperationCanada":continue
    yield {"source":self.board,"kind":"candidate","url":link.url,"title_hint":label or None}
 async def parse(self,response):
  page=response.meta.get("playwright_page")
  try:
   if self.challenge(response):
    yield {"source":self.board,"kind":"diagnostic","status":"blocked","reason":"access_challenge"};return
   if not page:
    for row in self.rows(response):
     key=row.get("url") or row.get("listing_id")
     if key in self.seen:continue
     self.seen.add(key);yield row
    self.logger.info("SOURCE_INVENTORY %s count=%d",self.board,len(self.seen))
    yield {"source":self.board,"kind":"diagnostic","status":"visible_inventory_only","unique_candidates":len(self.seen)}
    return
   for index in range(1,101):
    await page.wait_for_timeout(1500)
    current=HtmlResponse(url=page.url,body=(await page.content()).encode(),encoding="utf-8")
    if self.challenge(current):
     yield {"source":self.board,"kind":"diagnostic","status":"blocked","reason":"access_challenge","unique_candidates":len(self.seen)};return
    new=0
    for row in self.rows(current):
     key=row["url"]
     if key in self.seen:continue
     self.seen.add(key);new+=1;yield row
    self.logger.info("SOURCE_INVENTORY %s page=%d new=%d count=%d",self.board,index,new,len(self.seen))
    yield {"source":self.board,"kind":"page","page":index,"new":new,"unique_candidates":len(self.seen)}
    more=page.locator("a.load_more_jobs:visible,button.load_more_jobs:visible").or_(page.get_by_role("button",name=re.compile(r"^(load|show|view) more(?: jobs| results| listings)?$",re.I))).or_(page.get_by_role("link",name=re.compile(r"^(load|show|view) more(?: jobs| results| listings)?$",re.I))).filter(visible=True)
    if not await more.count() or not await more.first.is_enabled():
     yield {"source":self.board,"kind":"diagnostic","status":"terminal_visible_control_unverified","unique_candidates":len(self.seen)};return
    before=set(self.seen)
    await more.first.click(timeout=5000)
    for _ in range(20):
     await page.wait_for_timeout(500)
     nxt=HtmlResponse(url=page.url,body=(await page.content()).encode(),encoding="utf-8")
     if self.challenge(nxt):
      yield {"source":self.board,"kind":"diagnostic","status":"blocked","reason":"access_challenge"};return
     if any(row.get("url") not in before for row in self.rows(nxt)):break
    else:
     yield {"source":self.board,"kind":"diagnostic","status":"partial","reason":"load_more_no_new_urls","unique_candidates":len(self.seen)};return
   yield {"source":self.board,"kind":"diagnostic","status":"partial","reason":"page_limit","unique_candidates":len(self.seen)}
  finally:
   if page:await page.close()
