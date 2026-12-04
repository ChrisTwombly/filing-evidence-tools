# Filing Evidence Tools

Offline Python tools for checking evidence manifests, replaying affected decisions, and publishing verified files through a recoverable journal.

This package implements the qualification, replay, and publication components described in Chris Twombly's manuscript *Source-Bound Validation for Point-in-Time Financial Filings*. In that application, a caller selects an eligible original annual report using the issuer, reporting period, and historical cutoff. The qualifier then checks the selected report's evidence and returns a pass or an abstention with reasons. For example, the catalogue may list a full original, a same-day summary, and a later revision. The caller chooses the edition policy before asking the package to qualify its selection.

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

The standalone fingerprint covers the full trusted case object. It hashes compact UTF-8 JSON with sorted keys and non-ASCII characters preserved. The manuscript benchmark fingerprints a projection of the bound case fields and can recognize stored or decoded gzip bytes by matching the recorded digest. Supply the byte representation explicitly when using the standalone package.

```sh
python -m filing_evidence fingerprint case.json
python -m filing_evidence qualify case.json manifest.json --root ./evidence
```

Qualification verifies claim structure, trusted rules, and source integrity. The caller reconciles source provenance and determines whether the file supports the claim. A passing decision is conditional on that reconciliation and the trusted case definition.

## Selective replay and publication

`ReplayIndex(entries, root).full()` evaluates all cases. Pass those decisions and the complete list of modified source paths to `index.refresh(previous, changed)`. Selective replay matches a full scan when previous decisions correspond to the old snapshot, the index contains every source dependency, and inputs are stable during replay. Rebuild the index when cases, manifests, or symbolic aliases change.

`Publisher(root).publish(changes, expected, head)` accepts a mapping of relative paths to new bytes and a mapping of the same paths to prior SHA-256 digests. An expected value of `None` requires an absent file. Cooperating publishers serialize through a filesystem lock and write the designated head last. `recover()` verifies or rolls back a publication interrupted by process exit. Keep the publication directory and its journal on a trusted local filesystem. The journal can contain before and after bytes. Readers that require a consistent multi-file view should verify the digests in their own head format. These guarantees cover the cooperating processes and process-exit recovery tested here.

## Methods and references

| Manuscript topic | Source and repository entry point |
| --- | --- |
| Historical filing selection, Eqs. 1–2 | Jensen and Snodgrass, [*Temporal Data Management*](https://doi.org/10.1109/69.755613), provides the temporal database context. Filing selection is supplied by the caller. |
| Fingerprinting and qualification, Eqs. 3–9 | [NIST FIPS 180-4](https://doi.org/10.6028/NIST.FIPS.180-4) specifies SHA-256. [RFC 8785](https://www.rfc-editor.org/rfc/rfc8785) explains repeatable hashing with deterministic JSON. The package uses [Python JSON serialization](https://docs.python.org/3.13/library/json.html). [RFC 8493](https://www.rfc-editor.org/rfc/rfc8493) describes digest-based file integrity checks, and [RFC 3339 §5.6](https://www.rfc-editor.org/rfc/rfc3339#section-5.6) defines the civil-date syntax. See [qualifier.py](filing_evidence/qualifier.py). |
| Selective replay, Eqs. 10–11 | Mokhov, Mitchell, and Peyton Jones, [*Build Systems à la Carte*](https://doi.org/10.1145/3236774), give the recomputation criterion. See [replay.py](filing_evidence/replay.py). |
| Publication and restart, Eqs. 12–13 | Mohan et al., [*ARIES*](https://doi.org/10.1145/128765.128770), describe write-ahead recovery. The standalone publisher confirms a commit using its own journal and receipt format. See [publication.py](filing_evidence/publication.py). |
| Benchmark statistics, Eq. 17 | The manuscript's evaluation uses an issuer-cluster bootstrap and percentile endpoints. See [Field and Welsh](https://doi.org/10.1111/j.1467-9868.2007.00593.x), [Efron and Tibshirani](https://doi.org/10.1201/9780429246593), and [Hyndman and Fan](https://doi.org/10.1080/00031305.1996.10473566). |
