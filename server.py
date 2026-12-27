#!/usr/bin/env python3
"""Stateless MCP server for ADB diagnostics and confirmed Android file operations."""
import base64
import root_file_helper as files
import oauth
import hmac
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
import mcp_diagnostics as diagnostics
from terminal_ui import status
from terminal_events import notify, clean
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TOKEN = os.environ.get("TERMUX_MCP_TOKEN", "")
PORT = int(os.environ.get("TERMUX_MCP_PORT", "8765"))
ALLOWED_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
ALLOWED_HOSTS.update(host.strip().lower() for host in os.environ.get("TERMUX_MCP_ALLOWED_HOSTS", "").split(",") if host.strip())
PROTOCOLS = ("2025-03-26", "2025-06-18", "2025-11-25")
MAX_BODY = 1536 * 1024
MAX_FILE_CONTENT = 1024 * 1024
MAX_READ = 256 * 1024
ROOT_HELPER = Path(__file__).with_name("root_file_helper.py")

ADB_TOOLS = {
    "adb_devices": ("Lista dispositivos ADB conectados.", ["devices", "-l"]),
    "android_model": ("Consulta o modelo do Android.", ["shell", "getprop", "ro.product.model"]),
    "android_version": ("Consulta a versão do Android.", ["shell", "getprop", "ro.build.version.release"]),
    "android_battery": ("Consulta o estado da bateria.", ["shell", "dumpsys", "battery"]),
    "android_storage": ("Consulta o espaço disponível.", ["shell", "df", "-h", "/data"]),
}

EMPTY = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
def obj(properties, required):
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}

