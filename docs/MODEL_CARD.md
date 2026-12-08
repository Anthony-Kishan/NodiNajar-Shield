# Model card: erosion-hazard model (v2)

All numbers below are written by the pipeline (`src/pipeline/export_shield.py`, `src/pipeline/export_evidence.py`) into `webapp/public/data/hazard.json` and `validation.json`; the web app's **Evidence** page shows the same numbers live.

## What it predicts

For every 500 m segment of both outer banks of the Jamuna at Sirajganj (264 segments), the probability of losing **at least 30 m of new land** (further inland than the bank had ever reached this season) before the end of the monsoon. Code: `src/compute/hazard_v2.py`. It is a ranking tool: the top 20% of segments is the watch list.

## Why v2 replaced v1

v1 (`src/compute/hazard.py`, still run and saved as `hazard_v1.json`) reported AUC 0.682 and Brier 0.1901 (base 0.2632) on 82 rows from 38 stretches. Testing it on the whole bank showed two problems:

1. **Selection.** The 38 stretches were picked because they moved.
2. **Bounce-back labels.** On 17 Aug 2026 the whole west bank line shifted 75.1 m toward the river and came back 95.4 m on the next pass (a water-level or threshold effect, not land). Most late-season "moves of 30 m" in v1's test were that return. A model can predict a return very well; it is not erosion.

## Data and measurement noise

* Full-bank panel (`src/compute/bankpanel.py`): bank position for every 500 m of both banks on all 8 NISAR passes, rebuilt from the saved bank lines; matches the radar engine's own stretch histories within about 15 m.
* Bank-wide shift removed per pass and bank (median change of all segments).
* Noise of one 12-day interval after that: **14.2 m** (robust, 1.4826 × MAD; 15.1 m before). The smallest change we call real at 95% is **27.9 m**, just below the 30 m threshold.

## Test

Spatial cross-validation, 5 folds of 5 km bank blocks; warnings issued at passes [2, 3], outcome = new land lost >= 30 m before the end of the monsoon season (about 60 to 85 days ahead in the test). 392 segment-warning rows, 13 of which lost new land.

| Model | AUC | Avg precision | Brier | Top 10% caught | Top 20% caught | Top 30% caught |
| --- | --- | --- | --- | --- | --- | --- |
| **Shipped: logistic regression** | 0.856 | 0.112 | 0.0317 | 3/13 | 9/13 | 13/13 |
| Challenger: boosted trees, 10 signals | 0.667 | 0.074 | 0.0349 | 2/13 | 7/13 | 10/13 |
| Base rate | 0.500 | 0.025 | 0.0327 | 0/13 | 0/13 | 0/13 |
| Rule: land lost so far | 0.892 | 0.143 | – | 7/13 | 11/13 | 13/13 |
| Rule: trend so far | 0.813 | 0.149 | – | 7/13 | 9/13 | 10/13 |

Shipped model: AUC 95% CI 0.801–0.904 (1000 bootstrap resamples); top-20% recall 95% CI 0.385–1.0; label-permutation test p = 0.005 (refit on every shuffle, same spatial folds).

### Signal selection (same spatial test, ties go to the simpler set)

| Signals | AUC | Brier | Chosen |
| --- | --- | --- | --- |
| lost_so_far_m | 0.856 | 0.0317 | yes |
| lost_so_far_m + neighbours_lost_m | 0.849 | 0.0322 |  |
| lost_so_far_m + trend_m_per_12d | 0.845 | 0.0323 |  |
| lost_so_far_m + trend_m_per_12d + neighbours_lost_m | 0.845 | 0.0327 |  |

Tested and not used: width of open water against the bank (AUC 0.422); the boosted challenger (AUC 0.667) is re-scored on every new pass and promoted only if it wins on held-out blocks.

## Season replay (only what was known on each date)

| Watch list issued | Size | Losses caught | Missed |
| --- | --- | --- | --- |
| 2026-07-12 | 35 of 173 | 7 of 8 | C037 |
| 2026-07-24 | 44 of 219 | 4 of 5 | C037 |

The miss is the Chauhali stretch with both newspaper reports: it lost land suddenly, with little loss before. Radar **detection** (the measured, confirmed retreat on the map) still saw it 23 days before one of the two reports.

## Decision replay

Crews placed on 2026-07-12; score = people living on stretches that then lost ≥ 30 m of new land (968 people in total).

| Crews | NodiNajar | Most people | Latest visible loss | Even spread |
| --- | --- | --- | --- | --- |
| 3 | 0 | 0 | 307 | 0 |
| 5 | 398 | 542 | 494 | 12 |
| 8 | 860 | 729 | 769 | 80 |

No strategy wins every row on one season; NodiNajar wins with more crews.

## Radar water masks (input quality)

| Date | Agreement | "All land" baseline | Water IoU | Water F1 | Kappa |
| --- | --- | --- | --- | --- | --- |
| 2026-08-29 | 94.1% | 67.4% | 83.4% | 0.909 | 0.866 |
| 2026-09-10 | 96.0% | 84.7% | 77.6% | 0.876 | 0.852 |

## Limits (read before using)

- One monsoon (2026), eight NISAR passes; few segments lost new land after mid-July, so the 95% intervals are wide.
- Probabilities rank the bank; read them as relative risk, not exact chances.
- The bank line follows the waterline; bank-wide shifts are removed, local water-level effects are not.
- More seasons (NISAR 2027, Sentinel-1 since 2016) are the way to a stronger learned model; the challenger is re-scored on every new pass.

## Rules

Deterministic (fixed seeds), tested (`tests/test_embankment.py`, `tests/test_shield.py`), versioned with the code. Language models never compute or change these numbers. Alerts stay fixed templates.
