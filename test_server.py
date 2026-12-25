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
        self.assertEqual(len(names), 13)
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
