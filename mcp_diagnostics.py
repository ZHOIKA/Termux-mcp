"""Opt-in MCP metadata logs. Never record arguments, response bodies or exception messages."""
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone


def request_id(value):
    if type(value) is int:
        return value
    if isinstance(value, str):
        return "sha256:" + hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()[:12]
    return "invalid"


def log(event, *, tool=None, request=None, start=None, size=None, error=None):
    if os.environ.get("TERMUX_MCP_DIAGNOSTICS") != "1":
        return
    record = {"time": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
              "event": event, "tool": tool if isinstance(tool, str) and tool.isascii() and tool.replace("_", "").isalnum() and len(tool) <= 128 else "unknown",
              "id": request_id(request),
              "duration_ms": round((time.monotonic() - start) * 1000, 2) if start is not None else None,
              "response_bytes": size,
              "error_type": type(error).__name__ if error is not None else None}
    print(json.dumps(record, ensure_ascii=True), file=sys.stderr, flush=True)
