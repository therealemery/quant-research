"""Synthetic end-to-end rehearsal: research, independent review, then paper trading.

One process plays all three roles, so this proves the hand-offs, not their separation.
"""
from datetime import date
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import research
from quantlab import board, t0_rule
from quantlab.final import final_review
from quantlab.paper import PaperBook
from quantlab.permits import ReviewVault
from quantlab.snapshots import Partition, canonical, digest

SCOPE, SNAPSHOT, FEED_DAYS = "demo-t0-gap-final", "t0-holdout", 15


def plan() -> dict:
    return json.loads((research.ROOT / "examples/t0-plan.json").read_text(encoding="utf-8"))


def feed() -> list[dict]:
    return t0_rule.synthetic(20261215, date(2027, 1, 4), FEED_DAYS)


def develop(folder: Path, family_plan: dict | None = None) -> dict:
    """Researcher: run the locked plan within its budget, then freeze the candidate."""
    db = research.connect(Path(folder) / "research" / "ledger.sqlite3")
    try:
        report = research.cycle(db, family_plan or plan())
        return {"cycle": report, "candidate": research.freeze(db, report["steps"][-1]["id"])}
    finally:
        db.close()


def seal_holdout(folder: Path) -> tuple[ReviewVault, Partition, str]:
    """Reviewer: a private vault and a holdout snapshot the research side is never handed."""
    private = Path(folder) / "reviewer"
    vault = ReviewVault(private / "vault.sqlite3")
    sealed = private / "holdout"
    sealed.mkdir(exist_ok=True)
    raw = canonical(t0_rule.synthetic(20211231, date(2022, 1, 4), 60))
    (sealed / f"{SNAPSHOT}.json").write_bytes(raw)
    return vault, Partition(sealed, date(2022, 1, 1), date(2022, 12, 31)), digest(raw)


def review(folder: Path, candidate: dict) -> dict:
    """Reviewer: one permit, one look. A second attempt with the same permit must be denied."""
    vault, holdout, sha = seal_holdout(folder)
    token = vault.authorize(candidate=candidate["candidate_sha256"], snapshot=sha, scope=SCOPE,
                            reviewer="pilot-reviewer")
    options = dict(candidate=candidate, holdout=holdout, snapshot=SNAPSHOT, snapshot_sha256=sha, scope=SCOPE)
    verdict = final_review(vault, token, **options)
    try:
        final_review(vault, token, **options)
        again = "allowed"
    except PermissionError:
        again = "denied"
    return {"vault": vault, "verdict": verdict, "second_attempt": again}


def trade(folder: Path, candidate: dict, vault: ReviewVault) -> dict:
    """Paper operator: day-end settlement through a repeated event, a pause and a restart."""
    paper = Path(folder) / "paper"
    try:
        PaperBook.start(paper / "live.sqlite3", candidate=candidate, vault=vault, venue="live")
        live = "allowed"
    except PermissionError:
        live = "denied"
    book = PaperBook.start(paper / "book.sqlite3", candidate=candidate, vault=vault)
    ignored = 0
    for number, row in enumerate(feed()):
        if number == 5:
            book.pause("pilot pause")
        if number == 8:
            book = PaperBook(book.path)
            book.resume("pilot resume")
        book.submit(f"pilot-{row['day']}", row)
        if number == 2:
            ignored += not book.submit(f"pilot-{row['day']}", row)
        book.settle()
    return book.status() | {"duplicates_ignored": ignored, "replayed_days": book.verify(), "live_venue": live}


def run(folder: Path) -> dict:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise ValueError("The pilot needs an empty directory. Permits and verdicts are never reissued.")
    developed = develop(folder)
    candidate = developed["candidate"]
    reviewed = review(folder, candidate)
    paper = trade(folder, candidate, reviewed["vault"])
    (folder / "board.html").write_text(board.render(folder / "research" / "ledger.sqlite3"), encoding="utf-8")
    result = reviewed["verdict"]["result"]
    held = ("days", "fills", "net_fen", "stressed_net_fen", "restoration_rate", "overnight_days")
    return {"synthetic": True, "cycle": developed["cycle"],
            "candidate": {k: candidate[k] for k in ("spec_id", "trial", "candidate_sha256")},
            "final_review": {"verdict": reviewed["verdict"]["verdict"], "second_attempt": reviewed["second_attempt"],
                             "holdout": {k: result[k] for k in held} | {
                                 k: result["decision"]["statistics"][k] for k in ("t_stat", "dsr")},
                             "vault_events": [e["event"] for e in reviewed["vault"].events()]},
            "paper": paper}


if __name__ == "__main__":
    if len(sys.argv) > 2:
        sys.exit("Usage: pilot.py [empty directory]")
    try:
        if len(sys.argv) == 2:
            report = run(Path(sys.argv[1]))
        else:
            with TemporaryDirectory() as scratch:
                report = run(Path(scratch))
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
    print(json.dumps(report, ensure_ascii=False))
