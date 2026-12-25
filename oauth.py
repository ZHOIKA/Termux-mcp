"""Single-owner OAuth authorization-code + PKCE for the fixed HTTPS MCP endpoint."""
import argparse
import base64
import hashlib
import html
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from urllib.parse import parse_qs, urlencode, urlsplit

ISSUER = "https://mcp.tavunox.shop"
RESOURCE = ISSUER + "/mcp"
CLIENT = "termux-chatgpt"
SCOPE = "termux.access"
METADATA = ISSUER + "/.well-known/oauth-protected-resource"
DB = Path.home() / ".config/termux-mcp/oauth.sqlite3"
REDIRECT = re.compile(r"https://chatgpt\.com/(?:connector/oauth/[A-Za-z0-9_-]{1,128}|connector_platform_oauth_redirect)")
PKCE = re.compile(r"[A-Za-z0-9._~-]{43,128}")

def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

@contextmanager
def database():
    DB.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(DB, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    os.fchmod(fd, 0o600)
    os.close(fd)
    conn = sqlite3.connect(DB, timeout=10)
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS credentials (hash TEXT PRIMARY KEY, kind TEXT NOT NULL, expiry INTEGER NOT NULL, data TEXT NOT NULL)")
        conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM credentials WHERE expiry <= ?", (int(time.time()),))
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()

def setting(conn, key):
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else None

def issue(conn, kind, ttl, data):
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO credentials VALUES (?,?,?,?)",
                 (digest(token), kind, int(time.time()) + ttl, json.dumps(data)))
    return token

def lookup(conn, token, kind, consume=False):
    if not token or len(token) > 256:
        return None
    key = digest(token)
    row = conn.execute("SELECT data FROM credentials WHERE hash=? AND kind=?", (key, kind)).fetchone()
    if not row:
        return None
    if consume:
        conn.execute("DELETE FROM credentials WHERE hash=?", (key,))
    return json.loads(row[0])

def pair(redirect):
    if not REDIRECT.fullmatch(redirect):
        raise ValueError("Use a URL de callback exata exibida pelo ChatGPT.")
    with database() as conn:
        previous = setting(conn, "redirect")
        if previous and previous != redirect:
            raise ValueError("Callback diferente: execute oauth.py revoke antes de cadastrar outro.")
        conn.execute("INSERT OR REPLACE INTO settings VALUES ('redirect',?)", (redirect,))
        conn.execute("DELETE FROM credentials WHERE kind = 'pair'")
        return issue(conn, "pair", 600, {})

def revoke():
    with database() as conn:
        conn.execute("DELETE FROM credentials")
        conn.execute("DELETE FROM settings")

def valid_access(token):
    if not token or len(token) > 256 or not DB.exists():
        return False
    with database() as conn:
        data = lookup(conn, token, "access")
        return bool(data and data.get("resource") == RESOURCE and data.get("scope") == SCOPE)

def fields(raw):
    parsed = parse_qs(raw, keep_blank_values=True, strict_parsing=False, max_num_fields=32)
    if any(len(v) != 1 for v in parsed.values()):
        raise ValueError("duplicate field")
    return {k: v[0] for k, v in parsed.items()}

def authorization_metadata():
    return {"issuer": ISSUER, "authorization_endpoint": ISSUER + "/oauth/authorize",
            "token_endpoint": ISSUER + "/oauth/token", "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"], "scopes_supported": [SCOPE]}

def resource_metadata():
    return {"resource": RESOURCE, "authorization_servers": [ISSUER],
            "scopes_supported": [SCOPE], "bearer_methods_supported": ["header"]}

def json_reply(handler, code, value):
    handler.reply(code, json.dumps(value).encode())

def form(handler):
    if handler.headers.get_content_type() != "application/x-www-form-urlencoded":
        raise ValueError("content type")
    n = int(handler.headers.get("Content-Length", "0"))
    if not 0 < n <= 16384:
        raise ValueError("body length")
    return fields(handler.rfile.read(n).decode("utf-8"))

