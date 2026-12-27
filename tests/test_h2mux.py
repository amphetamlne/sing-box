import base64
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import h2mux


class TestNative(unittest.TestCase):
    def setUp(self):
        self.item = dict(type="vless", listen="127.0.0.1", listen_port=32000,
                         transport=dict(type="ws", headers=dict(host="example.org"), path="/test"),
                         multiplex=dict(enabled=True), users=[dict(uuid="test")])
        self.pool = ["1.1.1.1", "8.8.8.8"]

    def test_profiles(self):
        data = h2mux.profiles(self.item, self.pool)
        self.assertEqual(len(data.splitlines()), len(self.pool))
        for ip, line in zip(self.pool, data.splitlines()):
            self.assertTrue(line.startswith(b"v2rayn://vless/"))
            node = json.loads(base64.urlsafe_b64decode(line.split(b"/")[-1] + b"==="))
            self.assertEqual((node["Address"], node["CoreType"], node["MuxEnabled"]), (ip, 24, True))
            self.assertEqual(node["TransportExtraObj"]["Host"], node["Sni"])
            self.assertEqual(node["AllowInsecure"], "false")

    def test_invalid(self):
        for pool in [[], self.pool[:1], self.pool * 2, ["127.0.0.1", self.pool[0]]]:
            with self.assertRaises(ValueError):
                h2mux.profiles(self.item, pool)
        self.item["multiplex"]["enabled"] = False
        with self.assertRaises(ValueError):
            h2mux.profiles(self.item, self.pool)

    def test_listener(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for addr in ["0.0.0.0", "127.0.0.1"]:
                self.item["listen"] = addr
                (root / "a.json").write_text(json.dumps(dict(inbounds=[self.item])))
                if addr == "0.0.0.0":
                    with self.assertRaises(ValueError):
                        h2mux.select(root, 32000)
                else:
                    self.assertEqual(h2mux.select(root, 32000)[2], self.item)
            (root / "b.json").write_bytes((root / "a.json").read_bytes())
            with self.assertRaises(ValueError):
                h2mux.select(root, 32000)


if __name__ == "__main__":
    unittest.main()
