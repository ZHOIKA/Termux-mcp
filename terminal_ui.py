"""Mensagens para o terminal. A saída padrão fica livre para JSON-RPC."""
import os
import sys


def status(label, message, color=36):
    prefix = f"[{label}]"
    if sys.stderr.isatty() and "NO_COLOR" not in os.environ and os.getenv("TERM") != "dumb":
        prefix = f"\033[1;{color}m{prefix}\033[0m"
    print(prefix, message, file=sys.stderr, flush=True)
