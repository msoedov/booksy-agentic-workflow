import json
import re
from dataclasses import dataclass
from typing import Protocol

from booksy.jev import THRESHOLD as JEV_THRESHOLD
from booksy.load import Book
from booksy.score import GENRE_CAP, KEEP, SHORTLIST, Scored, pick

MAX_SWAPS = 2
NUM = re.compile(r"\d+(?:\.\d+)?")
WORN = {"Poor", "Fair"}
WEAR = re.compile(
    r"\b(wear|worn|well-worn|read and loved|well-loved|well-thumbed|damage[sd]?|damp|scuff(?:s|ed)?|"
    r"stain(?:s|ed)?|tear|torn|ripped|creased?|crack(?:s|ed)?|dog-eared|faded|foxing|yellow(?:ed|ing)|"
    r"(?:loose|broken) (?:binding|spine|pages?)|battered|tattered|frayed|shabby)\b",
    re.I,
)
FACTORS = {"demand": "recent borrowing", "rating": "patron rating", "condition": "condition", "lifetime": "lifetime borrowing"}

DECIDE_SYSTEM = f"""You are the curator of Booksy, a cooperative library of 20 member-owned books.
Each month exactly {KEEP} books stay and the rest return to their owners.
You get every eligible book with 0-1 component scores from a transparent scoring model, its data and the last patron comment,
plus `scorer_pick` (the {KEEP} the model would keep) and `shortlist` (the only ids you may keep).
Keep `scorer_pick` unless the comments or data show something the scores miss. You may swap at most {MAX_SWAPS} books.
No more than {GENRE_CAP} kept books may share a genre family.
Give every book, kept or not, one plain sentence explaining the decision, using only the data given.
For a returned book, the sentence must name what put it behind the keepers: the factors in its `behind_keepers`,
or physical damage reported in the comment. Never give a patron's opinion of the content (slow, overrated, predictable,
depressing) as the reason. The owner will read it: do not mention scores, the scorer, the shortlist, ids or genre caps.
Return JSON: {{"keep": [ids], "reasons": {{"<id>": "sentence"}}, "swaps": "why you changed scorer_pick, or empty"}}"""

EMAIL_SYSTEM = """You write for Booksy, a cooperative library whose books are lent by their member owners.
Write a short, warm email to a member whose book is leaving the collection this month.
Use only the facts given and introduce no number that is not in them. Explain the reason honestly.
Never blame the owner. If `worn` is true, describe the wear kindly as a sign the book was read and loved.
If `worn` is false, do not mention wear or damage at all.
Never repeat a patron's criticism of the book's content (e.g. slow, overrated, predictable, depressing).
Say the book is returning to them and that they can put it forward again in a future month.
Under 150 words, plain text, signed "The Booksy curators".
If `critique` is present, fix every problem it lists.
Return JSON: {"subject": "...", "body": "..."}"""

CRITIC_SYSTEM = """You check an email from Booksy, a cooperative library, to a member whose book is leaving the collection.
Flag only clear failures:
- it blames the owner for the book or its condition
- cold corporate phrasing, e.g. "we regret to inform you", "any inconvenience"
- a claim that is not in the facts
- no reason for the decision
- it does not say the book is returning to the owner
- it repeats a patron's criticism of the book's content (slow, overrated, predictable, depressing, confusing)
- it mentions wear or damage when `worn` is false
When `worn` is true, describing wear as a sign the book was read and loved is fine. Do not flag style preferences.
Return JSON: {"problems": ["..."]}, with an empty list when the email passes."""


class Client(Protocol):
    def json(self, task: str, system: str, payload: dict, smart: bool = False) -> dict: ...

    def gate(self, facts: dict, email: dict) -> float | None: ...


@dataclass
class Decision:
    keep: list[int]
    reasons: dict[int, str]
    swaps: str
    fallback: bool
    errors: list[str]


def validate_keep(keep: list, scored: list[Scored]) -> list[str]:
    by_id = {s.book.id: s for s in scored}
    shortlist = {s.book.id for s in scored[:SHORTLIST]}
    base_pick = pick(scored)
    base = {s.book.id for s in base_pick}
    if not isinstance(keep, list) or not all(isinstance(i, int) for i in keep):
        return ["keep must be a list of integer ids"]
    errors = []
    if len(keep) != len(base):
        errors.append(f"keep has {len(keep)} ids, need exactly {len(base)}")
    if len(set(keep)) != len(keep):
        errors.append("keep has duplicate ids")
    if outside := sorted(set(keep) - shortlist):
        errors.append(f"ids not in shortlist: {outside}")
    if len(set(keep) - base) > MAX_SWAPS:
        errors.append(f"more than {MAX_SWAPS} swaps from scorer_pick")
    families = [by_id[i].family for i in set(keep) if i in by_id]
    cap = {f: max(GENRE_CAP, sum(s.family == f for s in base_pick)) for f in families}
    if over := sorted({f for f in families if families.count(f) > cap[f]}):
        errors.append(f"genre cap {GENRE_CAP} exceeded for {over}")
    return errors


