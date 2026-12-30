# Remaining Project Deliverables

The [proposal](PROPOSAL.md) defines the business scope and course requirements. [Progress and
results](PROGRESS.md) owns verified evidence. [Decisions](DECISIONS.md) owns accepted methods and
architecture. ADR-035 records owner authorization for two dedicated Vercel projects and its explicit
canonical development-artifact allowlist. The official Kaggle data page labels the source **Subject
to Competition Rules**, but no applicable third-party redistribution permission has been established
for the v7 Booster, origin-censored history, Store metadata, or derived outputs. The release-manifest
owner authorization does not establish those rights. Protected evaluation remains separately
unauthorized.

F01-R completed with `DESIGN_READY_WITH_OPEN_DECISIONS`. F01-E completed the documentation
reconciliation within its authorized scope.

## Requirements reconciliation

| Requirement group | Current evidence | Remaining acceptance |
|---|---|---|
| Business understanding | Store × Date monetary Sales, H14 decision objective, KPIs and conditional inventory semantics | Preserve assumptions and adverse outcomes in final delivery |
| Synthetic data generation | Deterministic Phase 9 assumptions and verified F02 full-roster sidecar for weather sensitivity, perishability and shelf life | Keep these fields as synthetic context; do not alter the frozen predictors or Phase 9 draws |
| Data dictionary | Real fields, frozen 29 predictors, synthetic operational outputs and bounded F03/F04 inference fields | Independent review and any later authorized extensions |
| Exploratory analysis | Existing trend/weekday/annual evidence, cutoff-bounded robust weekly STL and 28-lag observed-Sales ACF plus residual review screen for Stores 1–3, exact-key metadata scenarios, and synthetic-context exploration | Independent review; bounded STL sample, descriptive ACF, review-only residual candidates and sparse groups remain explicit |
| Data cleaning and feature engineering | Source-faithful preparation and frozen point-in-time predictor contract | Preserve sparse rows, missingness, origin boundaries and accepted 29-feature order |
| Model development | Chronological three-candidate comparison, selected LightGBM and separate daily/cumulative uncertainty; F03 metadata comparisons reuse frozen candidates | Protected Phase 13 replay remains unauthorized and unverified under its own protocol |
| Scenario and inventory decisions | WP1-C and WP3-A evidence plus F03-B metadata scenarios and F03-C matched zero-buffer, point-only synthetic inventory diagnostic | Independent Sol review; no physical inventory, realized savings or nominal service claim |
| Canonical inference history | Corrected local API candidate includes the pinned June 19 Booster, static Store context and origin-censored Sales history; the exact file inventory is recorded in its release manifest | The official data page refers to Competition Rules but does not establish a redistribution grant for these files. No public upload has occurred; preserve the local candidate until an applicable rights basis is documented |
| Deployment | Dedicated `rossmann-demand-forecasting-api` and `rossmann-demand-forecasting-frontend` projects exist; corrected candidate and frontend configuration are prepared | Owner authorization covers the projects and candidate, not third-party redistribution. No Rossmann payload, URL or hosted acceptance exists |
| Monitoring | WP4 development replay is served in the Observatory with date playback and supported metrics; feature drift is unavailable | Independent WP4 review and any origin-safe feature monitoring require applicable authorization |
| Reporting and submission | Refreshed report and 20-slide Beamer presentation use the recovered official masters and current verified results; the final archive is rebuilt from the corrected v7 API candidate | No hosted URL or hosted screenshot is claimed while third-party redistribution permission for the required canonical artifacts remains unestablished; archive verification and final course acceptance remain distinct |

