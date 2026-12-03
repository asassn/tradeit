# Pre-registration — does shorting the most volatile stocks pay? Trial 146.

**Registered 2026-12-03, on the owner's approval ("Yes, approve it"), including
the reversal of §37's stop rule argued below.** Drafted 2026-12-02 as
`DRAFT_SHORT_VOLATILE_2026-12-02.md` (`d6b44ca`). This commit is pushed
**before the strategy is coded and before any backtest of it is run**; the code
follows in a separate commit, also pushed before the first run.

The only changes from the draft are this header and the section "Fixed before
coding" at the end, which pins every implementation choice that could otherwise
be made after seeing a result. No criterion, threshold, window, universe or arm
changed.

## Why this one, out of everything the short side could test

The short side is the one line ADR-0040 leaves open that costs nothing. The
backtester and paper book can now carry a short (`SHORT_SIDE_DESIGN.md` §5–§6),
so the question is which short to ask about first. The record answers it:

* **Volatility is the only signal that has passed out of sample** on this
  corpus, twice: §26 on 2010–2019 and §35 on 2020–2025 (IC −0.137, t −3.32).
  The relationship is negative, so it is a statement about **both ends**: the
  calmest stocks did better than their universe, and the most volatile did
  worse. Every test so far has used only the first half, by buying.
* **Buying the calm end did not pay** (§37): a calm book lost to a random one
  in every sample. Its diagnostics suggested two reasons — the calmest names
  looked like pending takeovers (not confirmed against acquisition records),
  and the stop ladder already gave the random book much of what calmness
  offered. **Neither obviously carries over to the volatile end**, which is not
  where pinned takeover prices sit. That is a reason to ask the question, not
  evidence of the answer.
* **Everything else is weaker.** The patterns sit below this corpus's
  resolution (`PATTERN_PROGRAM.md`, "measuring below its own resolution"); the
  pennant short is closed by §53's stop rule; and the mirrored crossover has no
  evidence behind it at all.

### The owner's decision: this reverses a written stop rule, once (2026-12-03)

§37's stop rule says the low-volatility factor *"does NOT become a candidate
strategy on this corpus. No other lookback, quintile, holding period, position
count, sizing rule or cost assumption is tried to rescue it."* **Shorting the
most volatile fifth is another quintile of the same signal.** Read literally,
§37 forbids this trial.

**Approved by the owner on 2026-12-03.** The case put to him:

1. §37 was written in a system that could not short. Its "no other quintile"
   ruled out reshuffling a *long* book until something passed. A short book is a
   different trade, with different costs (borrow) and a different failure
   (squeezes), and ADR-0040 names *"the short side"* as exactly the kind of new
   information that may justify a further trial.
2. This is still one trial, registered before anything is read, with its own
   stop rule. If it fails, the volatility line closes on both sides and nothing
   else is tried.

The cost of approving it wrongly is one trial — the hurdle every later trial
must clear rises from |t| 2.6587 to 2.6610 — and a precedent that a stop rule can
be reopened by changing direction. The cost of refusing it is that the
strongest evidence this project has is never tested on the side it points to.

## The registration

