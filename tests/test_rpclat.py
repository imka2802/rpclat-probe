import json
import tempfile
import unittest
from pathlib import Path

from rpclat import probe, store


def make_transport(responses):
    calls = []

    def transport(url, payload, timeout):
        calls.append((url, json.loads(payload.decode("utf-8")), timeout))
        outcome = responses.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return json.dumps(outcome).encode("utf-8")

    transport.calls = calls
    return transport


class LoadEndpointsTest(unittest.TestCase):
    def test_bare_url_uses_host_label(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "endpoints.txt"
            path.write_text("# pool\nhttps://rpc.internal:8545\n", encoding="utf-8")
            endpoints = probe.load_endpoints(path)
        self.assertEqual(endpoints[0].label, "rpc.internal:8545")

    def test_label_and_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "endpoints.txt"
            path.write_text("local http://127.0.0.1:8545\n", encoding="utf-8")
            endpoints = probe.load_endpoints(path)
        self.assertEqual(endpoints[0].url, "http://127.0.0.1:8545")
        self.assertEqual(endpoints[0].label, "local")

    def test_empty_file_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "endpoints.txt"
            path.write_text("\n# nothing here\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                probe.load_endpoints(path)


class ParseBlockNumberTest(unittest.TestCase):
    def test_hex_quantity(self):
        self.assertEqual(probe.parse_block_number("0x10"), 16)

    def test_non_quantity(self):
        self.assertIsNone(probe.parse_block_number("pending"))
        self.assertIsNone(probe.parse_block_number(None))


class PercentileTest(unittest.TestCase):
    def test_empty(self):
        self.assertIsNone(probe.percentile([], 0.5))

    def test_single_sample(self):
        self.assertEqual(probe.percentile([7.0], 0.95), 7.0)

    def test_upper_tail(self):
        self.assertEqual(probe.percentile([1, 2, 3, 4, 5], 0.95), 5)


class ProbeEndpointTest(unittest.TestCase):
    def test_mixed_samples(self):
        transport = make_transport([
            {"jsonrpc": "2.0", "id": 1, "result": "0x64"},
            probe.ProbeError("boom"),
            {"jsonrpc": "2.0", "id": 1, "result": "0x65"},
        ])
        report = probe.probe_endpoint(
            probe.Endpoint("local", "http://127.0.0.1:8545"),
            samples=3,
            transport=transport,
        )
        self.assertEqual(report.ok_count, 2)
        self.assertEqual(report.error_count, 1)
        self.assertEqual(report.head_block, 0x65)
        self.assertIsNotNone(report.median_latency)

    def test_rpc_error_payload(self):
        transport = make_transport([{"jsonrpc": "2.0", "id": 1, "error": {"code": -32000}}])
        with self.assertRaises(probe.ProbeError):
            probe.rpc_call("http://127.0.0.1:8545", transport=transport)

    def test_block_lag(self):
        fast = probe.EndpointReport("fast", "http://a", [probe.Sample(1.0, 100)])
        slow = probe.EndpointReport("slow", "http://b", [probe.Sample(1.0, 97)])
        self.assertEqual(probe.block_lag([fast, slow]), {"fast": 0, "slow": 3})


class StoreTest(unittest.TestCase):
    def test_record_and_read(self):
        report = probe.EndpointReport("local", "http://127.0.0.1:8545", [probe.Sample(2.5, 12)])
        with tempfile.TemporaryDirectory() as tmp:
            connection = store.connect(Path(tmp) / "runs.sqlite3")
            run_id = store.record_run(connection, [report], "2024-01-01T00:00:00+00:00")
            self.assertEqual(run_id, 1)
            self.assertEqual(store.latest_blocks(connection), {"local": 12})
            connection.close()

    def test_recent_errors_newest_first(self):
        samples = [probe.Sample(1.0, 5), probe.Sample(None, None, "timeout")]
        report = probe.EndpointReport("local", "http://127.0.0.1:8545", samples)
        with tempfile.TemporaryDirectory() as tmp:
            connection = store.connect(Path(tmp) / "runs.sqlite3")
            store.record_run(connection, [report], "2024-01-02T00:00:00+00:00")
            self.assertEqual(store.recent_errors(connection), [("local", "timeout")])
            connection.close()
