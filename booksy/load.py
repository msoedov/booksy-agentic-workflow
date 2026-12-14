import csv
from dataclasses import dataclass
from pathlib import Path

# Book trade grades: Fine outranks Very good. "Excellent" is not a trade grade; treated as top.
CONDITION = {"Poor": 0.1, "Fair": 0.35, "Good": 0.6, "Very good": 0.8, "Fine": 0.95, "Excellent": 1.0}


@dataclass(frozen=True)
class Book:
    id: int
    title: str
    author: str
    genre: str
    year: int | None
    condition: str
    borrowed_total: int
    borrowed_last_month: int
    rating: float | None
    owner_name: str
    owner_email: str
    isbn: str
    last_comment: str

    @property
    def complete(self) -> bool:
        return bool(self.title)

    @property
    def label(self) -> str:
        return self.title or f"your {self.author} book"


def _num(v: str, kind: type, hi: float, name: str, issues: list[str], i: int) -> int | float | None:
    if not v:
        return None
    try:
        n = kind(v)
    except ValueError:
        issues.append(f"row {i}: {name} {v!r} is not a number, treated as missing")
        return None
    if not 0 <= n <= hi:
        issues.append(f"row {i}: {name} {v} out of range, treated as missing")
        return None
    return n


def load(path: str | Path) -> tuple[list[Book], list[str]]:
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))[1:]
    books, issues = [], []
    for i, r in enumerate(rows, start=1):
        if len(r) != 12:
            issues.append(f"row {i}: expected 12 columns, got {len(r)}, skipped")
            continue
        r = [c.strip() for c in r]
        b = Book(
            id=i,
            title=r[0],
            author=r[1],
            genre=r[2],
            year=_num(r[3], int, 9999, "year", issues, i),
            condition=r[4],
            borrowed_total=_num(r[5], int, 1e9, "times borrowed", issues, i) or 0,
            borrowed_last_month=_num(r[6], int, 1e9, "borrowed last month", issues, i) or 0,
            rating=_num(r[7], float, 5, "rating", issues, i),
            owner_name=r[8],
            owner_email=r[9],
            isbn=r[10],
            last_comment=r[11],
        )
        books.append(b)
        if not b.title:
            issues.append(f"row {i}: missing title, excluded from ranking, email needs review")
        if not b.isbn:
            issues.append(f"row {i}: missing isbn")
        if b.year is None:
            issues.append(f"row {i}: missing year")
        if b.rating is None:
            issues.append(f"row {i}: no rating, using prior")
        if b.condition not in CONDITION:
            issues.append(f"row {i}: unknown condition {b.condition!r}, scored as Good")
        if b.borrowed_last_month > b.borrowed_total:
            issues.append(f"row {i}: borrowed last month exceeds total")
        if not b.owner_email:
            issues.append(f"row {i}: missing owner email")
    same = sum(1 for b in books if b.borrowed_total and b.borrowed_total == b.borrowed_last_month)
    if same > len(books) / 2:
        issues.append(f"{same} of {len(books)} rows: every lifetime borrow was last month, so lifetime adds little beyond demand")
    return books, issues
