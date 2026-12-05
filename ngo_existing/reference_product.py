"""Independent nonprofit inventory dashboard, using only the prior NGO benchmark.
No GovJobsGTA content or software is imported. No claim of live vacancy coverage.
"""
import argparse, html, json
from pathlib import Path
from urllib.parse import urlsplit
def safe_url(value):
 p=urlsplit(value or "")
 return value if p.scheme=="https" and p.hostname and not p.username and not p.password else None
def build(base):
 sources={s["board"]:s for s in base["sources"]}
 assert len(sources)==18
 rows=[]
 for r in base.get("candidate_urls",[]):
  url=safe_url(r["url"])
  if not url:continue
  rows.append({"title":next(iter(r.get("title_hints",[])),"Untitled candidate"),"url":url,"sources":r["sources"],"type":"URL candidate"})
 for r in base.get("card_rows",[]):
  rows.append({"title":r.get("title_hint") or "Opportunity card","url":safe_url(r.get("direct_posting_url")) or safe_url(r.get("source_url")),"sources":[r["source"]],"type":"Card candidate; direct link unverified"})
 return {"sources":list(sources.values()),"rows":rows,"snapshot":"2026-12-05 consolidated test","coverage_certified":False}
def write_page(data,out):
 out.mkdir(parents=True,exist_ok=True)
 (out/"inventory.json").write_text(json.dumps(data,indent=2),encoding="utf-8")
 # Escape JSON before embedding to prevent source-provided HTML from executing.
 payload=json.dumps(data,ensure_ascii=False).replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026")
 template="""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>NGO Opportunity Monitor</title><style>
 :root{font-family:system-ui,sans-serif;color:#172a36;background:#f5f7f8}body{max-width:1080px;margin:auto;padding:24px}header{padding:28px 0}h1{font-size:clamp(28px,5vw,44px);letter-spacing:-.035em;margin:0 0 12px}p{line-height:1.55;color:#52636e}.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px}.metric,article,details{background:white;border:1px solid #dce4e8;border-radius:12px;padding:16px}.metric strong{display:block;font-size:30px}.metric span,small{color:#5b6c76}section{margin:28px 0}.controls{display:flex;gap:12px;flex-wrap:wrap}input,select{padding:12px;border:1px solid #c7d2d9;border-radius:8px;background:white;font:inherit;max-width:100%}input{flex:1;min-width:170px}article{margin:8px 0}article h3{font-size:17px;margin:0 0 7px}a{color:#075daa}details{overflow:auto}table{width:100%;border-collapse:collapse;font-size:14px}th,td{padding:9px;text-align:left;border-bottom:1px solid #e7ebee}summary{cursor:pointer;font-weight:600}footer{font-size:13px;color:#52636e;padding:16px 0}@media(max-width:500px){body{padding:14px}.controls>*{width:100%;box-sizing:border-box}}
 </style></head><body><header><small>MAYURJOB / RESEARCH PROTOTYPE</small><h1>NGO opportunity monitor</h1><p>One searchable inventory across the original 18 nonprofit sources. This is a benchmark snapshot, not a verified live job feed.</p><div class="metrics" id="metrics"></div></header><main><details open><summary>Source coverage</summary><table><thead><tr><th>Source</th><th>Candidate records</th><th>Coverage status</th></tr></thead><tbody id="health"></tbody></table></details><section><h2>Discovered opportunities</h2><div class="controls"><input id="query" type="search" placeholder="Search title" aria-label="Search title"><select id="source" aria-label="Filter source"><option value="">All sources</option></select></div><p id="result" role="status"></p><div id="jobs"></div></section></main><footer>No application generation, new sources or scheduled refresh. Links and titles are candidate observations; employer identity, eligibility and active status remain unverified.</footer><script id="data" type="application/json">__PAYLOAD__</script><script>
 const d=JSON.parse(document.getElementById('data').textContent);
 function node(tag,txt){const n=document.createElement(tag);if(txt!==undefined)n.textContent=txt;return n}
 const count=s=>(s.candidate_urls||0)+(s.card_candidates||0);
 const metrics=document.getElementById('metrics');
 for(const [label,value] of [['Sources tracked',d.sources.length],['Candidate records',d.rows.length],['Sources yielding candidates',d.sources.filter(s=>count(s)>0).length],['Count reconciled',d.sources.filter(s=>s.status==='count_matched_unvalidated').length]]){
  const m=node('div');m.className='metric';m.append(node('strong',value),node('span',label));metrics.append(m)
 }
 const names=new Map(d.sources.map(s=>[s.board,s.source]));
 for(const s of d.sources){const tr=node('tr');tr.append(node('td',s.source),node('td',count(s)),node('td',s.status.replaceAll('_',' ')));document.getElementById('health').append(tr);const op=node('option',s.source);op.value=s.board;document.getElementById('source').append(op)}
 const q=document.getElementById('query'),sel=document.getElementById('source'),jobs=document.getElementById('jobs');
 function render(){let t=q.value.trim().toLowerCase();let rows=d.rows.filter(r=>(!sel.value||r.sources.includes(sel.value))&&r.title.toLowerCase().includes(t));jobs.replaceChildren();document.getElementById('result').textContent=rows.length+' candidate records';for(const r of rows){const a=node('article');let h=node('h3',r.title);a.append(h,node('small',r.sources.map(s=>names.get(s)||s).join(' · ')+' | '+r.type));if(r.url){const p=node('p');const link=node('a','View source posting');link.href=r.url;link.target='_blank';link.rel='noopener noreferrer';p.append(link);a.append(p)}jobs.append(a)}}
 q.addEventListener('input',render);sel.addEventListener('change',render);render();
 </script></body></html>"""
 (out/"index.html").write_text(template.replace("__PAYLOAD__",payload),encoding="utf-8")
if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("--baseline",required=True);p.add_argument("--out",default="product");a=p.parse_args()
 data=build(json.loads(Path(a.baseline).read_text()))
 write_page(data,Path(a.out))
 print(json.dumps({"sources":len(data["sources"]),"candidate_records":len(data["rows"]),"coverage_certified":False}))
