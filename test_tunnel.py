import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import start_openai_tunnel as app
from terminal_ui import status


class TunnelTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.key = self.folder / "termux-mcp.key"
        self.profile = self.folder / "termux-mcp.yaml"
        self.enterContext(patch.object(app, "CONFIG", self.folder))
        self.enterContext(patch.object(app, "choose_client", return_value="client"))
        self.log = self.enterContext(patch("sys.stderr", new_callable=io.StringIO))
        self.prompt = self.enterContext(patch("getpass.getpass", return_value="sk-example"))
        self.ask = self.enterContext(patch("builtins.input", return_value="tunnel_" + "a"*32))
        self.run_client = self.enterContext(patch.object(app, "run_client"))

    def launch(self, *options):
        with patch("sys.argv", ["tunnel.py", *options]):
            return app.cli()

    def test_setup_and_restart(self):
        self.assertEqual(self.launch(), 0)
        self.assertEqual(self.key.stat().st_mode & 0o777, 0o600)
        self.profile.touch()  # created by the real client during init
        self.assertEqual(self.launch(), 0)
        self.ask.assert_called_once()
        self.prompt.assert_called_once()
        self.assertEqual([c.args[0][1] for c in self.run_client.call_args_list],
                         ["init", "doctor", "run", "doctor", "run"])
        for call in self.run_client.call_args_list:
            self.assertNotIn("sk-example", str(call.args))
            self.assertEqual(call.kwargs["env"]["CONTROL_PLANE_API_KEY"], "sk-example")
        self.assertNotIn("sk-example", self.log.getvalue())

    def test_rotation_and_diagnostics(self):
        self.profile.touch()
        self.key.write_text("sk-old")
        self.run_client.side_effect = subprocess.CalledProcessError(1, ["client", "doctor"])
        self.assertEqual(self.launch("--trocar-chave"), 1)
        self.assertEqual(self.key.read_text(), "sk-old")
        self.run_client.reset_mock(side_effect=True)
        self.assertEqual(self.launch("--diagnostico", "--trocar-chave"), 0)
        self.assertEqual(self.key.read_text(), "sk-example")
        self.run_client.assert_called_once()
        self.assertEqual(self.run_client.call_args.args[0][1], "doctor")

    def test_invalid_id(self):
        self.ask.return_value = "bad"
        self.assertEqual(self.launch(), 1)
        self.prompt.assert_not_called()
        self.run_client.assert_not_called()

    def test_colors(self):
        with patch.dict(os.environ, {"TERM": "xterm"}, clear=True):
            status("OK", "pipe")
            self.assertNotIn("\033", self.log.getvalue())
            self.log.isatty = lambda: True
            status("OK", "terminal")
            self.assertIn("\033", self.log.getvalue())
            os.environ["NO_COLOR"] = "1"
            status("OK", "plain")
            self.assertTrue(self.log.getvalue().endswith("[OK] plain\n"))


class ClientOutputTests(unittest.TestCase):
    def test_compact(self):
        stream = io.StringIO()
        program = """
import sys
print('{"level":"INFO","msg":"OnStart hook executed"}')
for _ in range(2):
    print('{"ui_url":"http://127.0.0.1:8080/ui","msg":"tunnel-client started"}')
    print('{"level":"WARN","msg":"retry tunnel_fake sk-example"}', file=sys.stderr)
print("ERROR: offline", file=sys.stderr)
sys.exit(2)
"""
        with patch("sys.stderr", stream), self.assertRaises(subprocess.CalledProcessError):
            app.run_client([app.sys.executable, "-c", program],
                           env=dict(os.environ, CONTROL_PLANE_API_KEY="sk-example"))
        result = stream.getvalue()
        self.assertEqual(result.count("retry"), 1)
        self.assertIn("offline", result)
        for item in ("OnStart", "tunnel_fake", "sk-example", "{"):
            self.assertNotIn(item, result)

    def test_startup(self):
        stream = io.StringIO()
        with patch("sys.stderr", stream), patch("subprocess.Popen") as child:
            proc = child.return_value.__enter__.return_value
            proc.stdout = ['{"ui_url":"http://127.0.0.1:8080/ui","msg":"🟢 tunnel-client started"}'] * 2
            proc.wait.return_value = 0
            app.run_client(["client", "run"], env={})
        self.assertEqual(stream.getvalue().count("PAINEL"), 1)
        self.assertEqual(stream.getvalue().count("Cliente iniciado"), 1)

    def test_verbose(self):
        with patch("subprocess.run") as run:
            app.run_client(["client", "run"], env={}, verbose=True)
            run.assert_called_once_with(["client", "run"], env={}, check=True)
