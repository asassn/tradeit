#!/usr/bin/env python
"""The daily forward capture. Approved by the owner 2026-10-20.

**Why this is Python and not the shell script it replaces.** The first version
of this job was ``ops/forward_daily.sh``, and under ``launchd`` it failed with
``Operation not permitted`` before executing a single line. The cause is macOS
TCC, and the shape of it is worth recording because it is invisible from the
code and the obvious diagnoses are all wrong:

**TCC is granted per executable, not per user and not per directory.** A
``launchd`` agent in this session can traverse ``~/Documents`` and can ``stat``
files inside it, but ``/bin/bash``, ``head`` and ``ls`` cannot *read* a file
there -- ``cat pyproject.toml`` is denied, and so is listing the repository.
The framework interpreter at ``/Library/Frameworks/Python.framework`` already
holds a Documents grant, so it reads the same files without complaint. Measured
2026-10-21 with a throwaway agent, because every chain of reasoning about this
produced a different wrong answer:

===================================  ========  ==========
operation under ``~/Documents``      ``bash``  ``python``
===================================  ========  ==========
``cd`` into the repository           OK        OK
``stat`` a file                      OK        OK
list the repository                  DENIED    OK
read ``pyproject.toml``              DENIED    OK
read ``.env``                        DENIED    OK
read ``research01.sqlite``           DENIED    OK
===================================  ========  ==========

``.venv/bin/python`` is a symlink to that framework interpreter, which is why
``launchd`` can exec it even though the symlink itself lives under
``~/Documents`` -- and why the earlier probe's "the agent can read the repo"
was a false positive: that line used ``ls``, which only stats.

So **the shell is removed from the path entirely** rather than worked around.
There is no wrapper to grant access to, no copy of ``bash`` to register in
System Settings, and no system setting changed at all. The consequence for
anyone editing this file: **do not reintroduce a shell step.** A pipe to
``grep``, a ``$(cat ...)`` or a wrapper script will fail at run time with a
permission error that looks like a bug in the capture.

**A trailing window, not yesterday alone.** A laptop asleep at 22:10 misses its
run and ``launchd`` does not replay a missed ``StartCalendarInterval``. Asking
about the last ``LOOKBACK`` sessions every day means a missed day is recovered
by the next run that happens, with no catch-up logic and no state to go wrong:
the capture is idempotent on prices, so re-asking costs credits and writes
nothing new. A job that only ever asked about yesterday would lose a day
permanently every time the machine slept, and lose it silently.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import traceback
from pathlib import Path
from typing import NamedTuple

REPO = Path(__file__).resolve().parent.parent
OUT = Path("/Users/ericsasson/Documents/TradeItData/out")
#: Snapshots of the forward record, taken before each capture.
BACKUPS = Path("/Users/ericsasson/Documents/TradeItData/backups")
#: How many snapshots to keep. Fourteen is a fortnight of daily runs at roughly
#: 3 MB each, which is nothing, and it is long enough that a corruption
#: introduced on a Friday is still recoverable after a week of not looking.
KEEP_BACKUPS = 14
LOOKBACK = 7

#: **One vendor per security, never pooled.** Tiingo declares `RAW_UNADJUSTED`
#: and EODHD declares `UNKNOWN`; a series mixing the two bases would be a price
#: whose adjustment state depends on which vendor happened to answer that day,
#: which is the §0.1a defect reintroduced through the back door. The split is a
#: pair of committed files so the assignment is checkable, and
#: `tests/unit/test_forward_universe.py` asserts they stay disjoint.
VENDORS = (
    ("tiingo", "forward_universe.txt"),
    ("eodhd", "forward_universe_eodhd.txt"),
)

#: ``KEY=value``, and nothing else. The ``.env`` file is **parsed, never
#: sourced**: the shell version of this job executed it and died on a value
#: containing parentheses, which is shell syntax. Executing a config file is
#: also how a value containing ``$(...)`` becomes a command. Reading key=value
#: line by line makes the contents data, which is what they are.
_ASSIGNMENT = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


def load_env(path: Path) -> int:
    """Put ``.env`` into the environment. **Never logs or returns a value.**

    Returns the number of names set, which is safe to print; the values are
    credentials and the count is the only thing a log may say about them.
    An existing environment variable wins, so an operator can override one
    for a single manual run without editing the file.
    """
    if not path.exists():
        return 0
    count = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = _ASSIGNMENT.match(line)
        if not match:
            continue
        name, value = match.group(1), match.group(2).strip().strip("\"'")
        if not value or name in os.environ:
            continue
        os.environ[name] = value
        count += 1
    return count


def snapshot_record() -> None:
    """Copy the forward record aside before the capture writes to it.

    **This is the one dataset in the project that cannot be rebuilt.** The
    corpus can be reconstructed from EDGAR and vendor pulls given time and
    money; a session not captured is gone at any price, which is the whole
    argument the forward programme rests on. On 2026-11-15 it held 17 sessions
    and 3,269 symbol-sessions in a single 3 MB file, **with no backup of any
    kind** -- not in git, and `tmutil` reported no Time Machine destination
    configured on the machine at all.

    Uses sqlite's own backup API rather than copying the file. A plain copy of
    a database with a writer mid-transaction can be torn; this one is
    consistent by construction, and a torn backup is worse than none because it
    looks like a backup.

    **Never fails the capture.** A backup problem must not cost a session --
    that would trade the thing being protected for the protection. Any error is
    reported and the run continues.

    Not committed to git, deliberately: the bars are vendor data and this
    repository is public, so committing them would be redistribution. An
    off-machine backup moves that data off this machine and is the owner's call,
    not mine.
    """
    try:
        BACKUPS.mkdir(parents=True, exist_ok=True)
        record = OUT / "forward.sqlite"
        if not record.exists():
            print("no record to snapshot yet", flush=True)
            return
        stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
        target = BACKUPS / f"forward-{stamp}.sqlite"
        source = sqlite3.connect(f"file:{record}?mode=ro", uri=True)
        try:
            destination = sqlite3.connect(target)
            try:
                source.backup(destination)
            finally:
                destination.close()
        finally:
            source.close()

        journal = OUT / "forward_journal.jsonl"
        if journal.exists():
            shutil.copy2(journal, BACKUPS / f"forward_journal-{stamp}.jsonl")

        kept = 0
        for pattern in ("forward-*.sqlite", "forward_journal-*.jsonl"):
            snapshots = sorted(BACKUPS.glob(pattern))
            for stale in snapshots[:-KEEP_BACKUPS]:
                stale.unlink()
            kept = max(kept, len(snapshots[-KEEP_BACKUPS:]))
        print(f"snapshot: {target.name} ({kept} kept)", flush=True)
    except Exception as exc:
        # Reported, never raised. See the docstring: a backup failure must not
        # cost a capture.
        print(f"SNAPSHOT FAILED, continuing with the capture: {exc}", file=sys.stderr, flush=True)


def report_discontinuities() -> None:
    """Report single-session moves too large to be trading. **Never gates.**

    Added 2026-11-15, from `docs/ELME_VENUE_BREAK_2026-11-15.md`. ELME left the
    NYSE after 2026-10-23 and traded OTC as ``ELMES`` from 2026-10-26; the
    vendor served both venues as one series with a -97.6% move at the join and
    no marker, the capture got ``ok`` sixteen times, and **a person found it
    three weeks later by asking a question nobody had scheduled.** This prints
    it on the night.

    It runs *after* the captures and reads what they wrote, which is the whole
    design: a check inside the write path would have to decide what to do about
    a disagreeing bar, and that needs the which-vendor-wins decision
    `_write_bars` deliberately defers. This decides nothing.

    **Never raises and never changes the exit code.** Same rule as
    `snapshot_record`, for a sharper reason: a report that failed the job would
    make the capture report failure for a *correct observation*, and a job that
    goes red when it is working is a job whose output gets ignored. A finding
    here is information for a person, not an error.
    """
    try:
        # **Put `src` on the path here rather than relying on the capture
        # having done it.** `forward_capture` inserts a relative "src" as a
        # side effect of being imported, so this would usually work without the
        # line -- but both vendors can be skipped (an empty universe file turns
        # one off), and a report that only runs when a capture ran is not a
        # check on the record. Guarded so a second run does not duplicate it.
        src = str(REPO / "src")
        if src not in sys.path:
            sys.path.insert(0, src)
        from tradeit.forward.discontinuity import scan_record

        record = OUT / "forward.sqlite"
        if not record.exists():
            return
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker

        engine = create_engine(f"sqlite:////{record.as_posix().lstrip('/')}", future=True)
        with sessionmaker(bind=engine, future=True)() as session:
            scan = scan_record(session)
        print(f"\n--- {scan.describe()}", flush=True)
    except Exception as exc:
        print(f"discontinuity scan failed, the capture stands: {exc}", file=sys.stderr, flush=True)


def report_silences() -> None:
    """Say whether each silent symbol really stopped trading. **Never gates.**

    Added 2026-11-15, from `docs/FORWARD_SILENCE_CLASSIFICATION_2026-11-15.md`.
    A security that stops printing is recorded as silent, and silence is how
    this record observes a delisting -- but **a company that renames and changes
    ticker also stops printing under the old symbol.** MGPI did exactly that
    inside the record's first month, and recording it as an exit would put a
    false delisting into the one dataset built to be survivorship-honest.

    **It prints the filing index's own age every run, not only on failure.** The
    index was three months stale on 2026-11-15 and nothing said so, so every
    answer it gave was confident and wrong by omission. An age in the nightly
    output is the cheapest guard against that recurring, and it costs one line
    on the good nights.

    Never raises and never changes the exit code, for the same reason as
    `report_discontinuities`: a finding here is information for a person, not an
    error, and a job that goes red when it is working gets switched off.
    """
    try:
        src = str(REPO / "src")
        if src not in sys.path:
            sys.path.insert(0, src)
        from tradeit.cli import build_parser

        record = OUT / "forward.sqlite"
        corpus = REPO / "research01.sqlite"
        if not record.exists() or not corpus.exists():
            return
        print("\n--- silences", flush=True)
        args = build_parser().parse_args(
            ["forward", "silences", "--record", str(record), "--corpus", str(corpus)]
        )
        args.func(args)
    except Exception as exc:
        print(f"silence report failed, the capture stands: {exc}", file=sys.stderr, flush=True)


#: The EDGAR full-index, and where superseded copies go when one is replaced.
INDEX_ROOT = Path("/Users/ericsasson/Documents/TradeItData/edgar/full-index")
SUPERSEDED = Path("/Users/ericsasson/Documents/TradeItData/edgar/superseded")


def refresh_edgar_index() -> None:
    """Pull the current and previous quarter's filing index. **Never gates.**

    Added 2026-11-15. The archive had held filings only to 2026-08-13 -- QTR3
    downloaded mid-quarter and never revisited, QTR4 absent -- and **nothing
    reported it**, so `tradeit.forward.silence` answered "no exit found" about
    companies whose deregistration filings were not in the archive at all.

    `report_silences` prints the index's age, which makes a gap visible. This
    closes it. **Two quarters, not one**, because refreshing only the current
    one leaves the previous one permanently incomplete the moment the calendar
    turns -- which is precisely how the three-month gap happened.

    **Never installs a file that knows less than the one it replaces**, and
    preserves any line SEC has withdrawn; see `tradeit.edgar.refresh` for why
    both matter. Runs *before* the captures so the night's reports read a
    current index.

    **No shell.** The published fetch recipe is ``curl`` in a loop, which is
    right for an operator at a terminal and would fail silently here: macOS TCC
    grants Documents access per executable and ``/bin/bash`` does not have it
    under ``launchd``. See this module's own docstring.

    Never raises and never changes the exit code. A refresh problem must not
    cost a capture, and a session not captured cannot be bought back.
    """
    try:
        src = str(REPO / "src")
        if src not in sys.path:
            sys.path.insert(0, src)
        from tradeit.edgar.refresh import fetch_quarter, quarters_to_refresh, refresh_quarter

        agent = os.environ.get("EDGAR_USER_AGENT", "")
        if not agent.strip():
            # Not an error. Without an identifying User-Agent we do not ask SEC
            # at all -- fair-access guidance requires one, and an unidentified
            # client is both rude and liable to be blocked.
            print("no EDGAR_USER_AGENT; the filing index is not refreshed", flush=True)
            return
        stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
        print("\n--- filing index", flush=True)
        for year, quarter in quarters_to_refresh(dt.datetime.now(dt.UTC).date()):
            outcome = refresh_quarter(
                year,
                quarter,
                root=INDEX_ROOT,
                superseded=SUPERSEDED,
                # The agent is passed, never printed: it carries contact details.
                fetch=lambda y, q: fetch_quarter(y, q, user_agent=agent),
                stamp=stamp,
            )
            print(outcome.describe(), flush=True)
    except Exception as exc:
        print(f"index refresh failed, the capture stands: {exc}", file=sys.stderr, flush=True)


#: The swing paper book, run forward one session per night. Approved by the
#: owner 2026-11-28 ("proceed to recommended next step": a daily paper run).
PAPER_BOOK = OUT / "paper_swing.sqlite"
PAPER_NAME = "swing-paper"
#: Fetched once on 2026-11-28 to close the hole between the corpus's last
#: session (2026-09-04) and the forward record's first (2026-10-14). Kept out
#: of the forward record, whose claim is that every bar was captured on the day.
PAPER_BACKFILL = OUT / "paper_backfill.sqlite"
#: Where the signal starts warming. **Fixed, never "a year ago"**: a resumed
#: run re-derives the moving averages by replaying from here, so a start that
#: moved with the calendar would re-derive a different signal state every night.
PAPER_WARMUP_FROM = "2025-06-02"
#: The first session the book decides on: the first one no record held when
#: it was set up (the forward record then ended 2026-11-25). A paper book that
#: decided on sessions already seen would be a backtest wearing a paper label.
PAPER_DECIDE_FROM = "2026-11-27"


class PaperBook(NamedTuple):
    """One paper book the night advances: which strategy, where it is kept.

    A ``NamedTuple`` rather than a dataclass: this file is loaded from its
    path without a ``sys.modules`` entry, and a dataclass resolving its
    annotations then finds no module and raises.
    """

    strategy: str
    filename: str
    name: str
    decide_from: str
    label: str


#: The swing book, and since 2026-12-12 the two Retirement books
#: (`docs/prereg/RETIREMENT_PAPER_2026-12-12.md`): the stop ladder and its
#: plain-holding yardstick, on the same random picks. **Separate files**, so a
#: refusal or a crash in one leaves the others' records untouched. The
#: Retirement books decide from the first session no record held when they
#: were registered -- 2026-12-11 was the last captured.
SWING_BOOK = PaperBook("swing", "paper_swing.sqlite", PAPER_NAME, PAPER_DECIDE_FROM, "swing")
PAPER_BOOKS = (
    SWING_BOOK,
    PaperBook(
        "retirement-ladder",
        "paper_retirement_ladder.sqlite",
        "retirement-ladder-paper",
        "2026-12-14",
        "retirement (stop ladder)",
    ),
    PaperBook(
        "retirement-hold",
        "paper_retirement_hold.sqlite",
        "retirement-hold-paper",
        "2026-12-14",
        "retirement (plain holding, the yardstick)",
    ),
)


def run_paper_sessions() -> None:
    """Advance every paper book, each on its own; one failing stops none."""
    for book in PAPER_BOOKS:
        run_paper_session(book)


def run_paper_session(book: PaperBook = SWING_BOOK) -> None:
    """Advance one paper book through whatever tonight's capture brought.

    **After the captures, in this job, rather than a second scheduled job.**
    The rejected alternative was a separate agent at a later time; its order
    relative to the capture would be decided by the clock, and a capture that
    ran long, or a laptop that slept through one and woke for the other, would
    decide on a session the record did not yet hold. Here it cannot.

    **Never raises and never changes the exit code**, like the reports: a paper
    problem must not cost a capture. A refusal -- a hole in the record, a held
    security the splice refused -- is printed and leaves the book where it was,
    and the next night continues from there.
    """
    try:
        if not PAPER_BACKFILL.exists():
            print(f"\n--- paper: no backfill at {PAPER_BACKFILL}; not run", flush=True)
            return
        tickers = ",".join(
            (REPO / "ops" / filename).read_text(encoding="utf-8").strip()
            for _, filename in VENDORS
            if (REPO / "ops" / filename).exists()
        )
        spec = importlib.util.spec_from_file_location(
            "paper_live_shape", REPO / "scripts" / "paper_live_shape.py"
        )
        if spec is None or spec.loader is None:
            print("cannot load scripts/paper_live_shape.py", file=sys.stderr, flush=True)
            return
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        print(f"\n--- paper: {book.label}", flush=True)
        sys.argv = [
            "paper_live_shape.py",
            "--strategy",
            book.strategy,
            "--tickers",
            tickers,
            "--start",
            PAPER_WARMUP_FROM,
            "--end",
            "latest",
            "--forward",
            str(PAPER_BACKFILL),
            "--forward",
            str(OUT / "forward.sqlite"),
            "--decide-from",
            book.decide_from,
            "--record",
            # The swing book's path is read from the module constant, which
            # the tests repoint; the others live beside it.
            str(PAPER_BOOK if book is SWING_BOOK else OUT / book.filename),
            "--name",
            book.name,
            # Every night continues the book; the first night finds nothing
            # recorded and starts flat, which `--resume` reports as such.
            "--resume",
        ]
        try:
            module.main()
        except SystemExit as stop:
            if stop.code not in (None, 0):
                print(f"paper: refused, book left as it was: {stop}", file=sys.stderr, flush=True)
    except Exception as exc:
        print(f"paper session failed, the capture stands: {exc}", file=sys.stderr, flush=True)


def check_announcements() -> None:
    """Ask the SEC what each watched company announced. **Never gates.**

    Approved by the owner 2026-12-15. Last, after the paper books: it can wait
    on a slow site for minutes, nothing else tonight reads what it writes, and
    the books must not wait for it. An announcement missed tonight is in the
    feed tomorrow with its own time on it, so unlike a price it can be asked
    for again.

    Never raises and never changes the exit code, like the reports above.
    """
    try:
        src = str(REPO / "src")
        if src not in sys.path:
            sys.path.insert(0, src)
        from tradeit.cli import build_parser

        record, corpus = OUT / "forward.sqlite", REPO / "research01.sqlite"
        files = [REPO / "ops" / name for _, name in VENDORS if (REPO / "ops" / name).exists()]
        print("\n--- company announcements (SEC)", flush=True)
        asked = ["forward", "announcements", "--record", str(record), "--corpus", str(corpus)]
        for path in files:
            asked += ["--universe", str(path)]
        args = build_parser().parse_args(asked)
        args.func(args)
    except Exception as exc:
        print(f"announcements not checked, the capture stands: {exc}", file=sys.stderr, flush=True)


def main(argv: list[str] | None = None) -> int:
    # **`--dry-run` is passed straight through**, so the scheduled job can be
    # proved end to end without spending a vendor's daily allowance. Without
    # it the only way to check this file was to let it run for real, which
    # costs credits and writes rows -- so in practice nobody checked it, and
    # the first proof of a change was the unattended 22:10 run. A dry run
    # resolves tickers against the corpus and reports exactly what each vendor
    # would be asked, which is where the mistakes have actually been.
    dry_run = "--dry-run" in (argv if argv is not None else sys.argv[1:])
    os.chdir(REPO)  # forward_capture.py puts a relative "src" on sys.path
    snapshot_record()
    stamp = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    print(f"=== forward capture {stamp} ===", flush=True)
    print(f"credentials loaded: {load_env(REPO / '.env')} names", flush=True)
    # **Before the captures**, so the night's silence report reads a current
    # index rather than yesterday's. `load_env` has just run, so
    # EDGAR_USER_AGENT is available.
    if not dry_run:
        refresh_edgar_index()

    # Imported from its path rather than by name: `scripts/` is not a package
    # and must not become one just to be scheduled. Loaded once and called per
    # vendor, so the two runs share an interpreter but nothing else.
    spec = importlib.util.spec_from_file_location(
        "forward_capture", REPO / "scripts" / "forward_capture.py"
    )
    if spec is None or spec.loader is None:
        print("cannot load scripts/forward_capture.py", file=sys.stderr)
        return 2
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    worst = 0
    for source, filename in VENDORS:
        path = REPO / "ops" / filename
        universe = path.read_text(encoding="utf-8").strip() if path.exists() else ""
        if not universe:
            # Not an error. An empty or absent file is how a vendor is turned
            # off, and a vendor being off must not take the other one down.
            print(f"\n--- {source}: {filename} is empty or absent; skipping", flush=True)
            continue
        print(f"\n--- {source}: {universe.count(',') + 1} symbols", flush=True)
        sys.argv = [
            "forward_capture.py",
            "--source",
            source,
            "--tickers",
            universe,
            "--lookback",
            str(LOOKBACK),
            "--record",
            str(OUT / "forward.sqlite"),
            "--journal",
            str(OUT / "forward_journal.jsonl"),
        ]
        if dry_run:
            sys.argv.append("--dry-run")
        try:
            code = int(module.main())
        except SystemExit as exit_code:
            # `forward_capture` refuses by raising SystemExit -- a missing
            # credential, for instance. **One vendor's refusal must not cancel
            # the other's capture**, because a day not captured is gone and
            # half a day is worth more than none.
            code = int(exit_code.code or 1)
            print(f"{source}: {exit_code}", file=sys.stderr, flush=True)
        worst = max(worst, code)
    # After the captures, never before: they read what the captures wrote.
    # Neither touches `worst` -- see their docstrings.
    report_discontinuities()
    report_silences()
    if not dry_run:
        run_paper_sessions()
        check_announcements()
    return worst


#: What the last text that was sent covered. Beside the records it describes.
TEXT_STATE = OUT / "nightly_text.json"
#: The variable in ``.env`` holding the number or address to text. Absent, no
#: text is sent. **Never printed**: the log is not the place for it.
TEXT_TO = "TRADEIT_TEXT_TO"
#: The oldest the newest copy of the record may be. Taken every night.
BACKUP_WITHIN = dt.timedelta(hours=26)

#: The recipient and the text arrive as arguments, never spliced into the
#: script: a company name with a quote in it is data here and cannot be code.
_SEND = """
on run {recipient, body}
  with timeout of 90 seconds
    tell application "Messages"
      set service1 to first account whose service type is iMessage and enabled is true
      send body to participant recipient of service1
    end tell
  end timeout
