"""
Finding the few lines worth showing, out of everything that has been written.

The model gets one short block of context per run. As the memory file and the
strategy folder grow, "show it everything" stops being an option long before
"show it the right thing" stops being necessary — so something has to rank.

BM25, in about eighty lines of standard library. It is a lexical ranker: it
scores a document by how many of the query's words it contains, weighted so that
rare words count for more than common ones and so that a long document does not
win simply by being long.

An embedding model would rank better on paraphrase. It would also mean a second
model resident in memory next to qwen3:4b on a machine that is already swapping
half of it to CPU, and a dependency that can break. Trading language is narrow
and repetitive — "sweep", "ADX", "XAUUSD", "stopped out" — which is exactly the
vocabulary lexical search handles well.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass


TOKEN = re.compile(r'[a-z0-9]+')

#: Words too common in trading notes to carry signal.
STOPWORDS = frozenset(
    """
    a an the and or but if then than that this these those is are was were be been being
    do does did done have has had having i it its of on in at to for from with without
    by as so not no nor too very can will just should now
    trade trades trading price prices level levels chart charts market markets
    """.split()
)


def tokenize(text: str) -> list[str]:
    return [t for t in TOKEN.findall(str(text).lower()) if t not in STOPWORDS and len(t) > 1]


@dataclass
class Hit:
    """One ranked document."""

    id: str
    score: float
    text: str
    meta: dict


class Index:
    """
    A BM25 index over short documents.

    k1 and b are the standard defaults. b=0.75 partially normalises for length,
    which suits a corpus mixing one-line lessons with paragraph-long strategy
    sections.
    """

    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.docs: list[dict] = []
        self.df: dict[str, int] = {}
        self.avg_len = 0.0

    def add(self, doc_id: str, text: str, meta: dict | None = None) -> None:
        tokens = tokenize(text)
        if not tokens:
            return

        counts: dict[str, int] = {}
        for token in tokens:
            counts[token] = counts.get(token, 0) + 1

        self.docs.append(
            {'id': doc_id, 'text': text, 'meta': meta or {}, 'tf': counts, 'len': len(tokens)}
        )
        for token in counts:
            self.df[token] = self.df.get(token, 0) + 1

        self.avg_len = sum(d['len'] for d in self.docs) / len(self.docs)

    def _idf(self, token: str) -> float:
        """
        Inverse document frequency, floored at zero.

        The textbook BM25 idf goes negative for a term in more than half the
        documents, which would let a common word actively subtract from a score.
        In a corpus this small that happens easily and produces nonsense
        rankings, so the floor stays.
        """
        n = len(self.docs)
        df = self.df.get(token, 0)
        if df == 0:
            return 0.0
        return max(0.0, math.log(1 + (n - df + 0.5) / (df + 0.5)))

    def search(self, query: str, limit: int = 6, boost: dict[str, float] | None = None) -> list[Hit]:
        """
        Rank documents against `query`.

        `boost` multiplies the score of specific document ids — used to push a
        pinned rule or a lesson about the symbol being traded up the list without
        distorting the ranking of everything else.
        """
        tokens = tokenize(query)
        if not tokens or not self.docs:
            return []

        boost = boost or {}
        hits = []

        for doc in self.docs:
            score = 0.0
            for token in tokens:
                tf = doc['tf'].get(token, 0)
                if not tf:
                    continue
                norm = 1 - self.b + self.b * (doc['len'] / self.avg_len if self.avg_len else 1)
                score += self._idf(token) * (tf * (self.k1 + 1)) / (tf + self.k1 * norm)

            if score <= 0:
                continue

            score *= boost.get(doc['id'], 1.0)
            hits.append(Hit(id=doc['id'], score=round(score, 4), text=doc['text'], meta=doc['meta']))

        hits.sort(key=lambda hit: -hit.score)
        return hits[:limit]


def index_lessons(lessons) -> Index:
    """Build an index over memory entries."""
    index = Index()
    for lesson in lessons:
        index.add(
            lesson.id,
            f'{lesson.symbol} {lesson.kind} {lesson.text}',
            {'kind': lesson.kind, 'symbol': lesson.symbol, 'pinned': lesson.pinned, 'raw': lesson.text},
        )
    return index


def index_strategies(strategies) -> Index:
    """
    Build an index over strategy documents, one entry per section.

    Section-level rather than document-level so a question about stop placement
    returns the Stop section rather than a whole strategy the model then has to
    read through — at 7 tok/s, handing it three paragraphs to find one line is
    not free.
    """
    index = Index()
    for strategy in strategies:
        header = f'{strategy.name} {" ".join(strategy.markets)} {" ".join(strategy.tags)}'
        for heading, content in strategy.sections.items():
            index.add(
                f'{strategy.name}#{heading}',
                f'{header} {heading} {content}',
                {'strategy': strategy.name, 'section': heading, 'raw': content},
            )
    return index
