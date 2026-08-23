"""
Every path and every threshold, in one file.

The thresholds are the system's judgement, so they are stated as constants with
the reasoning next to them rather than buried as magic numbers three modules
deep. Change them here and the whole brain changes its mind consistently.

Anything can be overridden with an environment variable, which is what the
tests use to point the package at a temporary directory instead of the real
account.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# The project root: the directory holding paper-account.json, i.e. the parent
# of this package. ZENIN_ROOT overrides it.
ROOT = Path(os.environ.get('ZENIN_ROOT', Path(__file__).resolve().parent.parent))


def _load_dotenv(path: Path) -> None:
    """
    Read KEY=VALUE lines from .env into the environment, if it exists.

    Hand-rolled rather than `python-dotenv` for the reason stated at the top of
    `candles.py`: the brain runs on the standard library, and a secret store
    that needs a package index to be readable is a bad secret store.

    A variable already set in the real environment always wins. That ordering
    is what lets the tests and the Node parent override anything on the file
    without editing it.
    """
    try:
        text = path.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError):
        return

    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        name, _, value = line.partition('=')
        name = name.strip()
        value = value.strip().strip('"').strip("'")
        if name and name not in os.environ:
            os.environ[name] = value


# Loaded at import, before anything reads a credential off the environment.
# `store.py` in particular resolves MONGODB_URI at module scope, and it imports
# this module first precisely so that the file has already been applied.
_load_dotenv(ROOT / '.env')


def _path(env: str, default: str) -> Path:
    """A path from the environment, else `default` under the project root."""
    raw = os.environ.get(env)
    return Path(raw) if raw else ROOT / default


@dataclass(frozen=True)
class Paths:
    """Where everything lives. Read from the Node app, written beside it."""

    root: Path = field(default_factory=lambda: ROOT)

    # Written by the Node app. The brain only ever reads these two.
    account: Path = field(default_factory=lambda: _path('ZENIN_ACCOUNT', 'paper-account.json'))
    memory: Path = field(default_factory=lambda: _path('ZENIN_MEMORY', 'qwen-memory.json'))

    # Written by the brain. Kept separate so a learning cycle can never corrupt
    # the trading record — the account file is the source of truth and this
    # package has no code that opens it for writing.
    brain_dir: Path = field(default_factory=lambda: _path('ZENIN_BRAIN', 'brain-data'))

    @property
    def rulebook(self) -> Path:
        return self.brain_dir / 'rulebook.json'

    @property
    def mistakes(self) -> Path:
        return self.brain_dir / 'mistakes.json'

    @property
    def cycles(self) -> Path:
        """One record per learning cycle — the brain's own history."""
        return self.brain_dir / 'cycles.json'

    @property
    def strategies_dir(self) -> Path:
        """Markdown strategy documents, one per file. The user writes these."""
        return self.brain_dir / 'strategies'

    @property
    def strategy_index(self) -> Path:
        return self.brain_dir / 'strategy-index.json'

    def ensure(self) -> None:
        """Create the brain's own directories. Never touches the Node files."""
        self.brain_dir.mkdir(parents=True, exist_ok=True)
        self.strategies_dir.mkdir(parents=True, exist_ok=True)


PATHS = Paths()


# ---------------------------------------------------------------------------
# Evidence thresholds
# ---------------------------------------------------------------------------

#: Below this many trades a cohort is an anecdote. Expectancy on three trades
#: has a standard error wider than any effect worth acting on.
MIN_EVIDENCE = 5

#: A rule needs this much evidence before it is allowed into the prompt.
PROMOTE_AFTER = 8

#: How strong the difference must look before a rule is proposed at all.
#: In R. Smaller than this and it is not worth a line of the model's context.
MIN_EFFECT_R = 0.25

#: Permutation p-value a rule must beat to go active. 0.05 is convention;
#: it is set here so it can be argued with.
MAX_P_VALUE = 0.05

#: Permutations per test. 2000 gives a p-value resolution of 0.0005, which is
#: finer than any decision made off it, and still runs in well under a second.
PERMUTATIONS = 2000

#: Fixed seed. A learning cycle that reaches a different verdict each time it
#: runs on the same data is not measuring anything.
SEED = 20260812


# ---------------------------------------------------------------------------
# Rule lifecycle
# ---------------------------------------------------------------------------

#: Once active, a rule must keep earning its place. After this many further
#: trades in its scope it is re-scored, and retired if the edge has gone.
REVIEW_AFTER = 12

#: A rule whose measured effect falls below this on review is retired. Set
#: below MIN_EFFECT_R deliberately: promotion should be harder than survival,
#: or rules flap in and out on noise.
RETIRE_BELOW_R = 0.10

#: Hard cap on active rules. The model has a finite context and a finite
#: attention span; twelve rules it reads beat forty it skims.
MAX_ACTIVE_RULES = 12


# ---------------------------------------------------------------------------
# The brief
# ---------------------------------------------------------------------------

#: How many recalled lessons ride along with the rules.
BRIEF_LESSONS = 6

#: Characters. The brief competes with the chart read for context, and on a 4B
#: model at ~7 tok/s every 400 characters is about a second and a half of wall
#: clock on every single run.
BRIEF_BUDGET = 2600


# ---------------------------------------------------------------------------
# Mistake detection
# ---------------------------------------------------------------------------

#: MFE above this on a losing trade means price paid you and you did not take
#: it — the trade was right and the management was wrong.
GAVE_BACK_R = 1.5

#: MAE this deep on a winner means the stop was nearly hit. Won, but not by
#: design, and the same entry loses on a slightly worse tick.
NEAR_MISS_R = 0.8

#: A trade opened within this many minutes of a loss closing is flagged for
#: review as a possible revenge entry.
REVENGE_MINUTES = 30

#: Planned reward:risk below this needs a hit rate most strategies do not have.
MIN_PLANNED_RR = 1.0
