# Bounded development scenario evidence (WP1-C)

This report reuses the exact accepted Phase 7 cached development forecasts. WP1 L4 and independent WP1 result review remain pending.

## Population

- Observed target rows: 46,830.
- Three-way common, Open=1, observed-Sales rows: 38,553.
- Distinct Stores on the pooled common population: 1,115.
- Forecast origins: 2015-05-22, 2015-06-05, 2015-06-19. Target dates end at 2015-07-03.
- Forecast availability: Seasonal Naive 46,830/46,830 raw; 38,553/38,553 eligible; Holt-Winters 46,830/46,830 raw; 38,553/38,553 eligible; LightGBM 46,830/46,830 raw; 38,553/38,553 eligible (raw target keys; eligible open-label keys).

## Pooled common-population metrics

| Candidate | MAE | RMSE | MAPE (%) | WAPE (%) | Bias (actual − forecast) | Common rows |
|---|---:|---:|---:|---:|---:|---:|
| Seasonal Naive | 1681.27 | 2416.97 | 26.27 | 23.27 | -521.88 | 38,553 |
| Holt-Winters | 1281.74 | 1708.31 | 18.37 | 17.74 | 98.04 | 38,553 |
| LightGBM | 871.06 | 1350.91 | 11.35 | 12.06 | 399.62 | 38,553 |

On this pooled population, LightGBM MAE is 48.19% lower than Seasonal Naive and 32.04% lower than Holt-Winters. This summarizes three late-spring Friday origins. On each of the three individual origins, LightGBM also has lower common-row MAE than both comparators.

## Horizon and weekday evidence

| Horizon | Common rows | Distinct Stores | Seasonal Naive MAE | Holt-Winters MAE | LightGBM MAE |
|---|---:|---:|---:|---:|---:|
| H2 | 97 | 33 | 861.88 | 879.12 | 1572.90 |
| H8 | 3,344 | 1,115 | 832.90 | 716.25 | 733.67 |
| H9 | 96 | 32 | 752.72 | 903.05 | 1707.53 |
| H10 | 3,344 | 1,115 | 1025.83 | 2341.77 | 2280.99 |

LightGBM leads both comparators on pooled MAE/RMSE/MAPE/WAPE and has lower common-row MAE at each of the three origins. Its MAE is higher than both comparators at H2 and H9 (97 and 96 rows across 33 and 32 Stores). At H8 it is slightly above Holt-Winters, and at H10 it is above Seasonal Naive. The pooled result therefore does not hold at every horizon.

The generated CSVs include origin, H1–H14, H1–H7/H8–H14, ISO weekday, and Store tables. The Friday origins map each horizon to the same weekday, so these results do not identify separate weekday or feature effects.

## Descriptive Store-level minima

Among 1,115 Stores with common rows, strict minimum-MAE counts are Seasonal Naive 1, Holt-Winters 31, LightGBM 1,083; 0 Stores have an exact tie. These are descriptive aggregates, not a routing or selection rule.

## Metadata scenarios

Promo, StoreType, Assortment, StateHoliday, and SchoolHoliday remain unsupported because no independently verified exact-key membership artifact is available. The local F03-A authorization did not supply the named-custodian records and exact one-use preparation packet required by CC-02; no real membership projection was prepared or loaded. WP1 L4 execution and independent Sol 6.1 result review remain pending. No subgroup metrics or inferred membership are reported; prior metadata-group metrics and promotion-causality claims are withdrawn from this evidence set.

## Phase 7 reconciliation and provenance

All 47,670 common-population metric rows reconcile to the pinned Phase 7 model_comparison.csv. The generated manifest records input/output hashes, environment, code identity, and command.

Seasonal Naive and Holt-Winters retain accepted legacy lineage limits. The Phase 7 plan records that the historical LightGBM manifest came from a modified worktree; this report preserves that disclosure.

## Regeneration

Required accepted artifacts are listed in data/README.md. Run this command from the repository root:

    uv run --locked python scripts/run_scenario_analysis.py

The command reads only the three pinned development_forecasts.parquet files, their accepted manifests, the pinned LightGBM configuration, the Phase 7 selection manifest, and model_comparison.csv. It reads no train.parquet, retrains no model, and evaluates no July 4–31 outcome.

## Final report and slide corrections

Remove claims of universal StoreType/Assortment superiority, promotion dominance or promotion-covariate causation, a 97-Store Sunday cohort, and a post-Sunday causal mechanism. Replace the unqualified no-leakage statement with the bounded artifact provenance above. Use H2/H9 observation and Store counts and disclose Friday-origin horizon/weekday confounding. Final PDF and PPTX remain unchanged.
