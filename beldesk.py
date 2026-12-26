#!/usr/bin/env python3
"""BelDesk. Run as the desktop user. No installation or background service."""
import ctypes as C
import hashlib, ipaddress, json, os, secrets, shutil, socket, ssl
import subprocess, sys, tempfile, threading, time, webbrowser
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parent
LOCK = threading.RLock()
HOST = secrets.token_hex(24)
LOCAL = 'http://127.0.0.1:8765'
REMOTE = ''
device = None
failures = []
state = {}

# Physical key codes for the standard Xorg evdev layout. Browser sends no text commands.
keys = dict(zip('KeyQ KeyW KeyE KeyR KeyT KeyY KeyU KeyI KeyO KeyP'.split(), range(24,34)))
keys.update(zip(('Key'+s for s in 'ASDFGHJKL'), range(38,47)))
keys.update(zip(('Key'+s for s in 'ZXCVBNM'), range(52,59)))
keys.update(zip(('Digit'+s for s in '1234567890'), range(10,20)))
keys.update({'Escape':9,'Minus':20,'Equal':21,'Backspace':22,'Tab':23,'BracketLeft':34,
 'BracketRight':35,'Enter':36,'ControlLeft':37,'Semicolon':47,'Quote':48,'Backquote':49,
 'ShiftLeft':50,'Backslash':51,'Comma':59,'Period':60,'Slash':61,'ShiftRight':62,
 'AltLeft':64,'Space':65,'CapsLock':66,'ControlRight':105,'AltRight':108,'Home':110,
 'ArrowUp':111,'PageUp':112,'ArrowLeft':113,'ArrowRight':114,'End':115,'ArrowDown':116,
 'PageDown':117,'Insert':118,'Delete':119,'MetaLeft':133,'MetaRight':134})
keys.update({'F'+str(i):i+66 if i<=10 else i+84 for i in range(1,13)})

class Desktop:
    def __init__(self):
        self.x = C.CDLL('libX11.so.6')
        self.t = C.CDLL('libXtst.so.6')
        self.x.XInitThreads()
        self.x.XOpenDisplay.restype = C.c_void_p
        self.d = C.c_void_p(self.x.XOpenDisplay(None))
        if not self.d: raise OSError('X11 недоступен')
        self.size = (self.x.XDisplayWidth(self.d,0),self.x.XDisplayHeight(self.d,0))
        self.held = set()

    def press(self, kind, n, down):
        fn = self.t.XTestFakeKeyEvent if kind=='k' else self.t.XTestFakeButtonEvent
        fn(self.d,n,int(down),C.c_ulong(0))
        (self.held.add if down else self.held.discard)((kind,n))

    def clear(self):
        for kind,n in list(self.held): self.press(kind,n,False)
        self.x.XFlush(self.d)

    def send(self, events):
        for kind,a,b in events:
            if kind=='m' and 0<=a<=1 and 0<=b<=1:
                self.t.XTestFakeMotionEvent(self.d,0,round(a*(self.size[0]-1)),
                                            round(b*(self.size[1]-1)),C.c_ulong(0))
            elif kind=='k' and a in keys: self.press(kind,keys[a],bool(b))
            elif kind=='b' and a in (1,2,3): self.press(kind,int(a),bool(b))
            elif kind=='w':
                n = 4 if a<0 else 5
                self.press('b',n,True)
                self.press('b',n,False)
            elif kind=='reset': self.clear()
        self.x.XFlush(self.d)

def reset():
    if device: device.clear()
    state.clear()
    state.update(pin='%010d'%secrets.randbelow(10**10),sid='',offer=None,answer=None,
                 active=False,control=False,expires=0,host_until=0,peer='')

