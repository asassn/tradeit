#!/usr/bin/env python
"""Arm the three risk rules that have never run, and say what each changes.

Registered in ``docs/prereg/ARM_RISK_RULES_2026-12-08.md`` before any run
below started. **Not a trial**: no return hypothesis, the ledger stays at 146.

The rules, at the thresholds ``StrategyConfig`` already declares -- none tuned:

* ``pyramid``       -- `PyramidRule`: adds to a holding only to a winner, with
  the stop raised, at most ``max_pyramid_entries``;
* ``drawdown_halt`` -- `DrawdownHaltRule`: no new position once the account is
  ``drawdown_halt_pct`` below its running peak;
* ``daily_loss``    -- `DailyLossRule`: no new position after a session that
  lost ``max_daily_loss_pct``.

The last two could not be installed before 2026-12-08: each took its reference
value only from its constructor, and a rule set is built once per run
(`measure_unarmed_rules.py` recorded why). They now read the running peak and
the previous mark from `PortfolioState`, which the engine fills each session.

Sets, each reproducing a published control before any arm is read:

* ``S``  -- the swing baseline (`record_decisions.py`'s engine, without the
  recorder), 195 names, 2003-2019. Control: 4.15%/yr, worst fall 25.06%,
  1,432 trades (`TRAILING_STOP_RERUN_2026-12-06.md` R2, ``trail``).
* ``L1`` / ``L2`` -- §38's stop-ladder arm, samples 0-3, base costs, recovery
  1.0, on 2010-2019 / 2020-2025. Controls: the ``trail`` rows of L1 and L2.
  The HOLD arm runs once per sample, unarmed: it is the plain holding every
  result is set beside (ADR-0042).

**Extended 2026-12-09** for ``docs/prereg/DRAWDOWN_SCALE_2026-12-09.md``:
`DrawdownScaleRule` (smaller new positions as the account falls, never none)
and three arms -- ``armed`` (the two rules the owner switched on 2026-12-08,
the configuration it is measured against), ``armed_scale`` (those plus the
scale) and ``drawdown_scale`` alone. Runs under ``--tag 2026-12-09``; the
2026-12-08 files were written before this and are untouched. A rule that
*shrinks* a trade is now counted too (``_reduced``), since this one never
refuses for drawdown alone.
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import datetime as dt
import functools
import json
import statistics
import sys
import time
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, "src")
sys.path.insert(0, "scripts")

from backtest_lowvol_tilt import (
    CAPITAL,
    DELISTING_AFTER,
    FLOOR,
    HORIZON,
    MIN_PRICE,
    PARTICIPATION,
    RISK_FREE,
    SEED,
    samples,
)
from backtest_lowvol_tilt import _manifest as _ladder_manifest
from backtest_research01 import MovingAverageCross, _universe
from backtest_research01 import _manifest as _ma_manifest
from backtest_stop_ladder import WINDOWS
from record_decisions import SECTORS_AS_OF
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from tradeit.backtesting.base import BacktestResult, BacktestSpec
from tradeit.backtesting.baselines import build_engine
from tradeit.backtesting.corpus import CorpusSessionData
from tradeit.backtesting.engine import EventDrivenEngine
from tradeit.backtesting.factor import FactorTilt, Selection
from tradeit.backtesting.performance import StandardPerformanceAnalyzer
from tradeit.core.calendar import get_calendar
from tradeit.core.enums import RiskDecision, RiskLimitType
from tradeit.execution.simulation import BarFillModel, ParticipationCostModel
from tradeit.portfolio.allocation import DiversityAwareRanker
from tradeit.portfolio.base import PortfolioState, SizingDecision
from tradeit.portfolio.cycle import PortfolioCycle
from tradeit.portfolio.sizing import RiskBasedSizer
from tradeit.portfolio.stops import StopLadder
from tradeit.risk.base import RiskAssessment, RiskRule
from tradeit.risk.contextual import (
    DailyLossRule,
    DrawdownHaltRule,
    DrawdownScaleRule,
    SectorExposureRule,
)
from tradeit.risk.engine import MostRestrictiveEngine
from tradeit.risk.rules import (
    GrossExposureRule,
    MaxPositionsRule,
    PortfolioHeatRule,
    PositionSizeRule,
    PyramidRule,
)
from tradeit.signals.sampling import common_grid
from tradeit.storage.session import install_sqlite_busy_timeout
from tradeit.strategy.config import StrategyConfig

OUT = Path("/Users/ericsasson/Documents/TradeItData/out")
TAG = "2026-12-08"
UNIVERSE_195 = Path("scripts/universes/sic_coverage_195.txt")
RULES = ("pyramid", "drawdown_halt", "daily_loss", "drawdown_scale")
ARMS: dict[str, tuple[str, ...]] = {
    "control": (),
    "pyramid": ("pyramid",),
    "drawdown_halt": ("drawdown_halt",),
    "daily_loss": ("daily_loss",),
    "all_three": ("pyramid", "drawdown_halt", "daily_loss"),
    # 2026-12-09 -- DRAWDOWN_SCALE_2026-12-09.md
    "armed": ("pyramid", "daily_loss"),
    "armed_scale": ("pyramid", "daily_loss", "drawdown_scale"),
    "drawdown_scale": ("drawdown_scale",),
}
#: A halt still engaged at the end of a run, having engaged continuously for
#: at least this many sessions, is reported as a LOCK-UP (registered).
LOCKUP_SESSIONS = 252


@dataclasses.dataclass
class Counted:
    """A rule that counts what it refused, and on which sessions."""

    inner: RiskRule
    consulted: int = 0
    rejected: int = 0
    reduced: int = 0
    sessions: set[dt.date] = dataclasses.field(default_factory=set)

    @property
    def name(self) -> str:
        return self.inner.name

    @property
    def limit_type(self) -> RiskLimitType:
        return self.inner.limit_type

    @property
    def parameters(self) -> dict[str, object]:
        return self.inner.parameters

    def evaluate(self, proposal: SizingDecision, portfolio: PortfolioState) -> RiskAssessment:
        verdict = self.inner.evaluate(proposal, portfolio)
        self.consulted += 1
        if verdict.decision is RiskDecision.REJECT:
            self.rejected += 1
            self.sessions.add(portfolio.as_of.date())
        elif verdict.decision is RiskDecision.ALLOW_REDUCED:
            self.reduced += 1
        return verdict


def arm_rules(config: StrategyConfig, names: tuple[str, ...]) -> list[Counted]:
    made: dict[str, RiskRule] = {
        "pyramid": PyramidRule(config=config.sizing),
        "drawdown_halt": DrawdownHaltRule(config=config.risk),
        "daily_loss": DailyLossRule(config=config.risk),
        "drawdown_scale": DrawdownScaleRule(config=config.risk),
    }
    return [Counted(made[n]) for n in names]


def lockup(counted: Counted, sessions: list[dt.date]) -> int:
    """Sessions in the final unbroken run of halted proposal-sessions, if it
    reaches the last session on which anything was proposed; else 0."""
    if not counted.sessions:
        return 0
    halted = sorted(counted.sessions)
    index = {d: i for i, d in enumerate(sessions)}
    run = 1
    for earlier, later in zip(reversed(halted[:-1]), reversed(halted), strict=False):
        if index.get(later, 0) - index.get(earlier, 0) > 21:
            break
        run += 1
    return run if index.get(halted[-1], 0) >= len(sessions) - 22 else 0


def row(
    set_name: str, sample: int, arm: str, result: BacktestResult, counted: list[Counted]
) -> dict[str, object]:
    m = result.metrics
    if m is None:
        raise SystemExit(f"{set_name} s{sample} {arm}: the run produced no metrics")
    out: dict[str, object] = {
        "set": set_name,
        "sample": sample,
        "arm": arm,
        "cagr": float(m.cagr),
        "max_drawdown": float(m.max_drawdown_pct),
        "sharpe": None if m.sharpe is None else float(m.sharpe),
        "trades": len(result.trades),
    }
    sessions = [d for d, _ in result.equity_curve]
    for name in RULES:
        found = next((c for c in counted if _key(c) == name), None)
        out[f"{name}_consulted"] = found.consulted if found else ""
        out[f"{name}_rejected"] = found.rejected if found else ""
        out[f"{name}_reduced"] = found.reduced if found else ""
        out[f"{name}_sessions"] = len(found.sessions) if found else ""
        out[f"{name}_lockup"] = lockup(found, sessions) if found else ""
    return out


def _key(counted: Counted) -> str:
    return {
        PyramidRule: "pyramid",
        DrawdownHaltRule: "drawdown_halt",
        DailyLossRule: "daily_loss",
        DrawdownScaleRule: "drawdown_scale",
    }[type(counted.inner)]


def run_swing(session: Session, arm: str) -> tuple[BacktestResult, list[Counted]]:
    """`record_decisions.py`'s engine exactly, without the recorder."""
    start, end = dt.date(2003, 1, 2), dt.date(2019, 12, 31)
    tickers = tuple(
        t.strip().upper()
        for line in UNIVERSE_195.read_text().splitlines()
        if not line.startswith("#")
        for t in line.split(",")
        if t.strip()
    )
    resolved = _universe(session, tickers)
    config = StrategyConfig(name="ma_cross_baseline")
    ids = set(resolved.values())
    rows = session.execute(SECTORS_AS_OF, {"as_of": start.isoformat()}).all()
    sectors = {int(i): str(s) for i, s in rows if int(i) in ids}
    rule = MovingAverageCross(fast=50, slow=200, stop_pct=Decimal("0.08"))
    data = CorpusSessionData(
        session=session,
        universe=tuple(sorted(ids)),
        start=start,
        end=end,
        candidate_source=rule,
    )
    rule.splits_on = data.splits_on
    counted = arm_rules(config, ARMS[arm])
    engine = EventDrivenEngine(
        cycle=PortfolioCycle(
            sizer=RiskBasedSizer(
                sizing=config.sizing, risk=config.risk, max_participation=Decimal("0.02")
            ),
            engine=MostRestrictiveEngine(
                rule_set=(
                    PortfolioHeatRule(config=config.risk),
                    MaxPositionsRule(config=config.risk),
                    PositionSizeRule(
                        max_position_pct_of_equity=config.sizing.max_position_pct_of_equity
                    ),
                    GrossExposureRule(config=config.risk),
                    SectorExposureRule(config=config.risk, sectors=sectors),
                    *counted,
                ),
                sizing=config.sizing,
            ),
            ranker=DiversityAwareRanker(
                correlation_weight=0.0, sector_penalty_per_holding=0.0, held_sectors={}
            ),
            ladder=StopLadder(config=config.exits),
        ),
        costs=ParticipationCostModel(config=config.costs),
        fills=BarFillModel(max_participation=Decimal("0.02")),
        data=data,
        analyzer=StandardPerformanceAnalyzer(
            annualisation_factor=config.indicators.annualisation_factor,
            risk_free_rate=0.02,
        ),
        delisting_after_sessions=10,
        delisting_recovery=Decimal(1),
        manifest=_ma_manifest(config, dt.datetime.now(dt.UTC), data.bar_count),
    )
    result = engine.run(
        BacktestSpec(
            name=f"armed-rules/S/{arm}",
            start=start,
            end=end,
            universe=",".join(sorted(resolved)),
            initial_capital=Decimal(100000),
            strategy_config_digest=config.digest,
            cost_model="participation",
            fill_model="bar",
        )
    )
    return result, counted


