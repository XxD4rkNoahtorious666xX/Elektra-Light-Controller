"""Local, opt-in HTTP control panel for ELC+. The GUI thread owns all lighting state."""
import theme
import concurrent.futures
import hmac
import ipaddress
import json
import queue
import re
import secrets
import socket
import threading
import time
import io
import sys
from functools import lru_cache
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

COOKIE = "elc_web_session"
SESSION_IDLE = 3600
# Foreground clients poll get_buttons every 2.5 s. Keep a grace period for
# slower requests and temporary network interruptions, independent of login expiry.
WEB_ACTIVE_WINDOW = 15
MAX_SESSIONS = 16
MAX_BODY = 4096


def default_web_config():
    return dict(enabled=False, host="0.0.0.0", port=8081, code=secrets.token_hex(6))


def validate_web_config(config):
    if type(config.get("enabled")) is not bool:
        raise ValueError("Ugyldig web-status")
    host = str(ipaddress.IPv4Address(config["host"]))
    port = config["port"]
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("Webport må være 1024–65535")
    code = config["code"]
    if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9]{8,64}", code):
        raise ValueError("Webkode må ha 8–64 bokstaver eller tall")
    return dict(enabled=config["enabled"], host=host, port=port, code=code)


def load_web_config(path):
    if not Path(path).exists():
        return default_web_config()
    return validate_web_config(json.loads(Path(path).read_text(encoding="utf-8")))


# Local home-screen metadata. No service worker caches lighting commands or login.
WEB_MANIFEST=dict(name="Elektra Light Controller",short_name="ELC+",start_url="/",
                  scope="/",display="standalone",background_color=theme.WEB_BACKGROUND,
                  theme_color=theme.WEB_BACKGROUND,icons=[dict(src=f"/icon-{n}.png",sizes=f"{n}x{n}",
                  type="image/png",purpose="any") for n in (192,512)])
WEB_HEAD=theme.css("""<meta name="theme-color" content="$WEB_BACKGROUND"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="ELC+"><link rel="manifest" href="/manifest.webmanifest"><link rel="apple-touch-icon" href="/icon-192.png"><link rel="icon" href="/icon-192.png">""")

