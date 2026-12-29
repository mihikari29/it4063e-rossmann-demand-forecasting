# Vercel Observatory and Public Course Demonstration

**Target architecture accepted; implementation, cloud preview and production release remain gated.**
The owner-confirmed objective and supersession record are in
[ADR-031](../../docs/DECISIONS.md#adr-031--vercel-observatory-and-bounded-on-demand-forecasting).
This plan records the application profile and release acceptance. The
[project plan](../../docs/PROJECT_PLAN.md) is the single source for course work-package order.

## Objective

Deliver a public, interactive Rossmann Analytics Observatory and a separately reachable FastAPI
service through two Vercel projects after the exact content and production candidate pass their
release gates. Use a React, TypeScript and Vite frontend. Preserve a separate precomputed mode and
actual on-demand inference.

The seven proposed screens are Overview, Data Explorer, EDA Explorer, Forecast Lab, Model Comparison,
Inventory Simulator and Monitoring Center. Screens use supported services and clearly identify
evidence populations, assumptions, unavailable values and historical replay status. Interface
animation follows actual backend execution events.

## Existing foundation and status

The controlled synthetic bundle and its provider, typed services, separate FastAPI adapter and
Streamlit dashboard are integrated. The integrated correction's independent Sol 6.1 acceptance is
recorded in [PR #56](https://github.com/mihikari29/it4063e-rossmann-demand-forecasting/pull/56).
That earlier synthetic application profile has formal Milestone B closeout pending. The local WP5-B
release candidate remains outside main and has outstanding independent review findings about
candidate verification, filesystem containment and deployment staging/readiness. These facts do not
establish Observatory implementation or public delivery.

The exact synthetic fixture and local profile are governed by the
[controlled synthetic release contract](../../docs/PUBLIC_DEMO_RELEASE_CONTRACT.md). That contract
continues to describe a private offline fixture with authored paths and illustrative bands. It is
not a trained model, canonical Rossmann forecast, empirical uncertainty result or approved hosted
release. The future Observatory needs its own typed request, output, uncertainty and provenance
contracts for each approved evidence profile.

## Bounded inference profile

The preferred canonical profile uses the verified June 19, 2015 LightGBM development model, an
explicit Store allowlist and H1–H14. The backend reuses the accepted global recursive engine and the
frozen ordered 29 predictors. The initial supported request is bounded by one allowlisted Store and
one H14 horizon. A seven-day view is a subset of the issued fourteen-day path.

| Input or output | Contract |
|---|---|
| Model | `global_lightgbm_gbdt_regression_l1`, accepted trial A and 180 rounds, with exact model, category, recipe and environment identities |
| Origin | June 19, 2015, if its fitted model and input history pass exact verification and release review |
| Historical input | Observed Sales through the origin, including closed-day zeros; absent dates remain absent; no future values |
| Future assumptions | Explicit origin-known promotion/holiday assumptions and planned Open for separate operational routing |
| Recursive features | Rebuild exact-date lags/windows from actual history plus earlier predictions from this request |
| Output | Raw and operational paths, clipping, availability reasons, uncertainty availability and artifact/request identities |
| Uncertainty | Use only the matching frozen supported calibration. Preserve sparse strata and unavailable reasons; identify unsupported transport |
| Training | No request-time training. Fitting a missing deployment artifact is a separately authorized offline operation |

No future Sales, Customers, Customers-derived values, actual future Open, outcome-derived field or
post-cutoff fit may enter the raw path. Complete raw prediction before routing known planned closure
to zero. Unknown Open remains unknown. Preserve recursive failure policy and exact model category
handling.

Canonical model and input artifacts require exact provenance, integrity, custody and redistribution
approval. If canonical release cannot be approved, a genuinely trained synthetic model is a possible
fallback after separate owner approval and instructor acceptance. Train and chronologically evaluate
it using artificial data, independently calibrate uncertainty where supported, and label it clearly
as a synthetic-model demonstration. Existing authored synthetic paths and fixed bands do not meet
this fallback contract.

## Inventory and monitoring views

Inventory controls recalculate target, safety buffer and replenishment amounts through existing
validated policy arithmetic. Preserve the accepted lead/review/protection timing, signed cumulative
uncertainty, unavailable states, monetary basis and finite H14 episode accounting. A full paired
simulation uses synthetic or separately authorized demand inputs and freezes targets before demand
is revealed. Profile-specific outputs must identify their supported assumptions and policy identity.

The Monitoring Center initially exposes the approved historical development replay. It identifies
the replay dates, candidate, eligible population, denominators, source coverage and unavailable
feature-drift inputs. A later Phase 13 replay uses its own accepted chronological procedure, only
after its independent custody and release gates. Monitoring graphics never label a static example as
observed execution or model drift.

## Vercel proof of concept

F07-P is an early, separately authorized proof of concept using reviewed wholly artificial content.
It does not publish canonical history, models or final-period outcomes. If model loading is needed,
use a separately identified synthetic-trained probe model under its own fitting authorization; an
authored output fixture is not inference evidence. The proof tests runtime dependencies and the
bounded inference interface planned for release, not Rossmann accuracy or canonical-model parity.

Measure and record:

- Locked-reference Python Linux import, native LightGBM/OpenMP compatibility and verified loading
  of the identified artificial probe model.
- Recursive prediction parity, feature order, model/category identity and explicit unavailable states.
- The actual streamed event sequence for request validation, completed horizons, routing and any
  requested inventory work. A failed or interrupted request must not appear completed.
- Uncompressed Function bundle size, cold/warm load and inference latency, peak memory, concurrency,
  request/response limits and the intended Vercel plan's limits.
- Frontend deep-link routing, API CORS/origin behavior, deployment preview access, error handling,
  rate and resource bounds, logging and rollback rehearsal.

If streaming or another required limit fails, record the limitation and obtain an accepted design
decision before depending on a different job or progress architecture. Passing a synthetic proof of
concept establishes no Rossmann analytical accuracy or release rights.

## Release and acceptance gates

| Gate | Required evidence |
|---|---|
| Content and data rights | Exact bundle/profile, model and input identities, source and derived-content rights, no secret or protected outcome, owner approval |
| Scientific correctness | Frozen 29-feature recipe, origin-safe history, future assumption availability, recursive parity, honest uncertainty and inventory semantics |
| Platform feasibility | F07-P native-runtime and resource measurements fit the approved service plan |
| Application behavior | Two-project API/frontend preview has bounded real requests, no mocked success paths, actual processing events and supported user-driven recomputation |
| Security and reliability | Independent review, authentication/protection decisions, strict validation, least-content packaging, rate/concurrency bounds, sanitized logs, failure states and rollback plan |
| Human acceptance | Named independent reviewer accepts the exact candidate; team visually tests real interactions and reconciles intended audience and hosting window |
| Production authorization | Owner approves exact content and pin, two services, hosting/plan, audience/window and release operation after instructor/course disposition |
| External acceptance | API and frontend URLs are reachable, integration and error behavior pass, content pin matches, and rollback/shutdown procedure is verified |

ADR-024's localhost boundary remains active until production authorization. A restricted cloud
preview is also a cloud operation and needs its own specific authorization. Do not place protected
July outcomes in either application. Do not infer artifact redistribution authority from local
availability, a hash, a fixture binding or a deployment build. No public listener, Vercel project,
purchase, domain or deployment is authorized by this plan.

Retire the existing Hugging Face static portal only after successful Vercel replacement and separate
owner authorization. The current portal does not establish live FastAPI behavior or on-demand model
inference.

## Independent course and analytical dependencies

Vercel Observatory implementation does not automatically close the existing synthetic Milestone B
or its WP5-B review finding. Record any such closeout only against the exact implementation and review
criteria for that scope. WP1 metadata scenarios, F04-B protected final evaluation, real historical
Sales packaging, feature-drift vectors, STL evidence and academic-integrity disposition each retain
their own plans or approvals. Course execution must retain human team understanding, review and
ownership under instructor policy.