```
PRE-REGISTRATION -- trial 146 -- a short book of the most volatile stocks,
held-out decade, against a short book chosen at random
registered 2026-12-03, BEFORE the strategy was coded or any backtest run

THE QUESTION
  Does a book that sells short the most volatile fifth of its tradeable
  universe, run through this platform's own sizer, risk rules, mirrored
  stop ladder, costs, borrow, fills and delisting handling, MAKE MONEY
  after costs -- and more than an identical book that sells short at
  random?

THE COMPARISON -- one change between two arms
  HOT     on each rebalance date, nominate the MOST volatile fifth of the
          sample's tradeable securities by realized_volatility_60 (the
          signal §26 and §35 measured, the same definition), scored so the
          most volatile rank first, each as a SHORT candidate.
  RANDOM  on the same dates, nominate the same NUMBER of the same
          sample's tradeable securities, ranked by a seeded hash of
          (security, date), each as a SHORT candidate.
  Everything else is identical. Any difference is the selection.

WHAT IS FIXED -- §37's design, mirrored
  Sizing: EQUAL DOLLAR. Every stop is 8% ABOVE entry. Notional per
    position is equity x 0.005 / 0.08 = 6.25%, so twelve positions are
    75% of equity short in both arms -- no leverage (buying power is
    equity less gross exposure, SHORT_SIDE_DESIGN.md §5).
  Holding: time_stop_sessions = 63. Pyramiding OFF.
  Rebalance: every 63rd XNYS session from 2010-01-04, from
    tradeit.signals.sampling.common_grid.
  Every other StrategyConfig value: the platform default, untouched --
    max_positions 12, risk_per_trade 0.5%, heat 6%, gross 100%, the
    mirrored breakeven / partial-profit ladder, CostConfig.
  Borrow: 3% a year on each short's value at every close it prints,
    the assumption SHORT_SIDE_DESIGN.md §2 fixed before any short number
    existed, and the one the engine and the paper venue share.

ELIGIBILITY ON A REBALANCE DATE -- the same for both arms, as §37
  100 of the security's own sessions seen; 20-session average dollar
  volume >= $1,000,000 on the corrected read; atr_percent_14 <= 1.0;
  a close of at least $5.00 (LiquidityConfig.min_price, the platform
  default). The $5 floor is ALSO this trial's only proxy for
  borrowability: below it most brokers will not lend. It is not a
  locate model and is not described as one.
  Raw bars, history rescaled at each recorded split.

WINDOW    2010-01-04 .. 2019-12-31, warm-up from 2009.
          Chosen because it is the STRICTER test for a short: a rising
          decade with no 2008 and no 2020. Rejected: 2003-2019, whose
          2008 would flatter any short book; 2020-2025, where §35 measured
          the signal's size and §37 ran its portfolio.
          HONEST LIMIT: the volatility SIGNAL was read on this window
          (§26). The PORTFOLIO question -- a short book -- has been read
          on no window at all. A pass is an out-of-sample portfolio
          result on an in-sample signal, and is reported as that.

UNIVERSE  Trial 145's held-out population, unchanged and not redrawn:
          breadth_dd_population_2010.json, 2,393 securities alive on
          2010-01-04 and liquid across 2009, NO SURVIVAL CONDITION --
          46.8% of the securities alive that day have no bar after 2019.
          FOUR DISJOINT SAMPLES of 500 on its seed, 20261125.
          Re-used rather than redrawn so no new choice is made: it was
          read for the drawdown of random LONG books, never for
          volatility and never for a short.

DELISTING A short whose prices stop is covered at its LAST PRICE (the
          engine's rule, SHORT_SIDE_DESIGN.md §6). This is the assumption
          least favourable to HOT: the volatile names that went to zero
          are HOT's best trades, and none of that gain is booked. No
          recovery variant is run; for a short there is none to vary.
          Delisting after 10 silent sessions, as §37.

CAPITAL   $100,000; participation 2%; risk-free 3.0%.

BLOCKS    twenty non-overlapping six-month calendar blocks, 2010-H1 ..
          2019-H2. The statistic per block is each arm's return over the
          block, read from its own equity curve, averaged across the four
          samples; the block observation is HOT minus RANDOM.

--------------------------------------------------------------------
WHAT COUNTS AS A PASS -- ALL FIVE

  1 PRIMARY. The mean block difference (HOT - RANDOM) is POSITIVE with
    |t| > small_sample_hurdle(146, 20) = 2.9744, t from the twenty
    block observations. The SIGN IS FIXED: HOT doing worse is a FAIL.
  2 EVERY SAMPLE. HOT's CAGR exceeds RANDOM's in all four samples.
  3 IT MAKES MONEY. HOT's CAGR, net of commission, spread, slippage,
    impact and borrow, exceeds the 3.0% risk-free rate in at least 3 of
    4 samples. A short book that merely loses less than a random short
    book is not a trade; profitability is the first consideration.
  4 BOTH HALVES AGREE. The mean block difference is positive in
    2010-2014 and in 2015-2019, and the weaker half is at least ONE
    THIRD the magnitude of the stronger (§52's correction, as §53 and
    trial 145 applied it).
  5 STRESSED COSTS. Criteria 2 and 3 still hold with spread and
    slippage at five times the defaults (15 and 25 bps, as §37) AND
    borrow at 10% a year. §35 found the effect concentrated in cheaper
    stocks; a volatile name costing more than 10% to borrow is likely
    one nobody would lend, which nothing here can model.

DIAGNOSTICS, DECLARED NOW, DECIDING NOTHING
  Sharpe and maximum drawdown of both arms; borrow paid; the worst
  single trade in each arm (a squeeze); positions covered because the
  security stopped printing; trades taken. None may stand in for a
  criterion after the fact.

STOP RULE
  If it fails any criterion, the volatility line is CLOSED ON BOTH SIDES
  on this corpus. No other quintile, lookback, holding period, position
  count, borrow assumption, window, price floor or hedge is tried, and
  the result is not re-read on 2020-2025. In particular a pass of
  criterion 1 with a fail of criterion 3 -- "it loses less than random"
  -- closes the line as stated.

  If it passes, that is ONE out-of-sample confirmation that a volatile
  short book pays on this corpus. It authorises: a short strategy in the
  library at DRAFT, its first gate, a walk-forward on the same design,
  and paper trading of it in the paper book. It authorises NO money:
  config.py's interlock and ADR-0004 stand, and a short result carries
  the locate limitation below wherever it is shown.

TRIALS  1. Ledger 145 -> 146. Hurdle at 20 blocks: |t| > 2.9744.
```

