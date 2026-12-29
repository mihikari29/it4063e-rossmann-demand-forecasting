# F03-A Custody Packet Drafts and Execution Sequence

**Draft only.** This worksheet records the owner and operator actions needed before any new
Rossmann source access. It is not an approval, authorization packet, provider binding, or accepted
real WP1 preparation contract. Do not place the placeholder packet at the fixed execution path.

## Current gate state

On 2026-12-29 the owner, Nguyễn Gia Minh, confirmed the narrow one-time CC-02D full-file mechanical
read/hash and development projection scope, and named the custodian and later reviewers below. The
owner also accepted the WP1 projection, exact-key scope and proposed destinations as the basis for a
reviewed real-preparation design. Neither confirmation is an executable packet or a waiver of the
remaining source, review, binding, loading, L4, STL and findings-release gates.

The owner named Nguyễn Gia Minh as custodian (actual principal `kurumi\minh`, runtime username
`Minh`, host `Kurumi`). A local identity preflight observed `whoami` as `kurumi\minh`, `getpass.getuser()` as
`Minh`, and hostname `Kurumi`; this is a current runtime match, not signed or out-of-band identity
evidence. The owner named Nguyen Trung Hieu to independently verify a generated development bundle
and receipt, and Pham Le Minh Quang to approve exact-hash binding and later provider access. Their
direct confirmations through the stated trusted team channel have not been recorded here.

The current F03-A worktree is uncommitted at `d2aaf6152ce99e22aa1a4472f376a92dd5d0a160`.
CC-02D requires an exact clean execution commit approved by the owner. The locked dependency
identity is `uv.lock` SHA-256
`16d76d6ffca3848e6af5f7ab838bc16c6b88d18b1af0097e5a3c216fe7e36ad0`; it is not an execution
approval.

## CC-02D Stage A packet draft: STL input preparation

The fixed source is `data/raw/rossmann/train.csv`, with the documented reference identity 38,057,952
bytes and SHA-256
`f6e4597c142d7d909a13d53b68a8e85c00b9a4c7b5ff40adbb37d6829cc1f4cc`. These are documentation
identities; no local source bytes were checked for this draft.

The following is the exact packet shape defined by CC-02D. Every angle-bracket value is an
unresolved placeholder; this JSON is deliberately invalid for execution until all approval and
custody evidence has been supplied and independently checked:

```json
{
  "schema_version": 1,
  "execution_id": "<new-canonical-lowercase-uuid>",
  "custodian": {
    "name": "Nguyễn Gia Minh",
    "windows_user": "Minh",
    "host_name": "Kurumi"
  },
  "valid_until_utc": "<unexpired-iso-8601-timestamp-with-offset>",
  "procedure": {
    "commit": "<owner-approved-exact-clean-40-hex-commit>",
    "lock_sha256": "16d76d6ffca3848e6af5f7ab838bc16c6b88d18b1af0097e5a3c216fe7e36ad0"
  },
  "source_snapshot": {
    "path": "data/raw/rossmann/train.csv",
    "bytes": 38057952,
    "sha256": "f6e4597c142d7d909a13d53b68a8e85c00b9a4c7b5ff40adbb37d6829cc1f4cc"
  },
  "artifact_id": "<new-owner-approved-lowercase-artifact-id>",
  "source_lineage_reference": "<same-record-id-as-source_access_approval>",
  "custodian_preparation_authorization_reference": "<same-record-id-as-preparation_approval>",
  "provider_loading_approval_reference": "<reserved-reference-pending-later-activation>",
  "preflight_reference": "<reserved-reference-pending-later-activation>",
  "evidence": {
    "source_access_approval": {
      "record_id": "<owner-verified-record-id>",
      "sha256": "<sha256-of-final-evidence-file>"
    },
    "custody_record": {
      "record_id": "<custodian-record-id>",
      "sha256": "<sha256-of-final-evidence-file>"
    },
    "preparation_approval": {
      "record_id": "<owner-verified-record-id>",
      "sha256": "<sha256-of-final-evidence-file>"
    }
  }
}
```

The matching evidence files belong at
`data/authorizations/cc02_custodian/<execution_id>/source_access_approval.json`,
`custody_record.json`, and `preparation_approval.json`. Their contents must establish:

- **Source access approval:** named custodian; the exact full mixed `train.csv` snapshot and its
  mechanical read/hash; one-time purpose limited to preparing development `Store`/`Date`/`Sales`
  through 2015-07-03; explicit exclusion of protected-value inspection, summary, modeling, scoring,
  Phase 13 and release.
- **Custody record:** source provenance, exact snapshot identity, approved host/account and handling
  controls, as verified by the trusted operator.
