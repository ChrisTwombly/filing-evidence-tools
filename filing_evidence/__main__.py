"""Run an offline qualification or replay from the command line."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from .publication import Publisher
from .qualifier import RULE_VERSION, qualify, signature
from .replay import ReplayIndex


def _load(name: str):
    return json.loads(Path(name).read_text(encoding="utf-8"))


def _demo() -> dict:
    with TemporaryDirectory() as folder:
        root = Path(folder)
        path = root / "example.txt"
        body = b"Synthetic filing for Example Company, published 2025-03-15.\n"
        path.write_bytes(body)
        case = {
            "case_id": "example-case",
            "gates": {"publication_date": {"role": "filing", "on_or_before": "2025-03-31"}},
        }
        manifest = {
            "case_id": case["case_id"],
            "case_sha256": signature(case),
            "rule_version": RULE_VERSION,
            "claims": {"publication_date": {"proved": True, "role": "filing", "value": "2025-03-15"}},
            "sources": [{"path": path.name, "sha256": sha256(body).hexdigest(), "role": "filing"}],
        }
        index = ReplayIndex([(case, manifest)], root)
        initial = index.full()
        key = case["case_id"]
        head = json.dumps(initial[key].as_dict()).encode("utf-8")
        publisher = Publisher(root)
        receipt = publisher.publish({"decision.json": head}, {"decision.json": None}, "decision.json")
        path.write_bytes(b"Changed evidence\n")
        return {
            "initial": initial[key].as_dict(),
            "after_source_change": index.refresh(initial, [path.name])[key].as_dict(),
            "publication_receipt": receipt,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="filing-evidence")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("qualify", help="verify a candidate manifest against a trusted case")
    check.add_argument("case")
    check.add_argument("manifest")
    check.add_argument("--root", required=True)
    fingerprint = commands.add_parser("fingerprint", help="calculate the trusted case SHA-256")
    fingerprint.add_argument("case")
    commands.add_parser("demo", help="run through the tools with synthetic input")
    args = parser.parse_args(argv)
    try:
        if args.command == "qualify":
            decision = qualify(_load(args.case), _load(args.manifest), args.root)
            print(json.dumps(decision.as_dict(), indent=2))
            return 0 if decision.status == "PASS" else 1
        if args.command == "fingerprint":
            print(signature(_load(args.case)))
        else:
            print(json.dumps(_demo(), indent=2))
    except (ValueError, KeyError, TypeError, OSError) as error:
        print(f"Invalid input: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
