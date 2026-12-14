import json
import os
import re
import sys
from pathlib import Path

from booksy.agents import Client, decide, write_email
from booksy.load import load
from booksy.score import score

DROP_REASON = "it ranked below this month's five keepers on recent demand, patron rating and condition"
INCOMPLETE_REASON = "some of its details are missing from our records, so it could not be included in this month's review"


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def cost_summary(log: list[dict]) -> dict:
    by_task: dict[str, dict] = {}
    for e in log:
        t = by_task.setdefault(e["task"], {"calls": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0})
        t["calls"] += 1
        t["tokens_in"] += e.get("tokens_in", 0)
        t["tokens_out"] += e.get("tokens_out", 0)
        t["cost_usd"] += e.get("cost_usd") or 0
    for t in by_task.values():
        t["cost_usd"] = round(t["cost_usd"], 6)
    return {"by_task": by_task, "total_usd": round(sum(t["cost_usd"] for t in by_task.values()), 6)}


def run(csv_path: str | Path, out_dir: str | Path, llm: Client) -> dict:
    out = Path(out_dir)
    emails_dir = out / "emails"
    emails_dir.mkdir(parents=True, exist_ok=True)
    for old in emails_dir.glob("*.md"):
        old.unlink()

    books, issues = load(csv_path)
    scored = score(books)
    d = decide(llm, scored)
    rank = {s.book.id: i for i, s in enumerate(scored, start=1)}
    by_id = {s.book.id: s for s in scored}
    kept_titles = [by_id[i].book.title for i in d.keep]

    records = []
    for b in books:
        s = by_id.get(b.id)
        keep = b.id in d.keep
        reason = d.reasons.get(b.id) or (INCOMPLETE_REASON if not b.complete else DROP_REASON)
        rec = {
            "id": b.id, "title": b.title, "author": b.author, "owner": b.owner_name, "decision": "keep" if keep else "drop",
            "rank": rank.get(b.id), "reason": reason,
            "scores": {k: getattr(s, k) for k in ("score", "demand", "rating", "condition", "lifetime")} if s else None,
        }
        if not keep:
            e = write_email(llm, b, reason, kept_titles)
            name = f"{_slug(b.owner_name)}-{_slug(b.label)}.md"
            (emails_dir / name).write_text(
                f"To: {e.to}\nSubject: {e.subject}\nStatus: {e.status}\n\n{e.body}\n", encoding="utf-8"
            )
            rec |= {"email": f"emails/{name}", "email_status": e.status, "email_problems": e.problems}
        records.append(rec)

    result = {
        "kept": kept_titles,
        "overrode_scorer": d.swaps,
        "fallback_to_scorer": d.fallback,
        "decision_errors": d.errors,
        "data_issues": issues,
        "cost": cost_summary(llm.log),
        "books": records,
    }
    (out / "decisions.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    with open(out / "run_log.jsonl", "w", encoding="utf-8") as f:
        for entry in llm.log:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return result


def main() -> None:
    csv_path = sys.argv[1] if len(sys.argv) > 1 else "data.csv"
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "out"
    if os.environ.get("BOOKSY_FAKE"):
        from booksy.llm import FakeLLM

        llm = FakeLLM()
    else:
        from booksy.llm import LLM

        llm = LLM()
    r = run(csv_path, out_dir, llm)
    review = [b["title"] or b["author"] for b in r["books"] if b.get("email_status") == "needs_review"]
    print(f"kept: {', '.join(r['kept'])}")
    print(f"cost: ${r['cost']['total_usd']:.4f} this run")
    print(f"emails: {sum('email' in b for b in r['books'])} written to {out_dir}/emails, needs review: {review or 'none'}")


if __name__ == "__main__":
    main()
