#!/usr/bin/env python3
"""
CheckPack live dashboard: a web page showing what's in the bag right now.

  python3 dashboard.py                 # then open http://checkpack.local:8000 (or http://<pi-ip>:8000)
  python3 dashboard.py --port 8080

Read-only: it listens to the same MQTT feed as the hub and classifies every tag the same way
(model.joblib if present, otherwise the fallback threshold), but never buzzes or sends alerts,
so it can run alongside checkpack_hub.py. Pick the activity on the page to see what's missing.
"""
import argparse
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import paho.mqtt.client as mqtt

import config as C

latest = {}  # (receiver, mac) -> (pi_receive_time, rssi or None)
heard = {}   # mac -> last time any receiver heard it
rx_seen = {}  # receiver -> last message time
lock = threading.Lock()

MODEL = None
if os.path.exists(C.MODEL_PATH):
    import joblib

    MODEL = joblib.load(C.MODEL_PATH)


def on_connect(client, userdata, *args):
    client.subscribe(C.MQTT_TOPIC)


def on_message(client, userdata, msg):
    try:
        d = json.loads(msg.payload)
    except ValueError:
        return
    now = time.time()
    with lock:
        rx_seen[d["rx"]] = now
        for t in d.get("tags", []):
            mac = t["mac"].lower()
            if t.get("rssi") is not None:  # same rule as the hub: an empty window keeps the last reading
                latest[(d["rx"], mac)] = (now, t["rssi"])
                heard[mac] = now


def feature_vector(mac, now):
    """Same as checkpack_hub.feature_vector: one RSSI per receiver, stale or missing -> MISSING_RSSI."""
    vec = []
    for rx in C.RECEIVERS:
        ts, rssi = latest.get((rx, mac), (0.0, None))
        fresh = rssi is not None and (now - ts) <= C.STALE_S
        vec.append(float(rssi) if fresh else C.MISSING_RSSI)
    return vec


def in_bag(vec):
    """Same rule as checkpack_hub.in_bag (probability >= IN_BAG_PROB; never in if nobody heard it)."""
    if max(vec) <= C.MISSING_RSSI:
        return False
    if MODEL is not None:
        p = float(MODEL.predict_proba([vec])[0][list(MODEL.classes_).index(1)])
        return p >= getattr(C, "IN_BAG_PROB", 0.5)
    return max(vec) >= C.FALLBACK_IN_BAG_RSSI


def state():
    now = time.time()
    with lock:
        items = []
        for mac, name in C.TAGS.items():
            vec = feature_vector(mac, now)
            items.append({"item": name, "in_bag": in_bag(vec),
                          "rssi": dict(zip(C.RECEIVERS, vec)),
                          "last_heard_s": round(now - heard[mac], 1) if mac in heard else None})
        receivers = {rx: (round(now - rx_seen[rx], 1) if rx in rx_seen else None) for rx in C.RECEIVERS}
    return {"items": items, "receivers": receivers, "lists": C.PACKING_LISTS,
            "missing_rssi": C.MISSING_RSSI, "model": MODEL is not None}


PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CheckPack</title>
<style>
:root{color-scheme:light dark;--bg:light-dark(#f6f7f5,#0f1411);--card:light-dark(#fff,#18201b);--ink:light-dark(#111,#eef3ef);
--mute:light-dark(#5d6b63,#9fb1a6);--in:#00a86b;--out:#e5332a;--idle:light-dark(#c9d1cc,#33413a)}
*{box-sizing:border-box;min-width:0}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:720px;margin:0 auto;padding:20px 16px 40px}
h1{font-size:30px;line-height:1.1;margin:0 0 14px}
.acts{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:16px}
.acts button{font:600 16px system-ui,sans-serif;min-height:44px;padding:0 18px;border-radius:22px;border:2px solid var(--idle);background:var(--card);color:var(--ink);cursor:pointer}
.acts button[aria-pressed=true]{border-color:var(--ink);background:var(--ink);color:var(--bg)}
#banner{border-radius:16px;padding:18px 20px;font-size:22px;font-weight:700;color:#fff;margin-bottom:16px}
#banner small{display:block;font-size:15px;font-weight:500;opacity:.9}
.ok{background:var(--in)}.bad{background:var(--out)}
.item{background:var(--card);border-radius:14px;padding:14px 16px;margin-bottom:10px;border-left:8px solid var(--idle)}
.item.in{border-left-color:var(--in)}.item.out.req{border-left-color:var(--out)}
.top{display:flex;justify-content:space-between;align-items:baseline;gap:10px;flex-wrap:wrap}
.name{font-size:19px;font-weight:700}
.tag{font-weight:700;font-size:15px}.in .tag{color:var(--in)}.out.req .tag{color:var(--out)}.out .tag{color:var(--mute)}
.req-note{font-size:13px;color:var(--mute);font-weight:500}
.bars{display:grid;grid-template-columns:4.5em minmax(0,1fr) 3.5em;gap:4px 8px;margin-top:10px;font-size:13px;color:var(--mute);align-items:center}
.bar{height:8px;border-radius:4px;background:var(--idle);overflow:hidden}.bar i{display:block;height:100%;background:var(--ink);opacity:.55}
.rx{font-size:13px;color:var(--mute);margin-top:18px}
</style></head><body><main>
<h1>What's in my bag</h1>
<div class="acts" id="acts"></div>
<div id="banner" class="ok">Connecting…</div>
<div id="items"></div>
<div class="rx" id="rx"></div>
</main>
<script>
{
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let act=null;try{act=localStorage.getItem('cp-act')}catch(e){}
const pct=(v,miss)=>v<=miss?0:Math.max(4,Math.min(100,(v+100)/70*100));
function render(s){
  const lists=s.lists, names=Object.keys(lists);
  if(!act||!lists[act])act=names[0];
  document.getElementById('acts').innerHTML=names.length<2?'':names.map(n=>`<button aria-pressed="${n===act}" data-a="${esc(n)}">${esc(n)}</button>`).join('');
  const req=new Set(lists[act]);
  const missing=s.items.filter(i=>req.has(i.item)&&!i.in_bag).map(i=>i.item);
  const b=document.getElementById('banner');
  b.className=missing.length?'bad':'ok';
  const forAct=names.length<2?'':` for ${esc(act)}`, pretty=n=>esc(n.replace(/_/g,' '));
  b.innerHTML=missing.length?`Missing${forAct}: ${missing.map(pretty).join(', ')}<small>Pack these before you go</small>`
                            :`All packed${forAct}<small>All ${req.size} item${req.size===1?'':'s'} are in the bag</small>`;
  const items=[...s.items].sort((a,b)=>(req.has(b.item)-req.has(a.item))||a.item.localeCompare(b.item));
  document.getElementById('items').innerHTML=items.map(i=>{
    const r=req.has(i.item), cls=(i.in_bag?'in':'out')+(r?' req':'');
    const bars=Object.entries(i.rssi).map(([rx,v])=>`<span>${esc(rx)}</span><span class="bar"><i style="width:${pct(v,s.missing_rssi)}%"></i></span><span>${v<=s.missing_rssi?'—':Math.round(v)}</span>`).join('');
    return `<div class="item ${cls}"><div class="top"><span class="name">${esc(i.item.replace(/_/g,' '))}</span>
      <span class="tag">${i.in_bag?'In bag':'Not in bag'} <span class="req-note">${r?'· needed':'· not needed'}</span></span></div>
      <div class="bars">${bars}</div></div>`}).join('');
  const rx=Object.entries(s.receivers).map(([k,v])=>`${esc(k)} ${v===null?'offline':(v<6?'live':'last seen '+v+'s ago')}`).join(' · ');
  document.getElementById('rx').textContent=`Receivers: ${rx}. ${s.model?'Using the trained model.':'No model yet: using the signal threshold.'}`;
}
document.getElementById('acts').addEventListener('click',e=>{const t=e.target.closest('button');if(!t)return;act=t.dataset.a;try{localStorage.setItem('cp-act',act)}catch(e){}tick()});
async function tick(){try{const r=await fetch('/state',{cache:'no-store'});render(await r.json())}catch(e){document.getElementById('banner').className='bad';document.getElementById('banner').textContent='Lost connection to the Pi'}}
tick();setInterval(tick,1000);
}
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/state"):
            body, ctype = json.dumps(state()).encode(), "application/json"
        elif self.path in ("/", "/index.html"):
            body, ctype = PAGE.encode(), "text/html; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # keep the terminal quiet
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args()
    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    except AttributeError:  # paho-mqtt 1.x
        client = mqtt.Client()
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(C.MQTT_HOST, C.MQTT_PORT)
    client.loop_start()
    print(f"[model] {'loaded ' + C.MODEL_PATH if MODEL is not None else 'none yet, using fallback threshold'}")
    print(f"Dashboard on http://checkpack.local:{args.port}  (Ctrl+C to stop)")
    ThreadingHTTPServer(("0.0.0.0", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
