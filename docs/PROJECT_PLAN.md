# Remaining Project Deliverables

The [proposal](PROPOSAL.md) defines the business scope and course requirements. [Progress and
results](PROGRESS.md) owns verified evidence. [Decisions](DECISIONS.md) owns accepted methods and
architecture. This roadmap describes remaining work and acceptance boundaries. It does not authorize
data access, model fitting, hosting, release or protected evaluation.

F01-R completed with `DESIGN_READY_WITH_OPEN_DECISIONS`. F01-E completed the documentation
reconciliation within its authorized scope.

## Requirements reconciliation

| Requirement group | Current evidence | Remaining acceptance |
|---|---|---|
| Business understanding | Store × Date monetary Sales, H14 decision objective, KPIs and conditional inventory semantics | Preserve assumptions and adverse outcomes in final delivery |
| Synthetic data generation | Deterministic promotion, discount, lead-time, stock and cost assumptions | Add the required weather-sensitivity, perishability and shelf-life fields through an approved versioned sidecar |
| Data dictionary | Real fields, 29 predictors and existing synthetic operational outputs | Document approved extension and later runtime fields with units, types, availability and provenance |
| Exploratory analysis | Trend, weekday/annual patterns, ACF, anomalies and group summaries | Recover or authorizedly reproduce and review original STL components, figures and manifest |
| Data cleaning and feature engineering | Source-faithful preparation and frozen point-in-time predictor contract | Preserve sparse rows, missingness, origin boundaries and accepted 29-feature order |
| Model development | Chronological three-candidate comparison, selected LightGBM and separate daily/cumulative uncertainty | Verify metadata membership and finish the approved final replay under its own protocol |
| Scenario and inventory decisions | WP1-C horizon/weekday/Store evidence and WP3-A matched baseline/forecast inventory-impact evidence | Complete approved metadata comparisons and direct matched cross-model inventory-impact analysis on common supported inputs, with explicit denominators and the accepted policy arithmetic |
| Canonical inference history | Canonical artifacts are ignored and unavailable in a fresh checkout; historical Sales is not packaged for the local application | Verify, custody and package the bounded June 19 origin history only after exact-content and redistribution approval |
| Deployment | Local FastAPI/Streamlit applications and separate offline synthetic adapters | Deploy the approved interactive Observatory and FastAPI service publicly on Vercel, with actual bounded inference and backend-linked progress |
| Monitoring | Reproduced local WP4 chronological replay and selected Phase 13 method | Complete independent WP4 review; assess origin-safe feature drift when authorized vectors exist; implement approved replay views and human-review conditions |
| Reporting and submission | Corrected report, presentation and verified private archive at an earlier analytical snapshot | Reconcile later accepted evidence, obtain instructor disposition and verify final submission package |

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
| **F03 — EDA, STL and scenarios** | F03-A reproduced pooled WP1-C metrics from pinned Phase 7 inputs and completed synthetic context EDA. Real weekly STL and metadata scenarios await the CC-02/WP1 custody, verification, binding and execution gates. F03-B cross-model inventory impacts have not started. | Purpose-specific source preparation/custody, provider loading, STL and scenario execution authorizations; separately accepted comparison protocol and stratum definitions | F03-A evidence includes the reproduced pooled comparison and synthetic context tables/figure/manifest. Full F03 acceptance still requires verified STL components, exact metadata membership, common-row scenario evidence, matched inventory impacts and independent Sol 6.1 review |
| **F04-A — Development inference artifacts** | Verify and package the June 19 LightGBM Booster, category metadata, bounded origin-safe history and future assumptions for inference; canonical history is not currently packaged for the local app | Separate model/history preparation, fitting if needed, custody, rights and exact-content release authorization | Artifact identities and hashes; origin/cutoff checks; compatible load and recursive predictions matching the approved reference; bounded Store roster and approved packaged history |
| **F04-B — Phase 13 final evaluation** | Continue the existing M4-B/C, M5–M8 chronology for July 4–31 and its independent inventory episodes | All milestones, custody, resource, independent review, development rehearsal, mechanical staging and each chronological analytical release separately authorized as specified in the [Phase 13 plan](../plans/active/phase-13-sequential-final-evaluation.md) | Immutable issue-before-reveal records; reviewed metrics, uncertainty, availability, monitoring and paired inventory evidence; complete recovery and explicit closure. Not required for the initial June-origin live inference path |
| **F05 — On-demand inference and FastAPI** | Add a bounded request contract and actual recursive inference using F04-A; preserve independent precomputed mode | Approved model/input provider, inference scope and applicable academic-integrity clearance | H1–H14 responses for allowlisted Stores; actual processing-stage events; validation, unavailability and resource bounds; model, origin and request identity; API contract and recursive leakage tests |
| **F06 — Monitoring and Observatory frontend** | Build the seven-screen React, TypeScript and Vite Observatory and connect approved services, including F05 | Approved content/profile, UI behavior and course-authorship requirements | Responsive screens; real API interaction; inventory arithmetic recomputed by existing validated logic; explicitly labelled replay; available and unavailable states; human visual acceptance |
| **F07 — Vercel deployment candidate** | Stage the two-project frontend and FastAPI production candidate, routing and approved evidence | F07-P passed; exact content/profile, rights, production plan, secrets, hosting resources, rollback and audience/window owner approval | Restricted preview works end to end; public candidate meets security, resource and functional gates; independent review and production authorization remain distinct |
| **F07-R — Independent technical and release review** | Review exact Vercel candidate, artifact/content binding, application security, external acceptance, rollback and disclosure | Named independent reviewer and owner acceptance; instructor disposition where course rules require it | Review evidence identifies the exact candidate and accepts findings; human UI acceptance and externally verified API/frontend behavior pass before production promotion |
| **F08 — Final reports, slides, archive and acceptance** | Reconcile approved final evidence and deployed capability with deliverables | Team ownership approval and instructor acceptance of the final course submission | Accurate report and slides; reproducible source and dictionary; archive integrity; demonstrated public URLs where authorized; submission receipt before the course deadline |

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
