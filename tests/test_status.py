"""Status engine tests (issue #2).

The three scenarios from the issue run on the sample graph in
demo/fixture_graph.py, whose commits follow the demo history:
4 = Release 1.2 (audit), 5 = Update README, 6 = Rebrand, 7 = Modal change.
The last tests use tiny hand-made graphs for the narrower rules.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import relate

from accesstrace.status import Claim, Status, compute, resolve_ref, stale_evidence
from demo.fixture_graph import build

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def fixture_conn():
    conn = relate.connect(":memory:")
    build(conn)
    yield conn
    conn.close()


def test_audit_release_holds(fixture_conn):
    r = compute(fixture_conn, 4)
    assert r.claim == Claim.HOLDS
    assert r.counts[Status.SUPPORTS] + r.counts[Status.NA] == 55
    assert r.stale_evidence == []


def test_readme_commit_changes_nothing(fixture_conn):
    before, after = compute(fixture_conn, 4), compute(fixture_conn, 5)
    assert stale_evidence(fixture_conn, 5) == {}
    assert after.claim == Claim.HOLDS
    assert {c.sc: c.status for c in before.criteria} == {c.sc: c.status for c in after.criteria}


def test_rebrand_commit_fails_contrast(fixture_conn):
    r = compute(fixture_conn, 6)
    by = r.by_sc()
    assert by["1.4.3"].status == Status.FAILS
    assert set(by["1.4.3"].pages) == {"home", "products", "product", "cart", "checkout", "account"}
    assert by["1.4.11"].status == Status.STALE
    assert by["2.4.7"].status == Status.STALE
    # A colour change must not touch alt text or keyboard traps.
    assert by["1.1.1"].status == Status.SUPPORTS
    assert by["2.1.2"].status == Status.SUPPORTS
    assert r.claim == Claim.FAILS


def test_modal_commit_needs_keyboard_retest_on_cart_and_checkout(fixture_conn):
    r = compute(fixture_conn, 7)
    by = r.by_sc()
    for sc in ("2.1.2", "2.4.3"):
        assert by[sc].status == Status.STALE
        assert by[sc].pages == {"cart": "stale", "checkout": "stale"}
        reason = next(e.reason for e in by[sc].evidence if e.id == "M1")
        assert reason.commits == [7]
        assert "Modal" in reason.via
        assert reason.kinds == ["interaction"]
    # Contrast stays failed: the Modal change is not a style change.
    assert by["1.4.3"].status == Status.FAILS


def test_time_travel_matches_replay(fixture_conn):
    assert resolve_ref(fixture_conn, "v1.2") == 4
    assert resolve_ref(fixture_conn, "HEAD") == 7
    assert resolve_ref(fixture_conn, "HEAD~1") == 6
    assert resolve_ref(fixture_conn, "HEAD^^") == 5
    assert resolve_ref(fixture_conn, "c6") == 6
    with pytest.raises(LookupError):
        resolve_ref(fixture_conn, "nope")


def _tiny(conn, *, examined=None, verdict="SUPPORTS", sc="2.1.2", touched_kinds=("interaction",)):
    """Page P renders A and B; evidence E at commit 1; commit 2 touches B."""
    wcag = json.loads((ROOT / "accesstrace" / "data" / "wcag22.json").read_text(encoding="utf-8"))
    crit = next(c for c in wcag["criteria"] if c["sc"] == sc)
    x = conn.execute
    x("CREATE (:ConformanceClaim {id: 'k', title: 't'})-[:REQUIRES]->(:Criterion {sc: $sc, name: $n, level: $l, affected_by: $ab})",
      {"sc": sc, "n": crit["name"], "l": crit["level"], "ab": crit["affected_by"]})
    x("CREATE (p:Page {name: 'P'}), (a:Component {name: 'A'}), (b:Component {name: 'B'}), "
      "(p)-[:RENDERS]->(a), (p)-[:RENDERS]->(b), (:File {path: 'A.js'})-[:DEFINES]->(a), (:File {path: 'B.js'})-[:DEFINES]->(b), "
      "(c1:Commit {seq: 1, short: 'c1'}), (c2:Commit {seq: 2, short: 'c2'})-[:PARENT]->(c1)")
    x("MATCH (c:Commit {seq: 2}), (f:File {path: 'B.js'}) CREATE (c)-[:TOUCHED {kinds: $k}]->(f)", {"k": list(touched_kinds)})
    x(f"MATCH (c:Commit {{seq: 1}}), (p:Page), (k:Criterion) "
      f"CREATE (e:Evidence {{id: 'E', method: 'manual', tester: 't'}})-[:OBSERVED_AT]->(c), (e)-[:COVERS]->(p), (e)-[:{verdict}]->(k)")
    for name in examined or []:
        x("MATCH (e:Evidence {id: 'E'}), (c:Component {name: $n}) CREATE (e)-[:EXAMINED]->(c)", {"n": name})


def test_narrow_test_ignores_components_it_did_not_examine():
    conn = relate.connect(":memory:")
    _tiny(conn, examined=["A"])
    assert compute(conn, 2).by_sc()["2.1.2"].status == Status.SUPPORTS
    conn.close()
    conn = relate.connect(":memory:")
    _tiny(conn, examined=["B"])
    assert compute(conn, 2).by_sc()["2.1.2"].status == Status.STALE
    conn.close()


def test_irrelevant_change_kind_does_not_expire_evidence():
    conn = relate.connect(":memory:")
    _tiny(conn, touched_kinds=("content",))
    assert compute(conn, 2).by_sc()["2.1.2"].status == Status.SUPPORTS
    conn.close()


def test_not_applicable_expires_when_media_arrives():
    conn = relate.connect(":memory:")
    _tiny(conn, verdict="NOT_APPLICABLE", sc="1.2.2", touched_kinds=("media",))
    assert compute(conn, 1).by_sc()["1.2.2"].status == Status.NA
    assert compute(conn, 2).by_sc()["1.2.2"].status == Status.STALE
    conn.close()


def test_evidence_after_head_is_ignored():
    conn = relate.connect(":memory:")
    _tiny(conn)
    conn.execute("MATCH (e:Evidence) MATCH (c:Commit {seq: 2}) MATCH (e)-[o:OBSERVED_AT]->() DELETE o CREATE (e)-[:OBSERVED_AT]->(c)")
    assert compute(conn, 1).by_sc()["2.1.2"].status == Status.NONE
    assert compute(conn, 1).claim == Claim.INCOMPLETE
    conn.close()