- **Preparation approval:** exact clean commit and lock hash, fixed CLI, one-time execution, artifact
  ID, cutoff and three-field output contract.

The owner has explicitly approved the mechanical full-file read/hash solely for the stated projection.
Although the projection later discards dates after 2015-07-03 before parsing other row fields,
opening and hashing the source mechanically accesses protected-period bytes. The current owner
confirmation still needs the runbook's exact source-access and preparation evidence files. The
packet's `windows_user` must match runtime `getpass.getuser()` (`Minh`); custody evidence must record
and authenticate the actual Windows principal (`kurumi\minh`). The trusted operator must verify
approval evidence and actual Windows identity outside the Python checks.

After Stage A passes, the fixed command is
`scripts/prepare_cc02_development.py --execute-once` in the locked environment. The expected
immutable outputs are `data/interim/cc02_development/<artifact_id>/sales.parquet` and
`partition_manifest.json`, plus
`reports/generated/cc02_custodian/<artifact_id>/preparation_record.json`. The execution marker is
`reports/generated/cc02_custodian/execution_authorizations/<execution_id>.json`; it consumes the
one-use authorization before source access, even if preparation fails. A consumed marker is never
deleted or retried.

## WP1 exact-key metadata preparation draft

The accepted L2 membership contract requires exact observed `(Store, forecast_origin, Date)` keys
and only `Promo`, `StoreType`, `Assortment`, `StateHoliday`, and `SchoolHoliday`. Static
`StoreType`/`Assortment` must stay constant per Store. Null category values remain missing levels;
missing keyed rows are integrity errors; accepted normalizations and observed unrecognized levels
are preserved. No interactions or Sales-derived volume cohorts are allowed.

For owner review, the proposed source projection is:

| Source | Allowed projection | Documented snapshot identity |
|---|---|---|
| `data/raw/rossmann/train.csv` | `Store`, `Date`, `Promo`, `StateHoliday`, `SchoolHoliday`; classify Date before interpreting other row values; retain only approved target dates through 2015-07-03 | 38,057,952 bytes; `f6e4597c142d7d909a13d53b68a8e85c00b9a4c7b5ff40adbb37d6829cc1f4cc` |
| `data/raw/rossmann/store.csv` | `Store`, `StoreType`, `Assortment` only | 45,010 bytes; `f56bd124a2849489e6bbb5c000f5fc9640204355e316475c918ae4d089afb344` |
| Nine pinned Phase 7 development inputs | Existing accepted candidate keys and labels for exact comparison; no model fitting or forecast regeneration | Exact identities in the WP1-C loader and generated scenario manifest |

The key roster must be the complete observed L1 population, not only the three-way common-eligible
subset. It covers the three approved origins (2015-05-22, 2015-06-05 and 2015-06-19) and their sparse
target keys through 2015-07-03. `forecast_origin` comes from the validated L1 key roster. The
membership projection contains no `Sales`, `Customers`, `Open`, other Store metadata, inventory
fields or F02 synthetic fields. Directories, bytes and hashes for the two raw source files must
still be checked only after a separate WP1 execution authorization.

The pinned candidate inputs are exactly these files, with byte identities enforced by the existing
WP1-C loader:

- `data/processed/seasonal_naive/manifest.json`
- `data/processed/seasonal_naive/development_forecasts.parquet`
- `data/processed/holt_winters/manifest.json`
- `data/processed/holt_winters/development_forecasts.parquet`
- `data/processed/lightgbm/manifest.json`
- `data/processed/lightgbm/development_forecasts.parquet`
- `data/processed/lightgbm/configuration.json`
- `data/processed/model_selection/manifest.json`
- `data/processed/model_selection/model_comparison.csv`

The three accepted candidate identities are `seasonal_naive`, `holt_winters_additive_weekly` and
`global_lightgbm_gbdt_regression_l1`. Reuse the existing candidate/label validation and
`build_scenario_population` to construct the exact observed L1 key roster; preserve rows that are
not three-way common-eligible. Do not regenerate forecasts or fit a model.

The accepted fixture contract names logical payload `C/membership.parquet` but expressly does not
define a real-source archive, decoder, verifier, provider, authorization issuer or output root. A
possible real output location for owner/design review is
`data/interim/wp1_scenario_membership/<artifact_id>/C/membership.parquet` with an immutable manifest
and a separate receipt under `reports/generated/wp1_custodian/<artifact_id>/`. These locations and
the real manifest/receipt schemas are **proposals**, not accepted contracts. The synthetic fixture
verifier/provider cannot be used for this work.

