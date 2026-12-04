import unittest
from unittest.mock import patch
import server

class Tests(unittest.TestCase):
    def call(self,method,params=None):
        return server.dispatch({"jsonrpc":"2.0","id":1,"method":method,"params":params or {}})
    def test_initialize(self):
        self.assertEqual(self.call("initialize",{"protocolVersion":"2025-06-18"})["result"]["protocolVersion"],"2025-06-18")
    def test_list(self):
        self.assertEqual(len(self.call("tools/list")["result"]["tools"]),5)
    def test_unknown(self):
        self.assertEqual(self.call("tools/call",{"name":"shell"})["error"]["code"],-32602)
    def test_no_arguments(self):
        self.assertEqual(self.call("tools/call",{"name":"adb_devices","arguments":{"command":"id"}})["error"]["code"],-32602)
    def test_notifications(self):
        self.assertIsNone(server.dispatch({"jsonrpc":"2.0","method":"notifications/initialized"}))
    @patch("server.shutil.which",return_value=None)
    def test_adb_missing(self,_):
        self.assertTrue(self.call("tools/call",{"name":"adb_devices"})["result"]["isError"])
if __name__ == "__main__":
    unittest.main()