def api(local, action, auth, data, peer):
    now = time.monotonic()
    if local:
        if not secrets.compare_digest(auth, HOST): return 403,{}
        if action=='status':
            state['host_until']=now+15
            return 200,dict(pin=state['pin'],peer=state['peer'],sid=state['sid'],
                            offer=state['offer'],control=bool(device),url=REMOTE)
        if not state['sid'] or data.get('sid')!=state['sid']: return 409,{}
        if action=='answer' and not state['active']:
            state.update(answer=data['answer'],active=True,control=bool(device and data['control']),
                         offer=None,expires=now+15)
        elif action=='input' and state['active'] and state['control']:
            device.send(data['events'][:128])
        elif action=='stop': reset()
        else: return 403,{}
        return 200,{}
    if action=='join':
        failures[:]=[x for x in failures if now-x<60]
        if len(failures)>=8: return 429,{}
        if not secrets.compare_digest(auth,state['pin']):
            failures.append(now)
            return 403,{}
        if state['sid'] or now>state['host_until']: return 409,{}
        if data['offer']['type']!='offer': return 400,{}
        state.update(sid=secrets.token_hex(24),offer=data['offer'],peer=peer,
                     expires=now+60,pin='')
        return 200,dict(sid=state['sid'])
    if not state['sid'] or not secrets.compare_digest(auth,state['sid']): return 403,{}
    if action=='poll':
        if state['active']: state['expires']=now+12
        return 200,dict(answer=state['answer'],control=state['control'])
    if action=='leave':
        reset()
        return 200,{}
    return 404,{}

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def setup(self):
        super().setup()
        self.connection.settimeout(6)
    def reply(self,status,body,mime='application/json'):
        self.send_response(status)
        self.send_header('Content-Type',mime+'; charset=utf-8')
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)
    def valid(self):
        origin=LOCAL if self.server.local else REMOTE
        return self.headers.get('Host')==origin.split('//')[1] and (
            self.command=='GET' or self.headers.get('Origin')==origin)
    def do_GET(self):
        if not self.valid() or self.path!='/': return self.reply(404,b'{}')
        self.reply(200,(ROOT/'desk.html').read_bytes(),'text/html')
    def do_POST(self):
        if not self.valid(): return self.reply(403,b'{}')
        try:
            n=int(self.headers.get('Content-Length',0))
            if not 0<n<=131072: raise ValueError()
            data=json.loads(self.rfile.read(n))
            with LOCK:
                code,obj=api(self.server.local,self.path[1:],self.headers.get('X-Bel',''),
                             data,self.client_address[0])
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
            code,obj=400,{}
        self.reply(code,json.dumps(obj).encode())

class Server(ThreadingHTTPServer):
    tls=None
    def finish_request(self,request,address):
        if self.tls:
            request.settimeout(6)
            try:
                with self.tls.wrap_socket(request,server_side=True) as conn:
                    super().finish_request(conn,address)
            except OSError: pass
        else: super().finish_request(request,address)

def lan_addresses():
    values=subprocess.check_output(['hostname','-I'],text=True).split()
    return [s for s in values if any(ipaddress.ip_address(s) in ipaddress.ip_network(net)
            for net in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))]

def run():
    global REMOTE,device
    if sys.platform!='linux' or os.getuid()==0: sys.exit('Запусти на Linux без sudo.')
    if not shutil.which('openssl'): sys.exit('Для сертификата нужен openssl.')
    ips=lan_addresses()
    if not ips: sys.exit('Не найден адрес локальной сети.')
    ip=ips[0] if len(ips)==1 else input('Выбери и введи IP Wi-Fi из списка '+str(ips)+': ').strip()
    if ip not in ips: sys.exit('Нужен адрес из списка.')
    REMOTE='https://'+ip+':8766'
    if os.getenv('DISPLAY') and os.getenv('XDG_SESSION_TYPE')!='wayland' and not os.getenv('WAYLAND_DISPLAY'):
        try: device=Desktop()
        except OSError as err: print(err)
    reset()
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    with tempfile.TemporaryDirectory() as tmp:
        key,cert=Path(tmp)/'key.pem',Path(tmp)/'cert.pem'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
            '-subj','/CN=BelDesk','-addext','subjectAltName=IP:'+ip,
            '-keyout',key,'-out',cert],check=True,stderr=subprocess.DEVNULL)
        ctx.load_cert_chain(cert,key)
        print('SHA-256:',hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest())
    with Server(('127.0.0.1',8765),Handler) as host, Server((ip,8766),Handler) as lan:
        host.local=True
        lan.local=False
        lan.tls=ctx
        for srv in (host,lan):
            threading.Thread(target=srv.serve_forever,daemon=True).start()
        print('Windows:',REMOTE,'  Остановка: Ctrl+C')
        print('Linux:',LOCAL+'/#'+HOST,flush=True)
        webbrowser.open(LOCAL+'/#'+HOST)
        try:
            while True:
                time.sleep(1)
                with LOCK:
                    if state['sid'] and min(state['expires'],state['host_until'])<time.monotonic(): reset()
        finally:
            with LOCK: reset()
            host.shutdown()
            lan.shutdown()

if __name__=='__main__':
    try: run()
    except KeyboardInterrupt: pass
    except OSError as err: sys.exit(str(err))
