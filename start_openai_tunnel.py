#!/usr/bin/env python3
"""Install the official tunnel client and start the local Termux MCP bridge."""
import argparse
import getpass
import warnings
from terminal_ui import status
from terminal_events import display
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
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
    status("OK", f"Cliente oficial {tag} instalado em {BIN}.", 32)


def is_termux():
    return bool(os.environ.get("TERMUX_VERSION") or
                os.environ.get("PREFIX", "").startswith("/data/data/com.termux/"))


def executable_works(path):
    try:
        result = subprocess.run([str(path), "--version"], capture_output=True,
                                text=True, timeout=15)
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def build_android():
    missing = [tool for tool in ("git", "go", "clang") if not shutil.which(tool)]
    if missing:
        raise RuntimeError("Instale as dependências no Termux: pkg install git golang clang")
    # v0.0.12 requires Go 1.26.2; newer releases require Go 1.27.
    tag = "v0.0.12"
    BIN.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    status("BUILD", f"Compilando tunnel-client {tag} para Android. Isso pode demorar e baixar dependências.", 33)
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "source"
        candidate = Path(directory) / "tunnel-client"
        subprocess.run(["git", "clone", "--depth", "1", "--branch", tag,
                        "https://github.com/openai/tunnel-client.git", str(source)], check=True)
        build_env = dict(os.environ, GOOS="android", CGO_ENABLED="1", CC="clang")
        subprocess.run(["go", "build", "-buildmode=pie", "-o", str(candidate), "./cmd/client"],
                       cwd=source, env=build_env, check=True)
        if not executable_works(candidate):
            raise RuntimeError("O cliente compilado não iniciou no Android.")
        staged = BIN.with_name(".tunnel-client.android.tmp")
        shutil.copy2(candidate, staged)
        staged.chmod(0o700)
        os.replace(staged, BIN)
    status("OK", "Cliente Android compilado e validado.", 32)


PROFILE = "termux-mcp"
CONFIG = Path.home() / ".config" / "tunnel-client"


def choose_client():
    for candidate in (BIN, shutil.which("tunnel-client")):
        if candidate and executable_works(candidate):
            return str(candidate)
    if is_termux():
        build_android()
    else:
        status("DOWNLOAD", "Baixando o cliente oficial e verificando SHA-256.")
        install()
    if not executable_works(BIN):
        raise RuntimeError("O cliente instalado não iniciou neste sistema.")
    return str(BIN)


def credential(path, renew):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise RuntimeError("Caminho da chave inválido.")
    if path.exists() and not renew:
        path.chmod(0o600)
        key = path.read_text().strip()
    else:
        status("AVISO", "A chave ficará em texto simples no Termux (600).", 33)
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            key = getpass.getpass("Chave de runtime (sk-…): ").strip()
    if not (key.startswith("sk-") and len(key) > 3 and key.isascii()
            and key.isprintable() and " " not in key):
        raise RuntimeError("Formato de chave inválido. Use --trocar-chave para corrigir.")
    return key


def save_key(path, key):
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        staged = Path(folder) / "key"
        with open(staged, "x", opener=lambda p, flags: os.open(p, flags, 0o600)) as out:
            out.write(key)
        os.replace(staged, path)


def run_client(cmd, *, env, verbose=False):
    if verbose:
        subprocess.run(cmd, env=env, check=True)
        return
    shown = set()
    previous = None
    with subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors="replace") as proc:
        try:
            for line in proc.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    if not re.search(r"(?i)\b(error|fatal|fail(?:ed)?|warn(?:ing)?|panic)\b", line):
                        continue
                    event = {"level": "WARN" if "warn" in line.lower() else "ERROR", "msg": line}
                if not isinstance(event, dict):
                    continue
                message = str(event.get("msg", ""))
                level = str(event.get("level", "")).upper()
                if level in ("WARN", "WARNING", "ERROR", "FATAL", "PANIC"):
                    warning = level.startswith("W")
                    detail = message or str(event.get("error") or level)
                    detail = detail.replace(env["CONTROL_PLANE_API_KEY"], "***")
                    detail = re.sub(r"(?:tunnel_|sk-)[\w-]+|\b[a-fA-F0-9]{32}\b", "***", detail)
                    detail = " ".join("".join(c if c.isprintable() else " " for c in detail).split())[:160]
                    if previous != (level, detail):
                        status("AVISO" if warning else "ERRO", detail, 33 if warning else 31)
                    previous = (level, detail)
                elif cmd[1] == "run":
                    url = str(event.get("ui_url", ""))
                    if "ui" not in shown and re.fullmatch(r"http://(?:127\.0\.0\.1|localhost):\d+/ui", url):
                        status("PAINEL", url)
                        shown.add("ui")
                    if "started" not in shown and message.endswith("tunnel-client started"):
                        status("OK", "Cliente iniciado. Ctrl+C para sair.", 32)
                        shown.add("started")
        except BaseException:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
            raise
        if proc.wait():
            raise subprocess.CalledProcessError(proc.returncode, cmd)


