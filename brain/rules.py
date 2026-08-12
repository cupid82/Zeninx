"""
The rule book, and the lifecycle that keeps it honest.

This is where learning actually happens. Everything else gathers facts; this
decides which facts have earned the right to change how the model trades.

A rule moves through three states:

    candidate  noticed, has some evidence, the model never sees it
    active     the difference survived a permutation test; it is in the prompt
    retired    was active, stopped paying, kept on the record

Two properties matter more than any of the arithmetic below.

FIRST: nothing reaches the model on the strength of a pattern alone. A cohort
has to be big enough (MIN_EVIDENCE), the difference has to be worth acting on
(MIN_EFFECT_R), and it has to beat a shuffle test (MAX_P_VALUE). Most things
the brain notices die at one of those three gates, which is the point. An agent
that writes down every pattern it sees ends up with a rule book of superstitions
and no way to tell which ones are real.

SECOND: promotion is not permanent. Every active rule is re-scored on every
cycle against the whole record. A rule that was true across March and is not
true now gets retired automatically, with the reason written down. Without this
the rule book only ever grows, and an agent that cannot un-learn is worse than
one that never learned — it is confidently wrong and accumulating.

Rule ids are derived from what the rule is about, not randomly, so the same
finding maps to the same rule on every cycle and evidence accumulates instead of
resetting.
"""

from __future__ import annotations

from statistics import fmean

from . import config, mistakes as mistakes_mod
from .jsonstore import read_json, write_json
from .models import Mistake, Rule, Trade, stable_id, utcnow
from .permutation import label_permutation_test


EMPTY_BOOK = {'version': 1, 'updated': None, 'rules': []}


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------


def load_rulebook(path=None) -> list[Rule]:
    book = read_json(path or config.PATHS.rulebook, default=None) or EMPTY_BOOK
    return [Rule.from_dict(row) for row in book.get('rules', []) if isinstance(row, dict)]


def save_rulebook(rules: list[Rule], path=None) -> None:
    write_json(
        path or config.PATHS.rulebook,
        {
            'version': 1,
            'updated': utcnow(),
            'counts': {
                state: sum(1 for r in rules if r.state == state)
                for state in ('candidate', 'active', 'retired')
            },
            'rules': [rule.to_dict() for rule in rules],
        },
    )


def active_rules(rules: list[Rule]) -> list[Rule]:
    """Active rules, strongest effect first."""
    return sorted(
        (r for r in rules if r.state == 'active'),
        key=lambda r: (-abs(r.effect_r), r.p_value),
    )


# ---------------------------------------------------------------------------
# Scoring a claim
# ---------------------------------------------------------------------------


def score_cohort(
    trades: list[Trade],
    cohort_ids: set[str],
    seed: int | None = None,
) -> dict:
    """
    Measure the gap between a cohort and everything else, and test it.

    `effect_r` is signed so that positive always means "avoiding this cohort is
    better" — the direction a rule is written in. The permutation test asks
    whether the cohort's own mean is *worse* than a shuffle would produce, which
    is a one-tailed question because that is the only direction a warning is
    worth writing.
    """
    values = [t.r_multiple for t in trades]
    flags = [t.id in cohort_ids for t in trades]

    cohort = [v for v, flag in zip(values, flags) if flag]
    rest = [v for v, flag in zip(values, flags) if not flag]

    if not cohort or not rest:
        return {
            'sample': len(cohort),
            'rest': len(rest),
            'cohort_expectancy': round(fmean(cohort), 3) if cohort else None,
            'rest_expectancy': round(fmean(rest), 3) if rest else None,
            'effect_r': 0.0,
            'p_value': 1.0,
            'significant': False,
            'test': None,
        }

    result = label_permutation_test(
        values,
        flags,
        n_permutations=config.PERMUTATIONS,
        seed=config.SEED if seed is None else seed,
        alpha=config.MAX_P_VALUE,
        tail='less',
    )

    return {
        'sample': len(cohort),
        'rest': len(rest),
        'cohort_expectancy': round(fmean(cohort), 3),
        'rest_expectancy': round(fmean(rest), 3),
        # Positive = the rest of the book did better = worth avoiding.
        'effect_r': round(fmean(rest) - fmean(cohort), 4),
        'p_value': result.p_value,
        'significant': result.significant,
        'test': result.to_dict(),
    }


