"""
Qwen's brain — the part that learns.

The Node app is the body: it reads charts, places paper trades and keeps the
record. It has no memory of *why* anything worked. This package is the part
that reads that record back, works out what the account is actually teaching,
and hands the model a short brief it can act on next run.

The whole thing is pure standard library. No pip install, no version drift,
nothing to break on a machine that has not been touched in a month.

Two ideas hold it together:

1. A lesson is a claim, and a claim needs evidence.
   Nothing the system notices becomes a rule the model reads until the
   difference it claims survives a permutation test. Three lucky trades look
   exactly like an edge if you never check, and an agent that "learns" from
   three lucky trades gets worse every week, confidently.

2. The record is the only teacher that cannot flatter you.
   Every rule keeps the trade ids it was built from, and keeps being scored
   after it goes live. A rule that stops paying is retired automatically.

Entry points:

    python -m brain reflect        run a learning cycle over the journal
    python -m brain brief XAUUSD   what the model should read before trading it
    python -m brain rules          the rule book and where each rule stands
    python -m brain serve          HTTP, so the Node app can ask

See README-brain.md for the whole picture.
"""

__version__ = '1.0.0'

__all__ = [
    'config',
    'jsonstore',
    'models',
    'stats',
    'permutation',
    'journal',
    'mistakes',
    'rules',
    'strategies',
    'retrieval',
    'reflect',
    'brief',
]
