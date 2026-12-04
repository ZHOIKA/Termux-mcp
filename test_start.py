import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import start


class StartTests(unittest.TestCase):
    def test_sync_key_is_private_and_validated(self):
        with tempfile.TemporaryDirectory() as directory:
            parent = Path(directory) / ".config" / "termux-mcp"
            path = parent / "site-sync.token"
            parent.mkdir(parents=True)
            path.write_text("a" * 43 + "\n", encoding="ascii")
            os.chmod(path, 0o644)
            key = start.load_sync_key(path)
            self.assertEqual(key, "a" * 43)
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            self.assertEqual(os.stat(parent).st_mode & 0o777, 0o700)

    def test_sync_key_rejects_bad_content(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "site-sync.token"
            path.write_text("not-a-sync-key\n", encoding="ascii")
            with self.assertRaisesRegex(RuntimeError, "Formato"):
                start.load_sync_key(path)

    def test_endpoint_sync_uses_https_and_does_not_print_key(self):
        key = "s" * 43
        endpoint = "https://quick-123.trycloudflare.com/mcp"

        class Reply:
            status = 200
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self, limit):
                self.limit = limit
                return json.dumps({"synced": True, "endpoint": endpoint}).encode()

        class Opener:
            def open(self, request, timeout):
                self.request = request
                self.timeout = timeout
                return Reply()

        opener = Opener()
        with patch("start.urllib.request.build_opener", return_value=opener):
            self.assertTrue(start.sync_site_endpoint(endpoint, key))
        self.assertEqual(opener.request.full_url, "https://termux-connect.generoushome64.chatgpt.site/api/sync/endpoint")
        self.assertEqual(opener.request.get_method(), "POST")
        payload = json.loads(opener.request.data)
        self.assertEqual(payload, {"endpoint": endpoint, "syncKey": key})
        self.assertEqual(opener.timeout, 20)

    def test_endpoint_sync_rejects_unconfirmed_response_without_leaking_key(self):
        key = "z" * 43

        class Reply:
            status = 200
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self, limit):
                return b'{"synced":false}'

        class Opener:
            def open(self, request, timeout):
                return Reply()

        with patch("start.urllib.request.build_opener", return_value=Opener()):
            with self.assertRaisesRegex(RuntimeError, "não confirmou") as caught:
                start.sync_site_endpoint("https://quick.trycloudflare.com/mcp", key)
        self.assertNotIn(key, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
