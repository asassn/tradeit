# Strategy definitions

One JSON file per version of each strategy, written by the strategy builder or
seeded from `src/tradeit/strategy/library.py`. **A file is never edited**: an
edit is a new file at the next version number, at Draft, naming its parent's
digest. `tests/unit/test_strategy_store.py` recomputes every digest and fails on
a file changed in place.

**Nothing here trades.** The nightly run builds from the library, in code; the
library's versions are pinned to their files here, not loaded from them. A
draft reaches trading only by being written into the library, on purpose.

See `docs/STRATEGY_BUILDER.md` §11 and `docs/adr/0041-a-builder-run-is-a-registered-trial.md`.
