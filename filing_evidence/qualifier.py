"""Check a manifest against a trusted case and independently rehash its evidence."""

from dataclasses import dataclass
from datetime import date
import gzip
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
from zlib import error as CompressionError

RULE_VERSION = "filing-evidence-v1"
_DIGEST = re.compile(r"[0-9a-fA-F]{64}")
_EMPTY = {"", "UNKNOWN", "AMBIGUOUS", "NULL", "NONE"}


@dataclass(frozen=True)
class Decision:
    case_id: str
    reasons: tuple[str, ...] = ()

    @property
    def status(self) -> str:
        return "PASS" if not self.reasons else "ABSTAIN"

    def as_dict(self) -> dict:
        return {"case_id": self.case_id, "status": self.status, "reasons": list(self.reasons)}


def signature(case: dict) -> str:
    """Fingerprint the full trusted case. This hash is not a digital signature."""
    payload = json.dumps(case, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return sha256(payload.encode("utf-8")).hexdigest()


def local_path(root: Path, name: str) -> Path:
    """Resolve a nonempty relative path confined to the supplied root."""
    if not isinstance(name, str) or not name:
        raise ValueError("Expected a relative path")
    path = Path(name)
    if path.anchor or ".." in path.parts or path == Path("."):
        raise ValueError("Expected a relative path beneath the root")
    root = root.resolve()
    target = (root / path).resolve()
    if root not in target.parents:
        raise ValueError("Path is outside the root")
    return target


def digest_file(path: Path, compressed: bool = False) -> str:
    opener = gzip.open if compressed else Path.open
    with opener(path, "rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def _day(value: str) -> date:
    day = date.fromisoformat(value)
    if day.isoformat() != value:
        raise ValueError("Expected YYYY-MM-DD")
    return day


def _sources(root: Path, receipts: object) -> tuple[dict[str, list[str]], list[str]]:
    by_role: dict[str, list[str]] = {}
    errors = []
    if not isinstance(receipts, list) or not receipts:
        return by_role, ["NO_SOURCE_RECEIPTS"]
    for index, record in enumerate(receipts):
        if not isinstance(record, dict):
            errors.append(f"INVALID_SOURCE_RECEIPT:{index}")
            continue
        role = record.get("role")
        expected = record.get("sha256")
        encoding = record.get("encoding", "stored")
        if (not isinstance(role, str) or not role.strip() or not isinstance(expected, str)
                or not _DIGEST.fullmatch(expected) or encoding not in ("stored", "gzip")):
            errors.append(f"INVALID_SOURCE_RECEIPT:{index}")
            continue
        try:
            path = local_path(root, record.get("path"))
            if not path.is_file():
                raise OSError("Evidence file is unavailable")
            actual = digest_file(path, encoding == "gzip")
        except (OSError, ValueError, EOFError, RuntimeError, CompressionError):
            errors.append(f"UNREADABLE_SOURCE:{index}")
            continue
        if actual != expected.lower():
            errors.append(f"SOURCE_HASH_MISMATCH:{index}")
            continue
        by_role.setdefault(role, []).append(actual)
    return by_role, errors


def _check_gate(name: str, rule: object, claim: object, sources: dict[str, list[str]]) -> list[str]:
    if (not isinstance(rule, dict) or not {"equals", "on_or_before"} & rule.keys()
            or set(rule) - {"role", "equals", "on_or_before", "sha256"}
            or not all(isinstance(item, str) and item.strip() for item in rule.values())
            or "role" not in rule or ("sha256" in rule and not _DIGEST.fullmatch(rule["sha256"]))):
        return [f"INVALID_GATE_RULE:{name}"]
    if not isinstance(claim, dict) or claim.get("proved") is not True:
        return [f"UNPROVED_GATE:{name}"]
    value = claim.get("value")
    if (not isinstance(value, str) or value.strip().upper() in _EMPTY
            or claim.get("ambiguous", False) is not False):
        return [f"AMBIGUOUS_GATE:{name}"]
    errors = []
    bound = sources.get(rule["role"], [])
    if claim.get("role") != rule["role"] or len(bound) != 1:
        errors.append(f"EXPECTED_UNIQUE_SOURCE_ROLE:{name}")
    elif "sha256" in rule and bound[0] != rule["sha256"].lower():
        errors.append(f"GATE_SOURCE_HASH_MISMATCH:{name}")
    if "equals" in rule and value != rule["equals"]:
        errors.append(f"GATE_VALUE_MISMATCH:{name}")
    if "on_or_before" in rule:
        try:
            too_late = _day(value) > _day(rule["on_or_before"])
        except ValueError:
            errors.append(f"INVALID_CIVIL_DATE:{name}")
        else:
            if too_late:
                errors.append(f"GATE_AFTER_CUTOFF:{name}")
    return errors


def qualify(case: dict, manifest: dict, root: str | Path) -> Decision:
    """Admit only claims that match every declared gate and verified source role."""
    case_id = case.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        raise ValueError("Each case needs a nonempty case_id")
    if case.get("protected", False) is not False:
        return Decision(case_id, ("PROTECTED_CASE",))
    if not isinstance(manifest, dict):
        return Decision(case_id, ("INVALID_MANIFEST",))
    rules, claims = case.get("gates"), manifest.get("claims")
    if not isinstance(rules, dict) or not rules or not isinstance(claims, dict):
        return Decision(case_id, ("INVALID_GATES_OR_CLAIMS",))
    errors = []
    if manifest.get("case_id") != case_id:
        errors.append("CASE_ID_MISMATCH")
    if manifest.get("rule_version") != RULE_VERSION:
        errors.append("RULE_VERSION_MISMATCH")
    if manifest.get("case_sha256") != signature(case):
        errors.append("STALE_CASE_FINGERPRINT")
    if errors:
        return Decision(case_id, tuple(errors))
    sources, errors = _sources(Path(root), manifest.get("sources"))
    for name, rule in sorted(rules.items()):
        errors.extend(_check_gate(name, rule, claims.get(name), sources))
    return Decision(case_id, tuple(errors))
