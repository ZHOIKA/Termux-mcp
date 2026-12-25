#!/usr/bin/env python3
"""Fixed-operation root helper for Termux MCP file tools; no shell command API."""
import base64
import json
import re
import subprocess
import pathlib
import os
import shutil
import stat
import sys
import tempfile

MAX_READ = 256 * 1024
MAX_WRITE = 1024 * 1024
MAX_LIST = 1000


class FileToolError(Exception):
    pass


def fail(code, message):
    raise FileToolError(f"{code}: {message}")


def clean_path(value):
    if not isinstance(value, str) or not value or len(value) > 4096 or "\x00" in value:
        fail("INVALID_PATH", "caminho inválido")
    if not value.startswith("/"):
        fail("INVALID_PATH", "use caminho absoluto")
    if any(part == ".." for part in value.split("/")):
        fail("INVALID_PATH", "segmento '..' não permitido")
    normalized = os.path.normpath(value)
    if not normalized.startswith("/"):
        fail("INVALID_PATH", "caminho inválido")
    return normalized


def target_path(value, follow_final=False):
    value = clean_path(value)
    if value == "/":
        return value
    parent, name = os.path.split(value)
    resolved_parent = os.path.realpath(parent or "/")
    if not os.path.isdir(resolved_parent):
        fail("NOT_FOUND", "diretório pai não encontrado")
    result = os.path.join(resolved_parent, name)
    if follow_final:
        result = os.path.realpath(result)
    return result


def regular_file(path):
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode):
        fail("SYMLINK", "operação em link simbólico não permitida")
    if not stat.S_ISREG(info.st_mode):
        fail("NOT_FILE", "o caminho não é arquivo regular")
    return info


def decode_content(value, encoding="utf-8"):
    if not isinstance(value, str):
        fail("INVALID_CONTENT", "conteúdo deve ser texto")
    try:
        data = base64.b64decode(value, validate=True) if encoding == "base64" else value.encode("utf-8")
    except (ValueError, UnicodeError):
        fail("INVALID_CONTENT", "conteúdo ou codificação inválida")
    if encoding not in ("utf-8", "base64"):
        fail("INVALID_ENCODING", "use utf-8 ou base64")
    if len(data) > MAX_WRITE:
        fail("LIMIT", f"escrita acima de {MAX_WRITE} bytes")
    return data


def do_list(args):
    path = clean_path(args.get("path"))
    real = os.path.realpath(path)
    if not os.path.isdir(real):
        fail("NOT_DIRECTORY", "o caminho não é diretório")
    entries = []
    try:
        with os.scandir(real) as iterator:
            for item in iterator:
                if len(entries) >= MAX_LIST:
                    fail("LIMIT", f"diretório excede {MAX_LIST} itens")
                try:
                    info = item.stat(follow_symlinks=False)
                    kind = "directory" if stat.S_ISDIR(info.st_mode) else "symlink" if stat.S_ISLNK(info.st_mode) else "file"
                    entries.append({"name": item.name, "type": kind, "size": info.st_size if kind == "file" else None})
                except OSError:
                    entries.append({"name": item.name, "type": "unknown", "size": None})
    except PermissionError:
        fail("PERMISSION", "sem permissão para listar diretório")
    entries.sort(key=lambda row: row["name"].casefold())
    return {"path": path, "entries": entries, "count": len(entries), "truncated": False}


def do_read(args):
    path = target_path(args.get("path"), follow_final=True)
    info = regular_file(path)
    if info is None:
        fail("NOT_FOUND", "arquivo não encontrado")
    limit = args.get("max_bytes", MAX_READ)
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_READ:
        fail("LIMIT", f"max_bytes deve ficar entre 1 e {MAX_READ}")
    if info.st_size > limit:
        fail("LIMIT", f"arquivo tem {info.st_size} bytes; limite informado é {limit}")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        data = os.read(fd, limit + 1)
    finally:
        os.close(fd)
    if len(data) > limit:
        fail("LIMIT", f"arquivo excede {limit} bytes")
    encoding = args.get("encoding", "utf-8")
    try:
        content = data.decode("utf-8") if encoding == "utf-8" else base64.b64encode(data).decode("ascii") if encoding == "base64" else None
    except UnicodeDecodeError:
        fail("ENCODING", "arquivo não é UTF-8; solicite encoding base64")
    if content is None:
        fail("INVALID_ENCODING", "use utf-8 ou base64")
    return {"path": args["path"], "encoding": encoding, "size": len(data), "content": content}


