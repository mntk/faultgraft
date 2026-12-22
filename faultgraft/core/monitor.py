# SPDX-License-Identifier: Apache-2.0
"""Read-only local HTTP monitor; intentionally no remote service or write API."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import sqlite3
from .contracts import ControlError

PAGE = r"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>FaultGraft • Incident monitor</title>
<style>
:root{color-scheme:dark;font:15px system-ui;background:#10171e;color:#e3eaf0}
body{max-width:1180px;margin:0 auto;padding:32px}h1{font-size:28px;margin:0}header{border-bottom:1px solid #354757;padding-bottom:22px}
p,small{color:#a7bacb}main{display:grid;grid-template-columns:275px 1fr;gap:24px;margin-top:24px}
aside,section{background:#17222c;border:1px solid #304354;padding:18px;border-radius:10px;min-width:0}
button{color:inherit;cursor:pointer;background:#243545;text-align:left;border:1px solid #3a5265;border-radius:5px;padding:12px;width:100%;margin-bottom:8px}
button:hover,button[aria-current=true]{border-color:#6ce4d0}h2{font-size:17px;margin-top:0}h3{font-size:14px;color:#8bded4}
.node{border-left:3px solid #71869a;background:#20313e;padding:12px;margin:8px 0;white-space:pre-wrap;overflow-wrap:anywhere}
.node.rejected,.node.verification_failed{border-left-color:#f59494}.node.verified{border-left-color:#6ce4d0}
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(125px,1fr));gap:10px;margin:14px 0}.metric{background:#10171e;border:1px solid #304354;padding:10px;border-radius:6px}.metric strong{display:block;font-size:22px;margin-top:3px}.good{color:#6ce4d0}.bad{color:#f59494}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#10171e;padding:12px;font-size:12px;max-height:380px;overflow:auto}
ul{padding-left:20px}li{margin:8px 0;overflow-wrap:anywhere}
@media(max-width:700px){body{padding:16px}main{grid-template-columns:1fr}}
</style>
<header><h1>FaultGraft <span style="color:#6ce4d0">/</span> Incident monitor</h1>
<p>Local live SQLite state · read-only · poll every 2 seconds. Approval and abort are CLI operations.</p><small id="connection" role="status">Connecting…</small></header>
<main><aside><h2>Incidents</h2><div id="list"></div></aside>
<section><h2 id="title">Select an incident</h2><div id="summary"></div><div class="metrics" id="metrics"></div>
<h3>Hypothesis lineage</h3><div id="nodes"></div><h3>Independent verification</h3><div id="verdict" role="status">Not yet verified.</div><details><summary>Verification details</summary><pre id="verification">Not yet verified.</pre></details>
<h3>Event journal</h3><ol id="events"></ol><details><summary>Full incident evidence</summary><pre id="raw"></pre></details></section></main>
<script>
const el=id=>document.getElementById(id);let selected=null,busy=false;
const get=async path=>{const r=await fetch(path,{cache:'no-store'});if(!r.ok)throw Error('HTTP '+r.status);return r.json()};
function line(parent,tag,value,cls){const node=document.createElement(tag);node.textContent=value;if(cls)node.className=cls;parent.append(node);return node}
function failureLabels(result){
 if(Array.isArray(result.failed_checks))return result.failed_checks;
 if(Array.isArray(result.checks))return result.checks.filter(c=>c.passed===false).map(c=>c.cents+' cents');
 return [];
}
async function refresh(){if(busy)return;busy=true;try{
 const incidents=await get('/api/incidents');if(!selected&&incidents.length)selected=incidents[0].id;
 el('list').replaceChildren();for(const i of incidents){const b=line(el('list'),'button',i.case+' · '+i.status+'\n'+i.id.slice(0,8));b.setAttribute('aria-current',String(i.id===selected));b.onclick=()=>{selected=i.id;refresh()}}
 if(selected){const id=selected;const [s,ev]=await Promise.all([get('/api/incidents/'+id),get('/api/incidents/'+id+'/events')]);if(id!==selected)return;
 el('title').textContent=s.case+' / '+s.status;
 el('summary').textContent='Provider: '+s.provider.provider+(s.provider.model?' ('+s.provider.model+')':'')+' · baseline '+(s.baseline?s.baseline.passed+'/'+s.baseline.total:'pending')+' · '+s.counters.trials+' trial dispatches · '+s.counters.model_calls+' model calls';
 el('metrics').replaceChildren();
 const metric=(label,value,cls)=>{const card=line(el('metrics'),'div','','metric');line(card,'small',label);line(card,'strong',value,cls)};
 metric('Baseline',s.baseline?s.baseline.passed+'/'+s.baseline.total:'Pending');
 metric('Verification',s.verification?s.verification.result.passed+'/'+s.verification.result.total:'Pending',s.verification?(s.verification.passed?'good':'bad'):'');
 metric('Model calls',String(s.counters.model_calls));metric('Reported tokens',String(s.counters.reported_tokens));
 el('nodes').replaceChildren();for(const c of s.candidates){line(el('nodes'),'div',(c.parent||'root')+' → '+c.id+'  |  '+c.status+'\n'+c.proposal.action+'\n'+c.proposal.hypothesis+(c.evidence?'\nChecks: '+c.evidence.result.passed+'/'+c.evidence.result.total:'')+(c.evidence&&failureLabels(c.evidence.result).length?'\nFailed checks: '+failureLabels(c.evidence.result).join(', '):''),'node '+c.status)}
 el('verdict').textContent=s.verification?(s.verification.passed?'PASS — independent checks verified; approval remains a human action.':'FAIL — independent verification did not pass.'):'Not yet verified.';
 el('verdict').className=s.verification?(s.verification.passed?'good':'bad'):'';
 el('verification').textContent=s.verification?JSON.stringify(s.verification,null,2):'Not yet verified.';
 el('events').replaceChildren();for(const e of ev)line(el('events'),'li',e.seq+' · '+e.kind+' · '+JSON.stringify(e.data));el('raw').textContent=JSON.stringify(s,null,2);
 }el('connection').textContent='Connected · '+new Date().toLocaleTimeString();
 }catch(e){el('connection').textContent='Disconnected: '+e.message}finally{busy=false}}
refresh();setInterval(refresh,2000);
</script></html>"""

def make_server(store, port=8765):
    if not 0 <= port <= 65535:
        raise ControlError("Invalid port")
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, value, status=200, typ="application/json"):
            data = (json.dumps(value).encode() if typ == "application/json" else value.encode())
            self.send_response(status)
            self.send_header("Content-Type", typ)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.headers.get("Host") not in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"} or self.headers.get("Sec-Fetch-Site") == "cross-site":
                return self.send({"error": "Local access only"}, 403)
            try:
                if self.path == "/":
                    return self.send(PAGE, typ="text/html; charset=utf-8")
                if self.path == "/api/incidents":
                    return self.send([{"id": s["id"], "status": s["status"], "case": s["case"]} for s in store.list()])
                match = re.fullmatch(r"/api/incidents/([a-f0-9]{32})(/events)?", self.path)
                if match:
                    return self.send(store.events(match[1]) if match[2] else store.get(match[1]))
                return self.send({"error": "Not found"}, 404)
            except ControlError:
                return self.send({"error": "Not found"}, 404)
            except sqlite3.Error:
                return self.send({"error": "Database temporarily unavailable"}, 503)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)

def serve(store, port):
    with make_server(store, port) as server:
        print(f"Read-only monitor: http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
