import base64
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import oauth

class Reply:
    def reply(self, code, body, content_type="application/json"):
        self.status = code
        self.body = body
    def send_response(self, code):
        self.status = code
        self.headers = {}
    def send_header(self, key, value):
        self.headers[key] = value
    def end_headers(self):
        pass

class OAuthTests(unittest.TestCase):
    def test_authorize_generates_pairing_bound_to_request(self):
        import contextlib
        import io
        import re
        with tempfile.TemporaryDirectory() as directory, patch.object(oauth, "DB", Path(directory) / "oauth.sqlite3"):
            redirect = "https://chatgpt.com/connector/oauth/test"
            oauth.pair(redirect)
            verifier = "a" * 64
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
            args = {"client_id": oauth.CLIENT, "redirect_uri": redirect, "response_type": "code",
                    "code_challenge_method": "S256", "code_challenge": challenge, "state": "state"}
            output = io.StringIO()
            first, second = Reply(), Reply()
            with contextlib.redirect_stdout(output):
                oauth.authorize(first, args)
                key = output.getvalue().strip().split()[-1]
                oauth.authorize(second, args)
            request1 = re.search(r"name='request' value='([^']+)'", first.body.decode()).group(1)
            request2 = re.search(r"name='request' value='([^']+)'", second.body.decode()).group(1)
            oauth.check_pair(first, {"request": request1, "pair": key})
            self.assertTrue(json.loads(first.body)["valid"])
            oauth.check_pair(second, {"request": request2, "pair": key})
            self.assertFalse(json.loads(second.body)["valid"])
            oauth.approve(second, {"request": request2, "pair": key})
            self.assertEqual(second.status, 400)
            oauth.approve(first, {"request": request1, "pair": " " + key + " "})
            self.assertEqual(first.status, 303)
            oauth.approve(first, {"request": request1, "pair": key})
            self.assertEqual(first.status, 400)
            oauth.check_pair(first, {"request": request1, "pair": key})
            self.assertEqual(json.loads(first.body)["reason"], "request")

    def test_pair_code_pkce_refresh_and_revoke(self):
        from urllib.parse import parse_qs, urlsplit
        import re
        with tempfile.TemporaryDirectory() as directory, patch.object(oauth, "DB", Path(directory) / "oauth.sqlite3"):
            redirect = "https://chatgpt.com/connector/oauth/test"
            pairing = oauth.pair(redirect)
            verifier = "a" * 64
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
            args = {"client_id": oauth.CLIENT, "redirect_uri": redirect, "response_type": "code",
                    "code_challenge_method": "S256", "code_challenge": challenge, "state": "state",
                    "resource": oauth.RESOURCE, "scope": oauth.SCOPE}
            h = Reply()
            oauth.authorize(h, dict(args, redirect_uri="https://example.org"))
            self.assertEqual(h.status, 400)
            oauth.authorize(h, args)
            self.assertEqual(h.status, 200)
            req = re.search(r"name='request' value='([^']+)'", h.body.decode()).group(1)
            oauth.approve(h, {"request": req, "pair": "wrong"})
            self.assertEqual(h.status, 400)
            oauth.approve(h, {"request": req, "pair": pairing})
            self.assertEqual(h.status, 303)
            code = parse_qs(urlsplit(h.headers["Location"]).query)["code"][0]
            oauth.approve(h, {"request": req, "pair": pairing})
            self.assertEqual(h.status, 400)
            token_args = {"client_id": oauth.CLIENT, "grant_type": "authorization_code", "code": code,
                          "redirect_uri": redirect, "code_verifier": verifier, "resource": oauth.RESOURCE}
            oauth.exchange(h, dict(token_args, code_verifier="b" * 64))
            self.assertEqual(h.status, 400)
            oauth.exchange(h, dict(token_args, resource="https://example.org"))
            self.assertEqual(h.status, 400)
            oauth.exchange(h, token_args)
            self.assertEqual(h.status, 200)
            tokens = json.loads(h.body)
            self.assertTrue(oauth.valid_access(tokens["access_token"]))
            self.assertFalse(oauth.valid_access(tokens["refresh_token"]))
            oauth.exchange(h, token_args)
            self.assertEqual(h.status, 400)
            refresh = {"client_id": oauth.CLIENT, "grant_type": "refresh_token",
                       "refresh_token": tokens["refresh_token"], "resource": oauth.RESOURCE}
            oauth.exchange(h, refresh)
            self.assertEqual(h.status, 200)
            renewed = json.loads(h.body)
            oauth.exchange(h, refresh)
            self.assertEqual(h.status, 400)
            oauth.revoke()
            self.assertFalse(oauth.valid_access(renewed["access_token"]))

if __name__ == "__main__":
    unittest.main()