def preflight():
    status("CHECK", "Validando o servidor MCP…")
    command = [
        sys.executable, "-c",
        "import json, server; print(json.dumps({'tools': len(server.TOOL_DEFS)}))",
    ]
    try:
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True,
                                errors="replace", timeout=20)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"Não consegui iniciar o Python do MCP: {exc}") from None
    if result.returncode:
        detail = " ".join((result.stderr or result.stdout).split())[:500]
        raise RuntimeError("Import do servidor falhou. " + (detail or "sem detalhe do Python"))
    try:
        count = json.loads(result.stdout).get("tools")
    except (ValueError, AttributeError):
        raise RuntimeError("O servidor importou, mas não retornou o diagnóstico MCP esperado.") from None
    status("OK", f"Servidor MCP carregado com {count} ferramentas.", 32)


def main():
    parser = argparse.ArgumentParser(description="Conecta o Termux ao túnel OpenAI.")
    parser.add_argument("--trocar-chave", action="store_true", help="solicita outra chave de runtime")
    parser.add_argument("--diagnostico", action="store_true", help="verifica o perfil e sai")
    parser.add_argument("--verbose", action="store_true", help="mostra a saída completa do cliente")
    args = parser.parse_args()
    verbose = args.verbose or args.diagnostico
    status("TERMUX MCP", "OpenAI  /  termux-mcp", 35)
    if verbose:
        status("1/4", "Verificando o cliente local…")
    preflight()
    client = choose_client()
    CONFIG.mkdir(mode=0o700, parents=True, exist_ok=True)
    profile = CONFIG / (PROFILE + ".yaml")
    secret = CONFIG / (PROFILE + ".key")
    new = not profile.exists()
    if verbose or new:
        status("2/4", "Primeira configuração" if new else "Perfil encontrado. Reutilizando o ID.")
    if new:
        tunnel_id = input("ID do túnel OpenAI: ").strip()
        if not re.fullmatch(r"tunnel_(?:[a-z0-9]{4}_)?[a-z0-9]{32}", tunnel_id):
            raise RuntimeError("ID inválido. Copie o identificador tunnel_… do painel.")
    key = credential(secret, args.trocar_chave)
    env = dict(os.environ, CONTROL_PLANE_API_KEY=key)
    common = ["--profile", PROFILE]
    if new:
        command = shlex.join([sys.executable, str(ROOT / "tunnel_stdio.py")])
        run_client([client, "init", "--sample", "sample_mcp_stdio_local", *common,
                        "--tunnel-id", tunnel_id, "--mcp-command", command], env=env, verbose=verbose)
    if verbose:
        status("3/4", "Verificando a configuração…")
    run_client([client, "doctor", *common, "--explain"], env=env, verbose=verbose)
    if args.trocar_chave or not secret.exists():
        save_key(secret, key)
        status("OK", "Chave salva no diretório privado do Termux.", 32)
    if args.diagnostico:
        status("4/4", "Diagnóstico concluído. Túnel não iniciado.", 32)
        return
    if verbose:
        status("4/4", "Iniciando o túnel…", 32)
    with display(CONFIG):
        run_client([client, "run", *common], env=env, verbose=verbose)


def cli():
    try:
        main()
    except KeyboardInterrupt:
        status("FIM", "Execução interrompida.", 33)
        return 130
    except (EOFError, getpass.GetPassWarning):
        status("ERRO", "Use um terminal interativo para digitar os dados.", 31)
        return 1
    except subprocess.CalledProcessError as exc:
        status("ERRO", f"{exc.cmd[1]} terminou com código {exc.returncode}. Use --verbose para detalhes.", 31)
        return 1
    except (OSError, RuntimeError, ValueError, zipfile.BadZipFile, KeyError) as exc:
        status("ERRO", str(exc), 31)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(cli())