def do_create(args, directory=False):
    path = target_path(args.get("path"))
    if path == "/":
        fail("EXISTS", "o caminho já existe")
    if directory:
        os.mkdir(path, 0o700)
        return {"path": args["path"], "created": "directory"}
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    os.close(fd)
    return {"path": args["path"], "created": "file"}


def do_write(args):
    path = target_path(args.get("path"))
    if path == "/":
        fail("INVALID_PATH", "não é possível substituir a raiz")
    data = decode_content(args.get("content"), args.get("encoding", "utf-8"))
    info = regular_file(path)
    if info and args.get("confirm_overwrite") is not True:
        fail("CONFIRMATION_REQUIRED", "defina confirm_overwrite=true para substituir")
    mode = stat.S_IMODE(info.st_mode) if info else 0o600
    fd, temp_path = tempfile.mkstemp(prefix=".termux-mcp-", dir=os.path.dirname(path))
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, path)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.unlink(temp_path)
        except OSError:
            pass
        raise
    return {"path": args["path"], "bytes_written": len(data), "replaced": bool(info)}


def do_append(args):
    path = target_path(args.get("path"))
    if path == "/":
        fail("INVALID_PATH", "caminho inválido")
    data = decode_content(args.get("content"), args.get("encoding", "utf-8"))
    info = regular_file(path)
    if info and info.st_size + len(data) > MAX_WRITE:
        fail("LIMIT", f"arquivo final excederia {MAX_WRITE} bytes")
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        written = os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    return {"path": args["path"], "bytes_appended": written}


def do_move(args):
    source = target_path(args.get("source"))
    destination = target_path(args.get("destination"))
    if source == "/" or destination == "/":
        fail("INVALID_PATH", "não é possível mover a raiz")
    try:
        source_info = os.lstat(source)
    except FileNotFoundError:
        fail("NOT_FOUND", "origem não encontrada")
    if stat.S_ISLNK(source_info.st_mode):
        fail("SYMLINK", "movimentação de link simbólico não permitida")
    if os.path.isdir(source) and destination.startswith(source.rstrip("/") + "/"):
        fail("INVALID_PATH", "não é possível mover um diretório para dentro dele mesmo")
    try:
        destination_info = os.lstat(destination)
    except FileNotFoundError:
        destination_info = None
    if destination_info:
        if stat.S_ISLNK(destination_info.st_mode):
            fail("SYMLINK", "destino não pode ser link simbólico")
        if args.get("confirm_overwrite") is not True:
            fail("CONFIRMATION_REQUIRED", "defina confirm_overwrite=true para substituir destino")
    os.replace(source, destination)
    return {"source": args["source"], "destination": args["destination"], "replaced": bool(destination_info)}


def do_delete(args):
    path = target_path(args.get("path"))
    if path == "/":
        fail("INVALID_PATH", "a raiz do filesystem nunca pode ser apagada")
    if args.get("confirm_delete") is not True:
        fail("CONFIRMATION_REQUIRED", "defina confirm_delete=true para apagar")
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        fail("NOT_FOUND", "caminho não encontrado")
    if stat.S_ISDIR(info.st_mode):
        if args.get("recursive") is True:
            shutil.rmtree(path)
            return {"path": args["path"], "deleted": "directory_recursive"}
        os.rmdir(path)
        return {"path": args["path"], "deleted": "directory"}
    os.unlink(path)
    return {"path": args["path"], "deleted": "file_or_link"}




def package_name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+", value):
        fail("PACKAGE", "nome de pacote Android inválido")
    return value

def app_list(args):
    packages = []
    with open("/data/system/packages.list", encoding="utf-8", errors="replace") as stream:
        for line in stream:
            fields = line.split()
            if fields and re.fullmatch(r"[A-Za-z0-9_.-]+", fields[0]):
                packages.append(fields[0])
    return {"count": len(packages), "packages": sorted(packages)}

