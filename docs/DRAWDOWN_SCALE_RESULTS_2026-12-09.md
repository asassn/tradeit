# Smaller trades after a fall: what it did

**Measured 2026-12-09** under
[`prereg/DRAWDOWN_SCALE_2026-12-09.md`](prereg/DRAWDOWN_SCALE_2026-12-09.md),
pushed at `7dfbece` before any run of the rule started. Reproduce with
`scripts/measure_armed_rules.py --set S|L1|L2 [--samples n] --arms
control,armed,armed_scale,drawdown_scale --tag 2026-12-09`; per-run rows are in
`armed_rules_*_2026-12-09.csv` beside the record. **Not a trial**: the ledger
stays at 146, nothing is promoted, and the return figures are in sample.

## Verdict, read as registered: **recommend against**

The rule did what it was built to do — it shrank the worst fall in every set
and never stranded the book in cash — but in L1 and L2 it **gave up slightly
more return than it saved in fall** (reading rule 2 fails there; rule 3 does
not fire, because no set's worst fall got deeper on the mean). Rule 4 applies:
the trade is stated below and the default is against.

## The controls reproduced the published figures

`control` gave S 4.15% / 25.06% / 1,432 trades, L1 3.86% / 12.42%, L2 8.16% /
13.76%, and plain holding L1 6.36% / 23.68%, L2 3.63% / 34.82% — the 2026-12-08
figures exactly. In L1 and L2 `armed` is identical to `control` (pyramid and
daily loss never bound there, as on 2026-12-08). In S the two armed rules
together, run for the first time, gave **4.57% / 23.38%** against 4.15% /
25.06%.

## The decisive comparison: `armed_scale` against `armed`

Percentage points; a negative ΔDD is a smaller worst fall. Rule 2 needs
ΔCAGR ≥ ΔDD in every set.

| set | armed | armed + scale | ΔCAGR | ΔDD | return lost ≤ fall saved? |
|---|---|---|---|---|---|
| S, 2003-2019 | 4.57% / 23.38% | 3.14% / 17.70% | −1.43 | −5.68 | **yes** |
| L1, 2010-2019 (mean of 4) | 3.86% / 12.42% | 2.97% / 11.57% | −0.89 | −0.85 | **no**, by 0.03 |
| L2, 2020-2025 (mean of 4) | 8.16% / 13.76% | 6.53% / 12.18% | −1.63 | −1.58 | **no**, by 0.05 |

Sharpe fell in every set: S 0.33 → 0.19, L1 0.14 → 0.03, L2 0.54 → 0.42. Per
sample, the worst fall rose in one of eight ladder runs (L2 sample 1, 10.20% →
10.83%); the registered reading is on the means.

**`drawdown_scale` alone against `control`** agrees in sign everywhere: S
−1.36 / −6.66, L1 and L2 identical to the table (the two armed rules never
bound there). The result is the rule's, not an interaction.

**Beside plain holding** (ADR-0042): with the scale, L1 is 2.97% / 11.57%
against holding's 6.36% / 23.68%; L2 is 6.53% / 12.18% against 3.63% / 34.82%.
Without it, 3.86% / 12.42% and 8.16% / 13.76%. The ladder already holds the
worst fall near half of holding's; the scale moves it a further point at about
the same cost in return.

## How often it acted

It shrank between 430 and 1,276 proposals per ladder run and 896 in S — it
was exercised everywhere, as the registration intended.

**It refused six proposals**, which the registration counts as a defect until
explained (L1 samples 2 and 3: 2 and 1; L2 samples 1 and 2: 2 and 1).
Explained: an instrumented re-run of L2 sample 1 printed both refusals as
**one-share proposals** at 71% and 59% of size, which floor to zero whole
shares. That is the shared whole-share rounding in `verdict_for_headroom`, not
a missing peak; the engine supplied the peak every time. Six one-share trades
cannot move these figures materially, and the verdict does not rest on them.

## Why it falls short — the reading, not a re-test

The halt failed because it stopped buying; this one keeps buying, so it does
not lock up. What remains is the ordinary cost of de-risking after a loss: the
book is smallest exactly when prices are lowest, and in these windows the
recoveries came soon enough that half-size entries missed about as much
gain as they avoided loss. In S, where the falls were long, the trade was
clearly favourable (5.7 points of fall for 1.4 of return). In the ladder sets
it was close to one for one.

**Not re-tuned.** A gentler cut or a later start might pass, but it would be
chosen having seen these three sets, and this reading could not judge it. The
registration says a different value is a separate proposition; it would need
new evidence, not these windows.

## Status

**Declined by the owner on 2026-12-10** (*"ok proceed to recommended next
steps"*, the first of which was to leave it off). `DrawdownScaleRule` stays in
`risk/contextual.py`, tested and not installed, and the plan reports it among
the controls that are not armed, with this record as the reason.

The recommendation, as written before the decision: **do not arm it**. The paper
book runs as it did on 2026-12-08 (pyramid and daily loss armed, no drawdown
control). If the owner arms it anyway, the wiring is the one the registration
names: `armed_rules` in `decide/runner.py`.
