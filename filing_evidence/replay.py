"""Index local source dependencies and recheck affected cases."""

from collections import defaultdict
from copy import deepcopy
from pathlib import Path

from .qualifier import Decision, local_path, qualify


class ReplayIndex:
    """An index over a fixed set of trusted cases and their candidate manifests."""

    def __init__(self, entries: list[tuple[dict, dict]], root: str | Path):
        self._root = Path(root).resolve()
        self._entries = {}
        self._dependents: dict[Path, set[str]] = defaultdict(set)
        for case, manifest in deepcopy(entries):
            key = case["case_id"]
            if key in self._entries:
                raise ValueError(f"Duplicate case: {key}")
            self._entries[key] = (case, manifest)
            receipts = manifest.get("sources") if isinstance(manifest, dict) else None
            if not isinstance(receipts, list):
                continue
            for source in receipts:
                if not isinstance(source, dict):
                    continue
                try:
                    path = local_path(self._root, source.get("path"))
                except (OSError, ValueError, RuntimeError):
                    continue
                self._dependents[path].add(key)

    def _evaluate(self, keys) -> dict[str, Decision]:
        return {key: qualify(*self._entries[key], self._root) for key in sorted(keys)}

    def full(self) -> dict[str, Decision]:
        return self._evaluate(self._entries)

    def refresh(self, previous: dict[str, Decision], changed: list[str]) -> dict[str, Decision]:
        """Reuse existing decisions and reevaluate only cases bound to changed files."""
        if previous.keys() != self._entries.keys():
            raise ValueError("Previous decisions must cover this index")
        ids = set()
        for name in changed:
            ids.update(self._dependents.get(local_path(self._root, name), ()))
        return previous | self._evaluate(ids)
