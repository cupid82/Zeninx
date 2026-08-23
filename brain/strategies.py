"""
Strategy documents — how the model comes to understand a system it is given.

The user writes a strategy as markdown. This turns it into something the brain
can do three things with: hand the relevant parts to the model at the moment
they matter, attach live trades to it, and eventually tell the user whether it
works.

Format — frontmatter, then sections:

    ---
    name: liquidity-sweep-reversal
    markets: [XAUUSD, BTCUSD]
    timeframes: [15m, 1h]
    setup_tags: [sweep-reversal, liq-grab]
    tags: [reversal, liquidity]
    ---

    ## Idea
    Price runs the obvious stops above a range high, fails to hold, and closes
    back inside. The sweep is the entry trigger, not the range.

    ## Entry
    - 15m close back inside the range after a wick through the high
    - ...

    ## Stop
    Beyond the sweep wick.

    ## Target
    Opposite side of the range.

    ## Invalidation
    A second close outside the range. The level is gone; do not fade it again.

`setup_tags` is the load-bearing field. The model writes a `setup_tag` on every
trade it opens, and that string is the only link between a document sitting in a
folder and a result in the journal. Without it a strategy can be read but never
scored, which makes it advice rather than a system.

The frontmatter parser handles the flat subset used above — `key: value` and
`key: [a, b, c]` — deliberately, rather than pulling in a YAML dependency for
five lines of metadata.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import config
from .jsonstore import write_json
from .models import Strategy, Trade, utcnow
from .stats import describe_edge, summarise


FRONTMATTER = re.compile(r'^---\s*\n(.*?)\n---\s*\n?', re.DOTALL)
HEADING = re.compile(r'^##+\s+(.+?)\s*$', re.MULTILINE)


def _parse_scalar(raw: str) -> str | list[str] | bool:
    value = raw.strip()

    if value.startswith('[') and value.endswith(']'):
        inner = value[1:-1].strip()
        if not inner:
            return []
        return [item.strip().strip('"\'') for item in inner.split(',') if item.strip()]

    if value.lower() in ('true', 'false'):
        return value.lower() == 'true'

    return value.strip('"\'')


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Split leading frontmatter from the body. No frontmatter is fine."""
    match = FRONTMATTER.match(text)
    if not match:
        return {}, text

    meta: dict = {}
    for line in match.group(1).splitlines():
        line = line.strip()
        if not line or line.startswith('#') or ':' not in line:
            continue
        key, _, raw = line.partition(':')
        meta[key.strip().lower()] = _parse_scalar(raw)

    return meta, text[match.end():]


def split_sections(body: str) -> dict[str, str]:
    """`## Heading` blocks, keyed by lower-cased heading."""
    sections: dict[str, str] = {}
    headings = list(HEADING.finditer(body))

    for index, match in enumerate(headings):
        start = match.end()
        end = headings[index + 1].start() if index + 1 < len(headings) else len(body)
        content = body[start:end].strip()
        if content:
            sections[match.group(1).strip().lower()] = content

    return sections


def _as_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    text = str(value).strip()
    if not text:
        return []
    return [part.strip() for part in text.split(',') if part.strip()]


def parse_strategy(path: Path) -> Strategy:
    """Read one strategy document."""
    text = path.read_text(encoding='utf-8')
    meta, body = parse_frontmatter(text)
    sections = split_sections(body)

    name = str(meta.get('name') or path.stem).strip()

    # A document with no setup_tags can still be read by the model; it just
    # cannot be scored. Defaulting to the file stem gives it a fighting chance
    # of matching a tag the model writes.
    setup_tags = _as_list(meta.get('setup_tags')) or [name]

    return Strategy(
        name=name,
        path=str(path),
        title=str(meta.get('title') or '').strip() or name,
        source=str(meta.get('source') or '').strip(),
        markets=[m.upper() for m in _as_list(meta.get('markets'))],
        timeframes=_as_list(meta.get('timeframes')),
        tags=_as_list(meta.get('tags')),
        setup_tags=[t.lower() for t in setup_tags],
        sections=sections,
        body=body.strip(),
        updated_at=utcnow(),
    )


def load_strategies(directory: Path | None = None) -> list[Strategy]:
    """Every .md document in the strategies folder, by name."""
    folder = directory or config.PATHS.strategies_dir
    if not folder.exists():
        return []

    found = []
    for path in sorted(folder.glob('*.md')):
        try:
            found.append(parse_strategy(path))
        except OSError:
            # One unreadable file must not take down a learning cycle.
            continue

    return found