# ---------------------------------------------------------------------------
# Proposing
# ---------------------------------------------------------------------------


def _scope_phrase(scope: str, value: str) -> str:
    """Adverbial: reads after a verb — "take something off {here}"."""
    if scope == 'global':
        return 'across the book'
    if scope == 'symbol':
        return f'on {value}'
    if scope == 'setup':
        return f'on "{value}" setups'
    if scope == 'direction':
        return f'on {value} trades'
    return f'on {value}'


def _cohort_noun(scope: str, value: str) -> str:
    """Nominal: reads as an object — "stop taking {this}"."""
    if scope == 'symbol':
        return f'trades on {value}'
    if scope == 'setup':
        return f'the "{value}" setup'
    if scope == 'direction':
        return f'{value} trades'
    return 'these trades'


def family(code: str) -> str:
    """
    Rules that say the same thing in different words.

    The three `losing_*` codes are one finding — a group of trades that loses —
    sliced by symbol, by setup and by direction. On a book where one symbol is
    only ever traded long, all three fire on the identical set of trades and
    produce three near-identical instructions. They are collapsed to one family
    so the brief can keep the strongest and drop the echoes.
    """
    return 'losing' if code.startswith('losing_') else code


def _threshold_for(code: str) -> str:
    return {
        'gave_back_winner': f'{config.GAVE_BACK_R:g}',
        'near_miss_win': f'−{config.NEAR_MISS_R:g}',
        'poor_rr': f'{config.MIN_PLANNED_RR:g}',
        'revenge_entry': f'{config.REVENGE_MINUTES}',
    }.get(code, '')


def propose_from_mistakes(
    trades: list[Trade],
    found: list[Mistake],
    seed: int | None = None,
) -> list[Rule]:
    """
    Turn repeated, costly mistakes into candidate rules.

    Each mistake code is tested at three scopes — the whole book, one symbol,
    one setup tag — because "you give back winners" and "you give back winners
    on gold specifically" call for different fixes, and only the record can say
    which one is true.
    """
    proposals: list[Rule] = []

    for code, mistake_type in mistakes_mod.TYPES.items():
        hits = [m for m in found if m.code == code]
        if not hits:
            continue

        scopes: list[tuple[str, str, set[str]]] = [
            ('global', '', {m.trade_id for m in hits}),
        ]

        for symbol in sorted({m.symbol for m in hits if m.symbol}):
            scopes.append(('symbol', symbol, {m.trade_id for m in hits if m.symbol == symbol}))

        for setup in sorted({m.setup_tag for m in hits if m.setup_tag}):
            scopes.append(('setup', setup, {m.trade_id for m in hits if m.setup_tag == setup}))

        for scope, value, ids in scopes:
            # A scoped cohort is only tested against its own scope, or a symbol
            # that simply trades badly would make every mistake on it look
            # expensive.
            pool = _pool_for(trades, scope, value)
            cohort = ids & {t.id for t in pool}

            if len(cohort) < config.MIN_EVIDENCE or len(pool) - len(cohort) < 2:
                continue

            scored = score_cohort(pool, cohort, seed=seed)
            if scored['effect_r'] < config.MIN_EFFECT_R:
                continue

            text = mistake_type.prescription.format(
                scope=_scope_phrase(scope, value),
                n=len(cohort),
                threshold=_threshold_for(code),
            )

            proposals.append(
                _build(
                    code=code,
                    scope=scope,
                    value=value,
                    text=text,
                    scored=scored,
                    evidence=sorted(cohort),
                )
            )

    return proposals