end run
"""


def send_text(body: str, to: str) -> None:
    """Hand one message to the Messages app. Raises when it is not accepted.

    **Through the owner's own iMessage, to the owner.** Approved 2026-12-16.
    Rejected: a notification service, which needs an account, and would put the
    portfolios in front of a company they have no reason to be in front of.

    ``osascript`` is run directly, with no shell, and opens nothing under
    ``~/Documents``, so this module's rule about macOS file permissions holds.
    macOS asked once whether this interpreter may control Messages; a timeout
    here usually means that answer was withdrawn in System Settings.

    Accepted is not delivered: Messages queues what it cannot send yet, and
    does not say so here.
    """
    subprocess.run(
        ["/usr/bin/osascript", "-e", _SEND, to, body],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
        cwd="/",
    )


def _problems(code: int, crashed: bool) -> list[str]:
    """What went wrong that the portfolios' own dates do not show."""
    out = []
    if crashed:
        out.append("The nightly run stopped before it finished.")
    elif code:
        out.append("The price download did not finish cleanly.")
    newest = max((p.stat().st_mtime for p in BACKUPS.glob("forward-*.sqlite")), default=None)
    if newest is None or dt.datetime.now(dt.UTC).timestamp() - newest > (
        BACKUP_WITHIN.total_seconds()
    ):
        out.append("The nightly copy of the price record was not made.")
    return out


