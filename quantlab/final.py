"""Independent final review. Runs as the reviewer, with the reviewer's vault and holdout."""
import argparse
from datetime import date
import hashlib
import json
from pathlib import Path
import sys

from . import t0_rule
from .permits import ReviewVault
from .snapshots import Partition, canonical, digest
from .t0_rule import evaluator_digest


def check_candidate(candidate: dict) -> str:
    """A frozen candidate must match its own fingerprints before anyone acts on it."""
    if (not isinstance(candidate, dict) or candidate.get("schema") != "frozen-candidate-v1"
            or not isinstance(candidate.get("spec"), dict) or not isinstance(candidate.get("evidence"), dict)):
        raise ValueError("Expected a frozen candidate")
    spec, evidence = candidate["spec"], candidate["evidence"]
    body = json.dumps(spec, ensure_ascii=False, sort_keys=True)
    if (hashlib.sha256(body.encode()).hexdigest() != evidence.get("spec_sha256")
            or digest(canonical(evidence)) != candidate.get("candidate_sha256")
            or spec.get("task") != "t0-rule-v1"):
        raise ValueError("Frozen candidate does not match its fingerprints")
    return candidate["candidate_sha256"]


def final_review(vault: ReviewVault, token: str, *, candidate: dict, holdout: Partition, snapshot: str,
                 snapshot_sha256: str, scope: str) -> dict:
    """One authorized look at the holdout. The permit is spent before the first read."""
    key = check_candidate(candidate)
    if candidate["evidence"].get("evaluator_sha256") != evaluator_digest():
        raise ValueError("Evaluator differs from the one the candidate was frozen with")
    vault.consume(token, candidate=key, snapshot=snapshot_sha256, scope=scope)
    rows = holdout.read(snapshot, snapshot_sha256)
    spec = candidate["spec"]
    result = t0_rule.evaluate(rows, **{k: spec[k] for k in t0_rule.CRITERIA})
    # The development criteria, unchanged, on data the research side has never seen.
    verdict = {"schema": "final-review-v1", "verdict": "PASS" if result["decision"]["decision"] == "CANDIDATE" else "FAIL",
               "candidate_sha256": key, "snapshot_sha256": snapshot_sha256, "scope": scope, "result": result}
    vault.record(candidate=key, snapshot=snapshot_sha256, scope=scope, verdict=verdict["verdict"],
                 body=canonical(verdict).decode())
    return verdict


def main() -> None:
    parser = argparse.ArgumentParser(description="Reviewer commands. Run them as the reviewer, never as the researcher.")
    parser.add_argument("--vault", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("authorize", "review"):
        command = commands.add_parser(name)
        command.add_argument("candidate", type=Path, help="Frozen candidate JSON handed over by research")
        command.add_argument("--sha", required=True, help="SHA256 of the sealed holdout snapshot")
        command.add_argument("--scope", required=True)
    commands.choices["authorize"].add_argument("--reviewer", required=True)
    look = commands.choices["review"]
    look.add_argument("--holdout", type=Path, required=True)
    look.add_argument("--snapshot", required=True)
    look.add_argument("--from", dest="start", type=date.fromisoformat, required=True)
    look.add_argument("--to", dest="end", type=date.fromisoformat, required=True)
    commands.add_parser("log")
    args = parser.parse_args()
    try:
        vault = ReviewVault(args.vault)
        if args.command == "log":
            for event in vault.events():
                print(json.dumps(event))
            return
        candidate = json.loads(args.candidate.read_text(encoding="utf-8"))
        if args.command == "authorize":
            print(vault.authorize(candidate=check_candidate(candidate), snapshot=args.sha, scope=args.scope,
                                  reviewer=args.reviewer))
            return
        # The permit arrives on stdin so it never shows in a process list or a shell history.
        print(json.dumps(final_review(
            vault, sys.stdin.read().strip(), candidate=candidate, snapshot=args.snapshot, snapshot_sha256=args.sha,
            holdout=Partition(args.holdout, args.start, args.end), scope=args.scope), ensure_ascii=False))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
