"""Fila temporária privada entre o servidor stdio e o terminal do túnel."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import uuid

from terminal_ui import status


def clean(text):
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())[:240]


def listen(queue, stop):
    labels = {"message": ("ChatGPT", 35), "ok": ("MCP", 32), "error": ("ERRO", 31)}
    while not stop.wait(0.1):
        for item in queue.glob("*.pending"):
            try:
                kind, text = json.loads(item.read_bytes())
                if not isinstance(text, str) or not clean(text):
                    continue
                label, color = labels[kind]
                status(label, clean(text), color)
                item.rename(item.with_suffix(".shown"))
            except (ValueError, TypeError, KeyError, OSError):
                pass
            finally:
                item.unlink(missing_ok=True)


@contextmanager
def display(folder):
    import fcntl
    pointer = folder / "events.active"
    with (folder / "events.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Já existe uma sessão do túnel aberta.") from None
        with tempfile.TemporaryDirectory(dir=folder, prefix="events-") as directory:
            queue = Path(directory)
            stop = threading.Event()
            worker = threading.Thread(target=listen, args=(queue, stop), daemon=True)
            pointer.unlink(missing_ok=True)
            pointer.symlink_to(queue)
            worker.start()
            try:
                yield
            finally:
                pointer.unlink(missing_ok=True)
                stop.set()
                worker.join()


def notify(kind, text):
    pointer = Path.home() / ".config/tunnel-client/events.active"
    try:
        queue = pointer.readlink()
        if queue.parent != pointer.parent or not queue.name.startswith("events-"):
            return False
        tmp = queue / uuid.uuid4().hex
        event = tmp.with_suffix(".pending")
        ack = tmp.with_suffix(".shown")
        try:
            with tmp.open("x") as stream:
                json.dump([kind, clean(text)], stream)
            os.replace(tmp, event)
            deadline = time.monotonic() + 1
            while time.monotonic() < deadline:
                if ack.exists():
                    return True
                time.sleep(0.02)
            return False
        finally:
            for path in (tmp, event, ack):
                path.unlink(missing_ok=True)
    except OSError:
        return False
