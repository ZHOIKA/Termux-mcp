#!/usr/bin/env python3
"""Install the official tunnel client and start the local Termux MCP bridge."""
import getpass
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent
BIN = Path.home() / ".local" / "bin" / "tunnel-client"


def download(url):
    req = urllib.request.Request(url, headers={"User-Agent": "termux-mcp-setup"})
    with urllib.request.urlopen(req, timeout=60) as response:
        return response.read()


def install():
    machine = platform.machine().lower()
    arch = {"aarch64": "arm64", "arm64": "arm64", "x86_64": "amd64"}.get(machine)
    if not arch:
        raise RuntimeError(f"Arquitetura não suportada: {machine}")
    release = json.loads(download("https://api.github.com/repos/openai/tunnel-client/releases/latest"))
    tag = release["tag_name"]
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise RuntimeError("Versão da release inválida.")
    name = f"tunnel-client-{tag}-linux-{arch}.zip"
    assets = {a["name"]: a for a in release["assets"]}
    if name not in assets or "SHA256SUMS.txt" not in assets:
        raise RuntimeError(f"Release oficial não contém {name}.")
    base = f"https://github.com/openai/tunnel-client/releases/download/{tag}/"
    sums = download(base + "SHA256SUMS.txt").decode("utf-8")
    expected = None
    for line in sums.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == name:
            expected = parts[0]
    if not expected or not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
        raise RuntimeError("Checksum do pacote não encontrado.")
    package = download(base + name)
    if hashlib.sha256(package).hexdigest().lower() != expected.lower():
        raise RuntimeError("Checksum incorreto. Instalação cancelada.")
    BIN.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        archive_path = Path(directory) / name
        archive_path.write_bytes(package)
        with zipfile.ZipFile(archive_path) as archive:
            matches = [x for x in archive.infolist() if Path(x.filename).name == "tunnel-client" and not x.is_dir()]
            if len(matches) != 1:
                raise RuntimeError("Executável não encontrado no pacote oficial.")
            binary = archive.read(matches[0])
        staged = BIN.with_name(".tunnel-client.tmp")
        staged.write_bytes(binary)
        staged.chmod(0o700)
        os.replace(staged, BIN)
    print(f"Cliente oficial {tag} instalado em {BIN}.", flush=True)


def main():
    tunnel_id = input("ID do túnel OpenAI: ").strip()
    if not re.fullmatch(r"tunnel_(?:[a-z0-9]{4}_)?[a-z0-9]{32}", tunnel_id):
        raise RuntimeError("ID do túnel inválido.")
    if not BIN.is_file():
        print("Baixando o cliente oficial da OpenAI e verificando o SHA-256...", flush=True)
        install()
    key = getpass.getpass("Cole a chave da OpenAI (não será exibida): ").strip()
    if not key.startswith("sk-") or any(c.isspace() for c in key):
        raise RuntimeError("Formato de chave inválido.")
    env = dict(os.environ, CONTROL_PLANE_API_KEY=key)
    command = shlex.join([sys.executable, str(ROOT / "tunnel_stdio.py")])
    init = [str(BIN), "init", "--sample", "sample_mcp_stdio_local", "--profile", "termux-mcp",
            "--tunnel-id", tunnel_id, "--mcp-command", command]
    subprocess.run(init, env=env, check=True)
    subprocess.run([str(BIN), "doctor", "--profile", "termux-mcp", "--explain"], env=env, check=True)
    print("Iniciando túnel. Mantenha este terminal aberto.", flush=True)
    subprocess.run([str(BIN), "run", "--profile", "termux-mcp"], env=env, check=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"Não foi possível iniciar: {exc}", file=sys.stderr)
        sys.exit(1)
