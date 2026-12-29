# Remaining Project Deliverables

The [proposal](PROPOSAL.md) defines the business scope and course requirements. [Progress and
results](PROGRESS.md) owns verified evidence. [Decisions](DECISIONS.md) owns accepted methods and
architecture. The owner-authorized F03–F08 task covers its bounded local implementation. It does not
authorize protected evaluation or public release of artifacts whose rights are unverified.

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
| Canonical inference history | Local F04 bundle includes the pinned June 19 Booster, static Store context and origin-censored Sales history | Public redistribution rights remain unverified; fresh checkouts do not contain the ignored bundle |
| Deployment | Local FastAPI and React/Vite applications with actual bounded inference and backend-linked progress | Vercel project identity, public artifact rights, hosted resource tests and release review are unresolved; no deployment was performed |
| Monitoring | WP4 development replay is served in the Observatory with date playback and supported metrics; feature drift is unavailable | Independent WP4 review and any origin-safe feature monitoring require applicable authorization |
| Reporting and submission | Historical report, presentation and earlier private archive remain available as prior evidence | Official template ZIPs were not found locally or in connected Drive; no refreshed PDFs or final 13.zip were generated |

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
| **F03 — EDA, STL and scenarios** | Owner-authorized local preparation through 2015-07-03 is recorded in ADR-032. F03-A robust weekly STL, observed-Sales ACF and residual review screen, and F03-B exact-key metadata/horizon/origin comparisons are implemented from local projections; F03-C runs the frozen Phase 7 candidates through matched Phase 9 synthetic inputs and the Phase 10 engine with zero uncertainty buffer under ADR-033. | The task authorization covers bounded local development fields. Protected-period analysis, changes to frozen methods, public release and independent Sol 6.1 review remain outside this authorization. | Reconciled 46,830 membership keys and 38,553 common eligible metric rows; MAPE with horizon/origin support, local STL and scenario tables with provenance; matched synthetic inventory report, figures and support counts. Independent review remains outstanding. |
| **F04-A — Development inference artifacts** | Verified and packaged the pinned June 19 LightGBM Booster, category metadata, origin-censored Store history and static Store context for local recursive inference under ADR-034. | Local inference is authorized for the bounded profile. Public model/history/metadata release and July holdout evaluation remain gated. | Pinned local bundle and manifest; request-time inference does not train, uses H1–H14 planning assumptions, recursively feeds predictions, and separates raw Sales from Open routing. Custom uncertainty/inventory results are unavailable. |
| **F04-B — Phase 13 final evaluation** | Continue the existing M4-B/C, M5–M8 chronology for July 4–31 and its independent inventory episodes | All milestones, custody, resource, independent review, development rehearsal, mechanical staging and each chronological analytical release separately authorized as specified in the [Phase 13 plan](../plans/active/phase-13-sequential-final-evaluation.md) | Immutable issue-before-reveal records; reviewed metrics, uncertainty, availability, monitoring and paired inventory evidence; complete recovery and explicit closure. Not required for the initial June-origin live inference path |
| **F05 — On-demand inference and FastAPI** | Local FastAPI preserves the saved read-only routes and adds bounded June 19 recursive inference, status/catalog/history, EDA/monitoring reads, pinned F03-C scenario impact, and newline-JSON execution progress. | Localhost only under ADR-024/034. Public artifacts, hosting, resource guarantees and independent release review remain gated. | Request validation, real feature/horizon events, OpenAPI and clear unavailable uncertainty/inventory states are implemented; 44 focused API tests pass. No training occurs in a request. |
| **F06 — Monitoring and Observatory frontend** | Seven-screen React/TypeScript/Vite local Observatory now reads supported data, STL/ACF/residual-screen, metadata and horizon/origin comparisons, synthetic context, pinned cross-model synthetic inventory impact, inference, saved inventory results and the development monitoring replay. | Local interface implementation is in scope. Any missing evidence remains unavailable; public content review and human visual acceptance are not established. | Production build passes. Inventory simulator is read-only over saved cases; request-time parameter recomputation and human visual review remain incomplete. |
| **F07 — Vercel deployment candidate** | No Vercel project was replaced or deployed. Existing F07-P is a separate artificial-only feasibility path. | Canonical model/history/metadata redistribution rights and exact project identity were not established for this candidate; preserve localhost boundary. | No preview, public listener, hosted inference, latency, concurrency or external acceptance evidence. |
| **F07-R — Independent technical and release review** | Review exact Vercel candidate, artifact/content binding, application security, external acceptance, rollback and disclosure | Named independent reviewer and owner acceptance; instructor disposition where course rules require it | Review evidence identifies the exact candidate and accepts findings; human UI acceptance and externally verified API/frontend behavior pass before production promotion |
| **F08 — Final reports, slides, archive and acceptance** | Current task did not replace the historical report/presentation or create a new archive. | The official `report.zip` and `HUST_THEME_BEAMER.zip` templates were not present in the repository/local project search or connected Drive search. | No updated final PDFs, source deck or `submission/final/13.zip` was generated. The existing PDFs/PPTX are prior evidence only; no submission or deployment URL is claimed. |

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

F07-P can begin early after its specific authorization. F02, F03 and initial F04-A evidence review
can progress alongside it under their own approvals. F04-B stays on the existing final-evaluation
protocol and does not gate June-origin deployment. F07 may prepare a preview candidate before F07-R,
but production promotion follows independent review and specific owner authorization.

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

Canonical Rossmann inference is preferred only if exact model, history, feature, uncertainty and
response content can be approved for redistribution. Local file availability and hashes identify
bytes but do not establish custody or rights. A trained synthetic model is a possible fallback after
separate owner approval and instructor acceptance. Authored demo paths, fixed bands and simulated
API examples cannot serve as trained-model inference or empirical calibration evidence.

Do not publish protected July outcomes. Do not expose a production listener, Vercel project, preview
or private artifact until its specific cloud/release authorization is effective. Security review,
resource and dependency measurements, external acceptance, rollback and human visual review remain
required. Retire the static Hugging Face portal only after its successful replacement and separate
authorization.

## Existing project gates

The [WP1 plan](../plans/active/wp1-scenario-forecast-evaluation.md) retains its separate L4 real-input
and analysis approval and independent Sol 6.1 review. The [public-demo plan](../plans/active/public-course-demo.md)
retains the offline synthetic bundle contract and records the replacement Observatory path. The
[release contract](PUBLIC_DEMO_RELEASE_CONTRACT.md) governs its exact synthetic fixture only. The
[workflow](WORKFLOW.md) governs scoped approvals, reviews, integration and handoff.

The completed analytical work, current limitations and unverified items remain in
[PROGRESS](PROGRESS.md). Independent WP1/WP4 reviews, original STL outputs, public deployment and the protected final replay remain outstanding as recorded there. The owner-reported course-development authorization is recorded in PROGRESS. F01-E completion is not deployment, phase completion or course delivery.
