"""Publish related files with digest preconditions and process-exit recovery."""

from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .qualifier import local_path


class PublicationError(RuntimeError):
    """The transaction could not be verified or safely recovered."""


def _hash(data: bytes | None) -> str | None:
    return None if data is None else sha256(data).hexdigest()


def _read(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _replace(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        staging = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            staging.unlink(missing_ok=True)
            raise
    try:
        os.replace(staging, path)
    finally:
        staging.unlink(missing_ok=True)


def _encode(data: dict) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")


class Publisher:
    """Coordinate cooperating writers under a local root and update a head file last."""

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        self.state = self.root / ".publication"

    @contextmanager
    def _lock(self):
        if self.state.resolve() != self.state:
            raise PublicationError("Publication state must be a local directory")
        self.state.mkdir(parents=True, exist_ok=True)
        with local_path(self.state, "lock").open("a+b") as stream:
            if stream.tell() == 0:
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl

                fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
            yield

    def _target(self, name: str) -> Path:
        try:
            path = local_path(self.root, name)
        except (ValueError, OSError, RuntimeError) as error:
            raise PublicationError("Invalid publication target") from error
        if path == self.state or self.state in path.parents:
            raise PublicationError("The publication state directory is reserved")
        if path != self.root / Path(name):
            raise PublicationError("Publication targets cannot use symbolic aliases")
        return path

    @staticmethod
    def _check_current(path: Path, before: str | None, after: str | None):
        if _hash(_read(path)) not in (before, after):
            raise PublicationError(f"Unexpected file version during recovery: {path.name}")

    def _recover(self) -> str:
        active_path = local_path(self.state, "active.json")
        journal_path = local_path(self.state, "journal.json")
        receipt_path = local_path(self.state, "receipt.json")
        active = _read(active_path)
        if active is None:
            return "clean"
        journal = _read(journal_path)
        if journal is None or _hash(journal).encode("ascii") != active:
            raise PublicationError("Active publication journal is missing or changed")
        try:
            rows = json.loads(journal)["files"]
            staged = [
                (
                    self._target(row["name"]),
                    None if row["before"] is None else bytes.fromhex(row["before"]),
                    bytes.fromhex(row["after"]),
                )
                for row in rows
            ]
        except (ValueError, KeyError, TypeError) as error:
            raise PublicationError("Invalid active publication journal") from error
        committed = _read(receipt_path) == active
        for path, before, after in staged:
            self._check_current(path, _hash(after) if committed else _hash(before), _hash(after))
        if not committed:
            for path, before, after in staged:
                if _hash(_read(path)) == _hash(after):
                    if before is None:
                        path.unlink()
                    else:
                        _replace(path, before)
            if any(_hash(_read(path)) != _hash(before) for path, before, _ in staged):
                raise PublicationError("Rollback contents did not verify")
        active_path.unlink()
        return "committed" if committed else "rolled_back"

    def recover(self) -> str:
        """Verify an interrupted commit or restore the exact previous bytes."""
        with self._lock():
            return self._recover()

    def publish(self, changes: dict[str, bytes], expected: dict[str, str | None], head: str) -> str:
        """Replace the specified files under a compare-and-swap contract."""
        if changes.keys() != expected.keys() or head not in changes:
            raise PublicationError("Expected digests and a designated head are required")
        order = [name for name in sorted(changes) if name != head] + [head]
        targets = {name: self._target(name) for name in order}
        paths = list(targets.values())
        if len(set(paths)) != len(paths) or any(set(path.parents).intersection(paths) for path in paths):
            raise PublicationError("Publication targets overlap")
        with self._lock():
            self._recover()
            before = {name: _read(targets[name]) for name in order}
            if any(_hash(before[name]) != expected[name] for name in order):
                raise PublicationError("Expected file digest does not match the current version")
            journal = _encode({"files": [
                {"name": name, "before": None if before[name] is None else before[name].hex(),
                 "after": changes[name].hex()}
                for name in order
            ]})
            active = _hash(journal).encode("ascii")
            receipt = local_path(self.state, "receipt.json")
            receipt.unlink(missing_ok=True)
            _replace(local_path(self.state, "journal.json"), journal)
            _replace(local_path(self.state, "active.json"), active)
            try:
                for name in order:
                    _replace(targets[name], changes[name])
                if any(_hash(_read(targets[name])) != _hash(changes[name]) for name in order):
                    raise PublicationError("New contents failed verification")
                _replace(receipt, active)
            except Exception:
                self._recover()
                raise
            self._recover()
            return active.decode("ascii")