def authorize(handler, query):
    with database() as conn:
        if (query.get("client_id") != CLIENT or not setting(conn, "redirect")
                or query.get("redirect_uri") != setting(conn, "redirect")
                or query.get("response_type") != "code"
                or query.get("code_challenge_method") != "S256"
                or not re.fullmatch(r"[A-Za-z0-9_-]{43}", query.get("code_challenge", ""))
                or query.get("resource", RESOURCE) != RESOURCE
                or query.get("scope", SCOPE) not in ("", SCOPE)
                or not query.get("state") or len(query["state"]) > 2048):
            return json_reply(handler, 400, {"error": "invalid_request"})
        request_id = issue(conn, "request", 600, {"redirect": query["redirect_uri"],
            "challenge": query["code_challenge"], "state": query["state"], "resource": RESOURCE, "scope": SCOPE})
        pairing = issue(conn, "pair", 600, {"request": digest(request_id)})
    attempt = digest(request_id)[:10].upper()
    print("\nChatGPT: tentativa " + attempt + " | chave de uso único (10 minutos): " + pairing, flush=True)
    body = ("""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="color-scheme" content="dark">
<title>Conectar Termux MCP</title><style>
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;padding:24px;background:#090d13;color:#edf5f1;font-family:system-ui,-apple-system,sans-serif}
main{width:min(100%,440px);padding:32px;border:1px solid #283a34;border-radius:22px;background:#111a19;box-shadow:0 24px 70px #0008}
.badge{display:inline-block;padding:7px 11px;border:1px solid #315647;border-radius:999px;color:#91e7bc;background:#162d24;font-size:.72rem;font-weight:700;letter-spacing:.08em}
h1{margin:22px 0 10px;font-size:clamp(1.65rem,7vw,2.1rem);line-height:1.12;letter-spacing:-.04em}p{color:#b2c1b9;line-height:1.6;font-size:.95rem}
label{display:block;margin:24px 0 8px;font-size:.88rem;font-weight:700}input{width:100%;padding:15px;border:1px solid #40554b;border-radius:12px;background:#0b1311;color:#fff;font-size:16px;outline:none}
input:focus{border-color:#75e4a8;box-shadow:0 0 0 3px #75e4a830}button{width:100%;margin-top:16px;padding:15px;border:0;border-radius:12px;background:#8df2b7;color:#082015;font-size:1rem;font-weight:750;cursor:pointer}button:hover{background:#adffce}button:focus-visible{outline:3px solid #fff;outline-offset:3px}
.note{margin:22px 0 0;padding-top:18px;border-top:1px solid #293c32;font-size:.8rem;color:#92a79a}
</style></head><body><main><span class="badge">TERMUX MCP</span><h1>Conectar ao ChatGPT</h1>
<p>Use a chave da tentativa <strong>""" + attempt + """</strong> mostrada no terminal do Termux. Cada tela tem sua própria chave.</p>
<form method="post" action="/oauth/approve"><input type="hidden" name='request' value='""" + html.escape(request_id, quote=True) + """'>
<label for="pair">Chave de pareamento</label><input id="pair" type="password" name="pair" placeholder="Cole sua chave aqui" required autocomplete="off" autocapitalize="none" spellcheck="false">
<button type="button" id="check">Verificar chave</button>
<p id="status" role="status" aria-live="polite"></p>
<button type="submit">Autorizar conexão</button></form>
<p class="note">Autorize apenas conexões iniciadas por você. Esta conexão pode acessar arquivos, inclusive com root quando autorizado. Não use o token Cloudflare ou Bearer aqui.</p>
</main><script>
const form = document.querySelector('form');
const check = document.querySelector('#check');
const status = document.querySelector('#status');
check.addEventListener('click', async () => {
  const pair = document.querySelector('#pair');
  if (!pair.value.trim()) { status.textContent = 'Digite a chave que apareceu no Termux.'; return; }
  check.disabled = true;
  status.textContent = 'Verificando...';
  try {
    const response = await fetch('/oauth/check', {method:'POST', credentials:'omit',
      headers:{'Content-Type':'application/x-www-form-urlencoded'},
      body:new URLSearchParams(new FormData(form))});
    const result = await response.json();
    status.textContent = result.valid
      ? 'Chave válida! Toque em Autorizar conexão para continuar no ChatGPT.'
      : result.reason === 'request'
        ? 'Esta página expirou ou já foi usada. Inicie uma nova conexão no ChatGPT.'
        : 'Chave inválida, expirada ou de outra tentativa. Confira a chave no Termux.';
  } catch (_) { status.textContent = 'Não foi possível verificar. Confira se o servidor e o túnel estão ligados.'; }
  finally { check.disabled = false; }
});
</script></body></html>""")
    handler.reply(200, body.encode(), "text/html; charset=utf-8")

def check_pair(handler, params):
    with database() as conn:
        request_id = params.get("request", "")
        data = lookup(conn, request_id, "request")
        pairing = lookup(conn, params.get("pair", "").strip(), "pair")
        valid = bool(data and pairing is not None and
                     (not pairing.get("request") or pairing["request"] == digest(request_id)) and
                     data["redirect"] == setting(conn, "redirect"))
        reason = None if valid else ("request" if not data else "pair")
    return json_reply(handler, 200, {"valid": valid, "reason": reason})

