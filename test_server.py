import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest.mock import patch

import root_file_helper as files
import server


class Tests(unittest.TestCase):
    def call(self, method, params=None):
        return server.dispatch({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})

    def test_initialize(self):
        self.assertEqual(self.call("initialize", {"protocolVersion": "2025-06-18"})["result"]["protocolVersion"], "2025-06-18")

    def test_list_includes_diagnostics_and_files_but_no_shell(self):
        names = {tool["name"] for tool in self.call("tools/list")["result"]["tools"]}
        self.assertEqual(len(names), 15)
        self.assertTrue({"file_list", "file_read", "file_create", "file_mkdir", "file_write", "file_append", "file_move", "file_delete"}.issubset(names))
        self.assertNotIn("shell", names)

    def test_unknown_tool_rejected(self):
        self.assertEqual(self.call("tools/call", {"name": "shell"})["error"]["code"], -32602)

    def test_notifications(self):
        self.assertIsNone(server.dispatch({"jsonrpc": "2.0", "method": "notifications/initialized"}))

    def test_file_operations_and_confirmations(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "a.txt")
            created = files.do_write({"path": path, "content": "primeiro", "confirm_overwrite": False})
            self.assertFalse(created["replaced"])
            with self.assertRaises(files.FileToolError):
                files.do_write({"path": path, "content": "segundo", "confirm_overwrite": False})
            files.do_write({"path": path, "content": "segundo", "confirm_overwrite": True})
            files.do_append({"path": path, "content": " terceiro"})
            self.assertEqual(files.do_read({"path": path})["content"], "segundo terceiro")
            dest = os.path.join(directory, "b.txt")
            files.do_move({"source": path, "destination": dest, "confirm_overwrite": False})
            with self.assertRaises(files.FileToolError):
                files.do_delete({"path": dest, "confirm_delete": False})
            files.do_delete({"path": dest, "confirm_delete": True, "recursive": False})
            self.assertFalse(os.path.exists(dest))

    def test_rejects_relative_and_root_delete(self):
        with self.assertRaises(files.FileToolError):
            files.clean_path("etc/passwd")
        with self.assertRaises(files.FileToolError):
            files.do_delete({"path": "/", "confirm_delete": True, "recursive": True})

    def test_live_log_never_contains_file_content(self):
        secret_content = "conteudo-que-nao-pode-ir-para-log"
        bearer = "bearer-token-que-nao-pode-ir-para-log-012345"
        capture = io.StringIO()
        def execute_as_test(name, args):
            return files.HANDLERS[name](args)
        with tempfile.TemporaryDirectory() as directory, patch("server.run_root_file", side_effect=execute_as_test), patch.object(server, "TOKEN", bearer):
            with contextlib.redirect_stderr(capture), contextlib.redirect_stdout(io.StringIO()) as protocol:
                result = server.execute_tool("file_write", {"path": os.path.join(directory, bearer + ".txt"), "content": secret_content, "confirm_overwrite": False})
            self.assertFalse(result["isError"])
        self.assertEqual(protocol.getvalue(), "")
        self.assertIn("file_write", capture.getvalue())
        self.assertIn("sucesso", capture.getvalue())
        self.assertNotIn(secret_content, capture.getvalue())
        self.assertNotIn(bearer, capture.getvalue())


if __name__ == "__main__":
    unittest.main()


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = server.Path(temp.name) / "MCP"
        self.enterContext(patch.object(server, "WORKSPACE", self.root))
        self.root_call = self.enterContext(patch.object(server, "run_root_file"))
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def tearDown(self):
        self.root_call.assert_not_called()

    def op(self, name, error=False, **args):
        result = server.execute_tool("file_" + name, args)
        self.assertEqual(result["isError"], error, result)
        if not error:
            return json.loads(result["content"][0]["text"])

    def test_lifecycle(self):
        path = "/MCP/a"
        self.op("mkdir", path="/MCP/docs")
        self.op("create", path=path)
        self.op("write", path=path, content="Oi", confirm_overwrite=True)
        self.op("append", path=path, content=", Davi!")
        self.op("edit", path=path, old_text="Oi", new_text="Olá", confirm_overwrite=True)
        self.assertEqual(self.op("read", path=path)["content"], "Olá, Davi!")
        self.op("move", source=path, destination="/MCP/docs/b", confirm_overwrite=False)
        self.assertEqual(self.op("list", path="/MCP/docs")["count"], 1)
        self.op("delete", path="/MCP/docs/b", confirm_delete=True)
        self.op("delete", path="/MCP/docs", confirm_delete=True)
        self.assertEqual(self.op("list", path="/MCP")["count"], 0)

    def test_guardrails(self):
        path = "/MCP/a"
        self.op("write", path=path, content="aaa", confirm_overwrite=False)
        self.op("edit", True, path=path, old_text="aa", new_text="", confirm_overwrite=True)
        self.op("edit", True, path=path, old_text="aaa", new_text="", confirm_overwrite=False)
        self.op("delete", True, path=path, confirm_delete=False)
        self.op("delete", True, path="/MCP", confirm_delete=True, recursive=True)
        self.op("move", True, source=path, destination="/outside", confirm_overwrite=False)
        (self.root / "link").symlink_to(self.root.parent)
        self.op("list", True, path="/MCP/link")
        self.op("list", True, path="/MCP/../outside")
        self.assertEqual(self.op("read", path=path)["content"], "aaa")


class DisplayTests(unittest.TestCase):
    def test_stdio_message(self):
        import subprocess
        import sys
        from terminal_events import display
        with tempfile.TemporaryDirectory() as home, contextlib.redirect_stderr(io.StringIO()) as output:
            config = server.Path(home) / ".config/tunnel-client"
            config.mkdir(parents=True)
            def call():
                request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": "terminal_message", "arguments": {"message": "Oi, Davi!\n\033"}}}
                proc = subprocess.run([sys.executable, "tunnel_stdio.py"], env=dict(os.environ, HOME=home),
                                      input=json.dumps(request)+"\n", text=True, capture_output=True,
                                      check=True, timeout=5)
                return json.loads(proc.stdout)["result"]["isError"]
            with display(config):
                self.assertFalse(call())
                self.assertEqual(output.getvalue(), "[ChatGPT] Oi, Davi!\n")
            self.assertTrue(call())