@lru_cache(maxsize=2)
def web_icon(size):
    from PIL import Image, ImageDraw, ImageFont
    root=Path(getattr(sys,"_MEIPASS",Path(__file__).resolve().parent))
    icon=root/"ELC+.ico"
    image=Image.new("RGBA",(size,size),theme.PANEL)
    if icon.is_file():
        with Image.open(icon) as source:
            source=source.convert("RGBA")
            source.thumbnail((size,size),Image.Resampling.LANCZOS)
            image.alpha_composite(source,((size-source.width)//2,(size-source.height)//2))
    else:
        draw=ImageDraw.Draw(image)
        font=ImageFont.load_default(size=int(size*.25))
        draw.text((size/2,size/2),"ELC+",font=font,fill=theme.TEXT,anchor="mm")
    buffer=io.BytesIO()
    image.save(buffer,format="PNG")
    return buffer.getvalue()

STYLE = theme.css("""
:root{color-scheme:$COLOR_SCHEME;--bg:${WEB_BACKGROUND};--panel:${WEB_PANEL};--line:${WEB_LINE};--muted:${MUTED};--text:${TEXT};--blue:${WEB_BUTTON};--contrast-dark:$ON_LIGHT;--contrast-light:$ON_COLOR}
*{box-sizing:border-box}html,body{margin:0;min-height:100%;background:var(--bg);color:var(--text);font-family:system-ui,-apple-system,'Segoe UI',sans-serif}
body{padding:env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left)}
main{max-width:720px;margin:auto;padding:22px 16px 40px}header{display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid var(--line);padding-bottom:16px;gap:10px}
h1{font-size:1.55rem;letter-spacing:-.04em;margin:0;font-weight:780}h2{font-size:1rem;margin:24px 0 12px;color:${WEB_HEADING};font-weight:650}
#status{font-size:.82rem;color:var(--muted);text-align:right}#status.ok{color:${SUCCESS_TEXT}}#status.error{color:${DANGER_SOFT}}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,145px),1fr));gap:10px}
button{font:inherit;color:inherit;border:0;cursor:pointer;-webkit-tap-highlight-color:transparent}
.control{border:1px solid $WEB_BUTTON_BORDER;border-radius:12px;min-height:96px;background:var(--color,var(--blue));padding:12px 10px;font-size:1.02rem;font-weight:700;line-height:1.25;overflow-wrap:anywhere;display:flex;align-items:center;justify-content:center;flex-direction:column;gap:6px;box-shadow:0 3px 9px $WEB_SHADOW;user-select:none;-webkit-user-select:none}
.control span{font-size:.75rem;font-weight:550;opacity:.88}.control.flash{touch-action:none}.control.pressed,.control.running{color:$ON_COLOR!important;background:${WEB_ACTIVE}!important;outline:2px solid ${WEB_ACTIVE_BORDER};outline-offset:-3px}.control.pending{opacity:.7}.control.blocked{background:${WEB_BLOCKED}!important}.control:disabled{opacity:.45;cursor:default}
.control:focus-visible,button:focus-visible,input:focus-visible{outline:3px solid ${FOCUS};outline-offset:2px}
p{color:var(--muted);line-height:1.5}#message{margin-top:15px;color:${WEB_MESSAGE};font-size:.9rem;min-height:1.3em}
.login{margin:12vh auto 0;max-width:340px;padding:24px;background:var(--panel);border:1px solid var(--line);border-radius:16px}
.login h1{margin-bottom:22px}label{display:block;color:var(--muted);font-size:.88rem;margin-bottom:8px}input{width:100%;padding:13px 12px;margin-bottom:13px;background:${WEB_BACKGROUND};border:1px solid var(--line);border-radius:8px;color:var(--text);font-size:1.05rem}
.login button{width:100%;padding:13px;background:var(--blue);border-radius:8px;font-weight:700}
@media(min-width:600px){main{padding-top:30px}.control{min-height:108px}}
""")

LOGIN_HTML = """<!doctype html><html lang="no"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ELC+ Mobil</title>""" + WEB_HEAD + """<style>""" + STYLE + """</style></head>
<body><main><form class="login" id="login"><h1>ELC+ Mobil</h1><label for="code">Webkode</label><input id="code" type="password" required autocomplete="current-password" autocapitalize="off" autocorrect="off" maxlength="64"><button type="submit">Koble til</button><p id="error" role="alert"></p></form></main>
<script>
document.querySelector('#login').onsubmit=async e=>{e.preventDefault();const b=e.target.querySelector('button');b.disabled=true;try{const r=await fetch('/login',{method:'POST',headers:{'Content-Type':'application/json','X-ELC-Web':'1'},body:JSON.stringify({code:document.querySelector('#code').value})});const j=await r.json();if(!j.success)throw Error(j.error);location.replace('/')}catch(err){document.querySelector('#error').textContent=err.message||'Tilkobling mislyktes'}finally{b.disabled=false}};
</script></body></html>"""

APP_HTML = """<!doctype html><html lang="no"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><title>ELC+ Mobil</title>""" + WEB_HEAD + """<style>""" + STYLE + """</style></head>
<body><main><header><h1>ELC+ Mobil</h1><span id="status" role="status">Kobler til</span></header><div id="buttons"></div><div id="message" role="alert"></div></main>
<script>
const root=document.querySelector('#buttons'), statusEl=document.querySelector('#status'), msg=document.querySelector('#message');
const tab=Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,'0')).join('');
let cards=new Map(), holds=new Map(), signature='', online=false, polling=false;
let pressCounter=0;
function showError(e){msg.textContent=e.message||String(e)}
function status(text,ok){statusEl.textContent=text;statusEl.className=ok?'ok':'error';online=ok;for(const c of cards.values())c.button.disabled=!ok}
async function request(action,fields={},keepalive=false){
 const r=await fetch('/command',{method:'POST',headers:{'Content-Type':'application/json','X-ELC-Web':'1'},body:JSON.stringify({action,tab,...fields}),cache:'no-store',keepalive});
 if(r.status===401){location.replace('/');throw Error('Logg inn på nytt')}
 const j=await r.json();if(!j.success)throw Error(j.error||'Kommando avvist');return j
}
function paint(c,b){c.item=b;c.button.classList.toggle('running',b.type==='sequence'&&!!b.run_id);c.sub.textContent=b.type==='flash'?'Hold inne':b.type==='trigger'?'Aktiver':b.run_id?'Stopp':b.running?'Start på nytt':'Start';c.button.disabled=!online}
function flashPaint(c,kind,text){c.button.classList.remove('pressed','pending','blocked');if(kind)c.button.classList.add(kind);c.sub.textContent=text}
function release(name,quiet=false){
 const h=holds.get(name);if(!h)return;
 holds.delete(name);clearInterval(h.timer);h.released=true;flashPaint(h.card,'','Hold inne');
 // Stop is also sent directly on page exit. The server rejects older renewals
 // using the press number, so a delayed on cannot defeat this release.
 request('flash_off',{name,press:h.press},true).catch(e=>{if(!quiet)showError(e)});
}
function releaseAll(){for(const name of [...holds.keys()])release(name,true)}
function press(c,event){
 if(!online||holds.has(c.item.name)||event.button!==0)return;
 event.preventDefault();try{c.button.setPointerCapture(event.pointerId)}catch{}
 const name=c.item.name,h={card:c,press:++pressCounter,released:false,busy:false,timer:null,pointer:event.pointerId};
 holds.set(name,h);flashPaint(c,'pending','Vent …');msg.textContent='';
 const renew=async()=>{
  if(h.released||h.busy)return;h.busy=true;
  try{const j=await request('flash_on',{name,press:h.press});if(!h.released)flashPaint(c,j.output_active?'pressed':'blocked',j.output_active?'Aktiv':'Takeover')}
  catch(e){if(!h.released){showError(e);release(name,true)}}finally{h.busy=false}
 };
 renew();h.timer=setInterval(renew,1000)
}
async function sequence(c){
 if(!online||c.busy)return;c.busy=true;c.button.classList.add('pending');msg.textContent='';
 try{const b=c.item;
  if(b.run_id)await request('stop_sequence',{name:b.name,run_id:b.run_id});
  else {const j=await request('start_sequence',{name:b.name});paint(c,{...b,run_id:j.run_id,running:true})}
  await update();
 }catch(e){showError(e)}finally{c.busy=false;c.button.classList.remove('pending')}
}
async function trigger(c){
 if(!online||c.busy)return;c.busy=true;c.button.classList.add('pending');msg.textContent='';
 try{await request('trigger_preset',{name:c.item.name});c.button.classList.add('pressed');c.sub.textContent='Aktivert';
  setTimeout(()=>{c.button.classList.remove('pressed');if(cards.get(c.item.name)===c)paint(c,c.item)},650);
 }catch(e){showError(e)}finally{c.busy=false;c.button.classList.remove('pending')}
}
function makeCard(b,grid){
 const button=document.createElement('button');button.className='control '+b.type;
 if(/^#[0-9a-f]{6}$/i.test(b.color||'')){
  button.style.setProperty('--color',b.color);const rgb=[1,3,5].map(i=>parseInt(b.color.slice(i,i+2),16));
  button.style.color=rgb[0]*.299+rgb[1]*.587+rgb[2]*.114>160?'var(--contrast-dark)':'var(--contrast-light)';
 }
 const text=document.createElement('strong');text.textContent=b.label;const sub=document.createElement('span');button.append(text,sub);grid.append(button);
 const c={button,sub,item:b,busy:false};cards.set(b.name,c);paint(c,b);
 if(b.type==='sequence')button.addEventListener('click',()=>sequence(c));
 else if(b.type==='trigger')button.addEventListener('click',()=>trigger(c));
 else if(b.type==='flash'){
  button.addEventListener('pointerdown',e=>press(c,e));for(const event of ['pointerup','pointercancel','lostpointercapture'])button.addEventListener(event,()=>release(b.name));
  button.addEventListener('contextmenu',e=>e.preventDefault());
  button.addEventListener('keydown',e=>{if((e.code==='Space'||e.code==='Enter')&&!e.repeat){e.preventDefault();press(c,{button:0,preventDefault(){},pointerId:0})}});
  button.addEventListener('keyup',e=>{if(e.code==='Space'||e.code==='Enter'){e.preventDefault();release(b.name)}});
 }
}
function render(items){
 const sig=JSON.stringify(items.map(b=>[b.name,b.label,b.type,b.color]));
 if(sig!==signature){
  releaseAll();signature=sig;cards.clear();root.replaceChildren();
  for(const [type,label] of [['sequence','Sekvenser'],['trigger','Presets'],['flash','Flash']]){
   const buttons=items.filter(b=>b.type===type);if(!buttons.length)continue;
   const heading=document.createElement('h2');heading.textContent=label;const grid=document.createElement('div');grid.className='grid';root.append(heading,grid);
   for(const b of buttons)makeCard(b,grid)
  }
  if(!items.length){const p=document.createElement('p');p.textContent='Ingen knapper er godkjent for webstyring.';root.append(p)}
 }else for(const b of items){const c=cards.get(b.name);if(c&&!holds.has(b.name))paint(c,b)}
}
async function update(){
 if(polling)return;polling=true;
 try{const j=await request('get_buttons');status(j.takeover?'Takeover aktiv':'● Tilkoblet',true);render(j.buttons)}
 catch(e){status('Frakoblet',false);releaseAll();showError(e)}finally{polling=false}
}
addEventListener('pagehide',releaseAll);addEventListener('blur',releaseAll);
document.addEventListener('visibilitychange',()=>{if(document.hidden)releaseAll();else update()});
update();setInterval(()=>{if(!document.hidden)update()},2500);
</script></body></html>"""


class BoundedHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = not hasattr(socket, "SO_EXCLUSIVEADDRUSE")

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def __init__(self, address, handler, owner):
        self.owner = owner
        self.slots = threading.BoundedSemaphore(24)
        super().__init__(address, handler)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class WebControlServer:
    """HTTP sessions and a bounded command queue. No Tk or DMX access."""
    def __init__(self, config):
        self.config = validate_web_config(config)
        self.commands = queue.Queue(maxsize=64)
        self.lock = threading.Lock()
        self.sessions = {}
        self.failures = []
        self.stopped = threading.Event()
        self.httpd = None
        self.thread = None

    def start(self):
        self.httpd = BoundedHTTPServer((self.config["host"], self.config["port"]), Handler, self)
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval":.15}, daemon=True, name="ELC-Web")
        self.thread.start()

    def session_counts(self):
        """Read-only snapshot: valid logins and recently active browser sessions."""
        now=time.monotonic()
        with self.lock:
            if self.stopped.is_set(): return 0,0
            valid=active=0
            for deadline in self.sessions.values():
                if deadline<=now: continue
                valid+=1
                # Login and authenticated requests already renew the expiry.
                # No new heartbeat, socket, cookie or per-tab state is needed.
                if deadline-SESSION_IDLE>now-WEB_ACTIVE_WINDOW:
                    active+=1
            return valid,active

    def session_count(self):
        return self.session_counts()[0]

    def active_session_count(self):
        return self.session_counts()[1]

    def stop(self):
        self.stopped.set()
        with self.lock:
            self.sessions.clear()
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd.server_close()
        while True:
            try:
                _, _, f = self.commands.get_nowait()
            except queue.Empty:
                break
            f.cancel()

    def _prune(self, now):
        for key, deadline in list(self.sessions.items()):
            if deadline<=now:
                self.sessions.pop(key,None)

    def login(self, code):
        now=time.monotonic()
        with self.lock:
            self._prune(now)
            self.failures=[t for t in self.failures if now-t<60]
            if len(self.failures)>=20:
                return None,"For mange forsøk. Vent ett minutt."
            if not isinstance(code,str) or not code.isascii() or not hmac.compare_digest(code,self.config["code"]):
                self.failures.append(now)
                return None,"Feil webkode"
            if self.stopped.is_set():
                return None,"Webserveren er stoppet"
            if len(self.sessions)>=MAX_SESSIONS:
                return None,"For mange aktive webøkter. Vent eller start webserveren på nytt."
            key=secrets.token_hex(32)
            self.sessions[key]=now+SESSION_IDLE
            return key,None

    def authenticated(self,key,touch=False):
        now=time.monotonic()
        with self.lock:
            deadline=self.sessions.get(key,0)
            if self.stopped.is_set() or deadline<=now:
                return False
            if touch:self.sessions[key]=now+SESSION_IDLE
            return True

    def connected(self,session):
        return self.authenticated(session.partition(":")[0])

    def command(self,session,request):
        if not self.connected(session):
            return dict(success=False,error="Logg inn på nytt")
        future=concurrent.futures.Future()
        try:
            self.commands.put_nowait((session,request,future))
        except queue.Full:
            return dict(success=False,error="Webkøen er full")
        try:
            return future.result(timeout=5)
        except concurrent.futures.TimeoutError:
            if future.cancel():return dict(success=False,error="Kommandoen rakk ikke å bli utført")
            return dict(success=False,error="Tidsavbrudd – hent status før nytt forsøk")
        except Exception:
            return dict(success=False,error="Webserveren er stoppet")


class Handler(BaseHTTPRequestHandler):
    server_version="ELCWeb"
    sys_version=""

    def setup(self):
        super().setup()
        self.connection.settimeout(7)

    def log_message(self,*args):
        # Never log login codes, cookies or commands.
        pass

    def _send(self,status,data,content_type="application/json; charset=utf-8",cookie=None):
        if not isinstance(data,bytes):data=json.dumps(data,ensure_ascii=False,allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type",content_type)
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy","default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if cookie:self.send_header("Set-Cookie",f"{COOKIE}={cookie}; Path=/; HttpOnly; SameSite=Strict")
        self.end_headers()
        try:self.wfile.write(data)
        except OSError:pass

    def _cookie(self):
        try:
            cookies=SimpleCookie();cookies.load(self.headers.get("Cookie",""))
            return cookies[COOKIE].value if COOKIE in cookies else ""
        except Exception:return ""

    def do_GET(self):
        if self.path=="/manifest.webmanifest":
            return self._send(200,WEB_MANIFEST,"application/manifest+json; charset=utf-8")
        if self.path in ("/icon-192.png","/icon-512.png"):
            try: data=web_icon(192 if self.path=="/icon-192.png" else 512)
            except (ImportError,OSError,ValueError,TypeError):
                return self._send(404,dict(success=False,error="Ikon ikke tilgjengelig"))
            return self._send(200,data,"image/png")
        if self.path!="/":
            return self._send(404,dict(success=False,error="Ikke funnet"))
        owner=self.server.owner
        page=APP_HTML if owner.authenticated(self._cookie(),touch=True) else LOGIN_HTML
        self._send(200,page.encode("utf-8"),"text/html; charset=utf-8")

    def do_POST(self):
        if self.path not in ("/login","/command"):
            return self._send(404,dict(success=False,error="Ikke funnet"))
        if self.headers.get("X-ELC-Web")!="1" or self.headers.get("Content-Type","").split(";")[0].strip().lower()!="application/json":
            return self._send(403,dict(success=False,error="Ugyldig forespørsel"))
        origin=self.headers.get("Origin")
        if origin and origin!="http://"+self.headers.get("Host",""):
            return self._send(403,dict(success=False,error="Ugyldig opprinnelse"))
        try:
            n=int(self.headers.get("Content-Length","0"))
            if not 0<n<=MAX_BODY:raise ValueError()
            obj=json.loads(self.rfile.read(n).decode("utf-8"))
            if not isinstance(obj,dict):raise ValueError()
        except (OSError,ValueError,RecursionError):
            return self._send(400,dict(success=False,error="Ugyldig JSON"))
        owner=self.server.owner
        if self.path=="/login":
            key,error=owner.login(obj.get("code"))
            if key:return self._send(200,dict(success=True),cookie=key)
            return self._send(401,dict(success=False,error=error))
        key=self._cookie()
        if not owner.authenticated(key,touch=True):
            return self._send(401,dict(success=False,error="Logg inn på nytt"))
        tab=obj.pop("tab",None)
        if not isinstance(tab,str) or not re.fullmatch(r"[a-f0-9]{32}",tab):
            return self._send(400,dict(success=False,error="Ugyldig nettleserøkt"))
        if obj.get("action") not in ("get_buttons","start_sequence","stop_sequence","trigger_preset","activate_preset","flash_on","flash_off"):
            return self._send(403,dict(success=False,error="Kommando ikke tilgjengelig på web"))
        self._send(200,owner.command(key+":"+tab,obj))