## The limitations that travel with any result

1. **Locate and recall are not modelled.** Every name above $5 is assumed
   borrowable for as long as it is held. Volatile names are the most likely to
   be hard to borrow or recalled, so **any profit here is an upper bound on
   what could have been traded** (`SHORT_SIDE_DESIGN.md` §2).
2. **Survivorship runs against the hypothesis.** The corpus prices 52.0% of
   dated exits; the ones it cannot price fell furthest, and covering at the
   last print books none of that. A pass is conservative on survivorship; a
   fail is not excused by it.
3. **Dividends owed to the lender are not charged.** Volatile names pay little,
   but the cost is understated, not zero.
4. **The signal was read on this window.** The short-book question was not; the
   relationship it rests on was (§26).
5. **The fixed 8% stop** is the one §37 used, mirrored. A volatile name can move
   8% in a day, so many trades will be stopped quickly; that is part of what is
   being tested, not a defect to tune afterwards.
6. **Short-sale restrictions** need intraday data and are not modelled.

## Fixed before coding

So that nothing below is a choice made after a number exists:

* **The selection.** `FactorTilt` with `volatility_lookback 60`, `fraction 0.2`,
  `min_history 100`, `min_price $5.00` (the `LiquidityConfig` default),
  `min_dollar_volume $1,000,000`, `dollar_volume_lookback 20`,
  `max_atr_percent 1.0`, `stop_pct 0.08` — §37's values. HOT ranks the most
  volatile first, ties broken by security id. RANDOM is §37's seeded hash with
  §37's seed, **20260918**, so the control's rule is the one already used.
* **The samples.** `breadth_dd_population_2010.json` (2,393 securities),
  permuted by `numpy.random.default_rng(20261125)` over the sorted ids, four
  disjoint samples of `min(500, 2393 // 4) = 500`, exactly as
  `trial_breadth_drawdown.py` draws them.
* **History.** Bars from 2009-01-02 are read as warm-up and never traded.
* **Engine.** `build_engine` with participation 2%, risk-free 3.0%, delisting
  after 10 silent sessions, `delisting_recovery 1.0` — which a short never reads
  (it covers at its last price), passed only because the engine requires it.
* **Block return.** For each arm and sample, equity at the last session of the
  block divided by equity at the last session before it (the starting capital
  for 2010-H1), less one. The block observation is the mean of HOT's four
  sample returns less the mean of RANDOM's. t is the mean of the twenty
  observations over their sample standard deviation (n − 1) divided by √20.
  The halves are blocks 1–10 (2010–2014) and 11–20 (2015–2019).
* **CAGR** is the engine's own (`StandardPerformanceAnalyzer`, risk-free 3%).
* **The stress run** is one configuration: spread 15 bps, slippage 25 bps and
  borrow 10% a year together. Criterion 5 reads it alone.
* **Runs.** Sixteen: four samples × two arms × {base, stress}. Nothing else is
  run for this question before the verdict is written.

## What is built after this commit, and committed before running

* `FactorTilt` gains a HOT selection (most volatile fifth) and short
  candidates — direction `SHORT`, stop 8% above entry — with tests that the
  scoring is the exact mirror of CALM's and that a short candidate's stop is
  above its price.
* A trial runner and verdict script on the pattern of
  `trial_breadth_drawdown.py`, reading trial 145's population file and seed.
* All of it committed and pushed before the first backtest is run, so the
  verdict code cannot be shaped by a result.
