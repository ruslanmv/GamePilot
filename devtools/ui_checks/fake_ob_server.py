"""Stand-in OllaBridge Cloud for a browser test: /device/start, /device/poll,
/link (opening it = the user approving), /v1/models. Then GamePilot's app."""
import json, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, ".")  # run from the repository root
state = {"approved": False}
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _j(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); self.rfile.read(n)
        if self.path == "/device/start":
            return self._j(200, {"user_code": "GAME-2026", "device_code": "dc-secret", "verification_url": "http://127.0.0.1:9099/link", "expires_in": 600})
        if self.path == "/device/poll":
            if state["approved"]: return self._j(200, {"status": "approved", "device_id": "dev_gamepilot", "device_token": "tok-from-fake"})
            return self._j(200, {"status": "pending"})
        self._j(404, {})
    def do_GET(self):
        if self.path.startswith("/link"):
            state["approved"] = True; b = b"<h1>GamePilot approved</h1>"
            self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(b))); self.end_headers(); return self.wfile.write(b)
        if self.path == "/v1/models":
            ok = self.headers.get("Authorization") == "Bearer tok-from-fake"
            return self._j(200 if ok else 401, {"data": [
                {"id": "homepilot-vision", "display_name": "HomePilot Vision", "x_status": "healthy", "description": "Image understanding on verified vision models"},
                {"id": "free-fast", "display_name": "Free Fast", "x_status": "healthy", "description": "Lowest-latency free cloud route"},
                {"id": "free-best", "display_name": "Free Best", "x_status": "healthy", "description": "Best free cloud route"},
                {"id": "grok-best", "display_name": "Grok Best", "x_status": "healthy", "description": "xAI Grok route"}]})
        self._j(404, {})
threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", 9099), H).serve_forever, daemon=True).start()
from gamepilot.guide import ollabridge_pair
ollabridge_pair.OLLABRIDGE_URL = "http://127.0.0.1:9099"
import uvicorn
uvicorn.run("gamepilot.app.api.server:app", host="127.0.0.1", port=8765, log_level="warning")
