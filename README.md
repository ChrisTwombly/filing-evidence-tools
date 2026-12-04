# Filing Evidence Tools

Offline Python tools for checking evidence manifests, replaying affected decisions, and publishing verified files through a recoverable journal.

## Run the synthetic example

Python 3.11 or later is required. The runtime uses the standard library.

```sh
python -m filing_evidence demo
python -m unittest discover -s tests -v
```

The example returns a passing qualification, writes its decision to a temporary directory, changes the source, and reports an abstention on replay. Install the command-line entry point with `python -m pip install .`.

## Qualification

Keep the trusted case separate from the candidate manifest. A case declares a case ID and a set of named gates. A gate requires an exact value, an inclusive cutoff date, or both. It also selects a unique source role and can pin a specific SHA-256. A case with `"protected": true` always abstains.

```json
{
  "case_id": "example-case",
  "gates": {
    "publication_date": {"role": "filing", "on_or_before": "2025-03-31"}
  }
}
```

The manifest contains `case_id`, `case_sha256`, `rule_version` (`filing-evidence-v1`), `claims`, and `sources`. Each claim supplies a gate name as its key and an object with `proved`, `value`, and `role`. Each source receipt supplies a relative `path`, `sha256`, and `role`. Set `encoding` to `gzip` to hash decoded bytes. The default hashes stored bytes.

```sh
python -m filing_evidence fingerprint case.json
python -m filing_evidence qualify case.json manifest.json --root ./evidence
```

Qualification verifies claim structure, trusted rules, and source integrity. The caller supplies the analysis that ties a claim to the source. A passing decision is conditional on that analysis and the trusted case definition.

## Selective replay and publication

`ReplayIndex(entries, root).full()` evaluates all cases. Pass those decisions and the complete list of modified source paths to `index.refresh(previous, changed)`. Rebuild the index when cases, manifests, or symbolic aliases change. Full replay can serve as an independent check.

`Publisher(root).publish(changes, expected, head)` accepts a mapping of relative paths to new bytes and a mapping of the same paths to prior SHA-256 digests. An expected value of `None` requires an absent file. Cooperating publishers serialize through a filesystem lock and write the designated head last. `recover()` verifies or rolls back a publication interrupted by process exit. Keep the publication directory and its journal on a trusted local filesystem. The journal can contain before and after bytes. Readers that require a consistent multi-file view should verify the digests in their own head format. These guarantees cover the cooperating processes and process-exit recovery tested here.