def propose_from_cohorts(trades: list[Trade], seed: int | None = None) -> list[Rule]:
    """
    Rules about *what* is traded rather than how, straight off the record.

    A setup tag or a symbol that loses reliably is the plainest lesson a track
    record has to offer, and it does not need a detector to find it — only the
    same three gates as everything else.
    """
    proposals: list[Rule] = []

    groupings = (
        ('setup', lambda t: t.setup_tag),
        ('symbol', lambda t: t.symbol),
        ('direction', lambda t: f'{t.symbol} {t.direction}'),
    )

    for scope, key in groupings:
        buckets: dict[str, set[str]] = {}
        for trade in trades:
            buckets.setdefault(key(trade), set()).add(trade.id)

        # Nothing to compare against if the whole book is one bucket.
        if len(buckets) < 2:
            continue

        for value, ids in sorted(buckets.items()):
            if len(ids) < config.MIN_EVIDENCE or len(trades) - len(ids) < 2:
                continue

            scored = score_cohort(trades, ids, seed=seed)
            if scored['effect_r'] < config.MIN_EFFECT_R:
                continue
            if (scored['cohort_expectancy'] or 0) >= 0:
                # Underperforming the rest but still making money is a ranking
                # observation, not a rule to stop.
                continue

            text = (
                f'Stop taking {_cohort_noun(scope, value)} — {len(ids)} trades at '
                f'{scored["cohort_expectancy"]:+.2f}R each against '
                f'{scored["rest_expectancy"]:+.2f}R for everything else. '
                f'Either the setup does not work here or it is not being read correctly; '
                f'until that is resolved, do not open it.'
            )

            proposals.append(
                _build(
                    code=f'losing_{scope}',
                    scope=scope,
                    value=value,
                    text=text,
                    scored=scored,
                    evidence=sorted(ids),
                )
            )

    return proposals


def _pool_for(trades: list[Trade], scope: str, value: str) -> list[Trade]:
    if scope == 'symbol':
        return [t for t in trades if t.symbol == value]
    if scope == 'setup':
        return [t for t in trades if t.setup_tag == value]
    if scope == 'direction':
        return [t for t in trades if f'{t.symbol} {t.direction}' == value]
    return list(trades)


def _build(code: str, scope: str, value: str, text: str, scored: dict, evidence: list[str]) -> Rule:
    return Rule(
        id=stable_id('r', code, scope, value),
        code=code,
        scope=scope,
        scope_value=value,
        text=text,
        state='candidate',
        effect_r=scored['effect_r'],
        p_value=scored['p_value'],
        sample=scored['sample'],
        evidence=evidence,
    )


def resolve_cohort(rule: Rule, trades: list[Trade], found: list[Mistake]) -> tuple[list[Trade], set[str]]:
    """
    Work out which of *today's* trades the rule is about.

    Re-derived from the current record rather than read back from the ids
    stored when the rule was written. Those ids are a historical note; if the
    cohort is frozen to them then a rule can never be measured against
    anything that happened after it was promoted, and "is this still true?"
    becomes unanswerable.
    """
    pool = _pool_for(trades, rule.scope, rule.scope_value)
    ids = {t.id for t in pool}

    if rule.code.startswith('losing_'):
        # The cohort is the group itself — every trade in the scope.
        return trades, ids

    cohort = {m.trade_id for m in found if m.code == rule.code} & ids
    return pool, cohort


# ---------------------------------------------------------------------------
# The lifecycle
# ---------------------------------------------------------------------------