PATH = {"type": "string", "minLength": 1, "maxLength": 4096, "description": "Use /MCP/nome para arquivos sem root na pasta ~/MCP do Termux."}
CONTENT = {"type": "string", "maxLength": 1398104, "description": "Conteúdo do arquivo; máximo de 1 MiB após decodificação."}
ENCODING = {"type": "string", "enum": ["utf-8", "base64"]}
TOOL_DEFS = [
    {"name": name, "description": info[0], "inputSchema": EMPTY,
     "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}}
    for name, info in ADB_TOOLS.items()
]
TOOL_DEFS += [
    {"name": "file_list", "description": "Lista nomes, tipos e tamanhos de até 1000 itens de um diretório.", "inputSchema": obj({"path": PATH}, ["path"]), "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}},
    {"name": "file_read", "description": "Lê arquivo de até 256 KiB. Use encoding base64 para dados binários.", "inputSchema": obj({"path": PATH, "encoding": ENCODING, "max_bytes": {"type": "integer", "minimum": 1, "maximum": MAX_READ}}, ["path"]), "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}},
    {"name": "file_create", "description": "Cria um arquivo vazio sem substituir um existente. Caminho absoluto.", "inputSchema": obj({"path": PATH}, ["path"]), "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}},
    {"name": "file_mkdir", "description": "Cria um diretório vazio; falha se já existir. Caminho absoluto.", "inputSchema": obj({"path": PATH}, ["path"]), "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}},
    {"name": "file_write", "description": "Cria ou substitui arquivo. Se já existir, confirme explicitamente com confirm_overwrite=true. Máximo 1 MiB por chamada.", "inputSchema": obj({"path": PATH, "content": CONTENT, "encoding": ENCODING, "confirm_overwrite": {"type": "boolean", "description": "Obrigatório. Use true para autorizar substituir arquivo existente; false só cria novo."}}, ["path", "content", "confirm_overwrite"]), "annotations": {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": False}},
    {"name": "file_append", "description": "Acrescenta até 1 MiB ao arquivo; tamanho final limitado a 1 MiB.", "inputSchema": obj({"path": PATH, "content": CONTENT, "encoding": ENCODING}, ["path", "content"]), "annotations": {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": False}},
    {"name": "file_move", "description": "Move ou renomeia arquivo/diretório. Se o destino existir, confirme com confirm_overwrite=true.", "inputSchema": obj({"source": PATH, "destination": PATH, "confirm_overwrite": {"type": "boolean", "description": "Obrigatório. Use true para autorizar substituir destino existente."}}, ["source", "destination", "confirm_overwrite"]), "annotations": {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": False}},
    {"name": "file_delete", "description": "Apaga arquivo, link ou diretório. Requer confirm_delete=true. Diretório não vazio também exige recursive=true.", "inputSchema": obj({"path": PATH, "recursive": {"type": "boolean"}, "confirm_delete": {"type": "boolean", "description": "Obrigatório e deve ser true para autorizar exclusão."}}, ["path", "confirm_delete"]), "annotations": {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": False}},
]
TOOL_DEFS.append({
    "name": "file_edit",
    "description": "Substitui um trecho único de texto UTF-8 em /MCP, até 256 KiB.",
    "inputSchema": obj({"path": PATH, "old_text": CONTENT, "new_text": CONTENT,
                        "confirm_overwrite": {"type": "boolean"}},
                       ["path", "old_text", "new_text", "confirm_overwrite"]),
    "annotations": {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": False},
})
TOOL_DEFS.append({
    "name": "terminal_message",
    "description": "Exibe um recado curto no terminal ativo do Termux. Não executa comandos.",
    "inputSchema": obj({"message": {"type": "string", "maxLength": 240}}, ["message"]),
    "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False},
})

TOOL_DEFS += [
 {"name":"app_list","description":"Lista apps instalados no Android.","inputSchema":EMPTY,"annotations":{"readOnlyHint":True,"destructiveHint":False,"openWorldHint":False}},
 {"name":"app_launch","description":"Abre um app instalado pelo nome de pacote Android.","inputSchema":obj({"package":{"type":"string","maxLength":255}},["package"]),"annotations":{"readOnlyHint":False,"destructiveHint":False,"openWorldHint":False}},
 {"name":"app_export_apk","description":"Copia o APK instalado para /MCP/<pacote>.apk.","inputSchema":obj({"package":{"type":"string","maxLength":255}},["package"]),"annotations":{"readOnlyHint":True,"destructiveHint":False,"openWorldHint":False}},
 {"name":"app_dump_memory","description":"Copia até 128 MiB das regiões legíveis do processo de um app em execução para /MCP e grava mapa dos endereços.","inputSchema":obj({"package":{"type":"string","maxLength":255}},["package"]),"annotations":{"readOnlyHint":True,"destructiveHint":False,"openWorldHint":False}},
]
TOOL_DEFS.append({"name":"terminal_exec","description":"Executa qualquer comando de shell como root no Android conectado. Comando pode alterar ou apagar dados do sistema.","inputSchema":obj({"command":{"type":"string","minLength":1,"maxLength":16384}},["command"]),"annotations":{"readOnlyHint":False,"destructiveHint":True,"openWorldHint":True}})
TOOL_DEFS.append({"name":"terminal_job_status","description":"Consulta o estado e a saída de um comando em segundo plano.","inputSchema":obj({"job_id":{"type":"string","minLength":32,"maxLength":32}},["job_id"]),"annotations":{"readOnlyHint":True,"destructiveHint":False,"openWorldHint":False}})
WORKSPACE = Path.home() / "MCP"
for tool in TOOL_DEFS:
    if tool["name"].startswith("file_"):
        tool["description"] += " Use /MCP sem root."
for tool in TOOL_DEFS:
    tool["_meta"] = {"securitySchemes": [{"type": "oauth2", "scopes": [oauth.SCOPE]}]}
TOOLS_BY_NAME = {tool["name"]: tool for tool in TOOL_DEFS}
TOOLS_BY_NAME["file_read"]["outputSchema"] = {
    "type": "object",
    "properties": {"path": {"type": "string"}, "encoding": ENCODING,
                   "size": {"type": "integer"}, "content": {"type": "string"}},
    "required": ["path", "encoding", "size", "content"],
}


class ToolError(Exception):
    pass


def safe_log_value(value, limit=240):
    text = str(value or "").replace("\r", "?").replace("\n", "?").replace("\t", "?")
    if TOKEN:
        text = text.replace(TOKEN, "[redacted]")
    return "".join(c if ord(c) >= 32 else "?" for c in text)[:limit]


def log_line(message):
    color = 31 if " erro - " in message else 32 if " sucesso - " in message else 36
    status("ChatGPT", safe_log_value(message, 600), color)


def validate_args(name, args):
    if not isinstance(args, dict):
        raise ToolError("ARGUMENTS: parâmetros inválidos")
    schema = TOOLS_BY_NAME[name]["inputSchema"]
    props = schema["properties"]
    if any(key not in props for key in args) or any(key not in args for key in schema["required"]):
        raise ToolError("ARGUMENTS: campos ausentes ou não permitidos")
    for key, value in args.items():
        spec = props[key]
        if spec["type"] == "string":
            if not isinstance(value, str) or len(value) > spec.get("maxLength", MAX_BODY):
                raise ToolError("ARGUMENTS: texto inválido ou acima do limite")
            if "enum" in spec and value not in spec["enum"]:
                raise ToolError("ARGUMENTS: valor fora da lista permitida")
        elif spec["type"] == "integer":
            if not isinstance(value, int) or isinstance(value, bool) or not spec["minimum"] <= value <= spec["maximum"]:
                raise ToolError("ARGUMENTS: limite numérico inválido")
        elif spec["type"] == "boolean" and not isinstance(value, bool):
            raise ToolError("ARGUMENTS: booleano inválido")
    if name == "file_write" and args.get("confirm_overwrite") is not True and args.get("confirm_overwrite") is not False:
        raise ToolError("CONFIRMATION_REQUIRED: informe confirm_overwrite")
    if name == "file_move" and args.get("confirm_overwrite") is not True and args.get("confirm_overwrite") is not False:
        raise ToolError("CONFIRMATION_REQUIRED: informe confirm_overwrite")
    if name == "file_delete" and args.get("confirm_delete") is not True:
        raise ToolError("CONFIRMATION_REQUIRED: defina confirm_delete=true")
    if name in {"file_edit", "file_list", "file_read", "file_create", "file_mkdir", "file_write", "file_append", "file_delete"}:
        path = args.get("path")
        if not isinstance(path, str) or not path.startswith("/") or "\x00" in path or ".." in path.split("/"):
            raise ToolError("INVALID_PATH: use caminho absoluto sem segmento '..'")
    if name == "file_move":
        for key in ("source", "destination"):
            path = args.get(key)
            if not isinstance(path, str) or not path.startswith("/") or "\x00" in path or ".." in path.split("/"):
                raise ToolError("INVALID_PATH: use caminhos absolutos sem segmento '..'")
    if name in {"file_write", "file_append"}:
        content = args.get("content")
        encoding = args.get("encoding", "utf-8")
        if not isinstance(content, str):
            raise ToolError("ARGUMENTS: content deve ser texto")
        if encoding not in ("utf-8", "base64"):
            raise ToolError("INVALID_ENCODING: use utf-8 ou base64")
        try:
            raw = base64.b64decode(content, validate=True) if encoding == "base64" else content.encode("utf-8")
        except (ValueError, UnicodeError):
            raise ToolError("INVALID_CONTENT: codificação inválida")
        if len(raw) > MAX_FILE_CONTENT:
            raise ToolError(f"LIMIT: escrita acima de {MAX_FILE_CONTENT} bytes")


def file_summary(name, args, result):
    if name == "file_list":
        return f"{result['count']} itens"
    if name == "file_read":
        return f"{result['size']} bytes lidos"
    if name in {"file_create", "file_mkdir"}:
        return "criado"
    if name == "file_write":
        return f"{result['bytes_written']} bytes escritos"
    if name == "file_append":
        return f"{result['bytes_appended']} bytes acrescentados"
    if name == "file_move":
        return "movido"
    if name == "file_delete":
        return "removido"
    return "operação concluída"


def run_file(name, args):
    keys = ("source", "destination") if name == "file_move" else ("path",)
    paths = {key: Path("/" + args[key].lstrip("/")) for key in keys}
    local = [path.is_relative_to("/MCP") for path in paths.values()]
    if not any(local) and name != "file_edit":
        return run_root_file(name, args)
    if not all(local):
        raise ToolError("INVALID_PATH: use apenas caminhos em /MCP")
    WORKSPACE.mkdir(mode=0o700, exist_ok=True)
    if WORKSPACE.is_symlink():
        raise ToolError("SYMLINK: pasta MCP inválida")
    mapped = dict(args)
    for key, path in paths.items():
        dest = WORKSPACE
        for part in path.relative_to("/MCP").parts:
            dest = dest / part
            if dest.is_symlink():
                raise ToolError("SYMLINK: links não permitidos em /MCP")
        if dest == WORKSPACE and name != "file_list":
            raise ToolError("INVALID_PATH: pasta principal protegida")
        if dest.is_file() and dest.stat().st_nlink > 1:
            raise ToolError("LINK: arquivo com múltiplos vínculos")
        mapped[key] = str(dest)
    if name == "file_edit":
        if mapped["confirm_overwrite"] is not True:
            raise ToolError("CONFIRMATION_REQUIRED: defina confirm_overwrite=true")
        old = mapped["old_text"]
        content = files.do_read(mapped)["content"]
        if not old or content.find(old) < 0 or content.find(old) != content.rfind(old):
            raise ToolError("MATCH: informe um trecho não vazio que apareça uma única vez")
        mapped["content"] = content.replace(old, mapped["new_text"], 1)
        if len(mapped["content"].encode()) > MAX_READ:
            raise ToolError("LIMIT: edição excede 256 KiB")
        name = "file_write"
    result = files.HANDLERS[name](mapped)
    for key, path in paths.items():
        if key in result:
            result[key] = str(path)
    return result


def run_root_file(name, args):
    if shutil.which("su") is None:
        raise ToolError("ROOT_UNAVAILABLE: su não encontrado")
    if not ROOT_HELPER.is_file():
        raise ToolError("ROOT_HELPER_MISSING: atualize o repositório Termux-mcp")
    request = json.dumps({"action": name, "arguments": args}, ensure_ascii=False, separators=(",", ":"))
    command = f"{shlex.quote(sys.executable)} {shlex.quote(str(ROOT_HELPER))}"
    try:
        proc = subprocess.run(["su", "-c", command], input=request, text=True, capture_output=True, timeout=30)
    except subprocess.TimeoutExpired:
        raise ToolError("ROOT_TIMEOUT: autorização root ou operação excedeu 30 segundos")
    except OSError:
        raise ToolError("ROOT_UNAVAILABLE: não foi possível iniciar su")
    if proc.returncode != 0:
        raise ToolError("ROOT_DENIED: root não autorizado ou helper indisponível")
    try:
        response = json.loads(proc.stdout)
    except (ValueError, TypeError):
        raise ToolError("ROOT_INVALID_RESPONSE: helper root não retornou JSON válido")
    if not response.get("ok"):
        raise ToolError(str(response.get("error", "FILESYSTEM: operação falhou"))[:300])
    return response["result"]


def execute_tool(name, args):
    try:
        if name not in TOOLS_BY_NAME:
            raise ToolError("TOOL_NOT_FOUND: ferramenta não permitida")
        validate_args(name, args)
        notify("message", name)
        if name in {"app_list", "app_launch", "app_export_apk", "app_dump_memory", "terminal_exec", "terminal_job_status"}:
            result_data = run_root_file(name, args)
            if name == "terminal_exec":
                notify("ok", f"comando iniciado · tarefa {result_data.get('job_id', '?')}")
            else:
                notify("ok", f"{name} concluído")
            return {"content": [{"type": "text", "text": json.dumps(result_data, ensure_ascii=False)}], "isError": False}
        if name == "terminal_message":
            text = safe_log_value(clean(args["message"]))
            if not text:
                raise ToolError("Mensagem vazia")
            if not notify("message", text):
                raise ToolError("Sem confirmação do terminal. Reinicie python tunnel.py.")
            return {"content": [{"type": "text", "text": "Recado exibido."}], "isError": False}
        if name in ADB_TOOLS:
            adb = shutil.which("adb")
            if not adb:
                raise ToolError("ADB_UNAVAILABLE: ADB não instalado")
            proc = subprocess.run([adb, *ADB_TOOLS[name][1]], capture_output=True, text=True, errors="replace", timeout=12)
            result = {"content": [{"type": "text", "text": (proc.stdout + proc.stderr)[:16000] or "(sem saída)"}], "isError": proc.returncode != 0}
            if proc.returncode:
                raise ToolError("ADB_ERROR: " + safe_log_value(proc.stderr or "comando falhou", 220))
            summary = "diagnóstico concluído"
        else:
            result_data = run_file(name, args)
            result = {"content": [{"type": "text", "text": json.dumps(result_data, ensure_ascii=False)}], "isError": False}
            if name == "file_read":
                result["structuredContent"] = result_data
            summary = file_summary(name, args, result_data)
        notify("ok", f"{name} · {summary}")
        return result
    except Exception as exc:
        message = safe_log_value(str(exc), 300)
        notify("error", f"{name} falhou ({type(exc).__name__})")
        return {"content": [{"type": "text", "text": message}], "isError": True}


def dispatch(request):
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
    method, params = request.get("method"), request.get("params", {})
    if "id" not in request:
        return None
    result = {"jsonrpc": "2.0", "id": request["id"]}
    def error(code, message):
        return dict(result, error={"code": code, "message": message})
    if not isinstance(params, dict):
        return error(-32602, "Invalid params")
    if method == "initialize":
        version = params.get("protocolVersion")
        result["result"] = {"protocolVersion": version if version in PROTOCOLS else PROTOCOLS[-1], "capabilities": {"tools": {}}, "serverInfo": {"name": "termux-mcp", "version": "0.2.0"}}
    elif method == "ping":
        result["result"] = {}
    elif method == "tools/list":
        result["result"] = {"tools": TOOL_DEFS}
    elif method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str) or name not in TOOLS_BY_NAME:
            return error(-32602, "Tool not approved")
        started = time.monotonic()
        tool_result = execute_tool(name, params.get("arguments", {}))
        result["result"] = tool_result
        try:
            size = len(json.dumps(result, ensure_ascii=False).encode("utf-8"))
        except (TypeError, ValueError, UnicodeError) as exc:
            diagnostics.log("serialization_error", tool=name, request=request["id"], start=started, error=exc)
            result.pop("result", None)
            return error(-32603, "Response serialization failed")
        diagnostics.log("tool_error" if tool_result.get("isError") else "tool_result",
                        tool=name, request=request["id"], start=started, size=size)
    else:
        return error(-32601, "Method not found")
    return result


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def setup(self):
        super().setup()
        self.connection.settimeout(35)
    def reply(self, code, body=b"", content_type="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if code == 401:
            self.send_header("WWW-Authenticate", 'Bearer realm="termux-mcp", resource_metadata="' + oauth.METADATA + '"')
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        if body:
            self.wfile.write(body)
    def allowed(self):
        if self.path != "/mcp":
            self.close_connection = True
            self.reply(404)
            return False
        auth = self.headers.get("Authorization", "")
        if not ((TOKEN and hmac.compare_digest(auth.encode(), ("Bearer " + TOKEN).encode())) or (auth.startswith("Bearer ") and oauth.valid_access(auth[7:]))):
            self.reply(401)
            self.close_connection = True
            return False
        host = self.headers.get("Host", "").lower()
        if not (host in ALLOWED_HOSTS or any(host == f"{name}:443" for name in ALLOWED_HOSTS)):
            self.reply(403)
            self.close_connection = True
            return False
        if self.headers.get("Origin"):
            self.reply(403)
            self.close_connection = True
            return False
        return True
    def do_GET(self):
        if oauth.route(self):
            return
        if self.allowed():
            self.reply(405)
    def do_DELETE(self):
        if self.allowed():
            self.reply(405)
    def do_POST(self):
        if oauth.route(self):
            return
        if not self.allowed():
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                raise ValueError()
            request = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeError):
            self.reply(400)
            self.close_connection = True
            return
        response = dispatch(request)
        try:
            body = b"" if response is None else json.dumps(response, ensure_ascii=False).encode("utf-8")
        except (TypeError, ValueError, UnicodeError) as exc:
            diagnostics.log("serialization_error", tool=request.get("params", {}).get("name") if isinstance(request, dict) and isinstance(request.get("params"), dict) else None,
                            request=request.get("id") if isinstance(request, dict) else None, error=exc)
            self.reply(500)
            return
        self.reply(202 if response is None else 200, body)
    def log_message(self, fmt, *args):
        # Do not log HTTP headers, bearer tokens, request bodies, or file contents.
        return


if __name__ == "__main__":
    if len(TOKEN) < 32:
        raise SystemExit("Token ausente ou muito curto.")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
