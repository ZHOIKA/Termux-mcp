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
import urllib.request
import urllib.error

def request(url, token=None):
    headers = {"Content-Type":"application/json","Accept":"application/json, text/event-stream"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = json.dumps({"jsonrpc":"2.0","id":1,"method":"initialize","params":{
        "protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"self-test","version":"1"}}}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url,body,headers),timeout=6) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as exc:
        return exc.code, None

def verify(url,token):
    status, _ = request(url)
    if status != 401:
        raise RuntimeError(f"Teste sem chave: HTTP {status}; esperado 401")
    status, data = request(url,token)
    if status != 200 or not data or "serverInfo" not in data.get("result",{}):
        raise RuntimeError(f"Teste MCP falhou: HTTP {status}")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tunnel",action="store_true")
    parser.add_argument("--port",type=int,default=8765)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Porta inválida.")
    if not shutil.which("adb") or (args.tunnel and not shutil.which("cloudflared")):
        raise SystemExit("Instale: pkg install android-tools cloudflared python")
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
            except urllib.error.URLError:
                time.sleep(.25)
        else:
            raise RuntimeError("Servidor local indisponível.")
        if args.tunnel:
            with tempfile.TemporaryFile(mode="w+b") as log:
                tunnel = subprocess.Popen(["cloudflared","tunnel","--url",local,
                    "--http-host-header",f"127.0.0.1:{args.port}"],stdout=log,stderr=subprocess.STDOUT)
                processes.append(tunnel)
                url = None
                for _ in range(40):
                    if tunnel.poll() is not None:
                        raise RuntimeError("Cloudflare encerrou.")
                    log.seek(0)
                    match = re.search(rb"https://[a-z0-9-]+\.trycloudflare\.com",log.read())
                    if match:
                        url = match.group().decode()+"/mcp"
                        break
                    time.sleep(1)
                if not url:
                    raise RuntimeError("Não foi possível obter o endereço do túnel.")
                for _ in range(8):
                    try:
                        verify(url,token)
                        break
                    except (OSError, RuntimeError):
                        time.sleep(2)
                else:
                    raise RuntimeError("Teste externo falhou; túnel será fechado.")
        else:
            url = local+"/mcp"
        print(f"\nMCP verificado.\nEndpoint: {url}\nBearer Token: {token}\nCtrl+C encerra. Não compartilhe a chave no chat.",flush=True)
        while all(p.poll() is None for p in processes):
            time.sleep(1)
    except KeyboardInterrupt:
        pass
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