def text_owner(code: int = 0, *, crashed: bool = False, send: bool = True) -> None:
    """Text the owner what the night did. Last of all, and **never gates.**

    ``send=False`` prints it instead and remembers nothing.

    What it covered is written down only after Messages accepts it, so a night
    whose text failed is told in the next one rather than lost. When the summary
    itself cannot be made, a text saying so goes out in its place: the night the
    code breaks is the night a silence would be read as a quiet market.
    """
    try:
        to = os.environ.get(TEXT_TO, "").strip()
        if send and not to:
            print(f"\n--- text: no {TEXT_TO} in .env; none sent", flush=True)
            return
        covers: dict[str, object] | None = None
        body: str | None
        try:
            body, covers = _summary(_problems(code, crashed))
        except Exception as exc:
            print(f"text: no summary: {exc}", file=sys.stderr, flush=True)
            wrong = _problems(code, crashed)
            body = "\n".join(
                [
                    "TradeIt",
                    "",
                    "SOMETHING WENT WRONG",
                    *wrong,
                    "Tonight's summary could not be written. Open TradeIt to check.",
                ]
            )
        if body is None:
            print("\n--- text: nothing new since the last one; none sent", flush=True)
            return
        if not send:
            print(f"\n--- text: would say\n{body}", flush=True)
            return
        send_text(body, to)
        if covers is not None:
            written = TEXT_STATE.with_suffix(".tmp")
            written.write_text(json.dumps(covers), encoding="utf-8")
            written.replace(TEXT_STATE)
        print("\n--- text: handed to Messages", flush=True)
    except subprocess.CalledProcessError as exc:
        # Messages' own words only. The exception's text repeats the whole
        # command, and the recipient is in it.
        print(f"text not sent: {str(exc.stderr).strip()}", file=sys.stderr, flush=True)
    except subprocess.TimeoutExpired:
        print("text not sent: Messages did not answer", file=sys.stderr, flush=True)
    except Exception as exc:
        print(f"text not sent: {type(exc).__name__}", file=sys.stderr, flush=True)


