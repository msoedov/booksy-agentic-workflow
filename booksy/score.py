import math
from dataclasses import dataclass

from booksy.load import CONDITION, Book

WEIGHTS = {"demand": 0.4, "rating": 0.3, "condition": 0.2, "lifetime": 0.1}
KEEP = 5
SHORTLIST = 8
GENRE_CAP = 2
FAMILIES = (("science fiction", "science fiction"), ("thriller", "thriller"), ("mystery", "mystery"), ("fantasy", "fantasy"))


def family(genre: str) -> str:
    g = genre.lower()
    return next((f for key, f in FAMILIES if key in g), g)


@dataclass(frozen=True)
class Scored:
    book: Book
    demand: float
    rating: float
    condition: float
    lifetime: float
    score: float

    @property
    def family(self) -> str:
        return family(self.book.genre)


def score(books: list[Book], weights: dict[str, float] = WEIGHTS) -> list[Scored]:
    books = [b for b in books if b.complete]
    if not books:
        return []
    rated = [b.rating for b in books if b.rating is not None]
    prior = sum(rated) / len(rated) if rated else 4.0
    max_last = max(b.borrowed_last_month for b in books) or 1
    max_total = math.log1p(max(b.borrowed_total for b in books)) or 1
    total_w = sum(weights.values())
    out = []
    for b in books:
        n = b.borrowed_total
        smoothed = ((b.rating if b.rating is not None else prior) * n + prior * 3) / (n + 3)
        c = {
            "demand": b.borrowed_last_month / max_last,
            "rating": min(1.0, max(0.0, (smoothed - 3) / 2)),
            "condition": CONDITION.get(b.condition, CONDITION["Good"]),
            "lifetime": math.log1p(n) / max_total,
        }
        s = sum(c[k] * weights[k] for k in c) / total_w
        out.append(Scored(book=b, score=round(s, 4), **{k: round(v, 4) for k, v in c.items()}))
    return sorted(out, key=lambda x: (-x.score, x.book.id))


def pick(scored: list[Scored], n: int = KEEP, cap: int = GENRE_CAP) -> list[Scored]:
    kept, count = [], {}
    for s in scored:
        if len(kept) == n:
            break
        if count.get(s.family, 0) < cap:
            kept.append(s)
            count[s.family] = count.get(s.family, 0) + 1
    kept += [s for s in scored if s not in kept][: n - len(kept)]
    return kept