Before any WP1 source read/hash, a reviewed real decoder/process design must specify bounded reads,
date-first parsing, exact membership schema, source identity checks, output inventory, one-use marker,
custody evidence and recovery behavior. Owner approval must identify the custodian and authorize
the exact source files, fields, purpose, cutoffs, clean execution commit, lock hash, output ID and
procedure. The `train.csv` approval must explicitly cover mechanical byte access to the full mixed
file while prohibiting interpretation of protected-period row values. `store.csv` requires its own
purpose/snapshot scope in the WP1 preparation record.

## Proposed WP1 preparation authorization record

No real WP1 authorization schema or executor has been accepted. This proposed owner-review shape is
not the fixed CC-02D schema, is not executable, and must not be placed at an execution path. The
procedure, identity hashes, artifact ID, execution UUID, evidence records and signatures can be
filled only after a reviewed real decoder/process design and its exact clean commit are approved.

```json
{
  "record_type": "wp1-membership-preparation-authorization-draft",
  "status": "DRAFT_NOT_EXECUTABLE",
  "authorization_id": "<owner-assigned-record-id>",
  "owner": "<owner-authenticated-identity>",
  "custodian": {
    "name": "<named-human-custodian>",
    "windows_user": "<exact-current-windows-account>",
    "host_name": "<owner-approved-host>"
  },
  "execution": {
    "execution_id": "<new-one-use-lowercase-uuid>",
    "valid_until_utc": "<unexpired-iso-8601-timestamp-with-offset>",
    "commit": "<owner-approved-exact-clean-40-hex-commit>",
    "uv_lock_sha256": "16d76d6ffca3848e6af5f7ab838bc16c6b88d18b1af0097e5a3c216fe7e36ad0",
    "reviewed_procedure_sha256": "<approved-real-decoder-and-process-design-hash>"
  },
  "purpose": "Prepare development-only exact-key metadata membership for WP1 scenario analysis",
  "sources": [
    {
      "path": "data/raw/rossmann/train.csv",
      "documented_bytes": 38057952,
      "documented_sha256": "f6e4597c142d7d909a13d53b68a8e85c00b9a4c7b5ff40adbb37d6829cc1f4cc",
      "allowed_fields": ["Store", "Date", "Promo", "StateHoliday", "SchoolHoliday"],
      "inclusive_date_cutoff": "2015-07-03",
      "handling": "Date-first classification; explicit approval for full-file mechanical read/hash; no protected-period value interpretation."
    },
    {
      "path": "data/raw/rossmann/store.csv",
      "documented_bytes": 45010,
      "documented_sha256": "f56bd124a2849489e6bbb5c000f5fc9640204355e316475c918ae4d089afb344",
      "allowed_fields": ["Store", "StoreType", "Assortment"],
      "inclusive_date_cutoff": null,
      "handling": "Static Store metadata only; separate purpose and custody scope."
    }
  ],
  "membership_contract": {
    "exact_key_fields": ["Store", "forecast_origin", "Date"],
    "metadata_fields": ["Promo", "StoreType", "Assortment", "StateHoliday", "SchoolHoliday"],
    "forecast_origins": ["2015-05-22", "2015-06-05", "2015-06-19"],
    "target_date_cutoff": "2015-07-03",
    "candidate_ids": ["seasonal_naive", "holt_winters_additive_weekly", "global_lightgbm_gbdt_regression_l1"],
    "candidate_key_source": "Exact observed L1 population returned by the accepted Phase 7 validator and build_scenario_population from the nine pinned inputs; retain all observed keys regardless of three-way eligibility.",
    "category_and_key_rules": "Preserve missing category levels and accepted normalizations; missing keyed rows are integrity errors; StoreType and Assortment are constant per Store; no interactions or Sales-derived cohorts."
  },
  "artifact": {
    "artifact_id": "<new-owner-approved-lowercase-artifact-id>",
    "membership_path": "data/interim/wp1_scenario_membership/<artifact_id>/C/membership.parquet",
    "manifest_path": "data/interim/wp1_scenario_membership/<artifact_id>/manifest.json",
    "preparation_receipt_path": "reports/generated/wp1_custodian/<artifact_id>/preparation_record.json",
    "one_use_marker_path": "reports/generated/wp1_custodian/execution_authorizations/<execution_id>.json"
  },
  "evidence": {
    "source_access_approval": "<owner-signed-record-id-and-final-file-sha256>",
    "custody_record": "<custodian-record-id-and-final-file-sha256>",
    "real_design_review": "<independent-review-record-id-and-final-file-sha256>",
    "preparation_approval": "<separate-owner-approval-record-id-and-final-file-sha256>"
  },
  "exclusions": [
    "No July 2015 target or protected-period row values are interpreted.",
    "No model fitting, forecast regeneration, Sales-derived cohorts, inventory simulation, or Phase 13 work.",
    "No provider loading, WP1 L4 run, findings release, or cloud publication is authorized by this record."
  ]
}
```