def behind(s: Scored, keepers: list[Scored]) -> list[str]:
    if s in keepers:
        return []
    return [name for k, name in FACTORS.items() if getattr(s, k) < sum(getattr(x, k) for x in keepers) / len(keepers) - 0.1]


def _book_view(s: Scored, keepers: list[Scored]) -> dict:
    b = s.book
    return {
        "id": b.id, "title": b.title, "author": b.author, "genre": b.genre, "family": s.family,
        "condition": b.condition, "times_borrowed": b.borrowed_total, "borrowed_last_month": b.borrowed_last_month,
        "average_rating": b.rating, "last_patron_comment": b.last_comment,
        "score": s.score, "demand": s.demand, "rating": s.rating, "condition_score": s.condition, "lifetime": s.lifetime,
        "behind_keepers": behind(s, keepers),
    }


def decide(llm: Client, scored: list[Scored]) -> Decision:
    keepers = pick(scored)
    payload = {
        "books": [_book_view(s, keepers) for s in scored],
        "scorer_pick": [s.book.id for s in keepers],
        "shortlist": [s.book.id for s in scored[:SHORTLIST]],
    }
    errors: list[str] = []
    for _ in range(2):
        out = llm.json("decide", DECIDE_SYSTEM, payload | ({"errors": errors} if errors else {}), smart=True)
        keep = out.get("keep", [])
        errors = validate_keep(keep, scored)
        reasons = {int(k): str(v) for k, v in (out.get("reasons") or {}).items() if str(k).isdigit()}
        if not errors:
            return Decision(keep, reasons, str(out.get("swaps") or ""), False, [])
    return Decision(payload["scorer_pick"], {}, "", True, errors)


def stray_numbers(text: str, facts: dict) -> list[str]:
    allowed = {float(n) for n in NUM.findall(json.dumps(facts))}
    return sorted({n for n in NUM.findall(text) if float(n) not in allowed})


def _check(llm: Client, draft: dict, facts: dict) -> list[str]:
    problems = []
    if not draft.get("subject") or not draft.get("body"):
        return ["missing subject or body"]
    text = draft["subject"] + " " + draft["body"]
    if stray := stray_numbers(text, facts):
        problems.append(f"numbers not in the facts: {stray}")
    if not facts["worn"] and WEAR.search(text):
        problems.append(f"mentions wear but the book is in {facts['condition']} condition")
    p = llm.gate(facts, draft)
    if not problems and p is not None and p < JEV_THRESHOLD:
        return []
    review = llm.json("critic", CRITIC_SYSTEM, {"facts": facts, "email": draft})
    if not isinstance(review.get("problems"), list):
        return problems + ["critic returned no problems list"]
    problems += [str(p) for p in review["problems"] if str(p).strip()]
    return problems


@dataclass
class Email:
    to: str
    subject: str
    body: str
    status: str
    problems: list[str]


def write_email(llm: Client, book: Book, reason: str, kept_titles: list[str]) -> Email:
    facts = {
        "owner_name": book.owner_name, "book": book.label, "author": book.author, "genre": book.genre,
        "year": book.year, "condition": book.condition, "worn": book.condition in WORN, "times_borrowed": book.borrowed_total,
        "borrowed_last_month": book.borrowed_last_month, "average_rating": book.rating,
        "last_patron_comment": book.last_comment, "reason": reason, "kept_this_month": kept_titles,
    }
    draft = llm.json("email", EMAIL_SYSTEM, {"facts": facts})
    problems = _check(llm, draft, facts)
    if problems:
        draft = llm.json("email", EMAIL_SYSTEM, {"facts": facts, "critique": problems, "previous": draft})
        problems = _check(llm, draft, facts)
    if not book.complete:
        problems.append("source record has no title")
    to = f"{book.owner_name} <{book.owner_email}>"
    status = "needs_review" if problems else "ready"
    return Email(to, str(draft.get("subject", "")), str(draft.get("body", "")), status, problems)

