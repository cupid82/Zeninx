"""
The shapes the brain thinks in.

Everything is a plain dataclass with `to_dict` / `from_dict`, because every one
of these ends up in a JSON file the user can open and read. There is no ORM and
no schema library — a trading record you cannot inspect in a text editor at
three in the morning is worse than no record.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any


def utcnow() -> str:
    """ISO-8601 in UTC, to the second. Matches what the Node app writes."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')


def parse_time(value: str | None) -> datetime | None:
    """Parse the Node app's ISO timestamps. Returns None rather than raising."""
    if not value:
        return None
    text = str(value).strip().replace('Z', '+00:00')
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def stable_id(prefix: str, *parts: Any) -> str:
    """
    A short id that is the same every time it is derived from the same facts.

    Rules are re-derived from the journal on every cycle. If ids were random,
    each cycle would produce a brand new rule that had never been tested, and
    nothing would ever accumulate evidence.
    """
    digest = hashlib.sha256('|'.join(str(p) for p in parts).encode('utf-8')).hexdigest()
    return f'{prefix}_{digest[:12]}'


# ---------------------------------------------------------------------------
# Trades
# ---------------------------------------------------------------------------


@dataclass
class Trade:
    """
    One closed trade, normalised out of the Node journal.

    R-multiples rather than currency throughout: an account that grows changes
    what a dollar means, and comparing a $12 win from last month against a $20
    win today measures the balance, not the decision.
    """

    id: str
    symbol: str
    timeframe: str
    direction: str
    setup_tag: str
    opened_at: str
    closed_at: str
    entry_price: float
    exit_price: float
    stop_price: float
    target_price: float | None
    r_multiple: float
    pnl_currency: float
    risk_currency: float
    planned_rr: float | None
    exit_reason: str
    followed_rules: bool
    mae: float
    mfe: float
    note: str = ''
    error_tag: str = ''
    entry_type: str = 'market'

    @property
    def won(self) -> bool:
        return self.r_multiple > 0

    @property
    def opened(self) -> datetime | None:
        return parse_time(self.opened_at)

    @property
    def closed(self) -> datetime | None:
        return parse_time(self.closed_at)

    @property
    def hold_minutes(self) -> float | None:
        start, end = self.opened, self.closed
        if not start or not end:
            return None
        return (end - start).total_seconds() / 60.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict) -> 'Trade':
        return cls(**raw)


# ---------------------------------------------------------------------------
# Mistakes
# ---------------------------------------------------------------------------


@dataclass
class Mistake:
    """One detector firing on one trade."""

    trade_id: str
    code: str
    detail: str
    symbol: str = ''
    setup_tag: str = ''
    at: str = ''
    #: R lost to this specific error where that can be estimated, else None.
    cost_r: float | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict) -> 'Mistake':
        return cls(**raw)


# ---------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------

#: candidate — noticed, not yet trusted, not shown to the model
#: active     — evidence survived the permutation test; in the prompt
#: retired    — was active, stopped paying, kept for the record
STATES = ('candidate', 'active', 'retired')


@dataclass
class Rule:
    """
    A claim about how to trade better, with the evidence that produced it and
    the score that keeps it honest.

    `text` is what the model reads. It has to be an instruction, not an
    observation: "do not take continuation entries on XAUUSD below ADX 20" is
    actionable, "XAUUSD chop hurts performance" is a mood.
    """

    id: str
    code: str
    scope: str
    scope_value: str
    text: str
    state: str = 'candidate'

    #: The current measurement, refreshed on every cycle.
    effect_r: float = 0.0
    p_value: float = 1.0
    sample: int = 0
    evidence: list[str] = field(default_factory=list)

    #: What it looked like at the moment it was promoted, frozen there.
    #:
    #: Kept separate from the live figures because retirement is a comparison
    #: between the two. Letting the current measurement overwrite the baseline
    #: — which an earlier version of this did — means a rule can never be seen
    #: to have decayed, because the thing it would be compared against moves
    #: with it.
    baseline_effect_r: float | None = None
    baseline_sample: int = 0

    proposed_at: str = field(default_factory=utcnow)
    activated_at: str | None = None
    retired_at: str | None = None
    retired_reason: str = ''

    #: Re-scored on every cycle once active — this is what catches a rule that
    #: was true in March and is not true now.
    reviews: list[dict] = field(default_factory=list)

    @property
    def active(self) -> bool:
        return self.state == 'active'

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict) -> 'Rule':
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in raw.items() if k in known})


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------


@dataclass
class Strategy:
    """
    A strategy document the user wrote, parsed into something the brain can
    attach trades to and score.

    `setup_tags` is the join key: the model writes a `setup_tag` on every trade,
    and that is what links a live result back to the strategy that called for it.
    """

    name: str
    path: str
    #: The document's own headline and where it was taken from. Presentation
    #: only — nothing joins on them — but Resources mode has to be able to name
    #: a strategy the way Strategy mode names it, and that name lives here.
    title: str = ''
    source: str = ''
    markets: list[str] = field(default_factory=list)
    timeframes: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    setup_tags: list[str] = field(default_factory=list)
    sections: dict[str, str] = field(default_factory=dict)
    body: str = ''
    updated_at: str = field(default_factory=utcnow)

    #: Filled in by the evaluator, not by the document.
    verdict: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict) -> 'Strategy':
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in raw.items() if k in known})


# ---------------------------------------------------------------------------
# Lessons (read out of the Node memory file)
# ---------------------------------------------------------------------------


@dataclass
class Lesson:
    """An entry from qwen-memory.json, in the brain's own shape."""

    id: str
    kind: str
    text: str
    at: str = ''
    symbol: str = ''
    source: str = ''
    pinned: bool = False
    outcome: str = ''
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)
