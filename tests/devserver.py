"""Окно в браузере для проверки интерфейса: те же методы Api через HTTP."""
import sys, os, json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'); sys.path.insert(0, ROOT)
os.environ.setdefault('MIXER_TRANSFER_PRESETS', sys.argv[2])
import app
api = app.Api(); api._extra = sys.argv[3:]
app.open_in_fl = lambda p: print('OPEN', p)
SHIM = """<script>window.pywebview={api:new Proxy({},{get:(_,f)=>(...a)=>fetch('/api/'+f,{method:'POST',body:JSON.stringify(a)}).then(r=>r.json())})}</script>"""
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def out(self, b, t):
        self.send_response(200); self.send_header('Content-Type', t); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        h = open(os.path.join(ROOT, 'ui', 'index.html'), encoding='utf-8').read().replace('<body>', '<body>' + SHIM)
        self.out(h.encode(), 'text/html; charset=utf-8')
    def do_POST(self):
        a = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.out(json.dumps(getattr(api, self.path[5:])(*a)).encode(), 'application/json')
ThreadingHTTPServer(('127.0.0.1', int(sys.argv[1])), H).serve_forever()
