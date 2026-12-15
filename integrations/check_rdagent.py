"""Optional check of the literature draft against the local report. No model call."""
import copy
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from quantlab.external import call
from quantlab.proposal import review

PYTHON = ROOT / ".local/upstreams/rdagent/bin/python"
ADAPTER = Path(__file__).with_name("rdagent_draft.py")
REPORT = ROOT.parent / "研究文档/聪明钱专题/01-聪明钱因子模型的2.0版本.pdf"
DRAFT = ROOT / "examples/smart-money-draft.json"


def broken_drafts(draft: dict) -> dict:
    """Each draft carries one fault the gate must block, with the reason it must give."""
    def window(**changes):
        other = copy.deepcopy(draft)
        next(c for c in other["claims"] if c["field"] == "window").update(changes)
        return other

    return {
        "citation_missing": (window(quote="回溯取其过去 5 个交易日的分钟行情数据", value=5),
                             "missing_citation:window"),
        "window_altered": (window(value=5), "unsupported_value:window"),
        "code_reads_market_data": (draft | {"code": "import pandas as pd\ndf = pd.read_hdf('daily_pv.h5')"},
                                   "code:import:pandas"),
    }


def check() -> dict:
    draft = json.loads(DRAFT.read_text(encoding="utf-8"))
    values = {c["field"]: c["value"] for c in draft["claims"]}
    factor = {draft["id"].replace("-", "_"): {"description": draft["hypothesis"],
                                              "formulation": values["formula"],
                                              "variables": draft["variables"]}}
    source = call(PYTHON, ADAPTER, {"pdf": str(REPORT), "factor": factor}, read=(REPORT,),
                  schema="rdagent-draft-v1", timeout=300)
    result = review(draft, source["pages"], source["sha256"])
    if result["status"] != "REVIEWABLE":
        raise AssertionError(result["reasons"])
    blocked = {}
    for name, (broken, reason) in broken_drafts(draft).items():
        outcome = review(broken, source["pages"], source["sha256"])
        if outcome["status"] != "BLOCKED" or reason not in outcome["reasons"]:
            raise AssertionError(f"{name} was not blocked")
        blocked[name] = outcome["reasons"]
    cited = "".join("".join(str(c[key]).split()) for c in draft["claims"] for key in ("value", "quote"))
    return {"review": result, "rdagent_tasks": source["tasks"], "blocked": blocked,
            "uncited_formulas": [f for f in source["formulas"] if "".join(f["text"].split()) not in cited],
            "versions": source["versions"], "model_calls": 0}


if __name__ == "__main__":
    print(json.dumps(check(), ensure_ascii=False, allow_nan=False, indent=1))