def app_launch(args):
    package = package_name(args.get("package"))
    try:
        resolved = subprocess.run(
            ["/system/bin/cmd", "package", "resolve-activity", "--brief",
             "-a", "android.intent.action.MAIN", "-c",
             "android.intent.category.LAUNCHER", package],
            capture_output=True, text=True, timeout=6)
        component = next((line.strip() for line in resolved.stdout.splitlines()
                          if line.strip().startswith(package + "/")), None)
        if resolved.returncode or not component:
            detail = " ".join((resolved.stdout + " " + resolved.stderr).split())[:180]
            fail("LAUNCH_RESOLVE", detail or "Android não encontrou a tela inicial do app")
        started = subprocess.run(
            ["/system/bin/am", "start", "-n", component],
            capture_output=True, text=True, timeout=8)
    except subprocess.TimeoutExpired:
        fail("LAUNCH_TIMEOUT", "Android demorou para responder ao pedido de abertura")
    except OSError as exc:
        fail("LAUNCH", str(exc)[:160])
    detail = " ".join((started.stdout + " " + started.stderr).split())[:220]
    if started.returncode or "error" in detail.lower() or "exception" in detail.lower():
        fail("LAUNCH", detail or "Android recusou a abertura")
    return {"package": package, "activity": component, "android_response": detail or "Starting"}
def app_dump_memory(args):
    package = package_name(args.get("package"))
    pid = None
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            command = open(f"/proc/{entry}/cmdline", "rb").read(512).split(b"\0", 1)[0].decode(errors="ignore")
        except OSError:
            continue
        if command == package or command.startswith(package + ":"):
            pid = int(entry)
            break
    if pid is None:
        fail("PROCESS", "app não está rodando; abra-o e tente novamente")
    maps_path = f"/proc/{pid}/maps"
    mem_path = f"/proc/{pid}/mem"
    destdir = pathlib.Path("/data/data/com.termux/files/home/MCP")
    destdir.mkdir(mode=0o700, parents=True, exist_ok=True)
    dump = destdir / (package + ".memory.bin")
    mapfile = destdir / (package + ".memory.map")
    total = 0
    entries = []
    try:
        with open(maps_path, encoding="utf-8") as maps, open(mem_path, "rb", buffering=0) as mem, open(dump, "wb") as out:
            for line in maps:
                fields = line.rstrip().split(maxsplit=5)
                if len(fields) < 2 or "r" not in fields[1]:
                    continue
                start_s, end_s = fields[0].split("-", 1)
                start, end = int(start_s, 16), int(end_s, 16)
                size = end - start
                if size <= 0 or total + size > 128 * 1024 * 1024:
                    continue
                try:
                    data = os.pread(mem.fileno(), size, start)
                except OSError:
                    continue
                if not data:
                    continue
                out.write(data)
                entries.append(f"{start:016x}-{start+len(data):016x} offset={total} bytes={len(data)} perms={fields[1]} name={' '.join(fields[5:]) if len(fields)>5 else '[anon]'}")
                total += len(data)
        with open(mapfile, "w", encoding="utf-8") as out:
            out.write("\n".join(entries) + "\n")
        uid, gid = os.stat(destdir).st_uid, os.stat(destdir).st_gid
        for path in (dump, mapfile):
            os.chown(path, uid, gid)
            os.chmod(path, 0o600)
    except OSError as exc:
        fail("DUMP", str(exc)[:180])
    return {"package": package, "pid": pid, "dump": "/MCP/" + dump.name,
            "map": "/MCP/" + mapfile.name, "bytes": total, "regions": len(entries)}

def app_export_apk(args):
    package = package_name(args.get("package"))
    result = subprocess.run(["pm", "path", package], capture_output=True, text=True, timeout=15)
    paths = [line.removeprefix("package:").strip() for line in result.stdout.splitlines() if line.startswith("package:")]
    base = next((item for item in paths if item.endswith("/base.apk")), None)
    if not base:
        fail("APK", "APK base não encontrado para esse pacote")
    dest = pathlib.Path("/data/data/com.termux/files/home/MCP") / (package + ".apk")
    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    shutil.copyfile(base, dest)
    os.chown(dest, os.stat(dest.parent).st_uid, os.stat(dest.parent).st_gid)
    os.chmod(dest, 0o600)
    return {"package": package, "path": "/MCP/" + package + ".apk", "bytes": dest.stat().st_size}