def approve(handler, params):
    with database() as conn:
        request_id = params.get("request", "")
        data = lookup(conn, request_id, "request")
        pairing = lookup(conn, params.get("pair", "").strip(), "pair")
        if not data or pairing is None or (pairing.get("request") and pairing["request"] != digest(request_id)):
            reason = ("solicitação ausente, expirada ou já usada" if not data else
                      "chave ausente, expirada ou substituída" if pairing is None else
                      "chave pertence a outra tentativa")
            print("ChatGPT: autorização recusada — " + reason + ".", flush=True)
            return json_reply(handler, 400, {"error": "invalid_or_expired_pairing"})
        if data["redirect"] != setting(conn, "redirect"):
            return json_reply(handler, 400, {"error": "invalid_request"})
        lookup(conn, params["pair"].strip(), "pair", True)
        lookup(conn, request_id, "request", True)
        code = issue(conn, "code", 120, data)
    location = data["redirect"] + "?" + urlencode({"code": code, "state": data["state"]})
    handler.send_response(303)
    handler.send_header("Location", location)
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Referrer-Policy", "no-referrer")
    handler.send_header("Content-Length", "0")
    handler.end_headers()

def exchange(handler, params):
    if params.get("client_id") != CLIENT:
        return json_reply(handler, 400, {"error": "invalid_client"})
    if params.get("resource", RESOURCE) != RESOURCE:
        return json_reply(handler, 400, {"error": "invalid_target"})
    with database() as conn:
        grant = params.get("grant_type")
        if grant == "authorization_code":
            token = params.get("code", "")
            data = lookup(conn, token, "code")
            verifier = params.get("code_verifier", "")
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
            if (not data or not PKCE.fullmatch(verifier) or not secrets.compare_digest(data["challenge"], challenge)
                    or params.get("redirect_uri") != data["redirect"]
                    or data["redirect"] != setting(conn, "redirect")):
                return json_reply(handler, 400, {"error": "invalid_grant"})
            lookup(conn, token, "code", True)
        elif grant == "refresh_token":
            token = params.get("refresh_token", "")
            data = lookup(conn, token, "refresh")
            if not data or params.get("scope", SCOPE) not in ("", SCOPE):
                return json_reply(handler, 400, {"error": "invalid_grant"})
            lookup(conn, token, "refresh", True)
        else:
            return json_reply(handler, 400, {"error": "unsupported_grant_type"})
        data = {"resource": RESOURCE, "scope": SCOPE}
        access = issue(conn, "access", 3600, data)
        refresh = issue(conn, "refresh", 90 * 86400, data)
    return json_reply(handler, 200, {"access_token": access, "token_type": "Bearer",
        "expires_in": 3600, "refresh_token": refresh, "scope": SCOPE})

def route(handler):
    if handler.headers.get("Host", "").lower() not in ("mcp.tavunox.shop", "mcp.tavunox.shop:443"):
        return False
    url = urlsplit(handler.path)
    path = url.path
    if path not in ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp",
                    "/.well-known/oauth-authorization-server", "/oauth/authorize", "/oauth/approve", "/oauth/check", "/oauth/token"):
        return False
    # Close on early errors so unread HTTP bodies cannot corrupt the next request.
    handler.close_connection = True
    try:
        if handler.command == "GET" and path.startswith("/.well-known/oauth-protected-resource"):
            json_reply(handler, 200, resource_metadata())
        elif handler.command == "GET" and path == "/.well-known/oauth-authorization-server":
            json_reply(handler, 200, authorization_metadata())
        elif handler.command == "GET" and path == "/oauth/authorize":
            authorize(handler, fields(url.query))
        elif handler.command == "POST" and path in ("/oauth/approve", "/oauth/check"):
            # The approval form is served with a restrictive CSP and uses two
            # independent single-use secrets (request and local pairing key).
            # Referrer-Policy: no-referrer can cause browsers to send Origin: null.
            # Reject explicit foreign origins; do not rely on ambient cookies.
            if handler.headers.get("Origin") not in (None, "null", ISSUER) or handler.headers.get("Sec-Fetch-Site") == "cross-site":
                json_reply(handler, 403, {"error": "invalid_origin"})
            else:
                params = form(handler)
                if path == "/oauth/check":
                    check_pair(handler, params)
                else:
                    approve(handler, params)
        elif handler.command == "POST" and path == "/oauth/token":
            exchange(handler, form(handler))
        else:
            json_reply(handler, 405, {"error": "method_not_allowed"})
    except (ValueError, UnicodeError):
        json_reply(handler, 400, {"error": "invalid_request"})
    return True

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("pair")
    p.add_argument("--redirect", required=True)
    sub.add_parser("revoke")
    args = parser.parse_args()
    if args.command == "pair":
        print("Chave de pareamento (10 minutos, uso único):", pair(args.redirect))
    else:
        revoke()
        print("Autorizações OAuth revogadas.")


