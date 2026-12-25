#!/usr/bin/env python3
"""MCP stdio adapter for a locally controlled OpenAI Secure MCP Tunnel."""
import contextlib
import json
import sys

import server

# OAuth on the legacy public HTTP endpoint is unrelated to stdio. Access to
# this process is controlled by the local account and the tunnel configuration.
for tool in server.TOOL_DEFS:
    tool.pop("_meta", None)


def main():
    for raw in sys.stdin.buffer:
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
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