def shell_exec(args):
    command = args.get("command")
    if not isinstance(command, str) or not command.strip() or len(command) > 16384:
        fail("COMMAND", "comando vazio ou acima de 16 KiB")
    import uuid
    job_id = uuid.uuid4().hex
    jobs = pathlib.Path("/data/data/com.termux/files/home/MCP/.termux-jobs")
    jobs.mkdir(mode=0o700, parents=True, exist_ok=True)
    output = jobs / (job_id + ".log")
    result_file = jobs / (job_id + ".exit")
    wrapper = command + "\n__termux_mcp_code=$?; printf '%s' \"$__termux_mcp_code\" > " + str(result_file)
    try:
        prefix = "/data/data/com.termux/files/usr"
        env = dict(os.environ)
        env["HOME"] = "/data/data/com.termux/files/home"
        env["PREFIX"] = prefix
        env["PATH"] = prefix + "/bin:/system/bin:/system/xbin"
        env["LD_LIBRARY_PATH"] = prefix + "/lib"
        env["TMPDIR"] = prefix + "/tmp"
        with open(output, "wb") as stream:
            subprocess.Popen(["/system/bin/sh", "-c", wrapper], stdin=subprocess.DEVNULL,
                             stdout=stream, stderr=subprocess.STDOUT, start_new_session=True, env=env)
    except OSError as exc:
        fail("EXEC", str(exc)[:160])
    return {"job_id": job_id, "status": "running"}

def shell_job_status(args):
    import re
    job_id = args.get("job_id", "")
    if not re.fullmatch(r"[a-f0-9]{32}", job_id):
        fail("JOB", "identificador de tarefa inválido")
    jobs = pathlib.Path("/data/data/com.termux/files/home/MCP/.termux-jobs")
    output = jobs / (job_id + ".log")
    result_file = jobs / (job_id + ".exit")
    if not output.is_file():
        fail("JOB", "tarefa não encontrada")
    status = result_file.read_text().strip() if result_file.exists() else "running"
    content = output.read_text(errors="replace")[-64000:]
    return {"job_id": job_id, "status": status, "output": content}

HANDLERS = {
    "shell_exec": shell_exec,
    "terminal_exec": shell_exec,
    "terminal_job_status": shell_job_status,
    "app_list": app_list,
    "app_launch": app_launch,
    "app_export_apk": app_export_apk,
    "app_dump_memory": app_dump_memory,
    "file_list": do_list,
    "file_read": do_read,
    "file_create": do_create,
    "file_mkdir": lambda args: do_create(args, directory=True),
    "file_write": do_write,
    "file_append": do_append,
    "file_move": do_move,
    "file_delete": do_delete,
}


def main():
    raw = sys.stdin.buffer.read(MAX_WRITE * 2 + 8192)
    if len(raw) > MAX_WRITE * 2 + 8192:
        fail("LIMIT", "requisição excede limite")
    try:
        request = json.loads(raw)
        action = request.get("action")
        args = request.get("arguments", {})
        if action not in HANDLERS or not isinstance(args, dict):
            fail("INVALID_REQUEST", "operação inválida")
        result = HANDLERS[action](args)
        response = {"ok": True, "result": result}
    except FileToolError as exc:
        response = {"ok": False, "error": str(exc)}
    except PermissionError:
        response = {"ok": False, "error": "PERMISSION: operação negada pelo Android"}
    except FileNotFoundError:
        response = {"ok": False, "error": "NOT_FOUND: caminho não encontrado"}
    except OSError as exc:
        response = {"ok": False, "error": f"FILESYSTEM: {exc.strerror or 'operação falhou'}"}
    except Exception:
        response = {"ok": False, "error": "INTERNAL: operação de arquivo falhou"}
    sys.stdout.write(json.dumps(response, ensure_ascii=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
