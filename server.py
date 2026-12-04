#!/usr/bin/env python3
"""Minimal stateless MCP HTTP server for local Android diagnostics."""
import hmac
import json
import os
import shutil
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = os.environ.get("TERMUX_MCP_TOKEN", "")
PORT = int(os.environ.get("TERMUX_MCP_PORT", "8765"))
ALLOWED_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
ALLOWED_HOSTS.update(host.strip().lower() for host in os.environ.get("TERMUX_MCP_ALLOWED_HOSTS", "").split(",") if host.strip())
PROTOCOLS = ("2025-03-26", "2025-06-18", "2025-11-25")
TOOLS = {
    "adb_devices": ("Lista dispositivos ADB conectados.", ["devices", "-l"]),
    "android_model": ("Consulta o modelo do Android.", ["shell", "getprop", "ro.product.model"]),
    "android_version": ("Consulta a versão do Android.", ["shell", "getprop", "ro.build.version.release"]),
    "android_battery": ("Consulta o estado da bateria.", ["shell", "dumpsys", "battery"]),
    "android_storage": ("Consulta o espaço disponível.", ["shell", "df", "-h", "/data"]),
}
def dispatch(request):
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
        return {"jsonrpc":"2.0","id":None,"error":{"code":-32600,"message":"Invalid request"}}
    method, params = request.get("method"), request.get("params", {})
    if "id" not in request:
        return None
    result = {"jsonrpc": "2.0", "id": request["id"]}
    def error(code, message):
        return dict(result, error={"code":code,"message":message})
    if not isinstance(params, dict):
        return error(-32602,"Invalid params")
    if method == "initialize":
        version = params.get("protocolVersion")
        result["result"] = {"protocolVersion":version if version in PROTOCOLS else PROTOCOLS[-1],
            "capabilities":{"tools":{}}, "serverInfo":{"name":"termux-mcp","version":"0.1.0"}}
    elif method == "ping":
        result["result"] = {}
    elif method == "tools/list":
        result["result"] = {"tools":[{"name":name,"description":info[0],
            "inputSchema":{"type":"object","properties":{},"additionalProperties":False},
            "annotations":{"readOnlyHint":True,"destructiveHint":False,"openWorldHint":False}}
            for name,info in TOOLS.items()]}
    elif method == "tools/call":
        name = params.get("name")
        if not isinstance(name,str) or name not in TOOLS or params.get("arguments",{}) != {}:
            return error(-32602,"Unknown tool or arguments")
        try:
            adb = shutil.which("adb")
            if not adb:
                raise RuntimeError("ADB não instalado.")
            proc = subprocess.run([adb,*TOOLS[name][1]], capture_output=True, text=True,
                                  errors="replace", timeout=12)
            output = (proc.stdout + proc.stderr)[:16000]
            failed = proc.returncode != 0
        except (OSError, subprocess.TimeoutExpired, RuntimeError) as exc:
            output, failed = str(exc), True
        result["result"] = {"content":[{"type":"text","text":output or "(sem saída)"}],"isError":failed}
    else:
        return error(-32601,"Method not found")
    return result

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def setup(self):
        super().setup()
        self.connection.settimeout(15)
    def reply(self, code, body=b"", content_type="application/json"):
        self.send_response(code)
        self.send_header("Content-Type",content_type)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        if code == 401:
            self.send_header("WWW-Authenticate",'Bearer realm="termux-mcp"')
        self.end_headers()
        if body:
            self.wfile.write(body)
    def allowed(self):
        if self.path != "/mcp":
            self.reply(404)
            return False
        if not hmac.compare_digest(self.headers.get("Authorization","").encode(), ("Bearer "+TOKEN).encode()):
            self.reply(401)
            self.close_connection = True
            return False
        host = self.headers.get("Host", "").lower()
        allowed = host in ALLOWED_HOSTS or any(host == f"{name}:443" for name in ALLOWED_HOSTS)
        if not allowed:
            self.reply(403)
            self.close_connection = True
            return False
        if self.headers.get("Origin"):
            self.reply(403)
            self.close_connection = True
            return False
        return True
    def do_GET(self):
        if self.allowed():
            self.reply(405)
    def do_DELETE(self):
        if self.allowed():
            self.reply(405)
    def do_POST(self):
        if not self.allowed():
            return
        try:
            n = int(self.headers.get("Content-Length","0"))
            if not 0 < n <= 65536:
                raise ValueError()
            request = json.loads(self.rfile.read(n))
        except (ValueError, UnicodeError):
            self.reply(400)
            self.close_connection = True
            return
        result = dispatch(request)
        self.reply(202 if result is None else 200, b"" if result is None else json.dumps(result).encode())
    def log_message(self, fmt, *args):
        pass

if __name__ == "__main__":
    if len(TOKEN) < 32:
        raise SystemExit("Token ausente ou muito curto.")
    ThreadingHTTPServer(("127.0.0.1",PORT),Handler).serve_forever()
