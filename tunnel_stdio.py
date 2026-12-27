#!/usr/bin/env python3
"""MCP stdio adapter for a locally controlled OpenAI Secure MCP Tunnel."""
import contextlib
import json
import sys
import time

import mcp_diagnostics as diagnostics
import server

# OAuth on the legacy public HTTP endpoint is unrelated to stdio. Access to
# this process is controlled by the local account and the tunnel configuration.
for tool in server.TOOL_DEFS:
    tool.pop("_meta", None)


def main():
    for raw in sys.stdin.buffer:
        started = time.monotonic()
        request = None
        if len(raw) > server.MAX_BODY:
            response = {"jsonrpc": "2.0", "id": None,
                        "error": {"code": -32600, "message": "Request too large"}}
        else:
            try:
                request = json.loads(raw)
            except (ValueError, UnicodeError):
                response = {"jsonrpc": "2.0", "id": None,
                            "error": {"code": -32700, "message": "Parse error"}}
            else:
                # stdout is reserved for MCP. Diagnostic logs go to stderr.
                with contextlib.redirect_stdout(sys.stderr):
                    response = server.dispatch(request)
        if response is not None:
            tool = (request.get("params", {}).get("name") if isinstance(request, dict)
                    and isinstance(request.get("params"), dict) else None)
            request_id = request.get("id") if isinstance(request, dict) else None
            try:
                serialized = json.dumps(response, ensure_ascii=False) + "\n"
                encoded_size = len(serialized.encode("utf-8"))
            except (TypeError, ValueError, UnicodeError) as exc:
                diagnostics.log("serialization_error", tool=tool, request=request_id,
                                start=started, error=exc)
                serialized = json.dumps({"jsonrpc": "2.0", "id": None,
                                         "error": {"code": -32603, "message": "Response serialization failed"}}) + "\n"
                encoded_size = len(serialized.encode("utf-8"))
            sys.stdout.write(serialized)
            sys.stdout.flush()
            diagnostics.log("stdio_response", tool=tool, request=request_id,
                            start=started, size=encoded_size)


if __name__ == "__main__":
    main()
