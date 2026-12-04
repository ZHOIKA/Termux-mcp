#!/usr/bin/env python3
"""Start the local Termux MCP server and either a temporary or stable Cloudflare tunnel."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import stat
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

def request(url, token=None):
    # curl uses Termux's CA bundle; never follow redirects or expose tokens in argv.
    body = json.dumps({"jsonrpc":"2.0","id":1,"method":"initialize","params":{
        "protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"self-test","version":"1"}}})
    config = 'header = "Content-Type: application/json"\nheader = "Accept: application/json, text/event-stream"\n'
    if token:
        config += 'header = "Authorization: Bearer ' + token + '"\n'
    proc = subprocess.run(["curl","--disable","--silent","--show-error","--connect-timeout","5",
        "--max-time","10","--config","-","--request","POST","--data-binary",body,
        "--write-out","\\n%{http_code}",url],input=config,text=True,capture_output=True,timeout=15)
    if proc.returncode:
        raise RuntimeError("curl: " + proc.stderr.strip()[:300])
    payload, sep, status = proc.stdout.rpartition("\n")
    if not sep or not status.isdigit():
        raise RuntimeError("Resposta HTTP inválida")
    try:
        data = json.loads(payload)
    except ValueError:
        data = None
    return int(status),data

def verify(url,token):
    status, _ = request(url)
    if status != 401:
        raise RuntimeError(f"Teste sem chave: HTTP {status}; esperado 401")
    status, data = request(url,token)
    if status != 200 or not isinstance(data,dict) or "serverInfo" not in data.get("result",{}):
        raise RuntimeError(f"Teste MCP autenticado: HTTP {status}; esperado 200 e initialize válido")

def load_or_create_token(path):
    path = path.expanduser()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        token = path.read_text(encoding="ascii").strip()
    except FileNotFoundError:
        token = secrets.token_hex(32)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            token = path.read_text(encoding="ascii").strip()
        else:
            with os.fdopen(fd, "w", encoding="ascii") as stream:
                stream.write(token + "\n")
    if not re.fullmatch(r"[0-9a-f]{64}", token):
        raise RuntimeError(f"Token inválido em {path}; remova o arquivo para gerar outro.")
    try:
        os.chmod(path, 0o600)
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    return token

def load_sync_key(path):
    path = path.expanduser()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except FileNotFoundError:
        raise RuntimeError(f"Chave de pareamento ausente em {path}. Gere-a no Site e salve no arquivo.")
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 128:
            raise RuntimeError("Arquivo da chave de pareamento inválido.")
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "r", encoding="ascii") as stream:
            fd = -1
            value = stream.read(129).strip()
    finally:
        if fd >= 0:
            os.close(fd)
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", value):
        raise RuntimeError("Formato da chave de pareamento inválido.")
    try:
        os.chmod(path, 0o600)
    except OSError:
        raise RuntimeError("Não foi possível restringir as permissões da chave local.")
    return value

def sync_site_endpoint(url, sync_key):
    site_url = "https://termux-connect.generoushome64.chatgpt.site/api/sync/endpoint"
    payload = json.dumps({"endpoint": url, "syncKey": sync_key}, separators=(",", ":")).encode("utf-8")
    request_obj = urllib.request.Request(site_url, data=payload, headers={"Content-Type": "application/json", "Accept": "application/json"}, method="POST")
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(request_obj, timeout=20) as response:
            if response.status != 200:
                raise RuntimeError(f"Site recusou a sincronização: HTTP {response.status}.")
            raw = response.read(4097)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Site recusou a sincronização: HTTP {exc.code}.") from None
    except (OSError, urllib.error.URLError, TimeoutError):
        raise RuntimeError("Não foi possível sincronizar o endpoint com o Site privado.") from None
    if len(raw) > 4096:
        raise RuntimeError("Resposta do Site excedeu o limite permitido.")
    try:
        result = json.loads(raw)
    except (UnicodeDecodeError, ValueError):
        raise RuntimeError("Resposta de sincronização inválida.") from None
    if not isinstance(result, dict) or result.get("synced") is not True or result.get("endpoint") != url:
        raise RuntimeError("O Site não confirmou a sincronização do endpoint.")
    return True

def verify_public(url, token, tunnel, log_path, timeout=120):
    last_error = ""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if tunnel.poll() is not None:
            logs = log_path.read_text(errors="replace")[-1000:] if log_path.exists() else ""
            raise RuntimeError("Cloudflare encerrou durante a validação. " + logs)
        try:
            verify(url, token)
            return
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            last_error = str(exc)
            time.sleep(3)
    logs = log_path.read_text(errors="replace")[-1000:] if log_path.exists() else ""
    raise RuntimeError("Teste externo falhou: " + last_error + "\n" + logs)

def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--tunnel",action="store_true",help="Cloudflare Quick Tunnel (endereço muda ao reiniciar)")
    mode.add_argument("--named-tunnel",action="store_true",help="túnel Cloudflare nomeado com endereço fixo")
    mode.add_argument("--auto",action="store_true",help="Quick Tunnel automático, sincronizado ao Site privado Termux Connect")
    parser.add_argument("--hostname",help="hostname público do túnel nomeado, por exemplo mcp.tavunox.shop")
    parser.add_argument("--cloudflare-token-file",default="~/.config/termux-mcp/cloudflare-token",
                        help="arquivo local com o token do túnel nomeado")
    parser.add_argument("--token-file",default="~/.config/termux-mcp/bearer.token",
                        help="arquivo local do Bearer Token estável do servidor")
    parser.add_argument("--port",type=int,default=8765)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Porta inválida.")
    if args.auto and args.port != 8765:
        parser.error("--auto usa a porta fixa 8765.")
    if args.named_tunnel:
        if not args.hostname or not re.fullmatch(r"(?:[A-Za-z0-9-]+\.)+[A-Za-z0-9-]+",args.hostname):
            parser.error("--named-tunnel exige --hostname com um domínio válido.")
    elif args.hostname:
        parser.error("--hostname só pode ser usado com --named-tunnel.")
    needs_tunnel = args.tunnel or args.named_tunnel or args.auto
    if not shutil.which("adb") or not shutil.which("curl") or (needs_tunnel and not shutil.which("cloudflared")):
        raise SystemExit("Instale: pkg install android-tools cloudflared python curl")
    token = load_or_create_token(Path(args.token_file))
    if args.named_tunnel:
        cf_token_path = Path(args.cloudflare_token_file).expanduser()
        if not cf_token_path.is_file() or not cf_token_path.read_text(errors="replace").strip():
            raise SystemExit(f"Token do Cloudflare não encontrado em {cf_token_path}. Configure-o uma vez conforme o README.")
    env = dict(os.environ,TERMUX_MCP_TOKEN=token,TERMUX_MCP_PORT=str(args.port),
               TERMUX_MCP_ALLOWED_HOSTS=args.hostname or "")
    local = f"http://127.0.0.1:{args.port}"
    processes = []
    try:
        server = subprocess.Popen([sys.executable,str(Path(__file__).with_name("server.py"))],env=env)
        processes.append(server)
        for _ in range(20):
            if server.poll() is not None:
                raise RuntimeError("Servidor não iniciou; verifique a porta.")
            try:
                verify(local+"/mcp",token)
                break
            except (OSError, RuntimeError, subprocess.TimeoutExpired):
                time.sleep(.25)
        else:
            raise RuntimeError("Servidor local indisponível.")
        if args.tunnel or args.auto:
            print("Servidor local verificado. Abrindo Cloudflare Quick Tunnel...",flush=True)
            with tempfile.TemporaryDirectory() as tmp:
                log_path = Path(tmp)/"cloudflared.log"
                with log_path.open("wb") as log:
                    tunnel = subprocess.Popen(["cloudflared","tunnel","--url",local,
                        "--http-host-header",f"127.0.0.1:{args.port}"],stdout=log,stderr=subprocess.STDOUT)
                processes.append(tunnel)
                url = None
                for _ in range(60):
                    if tunnel.poll() is not None:
                        raise RuntimeError("Cloudflare encerrou. " + log_path.read_text(errors="replace")[-1000:])
                    logs = log_path.read_text(errors="replace")
                    match = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com",logs)
                    if match and "Registered tunnel connection" in logs:
                        url = match.group()+"/mcp"
                        break
                    time.sleep(1)
                if not url:
                    raise RuntimeError("Túnel não ficou pronto. " + log_path.read_text(errors="replace")[-1000:])
                print("Túnel criado. Validando HTTPS e autenticação...",flush=True)
                verify_public(url,token,tunnel,log_path)
                if args.auto:
                    sync_key = load_sync_key(Path("~/.config/termux-mcp/site-sync.token"))
                    sync_site_endpoint(url, sync_key)
                    del sync_key
                    print("Endpoint sincronizado com o Site privado.",flush=True)
        elif args.named_tunnel:
            print(f"Servidor local verificado. Iniciando túnel fixo para {args.hostname}...",flush=True)
            url = f"https://{args.hostname}/mcp"
            with tempfile.TemporaryDirectory() as tmp:
                log_path = Path(tmp)/"cloudflared.log"
                with log_path.open("wb") as log:
                    tunnel = subprocess.Popen(["cloudflared","tunnel","run","--token-file",
                        str(cf_token_path)],stdout=log,stderr=subprocess.STDOUT)
                processes.append(tunnel)
                print("Validando endereço HTTPS e autenticação...",flush=True)
                verify_public(url,token,tunnel,log_path)
        else:
            url = local+"/mcp"
        print(f"\nMCP verificado.\nEndpoint: {url}\nBearer Token salvo em: {Path(args.token_file).expanduser()}\nCtrl+C encerra.",flush=True)
        while all(p.poll() is None for p in processes):
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"Erro: {exc}",file=sys.stderr)
        raise SystemExit(1)
    finally:
        for p in reversed(processes):
            if p.poll() is None:
                p.terminate()
        for p in processes:
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
if __name__ == "__main__":
    main()