def run_ladder(
    session: Session, window_name: str, sample: int, arm: str, *, hold: bool = False
) -> tuple[BacktestResult, list[Counted]]:
    """§38's ladder arm (or, with ``hold``, its unarmed HOLD arm), base costs, r1.0."""
    window = WINDOWS[window_name]
    pop = list(json.loads(window.population.read_text()))
    universe = samples(pop)[sample]
    data = CorpusSessionData(
        session=session,
        universe=tuple(universe),
        start=window.warmup_from,
        end=window.end,
        candidate_source=lambda d, b: [],
    )
    rebalance = frozenset(
        common_grid(get_calendar(), window.start, window.end, HORIZON, HORIZON).dates
    )
    tilt = FactorTilt(
        selection=Selection.RANDOM,
        rebalance_dates=rebalance,
        splits_on=data.splits_on,
        volatility_lookback=60,
        fraction=0.2,
        min_history=100,
        min_price=MIN_PRICE,
        min_dollar_volume=FLOOR,
        dollar_volume_lookback=20,
        max_atr_percent=1.0,
        stop_pct=Decimal("0.08"),
        seed=SEED,
    )
    for day in data.sessions(window.warmup_from, window.end):
        if day >= window.start:
            break
        tilt.observe(day, data.bars(day))
    data.candidate_source = tilt
    label = "hold" if hold else "ladder"
    config = StrategyConfig(
        name=f"stopladder_{label}",
        exits={"time_stop_sessions": HORIZON, "price_exits": not hold},
        sizing={"allow_pyramiding": False},
        costs={},
    )
    counted = [] if hold else arm_rules(config, ARMS[arm])
    engine = build_engine(
        config,
        data,
        _ladder_manifest(config, f"armed-{window_name}-s{sample}-{label}-{arm}", data.bar_count),
        participation=PARTICIPATION,
        risk_free_rate=RISK_FREE,
        delisting_after_sessions=DELISTING_AFTER,
        delisting_recovery=Decimal("1.0"),
        extra_rules=counted,
    )
    result = engine.run(
        BacktestSpec(
            name=f"armed-rules/{window_name}/{label}/{arm}",
            start=window.start,
            end=window.end,
            universe=f"{window_name}-sample-{sample}",
            initial_capital=CAPITAL,
            strategy_config_digest=config.digest,
            cost_model="participation",
            fill_model="bar",
        )
    )
    return result, counted


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="sqlite:///research01.sqlite")
    ap.add_argument("--set", required=True, choices=("S", "L1", "L2"))
    ap.add_argument("--arms", default=",".join(ARMS))
    ap.add_argument("--samples", default="0,1,2,3")
    ap.add_argument("--out", default="", help="elsewhere than the registered file (checks)")
    ap.add_argument("--tag", default=TAG, help="the registration the run belongs to")
    args = ap.parse_args()
    arms = [a for a in args.arms.split(",") if a]
    part = "" if args.set == "S" else "_s" + args.samples.replace(",", "")
    out = Path(args.out) if args.out else OUT / f"armed_rules_{args.set}{part}_{args.tag}.csv"
    if out.exists():
        print(f"{out} exists; refusing to overwrite a registered run")
        return 2
    session: Session = sessionmaker(
        bind=install_sqlite_busy_timeout(create_engine(args.db, future=True)), future=True
    )()

    jobs: list[tuple[int, str, Callable[[], tuple[BacktestResult, list[Counted]]]]] = []
    if args.set == "S":
        jobs = [(0, arm, functools.partial(run_swing, session, arm)) for arm in arms]
    else:
        window = "primary" if args.set == "L1" else "diagnostic"
        for sample in (int(x) for x in args.samples.split(",")):
            hold = functools.partial(run_ladder, session, window, sample, "control", hold=True)
            jobs.append((sample, "hold", hold))
            for arm in arms:
                jobs.append(
                    (sample, arm, functools.partial(run_ladder, session, window, sample, arm))
                )

    rows: list[dict[str, object]] = []
    for sample, arm, job in jobs:
        t0 = time.time()
        result, counted = job()
        r = row(args.set, sample, arm, result, counted)
        rows.append(r)
        refusals = "  ".join(
            f"{n} {r[f'{n}_rejected']}/{r[f'{n}_consulted']} on {r[f'{n}_sessions']} sessions"
            + (f" reduced {r[f'{n}_reduced']}" if r[f"{n}_reduced"] else "")
            + (f" LOCKUP {r[f'{n}_lockup']}" if r[f"{n}_lockup"] else "")
            for n in RULES
            if r[f"{n}_consulted"] != ""
        )
        print(
            f"  {args.set} s{sample} {arm:<14} CAGR {r['cagr']:+7.2%}  worst fall "
            f"{r['max_drawdown']:7.2%}  trades {r['trades']:>5}  {refusals}  "
            f"[{time.time() - t0:.0f}s]",
            flush=True,
        )

    with out.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    print(f"\nwritten {out}\n\nmean over samples:")
    for arm in ["hold", *arms] if args.set != "S" else arms:
        mine = [r for r in rows if r["arm"] == arm]
        if not mine:
            continue
        cagr = statistics.mean(float(str(r["cagr"])) for r in mine)
        dd = statistics.mean(float(str(r["max_drawdown"])) for r in mine)
        print(f"  {arm:<14} CAGR {cagr:+7.2%}   worst fall {dd:7.2%}   ({len(mine)} runs)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