def _summary(problems: list[str]) -> tuple[str | None, dict[str, object] | None]:
    """``(the text or None, what it covers)``, read from the records as they stand."""
    src = str(REPO / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from tradeit.api.nightly_text import LastText, nightly_text

    last = LastText()
    if TEXT_STATE.exists():
        held = json.loads(TEXT_STATE.read_text(encoding="utf-8"))
        last = LastText(at=dt.datetime.fromisoformat(held["at"]), sessions=dict(held["sessions"]))

    def reading(path: Path) -> Session:
        # Read-only, and a missing file raises rather than being created.
        return Session(create_engine(f"sqlite:///file:{path}?mode=ro&uri=true", future=True))

    paths = [OUT / book.filename for book in PAPER_BOOKS]
    sessions = [reading(p) for p in (*paths, REPO / "research01.sqlite", OUT / "forward.sqlite")]
    try:
        *books, corpus, forward = sessions
        text = nightly_text(books, corpus=corpus, forward=forward, last=last, problems=problems)
    finally:
        for session in sessions:
            session.close()
    if text is None:
        return None, None
    assert text.covers.at is not None
    return text.body, {"at": text.covers.at.isoformat(), "sessions": text.covers.sessions}


def run(argv: list[str] | None = None) -> int:
    """The night, then the text about it -- whatever became of the night.

    Outside `main` so that a crash in `main` is something this can still report,
    and so that nothing which calls `main` to test the capture sends a message.
    ``--text-only`` sends what the records already hold without capturing
    anything; with ``--dry-run`` the text is printed and not sent.
    """
    asked = argv if argv is not None else sys.argv[1:]
    code, crashed = 0, False
    if "--text-only" not in asked:
        try:
            code = main(asked)
        except (Exception, SystemExit):
            traceback.print_exc()
            code, crashed = 1, True
    # `main` loads this too, unless it died first. Names already set are kept.
    load_env(REPO / ".env")
    text_owner(code, crashed=crashed, send="--dry-run" not in asked)
    return code


if __name__ == "__main__":
    raise SystemExit(run())