def reconcile(
    existing: list[Rule],
    proposals: list[Rule],
    trades: list[Trade],
    found: list[Mistake] | None = None,
    seed: int | None = None,
) -> tuple[list[Rule], dict]:
    """
    Fold this cycle's findings into the book and move rules between states.

    Returns the new book and a note of everything that changed, which is what
    the cycle log and the CLI report off.
    """
    by_id = {rule.id: rule for rule in existing}
    changes = {'proposed': [], 'promoted': [], 'retired': [], 'revived': [], 'updated': []}

    for proposal in proposals:
        current = by_id.get(proposal.id)

        if current is None:
            by_id[proposal.id] = proposal
            changes['proposed'].append(proposal.id)
            current = proposal
        else:
            # Refresh the measurement; keep the history.
            current.text = proposal.text
            current.effect_r = proposal.effect_r
            current.p_value = proposal.p_value
            current.sample = proposal.sample
            current.evidence = proposal.evidence
            changes['updated'].append(current.id)

            # A retired rule whose evidence has come back is worth another look,
            # as a candidate — it does not go straight back into the prompt.
            if current.state == 'retired' and proposal.p_value <= config.MAX_P_VALUE:
                current.state = 'candidate'
                current.retired_at = None
                current.retired_reason = ''
                changes['revived'].append(current.id)

        if _should_promote(current):
            _promote(current)
            changes['promoted'].append(current.id)

    # Every active rule is re-measured against the record as it stands now,
    # including the ones that were re-proposed — a proposal only exists while
    # the pattern is still strong enough to notice, and a rule that has faded
    # below that threshold is exactly the one that needs re-measuring.
    for rule in by_id.values():
        if rule.state != 'active':
            continue
        _rescore(rule, trades, found or [], seed)

    for rule in by_id.values():
        reason = _retire_reason(rule)
        if reason:
            rule.state = 'retired'
            rule.retired_at = utcnow()
            rule.retired_reason = reason
            changes['retired'].append(rule.id)

    return list(by_id.values()), changes


def _should_promote(rule: Rule) -> bool:
    return (
        rule.state == 'candidate'
        and rule.sample >= config.PROMOTE_AFTER
        and rule.p_value <= config.MAX_P_VALUE
        and rule.effect_r >= config.MIN_EFFECT_R
    )


def _promote(rule: Rule) -> None:
    """Activate, and freeze what it looked like at this moment."""
    rule.state = 'active'
    rule.activated_at = utcnow()
    rule.baseline_effect_r = rule.effect_r
    rule.baseline_sample = rule.sample


def _rescore(rule: Rule, trades: list[Trade], found: list[Mistake], seed: int | None) -> None:
    """Re-measure an active rule against the record as it stands now."""
    pool, cohort = resolve_cohort(rule, trades, found)

    if not cohort or len(pool) - len(cohort) < 2:
        return

    scored = score_cohort(pool, cohort, seed=seed)
    rule.effect_r = scored['effect_r']
    rule.p_value = scored['p_value']
    rule.sample = scored['sample']
    rule.reviews.append(
        {
            'at': utcnow(),
            'effect_r': scored['effect_r'],
            'p_value': scored['p_value'],
            'sample': scored['sample'],
        }
    )
    # Keep the last handful; the full history belongs in the cycle log.
    rule.reviews = rule.reviews[-10:]


def _retire_reason(rule: Rule) -> str:
    """
    Why this rule should stop being shown, or '' to keep it.

    The `grown` guard is the important line. A rule that works stops the mistake
    happening, so its cohort stops growing — and retiring on "no new evidence"
    would retire precisely the rules that are doing their job. Only a rule whose
    cohort has *grown* since promotion and whose effect has *gone* is retired.
    """
    if rule.state != 'active' or rule.baseline_effect_r is None:
        return ''

    grown = rule.sample > rule.baseline_sample
    if not grown:
        return ''

    if rule.effect_r < config.RETIRE_BELOW_R:
        return (
            f'effect fell to {rule.effect_r:+.2f}R over {rule.sample} trades '
            f'(was {rule.baseline_effect_r:+.2f}R over {rule.baseline_sample}) — no longer supported'
        )

    if rule.sample >= rule.baseline_sample + config.REVIEW_AFTER and rule.effect_r < config.MIN_EFFECT_R:
        return (
            f'reviewed after {rule.sample} trades: effect {rule.effect_r:+.2f}R '
            f'is below the bar for a rule in the prompt'
        )

    return ''


def summarise_book(rules: list[Rule]) -> dict:
    return {
        'total': len(rules),
        'active': sum(1 for r in rules if r.state == 'active'),
        'candidate': sum(1 for r in rules if r.state == 'candidate'),
        'retired': sum(1 for r in rules if r.state == 'retired'),
    }
