"""
The brief — everything the brain has learned, compressed to what fits.

This is the only part of the package the model ever sees, so it is the only part
where brevity is a correctness requirement rather than a style preference. On
qwen3:4b at roughly 7 tokens a second, every 400 characters added here costs
about a second and a half on every single run, on every symbol, forever.

So the brief is ruthless:

  - Active rules only. Candidates are still being tested and a rule the model
    half-follows corrupts the evidence for whether it works.
  - Rules relevant to *this* symbol first, then global ones.
  - Lessons retrieved against the symbol, not dumped.
  - The strategy in play, if one matches, and only the sections that matter.
  - Hard character budget, applied last, cutting the weakest items.

Everything is plain text with the same block-header convention the Node prompt
already uses, so it drops in next to CHART READ and PAPER ACCOUNT without the
model having to learn a second format.
"""

from __future__ import annotations

from . import config, journal, retrieval, rules as rules_mod, strategies as strategies_mod
from .models import Rule
from .stats import summarise


def _display_symbol(symbol: str) -> str:
    """`CRYPTO:BTCUSD` and `BTCUSD` have to match — the journal stores the latter."""
    return str(symbol or '').split(':')[-1].upper().strip()


#: Two rules of the same family covering this much of the same trades are the
#: same lesson said twice. Measured against the smaller cohort, so a global rule
#: is recognised as the echo of a narrower one that fully contains it.
ECHO_OVERLAP = 0.7


def _drop_echoes(ranked: list[Rule]) -> list[Rule]:
    """
    Keep the sharpest statement of each finding, drop the restatements.

    The same fault is tested at several scopes on purpose — "you give back
    winners" and "you give back winners on gold" are different fixes and only
    the record can say which is true. But when both clear the bar on
    essentially the same trades, printing both spends the model's context
    twice on one lesson and splits its attention across two phrasings of it.

    The list arrives sorted strongest-first, so the survivor is the most
    specific, largest-effect version of each finding.
    """
    kept: list[Rule] = []

    for rule in ranked:
        mine = set(rule.evidence)
        echo = False

        for chosen in kept:
            if rules_mod.family(chosen.code) != rules_mod.family(rule.code):
                continue
            theirs = set(chosen.evidence)
            smaller = min(len(mine), len(theirs))
            if smaller and len(mine & theirs) / smaller >= ECHO_OVERLAP:
                echo = True
                break

        if not echo:
            kept.append(rule)

    return kept


def _relevant(rule: Rule, symbol: str, setup_tags: set[str]) -> bool:
    if rule.scope == 'global':
        return True
    if rule.scope == 'symbol':
        return rule.scope_value.upper() == symbol
    if rule.scope == 'direction':
        return rule.scope_value.split()[0].upper() == symbol
    if rule.scope == 'setup':
        return not setup_tags or rule.scope_value.lower() in setup_tags
    return True


def build(
    symbol: str = '',
    interval: str = '',
    budget: int | None = None,
) -> dict:
    """
    Assemble the brief for one symbol.

    Returns both the rendered text and the parts it was built from, so a caller
    can render it differently — the HTTP service hands the structured form to
    anything that wants to show it in a UI.
    """
    want = _display_symbol(symbol)
    limit = budget or config.BRIEF_BUDGET

    trades = journal.load_trades()
    lessons = journal.load_lessons()
    book = rules_mod.load_rulebook()
    strategy_docs = strategies_mod.load_strategies()

    mine = [t for t in trades if t.symbol.upper() == want] if want else []
    setup_tags = {t.setup_tag.lower() for t in mine}

    # --- rules -------------------------------------------------------------
    ranked = [r for r in rules_mod.active_rules(book) if _relevant(r, want, setup_tags)]

    # Symbol-specific rules outrank global ones at equal strength: a rule about
    # the chart in front of it is more actionable than a rule about the book.
    ranked.sort(key=lambda r: (r.scope == 'global', -abs(r.effect_r)))
    ranked = _drop_echoes(ranked)[: config.MAX_ACTIVE_RULES]

    # --- lessons -----------------------------------------------------------
    query = ' '.join(filter(None, [want, interval, *sorted(setup_tags)])) or 'trading'
    index = retrieval.index_lessons(lessons)
    # Pinned entries are the standing rules the user set by hand; they should
    # not be crowded out by a fresher observation about something else.
    boost = {lesson.id: 2.0 for lesson in lessons if lesson.pinned}
    hits = index.search(query, limit=config.BRIEF_LESSONS, boost=boost)

    # --- strategy ----------------------------------------------------------
    playing = None
    for strategy in strategy_docs:
        if want and strategy.markets and want not in strategy.markets:
            continue
        if setup_tags and not any(
            strategies_mod.matches(strategy, t) for t in mine
        ):
            continue
        playing = strategy
        break

    if playing is not None:
        strategies_mod.evaluate(playing, trades)

    # --- record ------------------------------------------------------------
    record = summarise([t.r_multiple for t in mine]) if mine else None

    text = _render(want, interval, ranked, hits, playing, record, limit)

    return {
        'symbol': want,
        'interval': interval,
        'text': text,
        'characters': len(text),
        'rules': [r.to_dict() for r in ranked],
        'lessons': [{'id': h.id, 'text': h.meta.get('raw', h.text), 'score': h.score} for h in hits],
        'strategy': playing.to_dict() if playing else None,
        'record': record.to_dict() if record else None,
    }