# ---------------------------------------------------------------------------
# Attaching results
# ---------------------------------------------------------------------------


def _normalise(tag: str) -> str:
    """Loose match: the model writes free text and will not match exactly."""
    return re.sub(r'[^a-z0-9]+', '', str(tag).lower())


def matches(strategy: Strategy, trade: Trade) -> bool:
    """
    Does this trade belong to this strategy?

    Matching is fuzzy on purpose. The model writes `setup_tag` by hand, so
    "sweep reversal", "sweep-reversal" and "SweepReversal" are the same
    intention and all three have to land on the same strategy. Substring
    matching in both directions catches "sweep-reversal-gold" too.
    """
    trade_tag = _normalise(trade.setup_tag)
    if not trade_tag:
        return False

    for tag in strategy.setup_tags:
        candidate = _normalise(tag)
        if not candidate:
            continue
        if candidate == trade_tag or candidate in trade_tag or trade_tag in candidate:
            return True

    return False


def evaluate(strategy: Strategy, trades: list[Trade]) -> dict:
    """
    Score a strategy against the trades taken under it.

    The verdict is deliberately conservative — see stats.describe_edge. A
    strategy with eight profitable trades has not been proven; it has not yet
    been disproven, and the difference matters when the next step is risking
    more on it.
    """
    mine = [t for t in trades if matches(strategy, t)]
    summary = summarise([t.r_multiple for t in mine])

    by_symbol: dict[str, dict] = {}
    for trade in mine:
        by_symbol.setdefault(trade.symbol, []).append(trade.r_multiple)

    verdict = {
        'trades': summary.n,
        'expectancy_r': summary.expectancy,
        'total_r': summary.total_r,
        'win_rate': summary.win_rate,
        'profit_factor': summary.profit_factor,
        't_stat': summary.t_stat,
        'max_drawdown_r': summary.max_drawdown_r,
        'verdict': describe_edge(summary),
        'trade_ids': [t.id for t in mine],
        'by_symbol': {
            symbol: summarise(values).to_dict() for symbol, values in sorted(by_symbol.items())
        },
        'evaluated_at': utcnow(),
    }

    strategy.verdict = verdict
    return verdict


def build_index(trades: list[Trade], directory: Path | None = None) -> list[Strategy]:
    """Parse every strategy, score each one, and write the index."""
    found = load_strategies(directory)
    for strategy in found:
        evaluate(strategy, trades)

    write_json(
        config.PATHS.strategy_index,
        {
            'version': 1,
            'updated': utcnow(),
            'count': len(found),
            'strategies': [s.to_dict() for s in found],
        },
    )
    return found


def unmatched_setups(strategies: list[Strategy], trades: list[Trade]) -> dict[str, int]:
    """
    Setup tags in the journal that no strategy document claims.

    Worth surfacing: either the model is inventing setups nobody wrote down, or
    a document's `setup_tags` do not match what it actually writes. Both are
    real problems and both are invisible without this.
    """
    orphans: dict[str, int] = {}
    for trade in trades:
        if any(matches(strategy, trade) for strategy in strategies):
            continue
        orphans[trade.setup_tag] = orphans.get(trade.setup_tag, 0) + 1

    return dict(sorted(orphans.items(), key=lambda item: -item[1]))


TEMPLATE = '''---
name: {name}
markets: [XAUUSD, BTCUSD]
timeframes: [15m, 1h]
setup_tags: [{tag}]
tags: []
---

## Idea
One paragraph. What inefficiency is this trading, and why does it exist?

## Entry
- The condition that has to be true
- The trigger that says now

## Stop
Where the idea is proven wrong. Not a distance — a place.

## Target
Where the move is expected to run out, and why there.

## Invalidation
What makes this setup stop applying entirely, as opposed to just losing.

## Notes
Anything the model should know that is not covered above.
'''


def scaffold(name: str, directory: Path | None = None) -> Path:
    """Write a blank strategy document to fill in."""
    folder = directory or config.PATHS.strategies_dir
    folder.mkdir(parents=True, exist_ok=True)

    slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-') or 'strategy'
    path = folder / f'{slug}.md'

    if path.exists():
        raise FileExistsError(f'{path} already exists')

    path.write_text(TEMPLATE.format(name=slug, tag=slug), encoding='utf-8')
    return path
