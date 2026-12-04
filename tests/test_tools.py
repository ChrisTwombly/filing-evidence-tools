import gzip
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from filing_evidence import PublicationError, Publisher, ReplayIndex, RULE_VERSION, qualify, signature


class ToolTest(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.root = Path(folder)

    def example(self, key, name):
        body = b"Made-up evidence"
        (self.root / name).write_bytes(gzip.compress(body))
        digest = sha256(body).hexdigest()
        case = {"case_id": key, "gates": {
            "date": {"role": "filing", "on_or_before": "2025-03-31", "sha256": digest},
        }}
        manifest = {
            "case_id": key, "rule_version": RULE_VERSION, "case_sha256": signature(case),
            "claims": {"date": {"proved": True, "role": "filing", "value": "2025-03-15"}},
            "sources": [{"path": name, "encoding": "gzip", "role": "filing", "sha256": digest}],
        }
        return case, manifest

    def test_gate_and_trusted_fingerprint(self):
        case, manifest = self.example("a", "a.gz")
        self.assertEqual(qualify(case, manifest, self.root).status, "PASS")
        manifest["claims"]["date"]["value"] = "2025-04-01"
        self.assertIn("GATE_AFTER_CUTOFF:date", qualify(case, manifest, self.root).reasons)
        case["gates"]["date"]["on_or_before"] = "2025-05-01"
        self.assertEqual(qualify(case, manifest, self.root).reasons, ("STALE_CASE_FINGERPRINT",))

    def test_selective_matches_full_replay(self):
        index = ReplayIndex([self.example("a", "a.gz"), self.example("b", "b.gz")], self.root)
        previous = index.full()
        (self.root / "a.gz").write_bytes(gzip.compress(b"Changed"))
        incremental = index.refresh(previous, ["a.gz"])
        self.assertEqual(incremental, index.full())
        self.assertIn("SOURCE_HASH_MISMATCH:0", incremental["a"].reasons)
        self.assertIs(incremental["b"], previous["b"])

    def test_path_escape_and_protected_case(self):
        case, manifest = self.example("a", "a.gz")
        manifest["sources"][0]["path"] = "../a.gz"
        self.assertIn("UNREADABLE_SOURCE:0", qualify(case, manifest, self.root).reasons)
        case["protected"] = True
        self.assertEqual(qualify(case, manifest, self.root).reasons, ("PROTECTED_CASE",))

    def test_publication_refuses_stale_expected_digest(self):
        publisher = Publisher(self.root)
        self.assertEqual(len(publisher.publish({"head": b"first"}, {"head": None}, "head")), 64)
        with self.assertRaises(PublicationError):
            publisher.publish({"head": b"second"}, {"head": None}, "head")
        self.assertEqual((self.root / "head").read_bytes(), b"first")

    def test_process_exit_recovery(self):
        script = """import os, sys
from filing_evidence import publication as p

replace = p._replace
def exit_mid_publication(path, data):
    replace(path, data)
    if path.name == sys.argv[2]:
        os._exit(27)

p._replace = exit_mid_publication
p.Publisher(sys.argv[1]).publish(
    {"body": b"new", "head": b"pointer"}, {"body": None, "head": None}, "head"
)
"""
        for abort, expected in [("body", "rolled_back"), ("receipt.json", "committed")]:
            with self.subTest(abort=abort):
                root = self.root / abort
                proc = subprocess.run([sys.executable, "-B", "-c", script, str(root), abort], check=False)
                self.assertEqual(proc.returncode, 27)
                publisher = Publisher(root)
                self.assertEqual(publisher.recover(), expected)
                self.assertEqual(publisher.recover(), "clean")
                self.assertEqual((root / "head").exists(), expected == "committed")
                self.assertEqual((root / "body").exists(), expected == "committed")


if __name__ == "__main__":
    unittest.main()
