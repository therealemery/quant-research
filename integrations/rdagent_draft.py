"""RD-Agent side of a literature draft. Runs only in the pinned RD-Agent environment.

Reads {"pdf": path, "factor": {name: {description, formulation, variables}}} on stdin.
No model is called. RD-Agent reads the pages and holds the draft as its own factor task.
"""
import contextlib
import hashlib
import json
import os
import re
import sys

# A reviewer aid: every "name = expression" in the text, up to the first CJK character.
FORMULA = re.compile(r"[A-Za-z][A-Za-z0-9]*\s*=\s*[^一-鿿，。；：（）\n]+")


def offline(event, _):
    if event in ("socket.connect", "socket.sendto", "socket.getaddrinfo"):
        raise PermissionError("Adapters run offline")


def read(job: dict) -> dict:
    os.environ.update(LITELLM_LOCAL_MODEL_COST_MAP="True", LITELLM_TELEMETRY="False")
    from importlib.metadata import version

    from rdagent.components.document_reader.document_reader import load_documents_by_langchain
    from rdagent.scenarios.qlib.factor_experiment_loader.json_loader import FactorExperimentLoaderFromDict

    with open(job["pdf"], "rb") as source:
        sha = hashlib.sha256(source.read()).hexdigest()
    documents = load_documents_by_langchain(job["pdf"])
    if [d.metadata["page"] for d in documents] != list(range(len(documents))):
        raise ValueError("Pages out of order")
    pages = [d.page_content for d in documents]
    formulas = sorted({(number, " ".join(found.split())) for number, text in enumerate(pages, 1)
                       for found in FORMULA.findall(text)})
    tasks = FactorExperimentLoaderFromDict().load(job["factor"]).sub_tasks
    return {"schema": "rdagent-draft-v1", "sha256": sha, "pages": pages,
            "formulas": [{"page": number, "text": text} for number, text in formulas],
            "tasks": [task.get_task_information() for task in tasks],
            "versions": {name: version(name) for name in ("rdagent", "pypdf")}}


if __name__ == "__main__":
    sys.addaudithook(offline)
    with contextlib.redirect_stdout(sys.stderr):
        result = read(json.load(sys.stdin))
    print(json.dumps(result, allow_nan=False))
