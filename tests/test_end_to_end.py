"""Real scan of the demo repository + evidence records -> the three scenarios of issue #2.

The evidence comes from demo/fixture_graph.py, rewritten into the record
format of issue #7 and loaded through graph.add_evidence, so this checks the
scanner, the evidence writer and the status engine together.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
import relate

from accesstrace import graph
from accesstrace.config import Config
from accesstrace.ingest_repo import ingest
from accesstrace.status import Claim, Status, compute
from demo import fixture_graph as fx

ROOT = Path(__file__).resolve().parents[1]
COMMIT_REF = {4: "v1.2", 6: "HEAD~1"}


def fixture_records() -> list[dict]:
    recs = []
    for eid, seq, method, tester, pages, examined, sup, ref, notes in fx.EVIDENCE:
        recs.append({"id": eid, "method": method, "tester": tester, "commit": COMMIT_REF[seq], "pages": pages,
                     "components": examined, "supports": sup, "refutes": ref, "notes": notes, "sample": True})
    na, note = fx.NOT_APPLICABLE
    recs.append({"id": "NA-1", "method": "review", "tester": "Lan Pham (demo)", "commit": "v1.2", "pages": fx.ALL_PAGES,
                 "criteria": na, "result": "not-applicable", "notes": note, "sample": True})
    return recs


@pytest.fixture(scope="module")
def store():
    if not (ROOT / "demo" / "history.py").exists():
        pytest.skip("demo/history.py (issue #5) is not in this checkout")
    subprocess.run([sys.executable, str(ROOT / "demo" / "history.py")], check=True, capture_output=True)
    conn = relate.connect(":memory:")
    ingest(conn, ROOT / ".demo-work", Config())
    conn.autocommit = False
    for rec in fixture_records():
        graph.add_evidence(conn, rec)
    conn.commit()
    conn.autocommit = True
    yield conn
    conn.close()


def test_scenarios_on_the_real_graph(store):
    assert compute(store, 4).claim == Claim.HOLDS
    assert compute(store, 5).claim == Claim.HOLDS
    r6 = compute(store, 6).by_sc()
    assert r6["1.4.3"].status == Status.FAILS
    assert r6["1.1.1"].status == Status.SUPPORTS
    r7 = compute(store, 7).by_sc()
    for sc in ("2.1.2", "2.4.3"):
        assert r7[sc].status == Status.STALE
        assert r7[sc].pages == {"cart": "stale", "checkout": "stale"}


def test_real_graph_agrees_with_the_sample_graph(store):
    sample = relate.connect(":memory:")
    fx.build(sample)
    for head in (4, 5, 6, 7):
        real = {c.sc: (c.status, c.pages) for c in compute(store, head).criteria}
        expected = {c.sc: (c.status, c.pages) for c in compute(sample, head).criteria}
        assert real == expected, f"commit {head}"
    sample.close()


def test_unknown_names_are_refused(store):
    with pytest.raises(graph.EvidenceError, match="unknown page: basket"):
        graph.add_evidence(store, {"id": "X1", "method": "manual", "tester": "t", "commit": "HEAD",
                                   "pages": ["basket"], "criteria": ["2.1.1"], "result": "pass"})
    with pytest.raises(graph.EvidenceError, match="unknown criterion: 2.1.20"):
        graph.add_evidence(store, {"id": "X2", "method": "manual", "tester": "t", "commit": "HEAD",
                                   "pages": ["cart"], "criteria": ["2.1.20"], "result": "pass"})
    with pytest.raises(graph.EvidenceError, match="result must be one of"):
        graph.add_evidence(store, {"id": "X3", "method": "manual", "tester": "t", "commit": "HEAD",
                                   "pages": ["cart"], "criteria": ["2.1.1"], "result": "passed"})
