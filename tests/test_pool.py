import ipaddress
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import h2mux_pool as pool

PINS = ["1.1.1.1", "1.0.0.1", "8.8.8.8"]
EXTRA = ["9.9.9.9", "8.8.4.4", "4.2.2.2"]


class Refresh(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state = Path(directory.name)
        self.path = self.state / "nodes.txt"
        inbound = dict(multiplex=dict(enabled=True), users=[dict(uuid="dummy")],
                       transport=dict(headers=dict(host="example.org"), path="/ws"))
        self.config = dict(port=1, pins=PINS, sources=["example.org"], origin="example.org")
        self.initial = pool.sb.profiles(inbound, PINS)
        self.path.write_bytes(self.initial)
        for p in (patch.object(pool.sb, "STATE", self.state),
                  patch.object(pool.sb, "select", return_value=(None, None, inbound)),
                  patch.object(pool, "networks", return_value=[]),
                  patch.object(pool, "candidates", return_value=[[ip] for ip in EXTRA]),
                  patch.object(pool, "test_engine", return_value=set(PINS + EXTRA))):
            p.start()
            self.addCleanup(p.stop)

    def test_dry_run_and_idempotency(self):
        pool.refresh(self.config, False)
        self.assertEqual(self.path.read_bytes(), self.initial)
        pool.refresh(self.config, True)
        inode = self.path.stat().st_ino
        self.assertEqual(pool.current_ips(self.path.read_bytes()), PINS + EXTRA)
        pool.refresh(self.config, True)
        self.assertEqual(self.path.stat().st_ino, inode)
        self.assertEqual((self.state / "previous.txt").read_bytes(), self.initial)

    def test_fail_closed(self):
        for result in [set(), set(PINS), set(EXTRA), set(PINS + EXTRA[:2])]:
            pool.test_engine.return_value = result
            with self.assertRaises((ValueError, RuntimeError)):
                pool.refresh(self.config, True)
            self.assertEqual(self.path.read_bytes(), self.initial)
        pool.networks.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            pool.refresh(self.config, True)
        self.assertEqual(self.path.read_bytes(), self.initial)

    def test_external_change(self):
        self.path.write_bytes(pool.sb.profiles(pool.sb.select()[2], PINS[::-1]))
        with self.assertRaises(ValueError):
            pool.refresh(self.config, True)

    def test_expand_preserve_and_fail_closed(self):
        self.config.update(dynamic_min=5, dynamic_max=7)
        extra = EXTRA + ["4.2.2.3", "9.9.8.1", "4.1.1.2", "8.8.5.5", "4.1.1.3"]
        groups = [extra[:3], extra[3:6], extra[6:] + [extra[0]]]
        pool.candidates.return_value = groups
        pool.test_engine.return_value = set(PINS + extra)
        pool.refresh(self.config, True)
        data = self.path.read_bytes()
        ips = pool.current_ips(data)
        self.assertEqual(ips[:3], PINS)
        self.assertEqual(len(set(ips)), 10)
        pool.candidates.return_value = [g[::-1] for g in groups[::-1]]
        pool.refresh(self.config, True)
        self.assertEqual(self.path.read_bytes(), data)
        pool.test_engine.return_value.remove(ips[4])
        pool.refresh(self.config, True)
        after = pool.current_ips(self.path.read_bytes())
        self.assertEqual([i for i in range(10) if ips[i] != after[i]], [4])
        pool.test_engine.return_value = set(PINS + extra[:5])
        pool.refresh(self.config, True)
        data = self.path.read_bytes()
        self.assertEqual(len(pool.current_ips(data)), 8)
        pool.test_engine.return_value.remove(extra[0])
        with self.assertRaises(ValueError):
            pool.refresh(self.config, True)
        self.assertEqual(self.path.read_bytes(), data)

    def test_limits(self):
        for low, high in [(3, 7), (5, 8), (7, 5)]:
            with self.assertRaises(ValueError):
                pool.stable_pool([], set(), [], low, high)

    def test_rotation(self):
        groups = [[EXTRA[0], "9.9.9.8"], [EXTRA[1]], [EXTRA[2]]]
        good = set(sum(groups, []))
        self.assertEqual(pool.choose(groups, good, 0), EXTRA)
        self.assertEqual(pool.choose(groups, good, 1)[0], "9.9.9.8")
        self.assertEqual(pool.choose(groups, set(EXTRA), 1), EXTRA)


class DNS(unittest.TestCase):
    def test_filter(self):
        ranges = [ipaddress.ip_network(ip + "/32") for ip in PINS + EXTRA]
        with patch.object(pool.socket, "getaddrinfo") as dns:
            dns.return_value = [(None, None, None, None, (ip, 443))
                                for ip in ["127.0.0.1", "2.2.2.2", EXTRA[0], EXTRA[0]]]
            self.assertEqual(pool.candidates(["example.org"], PINS, ranges), [[EXTRA[0]]])
            dns.return_value = []
            with self.assertRaises(ValueError):
                pool.candidates(["example.org"], PINS, ranges)


if __name__ == "__main__":
    unittest.main()
