#!/usr/bin/env python3
"""Starts the local server; --tunnel explicitly enables HTTPS access."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time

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

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tunnel",action="store_true")
    parser.add_argument("--port",type=int,default=8765)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Porta inválida.")
    if not shutil.which("adb") or not shutil.which("curl") or (args.tunnel and not shutil.which("cloudflared")):
        raise SystemExit("Instale: pkg install android-tools cloudflared python curl")
    token = secrets.token_hex(32)
    env = dict(os.environ,TERMUX_MCP_TOKEN=token,TERMUX_MCP_PORT=str(args.port))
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
        if args.tunnel:
            print("Servidor local verificado. Abrindo túnel HTTPS...",flush=True)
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
                print("Túnel registrado. Validando HTTPS e autenticação...",flush=True)
                last_error = ""
                deadline = time.monotonic()+120
                while time.monotonic() < deadline:
                    if tunnel.poll() is not None:
                        raise RuntimeError("Cloudflare encerrou durante a validação.")
                    try:
                        verify(url,token)
                        break
                    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
                        last_error = str(exc)
                        print("Teste externo: " + last_error,flush=True)
                        time.sleep(3)
                else:
                    raise RuntimeError("Teste externo falhou: " + last_error)
        else:
            url = local+"/mcp"
        print(f"\nMCP verificado.\nEndpoint: {url}\nBearer Token: {token}\nCtrl+C encerra. Não compartilhe a chave no chat.",flush=True)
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