The owner accepted the proposed locations and scope as a design basis. The exact WP1 record schema,
real decoder and process still require independent design review, and final output IDs and paths
must be named by a separate one-use owner authorization before implementation. This record cannot
replace a real verifier, binding, provider, one-use enforcement or separate L4 authorization.

## Verification, binding, loading and analysis sequence

1. **Owner and custodian packet:** populate, sign and independently authenticate the exact CC-02D
   Stage A packet above, including a distinct one-time preparation approval for an owner-approved
   artifact ID and exact clean commit. Obtain the focused independent design/code review and record
   its actual disposition. For WP1, finish and independently review the real preparation design,
   then obtain its separate source, field, cutoff, output and custody approval. Keep records outside
   canonical packet paths until complete.
2. **STL preparation:** run the fixed one-use CC-02D command only after all Stage A checks pass.
   Stop after preserving the bundle and preparation receipt; do not inspect it for analysis yet.
3. **STL independent verification:** after separate owner authorization, an independent verifier
   inspects only `sales.parquet`, `partition_manifest.json` and the receipt. Verify exact 17-field
   manifest, schema, hashes, unique sorted Store/Date keys, row/store counts and
   `date_max <= 2015-07-03`.
4. **STL binding and load:** only after verification, a delegated approver binds exact Parquet,
   manifest and receipt identities and activates the provider/preflight references. A separately
   authorized loader returns the copy-safe development frame. The binding and load do not grant STL
   authority.
5. **STL execution/release:** obtain separate owner approval for robust weekly STL on that verified
   frame: period 7, 56 contiguous finite days minimum, most recent eligible segment, latest 112
   days, first three eligible Stores ascending, zeros retained, gaps/missing/non-finite values split,
   reconstruction check and unavailable-Store status. Obtain a separate findings-release approval
   before publishing component tables or figures.
6. **WP1 verification and binding:** prepare only after the real membership process has passed
   independent design review and its own exact source/custody approval. An independent verifier
   checks membership keys against the complete observed L1 roster, category completeness/domains,
   StoreType/Assortment consistency, date cutoff, row counts and byte hashes. This verifies bundle
   integrity and recorded lineage; it does not independently re-read raw sources.
   A delegated approver binds the exact WP1 manifest, membership payload and receipt. The fixture
   binding type is not a real-input binding.
7. **WP1 loading and L4 execution:** obtain explicit permission for a reviewed real provider and
   then a separate L4 run on its copy-safe membership with the existing Phase 7 development inputs.
   Report pooled and each-origin support, coverage, all declared horizons/blocks/weekdays, the five
   independent metadata dimensions, and the exact three-way common population. Preserve sparse and
   empty strata. Do not retrain, alter Phase 7, use full-source Sales cohorts, add interactions, run
   inventory simulation or inspect July outcomes. Keep the F03-A-requested MAPE treatment tied to
   the existing zero-denominator accounting; do not change its formula.
8. **Review and release:** independent Sol 6.1 review of implementation and real results remains
   required. Owner approval for findings publication is a separate gate. Cloud publication is not
   included.

## Owner inputs still missing

- The exact clean CC-02D execution commit after review, owner approval of that hash, a one-time
  artifact ID/execution UUID/expiry, and the separate preparation approval record.
- Owner/custodian evidence files and a custody record that actually satisfy CC-02D; the owner scope
  confirmation is recorded above, but no signed evidence file has been supplied or created.
- Trusted-channel confirmation/authentication from Nguyen Trung Hieu and Pham Le Minh Quang. The
  owner named their downstream roles; their direct confirmations have not been recorded.
- Identity of the independent reviewer for the CC-02D readiness re-review and WP1 real-design
  review. Nguyen Trung Hieu is named for bundle verification only; no design-review role is inferred.
- A reviewed WP1 real procedure and a separate source-access/preparation packet naming its clean
  commit, exact source identities, approved procedure, output artifact ID, evidence and expiry. The
  owner accepted the design basis only; WP1 source access remains unauthorized.
- Separate owner authorizations for verified bundle inspection, provider loading, real STL, WP1 L4
  execution and findings release after their prerequisites pass.

Until those evidence records and approvals exist, CC-02D Stage A remains NO-GO. WP1 source
preparation, Stage B verification/binding/loading, STL, WP1 L4 and findings release also remain
NO-GO. No raw Rossmann source file has been read or hashed for this task.
