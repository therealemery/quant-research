"""Gate for literature proposals. Locates each claim in the source text. Never approves."""
import ast
from math import isfinite
import re

from .snapshots import canonical, digest

KEYS = {"id", "source", "hypothesis", "variables", "claims", "deviations", "undetermined",
        "challenges", "code"}
REQUIRED = ("formula", "universe", "rebalance", "cost", "sample_period")
IMPORTS = {"math", "statistics"}
NAMES = {"open", "exec", "eval", "compile", "input", "globals", "locals", "vars", "getattr",
         "setattr", "delattr", "breakpoint"}


def _need(ok: object) -> None:
    if not ok:
        raise ValueError("Malformed proposal draft")


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _name(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[a-z0-9_-]{1,64}", value) is not None


def _value(value: object) -> bool:
    return _text(value) or (type(value) in (int, float) and isfinite(value))


def _page(value: object) -> bool:
    return type(value) is int and value >= 1


def _rows(items: object, keys: set) -> list[dict]:
    _need(isinstance(items, list) and all(isinstance(i, dict) and set(i) == keys for i in items))
    return items


def _squash(text: str) -> str:
    return "".join(text.split())


def _locate(pages: list[str], page: int, quote: str) -> int | None:
    """1-based line where the quote starts. PDF extraction moves whitespace freely."""
    needle = _squash(quote)
    if page > len(pages) or len(needle) < 6:
        return None
    lines = [_squash(line) for line in pages[page - 1].splitlines()]
    at = "".join(lines).find(needle)
    if at < 0:
        return None
    for number, line in enumerate(lines, 1):
        at -= len(line)
        if at < 0:
            return number


def screen_code(source: str) -> list[str]:
    """Static screen for review. The platform never executes draft code."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return ["syntax"]
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(f"import:{a.name}" for a in node.names if a.name.split(".")[0] not in IMPORTS)
        elif isinstance(node, ast.ImportFrom):
            if node.level or node.module.split(".")[0] not in IMPORTS:
                found.add("import:" + "." * node.level + (node.module or ""))
        elif isinstance(node, ast.Name) and (node.id in NAMES or node.id.startswith("__")):
            found.add(f"name:{node.id}")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            found.add(f"attribute:{node.attr}")
    return sorted(found)


def review(draft: dict, pages: list[str], source_sha256: str) -> dict:
    """Check a draft against page texts the trusted reader extracted from the cited file."""
    _need(isinstance(draft, dict) and set(draft) == KEYS and _name(draft["id"]))
    _need(isinstance(pages, list) and all(isinstance(p, str) for p in pages))
    source = draft["source"]
    _need(isinstance(source, dict) and set(source) == {"title", "sha256", "pages"}
          and _text(source["title"]) and _page(source["pages"]) and isinstance(source["sha256"], str))
    _need(_text(draft["hypothesis"]) and isinstance(draft["variables"], dict)
          and all(_text(k) and _text(v) for k, v in draft["variables"].items()))
    claims = _rows(draft["claims"], {"field", "value", "page", "quote"})
    _need(all(_name(c["field"]) and _value(c["value"]) and _page(c["page"]) and isinstance(c["quote"], str)
              for c in claims) and len({c["field"] for c in claims}) == len(claims))
    deviations = _rows(draft["deviations"], {"field", "value", "reason"})
    _need(all(isinstance(d["field"], str) and _value(d["value"]) and isinstance(d["reason"], str)
              for d in deviations))
    open_items = _rows(draft["undetermined"], {"field", "question"})
    _need(all(_name(u["field"]) and _text(u["question"]) for u in open_items))
    challenges = _rows(draft["challenges"], {"text", "page", "quote"})
    _need(all(_text(c["text"]) and (c["page"] is None) == (c["quote"] is None)
              and (c["page"] is None or (_page(c["page"]) and isinstance(c["quote"], str)))
              for c in challenges))
    _need(draft["code"] is None or isinstance(draft["code"], str))

    reasons = []
    if source["sha256"] != source_sha256 or source["pages"] != len(pages):
        reasons.append("source_mismatch")
    values, located = {}, []
    for item in claims:
        line = _locate(pages, item["page"], item["quote"])
        value, quote = item["value"], item["quote"]
        if line is None:
            reasons.append(f"missing_citation:{item['field']}")
        elif (_squash(value) not in _squash(quote) if isinstance(value, str) else
              abs(value) not in {float(n) for n in re.findall(r"\d+(?:\.\d+)?", quote)}):
            reasons.append(f"unsupported_value:{item['field']}")
        values[item["field"]] = value
        located.append(item | {"line": line})
    unknown = {u["field"] for u in open_items}
    reasons += [f"conflict:{f}" for f in sorted(unknown & values.keys())]
    reasons += [f"missing_field:{f}" for f in REQUIRED if f not in values and f not in unknown]
    for change in deviations:
        field = change["field"]
        if field not in values or values[field] == change["value"] or not change["reason"].strip():
            reasons.append(f"invalid_deviation:{field}")
    if not challenges:
        reasons.append("no_challenge")
    doubts = []
    for number, item in enumerate(challenges, 1):
        line = None if item["page"] is None else _locate(pages, item["page"], item["quote"])
        if item["page"] is not None and line is None:
            reasons.append(f"missing_citation:challenge-{number}")
        doubts.append(item | {"line": line})
    findings = screen_code(draft["code"]) if draft["code"] is not None else []
    reasons += [f"code:{f}" for f in findings]
    return {"schema": "proposal-review-v1", "id": draft["id"],
            "status": "BLOCKED" if reasons else "REVIEWABLE",
            "kind": "variant" if deviations else "replication", "reasons": reasons,
            "source": source, "hypothesis": draft["hypothesis"], "variables": draft["variables"],
            "claims": located, "deviations": deviations, "undetermined": open_items,
            "challenges": doubts, "draft_sha256": digest(canonical(draft))}
