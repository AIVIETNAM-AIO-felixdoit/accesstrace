"""Sample evidence records, until the real ones land (issues #6 and #7).

`accesstrace demo` falls back to these when demo/evidence/ holds no records,
and says so. They are the records of demo/fixture_graph.py rewritten in the
evidence record format, so they load through graph.add_evidence like real
files would. Testers are fictional and marked "(demo)"; the automated
results here are not real scans.
"""
from __future__ import annotations

from demo import fixture_graph as fx

# Fixture commit numbers -> refs in the demo history built by demo/history.py.
COMMIT_REF = {4: "v1.2", 6: "HEAD~1"}


def sample_records() -> list[dict]:
    recs = []
    for eid, seq, method, tester, pages, examined, sup, ref, notes in fx.EVIDENCE:
        recs.append({"id": eid, "method": method, "tester": tester, "commit": COMMIT_REF[seq], "pages": pages,
                     "components": examined, "supports": sup, "refutes": ref, "notes": notes, "sample": True})
    na, note = fx.NOT_APPLICABLE
    recs.append({"id": "NA-1", "method": "review", "tester": "Lan Pham (demo)", "commit": "v1.2",
                 "pages": fx.ALL_PAGES, "criteria": na, "result": "not-applicable", "notes": note, "sample": True})
    findings: dict[str, list[dict]] = {}
    for eid, rule, impact, sc, comp, help_ in fx.FINDINGS:
        findings.setdefault(eid, []).append({"rule": rule, "impact": impact, "criterion": sc,
                                             "component": comp, "help": help_})
    for r in recs:
        if r["id"] in findings:
            r["findings"] = findings[r["id"]]
    return recs