def _render(
    symbol: str,
    interval: str,
    ranked: list[Rule],
    hits: list,
    playing,
    record,
    limit: int,
) -> str:
    blocks: list[tuple[int, str]] = []

    if ranked:
        # Trimmed rule by rule rather than dropped whole. The rules are the most
        # valuable thing in the brief and also the largest, so an all-or-nothing
        # block would either blow the budget or throw away everything the system
        # has learned. The strongest rule is always kept, even if it alone is
        # over budget — a truncated instruction is worse than a long one.
        lines = ['--- WHAT THE RECORD HAS TAUGHT YOU (earned, not assumed) ---']
        spent = len(lines[0])

        for rule in ranked:
            line = (
                f'• {rule.text}'
                f'  [{rule.sample} trades, {rule.effect_r:+.2f}R, p={rule.p_value:g}]'
            )
            if len(lines) > 1 and spent + len(line) + 1 > limit:
                break
            lines.append(line)
            spent += len(line) + 1

        # Priority 0: these outrank everything else in the brief.
        blocks.append((0, '\n'.join(lines)))

    if record is not None and record.n:
        blocks.append(
            (
                1,
                f'--- YOUR RECORD ON {symbol} ---\n'
                f'{record.n} closed, {record.expectancy}R each, {record.total_r}R total, '
                f'{record.win_rate}% won, worst drawdown {record.max_drawdown_r}R.',
            )
        )

    if playing is not None:
        lines = [f'--- STRATEGY IN PLAY: {playing.name} ---']
        for heading in ('idea', 'entry', 'stop', 'target', 'invalidation'):
            content = playing.sections.get(heading)
            if content:
                lines.append(f'{heading.upper()}: {" ".join(content.split())}')

        verdict = playing.verdict or {}
        if verdict.get('trades'):
            lines.append(
                f'ITS RECORD: {verdict["trades"]} trades, {verdict["expectancy_r"]}R each. '
                f'{verdict["verdict"]}'
            )
        blocks.append((2, '\n'.join(lines)))

    if hits:
        lines = ['--- RELEVANT NOTES ---']
        for hit in hits:
            lines.append(f'• {hit.meta.get("raw", hit.text)}')
        blocks.append((3, '\n'.join(lines)))

    if not blocks:
        return (
            '--- WHAT THE RECORD HAS TAUGHT YOU ---\n'
            'Nothing yet. Not enough closed trades to draw a conclusion from, so nothing is '
            'being claimed. Trade the doctrine and the chart.'
        )

    # Trim to budget by dropping the least important whole block, never by
    # truncating one mid-sentence — half a rule is worse than no rule.
    blocks.sort(key=lambda pair: pair[0])
    kept: list[str] = []
    used = 0

    for _, block in blocks:
        cost = len(block) + 2
        if used + cost > limit and kept:
            continue
        kept.append(block)
        used += cost

    return '\n\n'.join(kept)


def render(symbol: str = '', interval: str = '') -> str:
    """Just the text, for dropping straight into a prompt."""
    return build(symbol, interval)['text']
