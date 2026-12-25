"""Inicia o perfil existente do Termux MCP. Use --trocar-chave para renovar."""
import argparse
import getpass
import os
from pathlib import Path
import shutil
import tempfile
import warnings

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trocar-chave", action="store_true")
    args = parser.parse_args()
    client = shutil.which("tunnel-client")
    if not client:
        raise SystemExit("tunnel-client não encontrado no PATH.")
    folder = Path.home() / ".config" / "tunnel-client"
    if not (folder / "termux-mcp.yaml").is_file():
        raise SystemExit("Perfil termux-mcp ausente. Configure o perfil com tunnel-client init primeiro.")
    secret = folder / "termux-mcp.key"
    if secret.is_symlink():
        raise SystemExit("Arquivo da chave não pode ser um link.")
    if args.trocar_chave or not secret.exists():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            key = getpass.getpass("Chave de runtime (sk-...): ").strip()
        except (getpass.GetPassWarning, EOFError):
            raise SystemExit("Execute em um terminal interativo.") from None
        if not valid(key):
            raise SystemExit("Formato inválido. Nenhuma chave alterada.")
        with tempfile.NamedTemporaryFile(mode="w", dir=folder, delete=False) as tmp:
            tmp.write(key)
        os.replace(tmp.name, secret)
    else:
        secret.chmod(0o600)
        key = secret.read_text().strip()
    if not valid(key):
        raise SystemExit("Chave inválida. Execute novamente com --trocar-chave.")
    os.execve(client, [client, "run", "--profile", "termux-mcp"],
              dict(os.environ, CONTROL_PLANE_API_KEY=key))

def valid(key):
    return key.startswith("sk-") and len(key) > 3 and key.isascii() and key.isprintable() and " " not in key

if __name__ == "__main__":
    main()
