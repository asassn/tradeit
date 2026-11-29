#!/usr/bin/env python
"""Run the backtester against the real corpus.

**What this is not.** It is not evidence that anything is profitable. The
survivorship gate reads ``SURVIVOR_BIASED`` against ``research-01``, so the
companies that failed are substantially absent and a good result means the
failures are missing rather than that the rule works. This script exists to
exercise the machinery on 71 million real bars instead of scripted ones, and to
make the numbers it prints impossible to mistake for a finding.

The rule it runs is a **moving-average crossover baseline** -- one of the
baselines the roadmap requires every candidate signal to beat, not a strategy
anybody is proposing. It is here because a backtester needs something to trade,
and a deliberately unimpressive rule is the honest choice: if the plumbing
flatters anything, it will flatter this, and that is worth seeing.

Everything the run needs is declared on the command line or in ``StrategyConfig``.
Nothing is defaulted quietly.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
import time
from collections.abc import Sequence
from decimal import Decimal

sys.path.insert(0, "src")

from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from tradeit.backtesting.base import BacktestSpec
from tradeit.backtesting.baselines import MovingAverageCross
from tradeit.backtesting.corpus import CorpusSessionData
from tradeit.backtesting.engine import EventDrivenEngine
from tradeit.backtesting.overfitting import TrialLedger
from tradeit.backtesting.performance import StandardPerformanceAnalyzer
from tradeit.core.enums import ArtifactKind
from tradeit.execution.simulation import BarFillModel, ParticipationCostModel
from tradeit.portfolio.allocation import DiversityAwareRanker
from tradeit.portfolio.cycle import PortfolioCycle
from tradeit.portfolio.sizing import RiskBasedSizer
from tradeit.portfolio.stops import StopLadder
from tradeit.reproducibility.versioning import ArtifactVersion, RunManifest
from tradeit.risk.engine import MostRestrictiveEngine
from tradeit.risk.rules import (
    GrossExposureRule,
    MaxPositionsRule,
    PortfolioHeatRule,
    PositionSizeRule,
)
from tradeit.storage.session import install_sqlite_busy_timeout
from tradeit.strategy.config import StrategyConfig

DEFAULT_TICKERS = "AAPL,MSFT,IBM,KO,JNJ,XOM,GE,WMT,PG,INTC,CSCO,PFE,MRK,DIS,T"


# **The rule is imported, not defined here.** Until 2026-11-28 this file kept
# its own copy of the crossover. Commit 35b10f7 (2026-09-18) fixed the
# canonical one in `tradeit.backtesting.baselines` -- restating stored history
# at each split, and raising if `splits_on` is unset -- and added
# `rule.splits_on = data.splits_on` to every caller. Callers of a copy set an
# attribute nothing read, and went on reading every 2-for-1 inside the
# 200-session window as a 50% fall: the nightly paper book among them. Found
# while building the Opportunities screen; the owner approved the fix the same
# day. A copy is how a fix reaches some callers and not others, so there is
# one definition, and `tests/unit/test_one_crossover_rule.py` keeps it so.


def _universe(session: Session, tickers: Sequence[str]) -> dict[str, int]:
    rows = session.execute(
        text(
            "select alias_value, security_id from symbol_aliases "
            "where alias_kind='ticker' and alias_value in :t order by valid_from"
        ).bindparams(bindparam("t", value=list(tickers), expanding=True))
    ).all()
    found: dict[str, int] = {}
    for ticker, security_id in rows:
        found.setdefault(ticker, security_id)
    return found


def _manifest(config: StrategyConfig, as_of: dt.datetime, bars: int) -> RunManifest:
    """A real manifest: the actual configuration, and what the corpus held."""
    return RunManifest(
        run_id=f"ma-cross-{as_of.date()}",
        as_of=as_of,
        strategy_config=config.version(as_of),
        data_snapshot=ArtifactVersion.of(
            ArtifactKind.DATA_SNAPSHOT, "research-01", {"raw_bars_loaded": bars}, as_of
        ),
        feature_set=None,
        model=None,
        code_version="research01-backtest",
        created_at=as_of,
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="sqlite:///research01.sqlite")
    ap.add_argument("--tickers", default=DEFAULT_TICKERS)
    ap.add_argument("--start", default="2010-01-04")
    ap.add_argument("--end", default="2019-12-31")
    ap.add_argument("--capital", type=Decimal, default=Decimal(100000))
    ap.add_argument("--fast", type=int, default=50)
    ap.add_argument("--slow", type=int, default=200)
    ap.add_argument("--stop-pct", type=Decimal, default=Decimal("0.08"))
    ap.add_argument("--participation", type=Decimal, default=Decimal("0.02"))
    ap.add_argument("--risk-free", type=float, default=0.02)
    # Defaults match the other backtest scripts exactly; see the note at the
    # engine construction for why they are copied rather than chosen.
    ap.add_argument("--delisting-after", type=int, default=10)
    ap.add_argument("--delisting-recovery", type=Decimal, default=Decimal(1))
    ap.add_argument(
        "--cost-multiplier",
        type=float,
        default=1.0,
        help=(
            "scale every modelled cost. 1.0 is the declared model; 2.0 is the "
            "stress test `cost_sensitivity` asks for -- 'does the edge survive a "
            "doubling of modelled costs?' -- which had no way to be run before "
            "this flag existed, which is why the criterion sat unmeasured. It "
            "scales commission, spread, slippage and the impact coefficient "
            "together, because halving one while doubling another would answer a "
            "question nobody asked"
        ),
    )
    args = ap.parse_args()

    start = dt.date.fromisoformat(args.start)
    end = dt.date.fromisoformat(args.end)
    session: Session = sessionmaker(
        bind=install_sqlite_busy_timeout(create_engine(args.db, future=True)), future=True
    )()

    tickers = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
    resolved = _universe(session, tickers)
    missing = sorted(set(tickers) - set(resolved))
    print(f"universe: {len(resolved)} of {len(tickers)} tickers resolved")
    if missing:
        print(f"  not found: {', '.join(missing)}")

    config = StrategyConfig(name="ma_cross_baseline")
    if args.cost_multiplier != 1.0:
        # **Scaled here rather than in CostConfig's defaults.** The declared
        # model stays what ADR-0028 charges; this run says explicitly that it
        # is asking a different question, and prints the fact so a reader
        # cannot mistake a stress run's equity curve for the real one.
        if args.cost_multiplier <= 0:
            raise SystemExit("--cost-multiplier must be positive; 0 would model free trading")
        k = args.cost_multiplier
        costs = config.costs
        config = config.model_copy(
            update={
                "costs": costs.model_copy(
                    update={
                        "commission_per_share": costs.commission_per_share * k,
                        "commission_minimum": costs.commission_minimum * k,
                        "spread_bps": costs.spread_bps * k,
                        "slippage_bps": costs.slippage_bps * k,
                        "market_impact_coefficient": costs.market_impact_coefficient * k,
                    }
                )
            }
        )
        print(
            f"COST STRESS RUN: every modelled cost x{k}. This is not the declared "
            "model and its numbers are not comparable to a normal run."
        )
    rule = MovingAverageCross(fast=args.fast, slow=args.slow, stop_pct=args.stop_pct)

    print(f"loading bars {start} to {end} ...")
    t0 = time.time()
    data = CorpusSessionData(
        session=session,
        universe=tuple(sorted(resolved.values())),
        start=start,
        end=end,
        candidate_source=rule,
    )
    rule.splits_on = data.splits_on
    loaded = data.bar_count
    print(f"  {loaded:,} raw bars over {data.session_count:,} sessions in {time.time() - t0:.1f}s")
    print(f"  {data.excluded_out_of_window:,} bars excluded as outside a ticker's own interval")
    print(f"  {data.split_count} split events inside the window")

    spec = BacktestSpec(
        name="ma_cross_baseline",
        start=start,
        end=end,
        universe=",".join(sorted(resolved)),
        initial_capital=args.capital,
        strategy_config_digest=config.digest,
        cost_model="participation",
        fill_model="bar",
    )
    engine = EventDrivenEngine(
        cycle=PortfolioCycle(
            sizer=RiskBasedSizer(
                sizing=config.sizing, risk=config.risk, max_participation=args.participation
            ),
            engine=MostRestrictiveEngine(
                rule_set=(
                    PortfolioHeatRule(config=config.risk),
                    MaxPositionsRule(config=config.risk),
                    PositionSizeRule(
                        max_position_pct_of_equity=config.sizing.max_position_pct_of_equity
                    ),
                    GrossExposureRule(config=config.risk),
                ),
                sizing=config.sizing,
            ),
            ranker=DiversityAwareRanker(
                correlation_weight=0.0, sector_penalty_per_holding=0.0, held_sectors={}
            ),
            ladder=StopLadder(config=config.exits),
        ),
        costs=ParticipationCostModel(config=config.costs),
        fills=BarFillModel(max_participation=args.participation),
        data=data,
        analyzer=StandardPerformanceAnalyzer(
            annualisation_factor=config.indicators.annualisation_factor,
            risk_free_rate=args.risk_free,
        ),
        manifest=_manifest(config, dt.datetime.now(dt.UTC), loaded),
        # **This script could not run at all without these.**
        # `EventDrivenEngine` made them required and seven of its eight callers
        # were updated; this one -- the primary single-run harness -- was not,
        # and nothing caught it: `scripts/` is outside CI's type-check scope and
        # no test constructs the engine from here. It failed with a TypeError
        # before loading a bar, discovered 2026-10-23 on the first attempt to
        # run the cost-sensitivity stress test.
        #
        # The values are **copied from the other seven callers, not chosen**:
        # these are delisting assumptions and inventing one here would be a
        # scoped proposition. `backtest_walkforward.py` records the reasoning --
        # recovery 1.0 says a delisted holding was sold at its last print,
        # optimistic in general and inert on a survivor universe, with §50
        # measuring the real mix at 73% paid and 6.1% wiped out.
        delisting_after_sessions=args.delisting_after,
        delisting_recovery=args.delisting_recovery,
    )

    print("running ...")
    t0 = time.time()
    result = engine.run(spec)
    print(f"  {data.session_count:,} sessions in {time.time() - t0:.1f}s")

    metrics = result.metrics
    print("\n--- result ---")
    print(f"trades            {len(result.trades):,}")
    if metrics is not None:
        print(f"total return      {metrics.total_return_pct:>8.2%}")
        print(f"CAGR              {metrics.cagr:>8.2%}")
        print(
            f"max drawdown      {metrics.max_drawdown_pct:>8.2%}  "
            f"({metrics.max_drawdown_duration_sessions} sessions)"
        )
        sharpe = "    none" if metrics.sharpe is None else f"{metrics.sharpe:>8.2f}"
        print(f"sharpe            {sharpe}")
        print(f"win rate          {metrics.win_rate:>8.2%}")
        print(f"exposure          {metrics.exposure_pct:>8.2%}")
        print(f"turnover          {metrics.turnover:>8.2f}x/yr")
        print(f"enough trades?    {metrics.statistically_meaningful}")
    print(f"trustworthy       {result.trustworthy}")

    ledger = TrialLedger(hypothesis="ma_cross_baseline")
    ledger.record(spec, at=dt.datetime.now(dt.UTC))
    verdict, reason = ledger.assess(result)
    print(f"\ntrial check       {verdict}: {reason}")

    print(
        "\nNOT EVIDENCE OF PROFITABILITY. The survivorship gate reads "
        "SURVIVOR_BIASED against this corpus:\nthe companies that failed are "
        "substantially absent, so a good number here means the failures are\n"
        "missing, not that the rule works. This run exercises the machinery."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