The exact eight module mapping and requirement sources are in the [proposal's traceability
table](PROPOSAL.md#23-assignment-requirement-traceability). Instructor-approved monetary Store-level
scope does not establish physical quantities, actual inventory or SKU-level demand. Existing accepted
forecasting and inventory methods remain in force.

## Dependency-ordered work packages

| Work package | Scope and dependencies | Required authorization | Deliverables and objective acceptance |
|---|---|---|---|
| **F01-R — Requirements review** | Reconcile course, instructor, owner and engineering scope | Completed | `DESIGN_READY_WITH_OPEN_DECISIONS`, recorded in the task handoff |
| **F01-E — Governance integration** | Superseding ADR, requirements traceability and consolidated work-package roadmap | Documentation-only execution authorized by F01-E request | Allowed documents agree; links, diff and scope checks pass. **Complete** |
| **F07-P — Vercel feasibility proof of concept** | Early Linux runtime, native LightGBM, model loading, API routing, streaming, bundle, latency and memory probe with reviewed wholly artificial inputs and, if needed, a separately identified synthetic-trained probe model | Specific restricted preview/build and artificial-content authorization; separate approval for any model fitting; applicable course-code authorship clearance | Reproducible preview report; actual synthetic-probe inference parity, event trace and resource measurements meet declared limits or produce a reviewed blocking finding. This may run in parallel after authorization |
| **F02 — Business Understanding and synthetic data** | Complete Module 1 and add weather-sensitive, perishable and shelf-life context in a versioned sidecar | Owner confirms instructor permits AI-assisted development and no separate declaration is required; owner-reported, not independently verified | Decision framing documented; full-roster sidecar, manifest and focused regressions pass; Phase 9 draws and the 29-predictor recipe remain unchanged. **Complete**
| **F03 — EDA, STL and scenarios** | Owner-authorized local preparation through 2015-07-03 is recorded in ADR-032. F03-A robust weekly STL, observed-Sales ACF and residual review screen, and F03-B exact-key metadata/horizon/origin comparisons are implemented from local projections; F03-C runs the frozen Phase 7 candidates through matched Phase 9 synthetic inputs and the Phase 10 engine with zero uncertainty buffer under ADR-033. | The task authorization covers bounded local development fields. Protected-period analysis and changes to frozen methods remain outside scope; public distribution follows ADR-035's exact allowlist and applicable external rights terms. | Reconciled 46,830 membership keys and 38,553 common eligible metric rows; MAPE with horizon/origin support, local STL and scenario tables with provenance; matched synthetic inventory report, figures and support counts. Independent scientific review remains outstanding. |
| **F04-A — Development inference artifacts** | Verified and packaged the pinned June 19 LightGBM Booster, category metadata, origin-censored Store history and static Store context for local recursive inference under ADR-034. | Local inference is authorized for the bounded profile. ADR-035 authorizes the exact listed development artifacts for public distribution; July holdout evaluation remains separately gated. | Pinned local bundle and manifest; request-time inference does not train, uses H1–H14 planning assumptions, recursively feeds predictions, and separates raw Sales from Open routing. Custom uncertainty/inventory results are unavailable. |
| **F04-B — Phase 13 final evaluation** | Continue the existing M4-B/C, M5–M8 chronology for July 4–31 and its independent inventory episodes | All milestones, custody, resource, independent review, development rehearsal, mechanical staging and each chronological analytical release separately authorized as specified in the [Phase 13 plan](../plans/active/phase-13-sequential-final-evaluation.md) | Immutable issue-before-reveal records; reviewed metrics, uncertainty, availability, monitoring and paired inventory evidence; complete recovery and explicit closure. Not required for the initial June-origin live inference path |
| **F05 — On-demand inference and FastAPI** | Local FastAPI preserves saved reads and adds bounded June 19 recursive inference, status/catalog/history, EDA/monitoring reads, F03-C evidence, inventory recalculation and NDJSON execution progress. | Owner-authorized artifact allowlist is recorded; third-party rights terms still gate public upload. | Monitoring summary and Store detail responses are bounded; focused API regressions pass; Linux model inference and inventory are verified. No request trains a model. |
| **F06 — Monitoring and Observatory frontend** | Seven-screen React/TypeScript/Vite Observatory reads forecasts, intervals, EDA, metadata, F03-C and replay evidence, performs bounded recursive inference and recalculates supported synthetic inventory outputs. | Local implementation is in scope. Public content review and hosted acceptance await rights evidence and deployment. | Production build and Playwright desktop/mobile smoke pass; inventory assumptions recalculate through the existing engine; no browser console errors. |
| **F07 — Vercel deployment candidate** | Corrected v7 API candidate and frontend are prepared for the two dedicated projects. The owner authorizes the exact candidate as their initial Production deployment. | Verify applicable written third-party redistribution terms before uploading canonical artifacts. No placeholder deployment is needed. | No Rossmann payload, Production URL, hosted inference or external acceptance evidence yet. |
| **F07-R — Targeted final release corrections** | Four release findings have been corrected and locally verified against the bounded API, request identity, Vercel configuration and Linux runtime. | Public release remains conditional on applicable written third-party redistribution terms for the exact artifacts. | Focused regressions, actual local browser, and Linux checks pass; hosted acceptance awaits public deployment. |
| **F08 — Final reports, slides, archive and acceptance** | Recovered report and HUST Beamer masters; updated 29-page report and 20-slide deck; source and demo instructions; final archive rebuilt from the corrected candidate | Verify archive checksums, clean extraction, content scope and reproducibility; course submission remains separate |

Sol is recommended for architecture, scientific and independent review work. Luna is recommended
for implementation, fixture execution and authorized deployment work. The team retains code ownership,
review and course responsibility. These recommendations do not resolve instructor policy.

## Critical path and parallel work

```text
F01-E ─┬─ F07-P ───────────────────────────────┐
       ├─ F02 / F03 ────────────────────────────┤
       └─ F04-A → F05 → F06 → F07 candidate → F07-R → F07 production → F08
                         F04-B follows its separate protected-input gates
```

F04-B stays on the existing final-evaluation protocol and does not gate June-origin inference. The
corrected API candidate and frontend are prepared locally. Vercel requires a first Production
deployment before a new project can create a Preview, and the owner has authorized direct Production
deployment of the exact candidate; no placeholder is needed. Upload and hosted acceptance remain
blocked because the official data page refers to Competition Rules without establishing
redistribution permission for the Booster, source-derived runtime inputs, or saved evidence. Do not
interpret ADR-035 or the candidate manifest's owner-authorization field as third-party permission.

The December 31, 2026, 23:59 deadline does not shorten the accepted scientific, rights, security,
authorship or release gates. If a required gate remains open, report the specific incomplete
deliverable and obtain instructor disposition rather than presenting plans or fixtures as delivery.

## Protected final-evaluation boundary

Issue and persist the complete July 3 H14 forecast before releasing July 4–17 outcomes. Issue the
July 17 block only under its separate authorized chronology, with history limited to already
released outcomes through July 17. Preserve the frozen model recipe, unvalidated Fit B transport,
two independent standing-target inventory episodes, existing uncertainty populations and
deterministic integrity/data-quality alerts. The active Phase 13 plan owns each implementation,
custody, rehearsal, resource, release and closure gate.

The Observatory's initial on-demand model is the verified June 19 development model and does not
consume July outcomes. Its presence grants no access to or publication of June artifacts, real
history or protected results. A new provider must enforce the approved roster, feature availability,
data cutoff and exact artifact binding.

## Release and evidence limits

ADR-035 records owner authorization for its exact June 19 development artifact allowlist to the two
named Rossmann Vercel projects. It excludes raw source files and protected July outcomes. The owner
also authorizes direct initial Production deployment of the exact candidate. The official Kaggle
data page labels its license **Subject to Competition Rules**, and no applicable
third-party redistribution grant for the fitted model, origin-censored Sales history, Store metadata,
or saved outputs has been established. No Rossmann payload has been hosted, and no public URL or
hosted acceptance result exists. Do not upload the affected canonical artifacts until their rights
are established. No existing project may be repurposed; no purchase or protected-outcome access is
authorized. Preserve the disclosed limitations and rollback behavior.

## Existing project gates

The [WP1 plan](../plans/active/wp1-scenario-forecast-evaluation.md) retains its separate L4 real-input
and analysis approval and independent Sol 6.1 review. The [public-demo plan](../plans/active/public-course-demo.md)
retains the offline synthetic bundle contract and records the replacement Observatory path. The
[release contract](PUBLIC_DEMO_RELEASE_CONTRACT.md) governs its exact synthetic fixture only. The
[workflow](WORKFLOW.md) governs scoped approvals, reviews, integration and handoff.

The completed analytical work, current limitations and unverified items remain in
[PROGRESS](PROGRESS.md). Independent analytical/release reviews, public deployment and the protected final replay remain outstanding as recorded there. The owner-reported course-development authorization is recorded in PROGRESS. F01-E completion is not deployment, phase completion or course delivery.
