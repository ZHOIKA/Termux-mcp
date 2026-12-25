#!/data/data/com.termux/files/usr/bin/sh
# Install once; starts the existing authenticated connection on new shell sessions.
set -eu
repo=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
state="$HOME/.config/termux-mcp"
mkdir -p "$state" "$HOME/.local/bin"
chmod 700 "$state"
if [ ! -s "$state/cloudflare-token" ] || [ ! -s "$state/bearer.token" ]; then
  echo "Execute python start.py --connect uma vez para configurar as credenciais."
  exit 1
fi
command -v flock >/dev/null || { echo "Instale util-linux: pkg install util-linux"; exit 1; }
python - "$repo" <<'PY'
import pathlib, shlex, sys, os
home = pathlib.Path.home()
repo = shlex.quote(sys.argv[1])
launcher = home / ".local/bin/termux-connect"
launcher.write_text("""#!/data/data/com.termux/files/usr/bin/sh
set -eu
umask 077
state="$HOME/.config/termux-mcp"
case "${1:-start}" in
 start)
   [ -s "$state/cloudflare-token" ] && [ -s "$state/bearer.token" ] || exit 1
   nohup flock -n -F "$state/connect.lock" python """ + repo + """/start.py --connect </dev/null >>"$state/connect.log" 2>&1 &
   ;;
 status)
   if flock -n "$state/connect.lock" true; then echo "MCP parado"; else echo "MCP iniciado ou iniciando"; fi
   tail -n 8 "$state/connect.log" 2>/dev/null || true
   ;;
 *) echo "Uso: termux-connect start|status"; exit 2 ;;
esac
""")
launcher.chmod(0o700)
hook = '\n# Termux MCP autostart\ncase $- in *i*) "$HOME/.local/bin/termux-connect" start ;; esac\n'
for name in (".bashrc", ".zshrc"):
    path = home / name
    old = path.read_text() if path.exists() else ""
    if "# Termux MCP autostart" not in old:
        with path.open("a") as out:
            out.write(hook)
PY
echo "Autostart instalado para Bash e Zsh. Abra uma nova sessão ou use ~/.local/bin/termux-connect start."
