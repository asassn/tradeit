#!/usr/bin/env python
"""Trial 146 -- does a short book of the most volatile stocks pay?

**A REGISTERED TRIAL.** The hypothesis, window, universe, seeds, both arms,
the block definition and all five pass criteria were committed in
`docs/prereg/SHORT_VOLATILE_2026-12-03.md` (`d5913e8`) before this script
existed. Read that file before this one; this module implements it and adds
nothing to it.

**Ledger 145 -> 146. Hurdle at twenty blocks: |t| > 2.9744.**

This script only measures and records. The five criteria are graded by
`trial_short_volatile_verdict.py` from the CSVs this writes -- separated, as
every verdict here is, so a criterion cannot be adjusted to the number the same
pass just produced without that edit showing as a diff to a file that measures
nothing.

The design is §37's, mirrored: equal-dollar sizing through a fixed 8% stop
(here above the entry), a 63-session hold, pyramiding off, the platform's
defaults for everything else. The universe and samples are trial 145's,
imported from its script rather than re-implemented, so they cannot differ.

Sixteen runs: four samples x {HOT, RANDOM} x {base, stress}. Nothing else.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import sys
import time
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, "src")
sys.path.insert(0, "scripts")

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

# Trial 145's population and sampler, used as they are: the registration says
# "unchanged and not redrawn", and importing is how that is made true.
from trial_breadth_drawdown import population, samples

from tradeit.backtesting.base import BacktestSpec
from tradeit.backtesting.baselines import build_engine
from tradeit.backtesting.corpus import CorpusSessionData
from tradeit.backtesting.factor import FactorTilt, Selection
from tradeit.core.calendar import get_calendar
from tradeit.core.enums import ArtifactKind
from tradeit.reproducibility.versioning import ArtifactVersion, RunManifest
from tradeit.signals.sampling import common_grid
from tradeit.storage.session import install_sqlite_busy_timeout
from tradeit.strategy.config import StrategyConfig

# ---------------------------------------------------------------- registered
#: Every constant below is fixed by the registration. The verdict script
#: imports them from here, so the two cannot disagree.
START = dt.date(2010, 1, 4)
END = dt.date(2019, 12, 31)
WARMUP_FROM = dt.date(2009, 1, 2)
HORIZON = 63
TILT_SEED = 20260918  # §37's hash seed: the control's rule is the one already used
FRACTION = 0.2
VOL_LOOKBACK = 60
MIN_HISTORY = 100
MIN_PRICE = Decimal(str(StrategyConfig(name="defaults").liquidity.min_price))
FLOOR = Decimal(1_000_000)
DV_LOOKBACK = 20
MAX_ATR_PERCENT = 1.0
STOP_PCT = Decimal("0.08")
CAPITAL = Decimal(100_000)
PARTICIPATION = Decimal("0.02")
RISK_FREE = 0.03
DELISTING_AFTER = 10
#: Never read by a short, which covers at its last price; the engine requires it.
RECOVERY = Decimal("1.0")
ARMS = (Selection.HOT, Selection.RANDOM)
#: base: the platform's costs and the 3% borrow assumption. stress: five times
#: spread and slippage, as §37, and borrow at 10% a year, together.
COSTS: dict[str, tuple[dict[str, float], Decimal | None]] = {
    "base": ({}, None),
    "stress": ({"spread_bps": 15.0, "slippage_bps": 25.0}, Decimal("0.10")),
}

OUT = Path("/Users/ericsasson/Documents/TradeItData/out")
RESULT_COLUMNS = (
    "sample",
    "arm",
    "costs",
    "cagr",
    "total_return",
    "max_drawdown",
    "sharpe",
    "trades",
    "securities_held",
    "total_costs",
    "worst_trade_return",
    "delisted_covers",
    "rebalances",
)
CURVE_COLUMNS = ("sample", "arm", "costs", "date", "equity")


def _manifest(config: StrategyConfig, label: str, bars: int) -> RunManifest:
    now = dt.datetime.now(dt.UTC)
    return RunManifest(
        run_id=f"trial146-{label}-{now.date()}",
        as_of=now,
        strategy_config=config.version(now),
        data_snapshot=ArtifactVersion.of(
            ArtifactKind.DATA_SNAPSHOT, f"research-01/{label}", {"raw_bars": bars}, now
        ),
        feature_set=None,
        model=None,
        code_version="trial-146-short-volatile",
        created_at=now,
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="sqlite:///research01.sqlite")
    ap.add_argument("--sample", type=int, required=True, choices=range(4))
    ap.add_argument("--pilot", type=int, default=0, help="first N securities; mechanics only")
    args = ap.parse_args()

    engine_ = create_engine(args.db)
    install_sqlite_busy_timeout(engine_)
    session: Session = sessionmaker(bind=engine_)()

    pop = population(session)
    universe = samples(pop)[args.sample]
    if args.pilot:
        universe = universe[: args.pilot]
    print(
        f"population {len(pop):,}; sample {args.sample}: {len(universe):,} securities"
        f"{' (PILOT -- mechanics only, nothing written)' if args.pilot else ''}",
        flush=True,
    )
    res = OUT / f"trial146_results_s{args.sample}.csv"
    cur = OUT / f"trial146_curves_s{args.sample}.csv"
    if not args.pilot and (res.exists() or cur.exists()):
        print(f"{res.name} or {cur.name} exists; a registered run is written once")
        return 2

    started = time.time()
    data = CorpusSessionData(
        session=session,
        universe=tuple(universe),
        start=WARMUP_FROM,
        end=END,
        candidate_source=lambda day, bars: [],
    )
    print(f"  {data.bar_count:,} bars loaded in {time.time() - started:.0f}s", flush=True)
    rebalance = frozenset(common_grid(get_calendar(), START, END, HORIZON, HORIZON).dates)
    warmup = [d for d in data.sessions(WARMUP_FROM, END) if d < START]

    rows: list[tuple[object, ...]] = []
    curves: list[tuple[object, ...]] = []
    for cost_label, (cost_override, borrow) in COSTS.items():
        for arm in ARMS:
            tilt = FactorTilt(
                selection=arm,
                rebalance_dates=rebalance,
                splits_on=data.splits_on,
                volatility_lookback=VOL_LOOKBACK,
                fraction=FRACTION,
                min_history=MIN_HISTORY,
                min_price=MIN_PRICE,
                min_dollar_volume=FLOOR,
                dollar_volume_lookback=DV_LOOKBACK,
                max_atr_percent=MAX_ATR_PERCENT,
                stop_pct=STOP_PCT,
                seed=TILT_SEED,
                short=True,
            )
            # History only: nothing can trade before START, because the
            # backtest spec starts there and the tilt nominates only on the
            # rebalance grid, which starts there too.
            for day in warmup:
                tilt.observe(day, data.bars(day))
            data.candidate_source = tilt
            config = StrategyConfig(
                name=f"trial146_{arm.value}",
                exits={"time_stop_sessions": HORIZON},
                sizing={"allow_pyramiding": False},
                costs=cost_override,
            )
            label = f"s{args.sample}-{arm.value}-{cost_label}"
            backtester = build_engine(
                config,
                data,
                _manifest(config, label, data.bar_count),
                participation=PARTICIPATION,
                risk_free_rate=RISK_FREE,
                delisting_after_sessions=DELISTING_AFTER,
                delisting_recovery=RECOVERY,
                borrow_annual_rate=borrow,
            )
            spec = BacktestSpec(
                name=f"trial146/{label}",
                start=START,
                end=END,
                universe=f"trial145-sample-{args.sample}",
                initial_capital=CAPITAL,
                strategy_config_digest=config.digest,
                cost_model="participation",
                fill_model="bar",
            )
            t1 = time.time()
            result = backtester.run(spec)
            m = result.metrics
            if m is None:
                print(f"  {label}: no metrics; nothing recorded", flush=True)
                return 3
            if any(t.side != "short" for t in result.trades):
                print(f"  {label}: a trade that is not a short; refusing to record", flush=True)
                return 4
            worst = min((t.return_pct for t in result.trades), default=0.0)
            delisted = sum(1 for t in result.trades if t.exit_reason == "delisted_exit")
            rows.append(
                (
                    args.sample,
                    arm.value,
                    cost_label,
                    m.cagr,
                    m.total_return_pct,
                    m.max_drawdown_pct,
                    m.sharpe,
                    len(result.trades),
                    len({t.instrument_id for t in result.trades}),
                    sum((t.costs for t in result.trades), Decimal(0)),
                    worst,
                    delisted,
                    len([d for d, chosen in tilt.nominated.items() if chosen]),
                )
            )
            curves.extend(
                (args.sample, arm.value, cost_label, day.isoformat(), str(equity))
                for day, equity in result.equity_curve
            )
            if args.pilot:
                # A pilot reads the registered window, so it prints mechanics
                # only -- never a return, drawdown or Sharpe. A number seen
                # before the verdict code is pushed is a number that could
                # shape it.
                print(
                    f"  {label:<20} {len(result.trades):>5,} trades, all short; "
                    f"{rows[-1][-1]} rebalances nominated; [{time.time() - t1:.0f}s]",
                    flush=True,
                )
                continue
            sharpe = "n/a" if m.sharpe is None else f"{m.sharpe:6.3f}"
            print(
                f"  {label:<20} CAGR {m.cagr:>7.2%}  maxDD {m.max_drawdown_pct:>7.2%}  "
                f"Sharpe {sharpe}  {len(result.trades):>5,} trades  "
                f"[{time.time() - t1:.0f}s]",
                flush=True,
            )

    if args.pilot:
        print("\nPILOT: mechanics only; nothing written, nothing is a result.")
        return 0
    with res.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(RESULT_COLUMNS)
        writer.writerows(rows)
    with cur.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(CURVE_COLUMNS)
        writer.writerows(curves)
    print(f"\nwrote {res}\nwrote {cur}")
    print(
        "\nTRIAL 146. Nothing above is a verdict -- the five registered criteria are\n"
        "graded by trial_short_volatile_verdict.py from these CSVs."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
